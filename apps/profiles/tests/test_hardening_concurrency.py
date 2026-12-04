"""Hardening tests for profiles: concurrency/locking, erasure, URL validation, and media rollback cleanup."""

import pytest
from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.db import transaction

from apps.dashboard.tests.helpers import make_image
from apps.profiles import images
from apps.profiles import services as s
from apps.profiles.admin import ProfileAdminForm, ProfileLinkAdminForm
from apps.profiles.models import Profile, ProfileMedia, SlugRegistry
from apps.public.views import _http_url
from tests.factories import ProfileFactory, make_complete_profile

pytestmark = pytest.mark.django_db


class TestSlugAndDeletionLocking:
    def test_change_slug_locks_profile_before_quota_check(self, monkeypatch):
        profile = ProfileFactory(slug="premier-slug-test")
        events: list[str] = []
        real_lock = s._lock_profile
        real_count = s.slug_changes_last_year

        def spy_lock(p):
            events.append("lock")
            return real_lock(p)

        def spy_count(p):
            events.append("quota")
            return real_count(p)

        monkeypatch.setattr(s, "_lock_profile", spy_lock)
        monkeypatch.setattr(s, "slug_changes_last_year", spy_count)

        s.change_slug(profile, "deuxieme-slug-test")
        assert events == ["lock", "quota"]

    def test_change_slug_with_stale_instance_retires_actual_current_slug(self, settings):
        settings.SLUG_MAX_CHANGES_PER_YEAR = 2
        profile = ProfileFactory(slug="slug-initial-test")
        stale = Profile.objects.get(pk=profile.pk)

        s.change_slug(profile, "slug-intermediaire")
        s.change_slug(stale, "slug-final-test")

        stale.refresh_from_db()
        assert stale.slug == "slug-final-test"
        assert SlugRegistry.objects.get(slug="slug-initial-test").kind == SlugRegistry.Kind.OLD
        assert SlugRegistry.objects.get(slug="slug-intermediaire").kind == SlugRegistry.Kind.OLD
        assert SlugRegistry.objects.get(slug="slug-final-test").kind == SlugRegistry.Kind.CURRENT

    def test_change_slug_with_stale_instance_respects_quota_and_is_idempotent_on_same_slug(self, settings):
        settings.SLUG_MAX_CHANGES_PER_YEAR = 1
        profile = ProfileFactory(slug="slug-quota-un")
        stale = Profile.objects.get(pk=profile.pk)

        s.change_slug(profile, "slug-quota-deux")
        # Same target slug as already committed by the first worker: idempotent no-op.
        assert s.change_slug(stale, "slug-quota-deux").slug == "slug-quota-deux"
        # Different target slug hits the updated quota under the lock.
        with pytest.raises(ValidationError):
            s.change_slug(stale, "slug-quota-trois")

    def test_delete_profile_locks_and_is_idempotent_with_stale_instance(
        self, monkeypatch, django_capture_on_commit_callbacks
    ):
        profile = ProfileFactory(slug="profil-a-supprimer")
        stale = Profile.objects.get(pk=profile.pk)
        lock_calls = []
        real_lock = s._lock_profile

        def spy_lock(p):
            lock_calls.append(p.pk)
            return real_lock(p)

        monkeypatch.setattr(s, "_lock_profile", spy_lock)

        with django_capture_on_commit_callbacks(execute=True):
            s.delete_profile(profile)
        profile.refresh_from_db()
        first_slug = profile.slug

        # Second call with stale in-memory copy must lock, see DELETED, and exit without re-hashing.
        with django_capture_on_commit_callbacks(execute=True):
            s.delete_profile(stale)
        profile.refresh_from_db()
        assert profile.status == Profile.Status.DELETED
        assert profile.slug == first_slug
        assert lock_calls == [profile.pk, profile.pk]

    def test_change_slug_refuses_deleted_profile(self):
        profile = ProfileFactory(slug="profil-supprime-slug")
        stale = Profile.objects.get(pk=profile.pk)
        s.delete_profile(profile)
        with pytest.raises(ValidationError):
            s.change_slug(stale, "nouveau-slug-apres")

    def test_reserve_slug_does_not_override_erased_slug(self, django_capture_on_commit_callbacks):
        profile = ProfileFactory(slug="ancien-metier-efface")
        with django_capture_on_commit_callbacks(execute=True):
            s.delete_profile(profile)

        assert s.reserve_slug("ancien-metier-efface", "trade") is False
        assert not SlugRegistry.objects.filter(slug="ancien-metier-efface").exists()
        assert s.resolve_slug("ancien-metier-efface") == (SlugRegistry.Kind.ERASED, None)


class TestStrictUrlHardening:
    @pytest.mark.parametrize(
        "bad_url",
        [
            "http://exemple.test",
            "javascript:alert(1)",
            "data:text/html,<script>alert(1)</script>",
            "https://exemple.test/a\r\nb",
            "https://exemple.test/a\nb",
            "https://exemple.test/\tb",
            "https://exemple.test\n",
            "\thttps://exemple.test",
            "https://exemple.test/\x00",
            "https://exemple.test/\x7f",
            "https://exemple.test/\x85",
            "https://exemple.test/\u202eevil",
            "https://exemple.test/\u200eevil",
            "https://exemple.test/\u2066evil",
            "https://exemple.test/\u061cevil",
            "https://exemple.test/a b",
            "https://exemple.test/a\u00a0b",
            "https://user:pass@exemple.test",
            "https://exemple.test\\@evil.test",
            "https://",
        ],
    )
    def test_links_and_maps_url_reject_unsafe_or_control_urls(self, profile, bad_url):
        with pytest.raises(ValidationError):
            s.add_link(profile, "website", bad_url)
        with pytest.raises(ValidationError):
            s.update_profile(profile, maps_url=bad_url)
        assert _http_url(bad_url) == ""

    def test_maps_url_cleans_empty_and_valid_https(self, profile):
        s.update_profile(profile, maps_url="   ")
        profile.refresh_from_db()
        assert profile.maps_url == ""

        s.update_profile(profile, maps_url="  HTTPS://maps.app.goo.gl/abc  ")
        profile.refresh_from_db()
        assert profile.maps_url == "https://maps.app.goo.gl/abc"
        assert _http_url(profile.maps_url) == "https://maps.app.goo.gl/abc"

    def test_admin_forms_enforce_strict_https_validation(self, profile):
        form = ProfileAdminForm(
            data={"opening_hours": "{}", "maps_url": "http://maps.example.com"},
            instance=profile,
        )
        form.fields["maps_url"] = Profile._meta.get_field("maps_url").formfield()
        assert not form.is_valid()
        assert "maps_url" in form.errors

        link_form = ProfileLinkAdminForm(data={"kind": "website", "url": "http://exemple.test", "order": 0})
        assert not link_form.is_valid()
        assert "url" in link_form.errors

    def test_public_page_drops_http_links_and_http_maps_url(self, client):
        profile = make_complete_profile()
        profile.links.create(kind="website", url="http://insecure.exemple.test")
        Profile.objects.filter(pk=profile.pk).update(maps_url="http://maps.insecure.test")
        body = client.get(f"/{profile.slug}").content.decode()
        assert 'href="http://insecure.exemple.test"' not in body
        assert 'href="http://maps.insecure.test"' not in body


class TestMediaRollbackCleanup:
    def test_add_media_cleans_stored_files_on_db_error(self, profile, monkeypatch):
        written: list[str] = []
        real_store = images.store_image

        def spy_store(fieldfile, content):
            name = real_store(fieldfile, content)
            written.extend(images.stored_file_names(name))
            return name

        def boom(*args, **kwargs):
            raise RuntimeError("db save failure")

        monkeypatch.setattr(images, "store_image", spy_store)
        monkeypatch.setattr(ProfileMedia, "save", boom)

        with pytest.raises(RuntimeError, match="db save failure"):
            s.add_media(profile, make_image(size=(1600, 1200)))

        assert written
        assert not any(default_storage.exists(name) for name in written)
        assert not profile.media.exists()

    def test_add_media_cleans_stored_files_on_outer_transaction_rollback(self, profile):
        names: list[str] = []
        with pytest.raises(RuntimeError, match="outer rollback"), transaction.atomic():
            media = s.add_media(profile, make_image(size=(1600, 1200)))
            names = images.stored_file_names(media.image.name)
            assert all(default_storage.exists(n) for n in names)
            raise RuntimeError("outer rollback")

        assert names
        assert not any(default_storage.exists(n) for n in names)
        assert not profile.media.exists()

    def test_set_photo_cleans_new_files_and_keeps_old_on_rollback(self, profile, django_capture_on_commit_callbacks):
        with django_capture_on_commit_callbacks(execute=True):
            s.set_photo(profile, make_image(size=(1000, 800)))
        old_names = [
            profile.photo.name,
            *(images.variant_name(profile.photo.name, w) for w in images.variant_widths(profile.photo_width)),
        ]
        assert all(default_storage.exists(n) for n in old_names)

        new_names: list[str] = []
        with pytest.raises(RuntimeError, match="outer rollback"), transaction.atomic():
            s.set_photo(profile, make_image(size=(1000, 800)))
            new_names = [
                profile.photo.name,
                *(images.variant_name(profile.photo.name, w) for w in images.variant_widths(profile.photo_width)),
            ]
            assert new_names != old_names
            assert all(default_storage.exists(n) for n in new_names)
            raise RuntimeError("outer rollback")

        assert not any(default_storage.exists(n) for n in new_names)
        assert all(default_storage.exists(n) for n in old_names)
        profile.refresh_from_db()
        assert profile.photo.name == old_names[0]
