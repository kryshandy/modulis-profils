"""End-of-batch security review: malformed URLs must be form errors, never a 500."""

import pytest
from django.core.exceptions import ValidationError

from apps.profiles.models import Profile
from apps.profiles.services import clean_https_url
from tests.factories import ProfileFactory


@pytest.mark.parametrize(
    "url",
    [
        "https://[abc/x",  # urlsplit: Invalid IPv6 URL
        "https://[::1",  # unterminated IPv6 literal
        "https://exemple.cm:99999/",  # .port: out of range
        "https://exemple.cm:abc/",  # .port: not a number
    ],
)
def test_malformed_https_urls_raise_validation_error_not_value_error(url):
    with pytest.raises(ValidationError):
        clean_https_url(url)


def test_valid_https_url_with_port_is_kept():
    assert clean_https_url("https://exemple.cm:8443/plan") == "https://exemple.cm:8443/plan"


@pytest.mark.django_db
def test_public_page_survives_a_malformed_maps_url_already_in_database(client):
    profile = ProfileFactory()
    # Stored before the stricter validator existed: bypass the service on purpose.
    Profile.objects.filter(pk=profile.pk).update(maps_url="https://[abc/x")

    response = client.get(f"/{profile.slug}")

    assert response.status_code == 200
    assert "[abc" not in response.content.decode()


@pytest.mark.django_db
def test_jsonld_never_publishes_a_link_the_page_hides():
    from apps.profiles.models import ProfileLink
    from apps.seo.jsonld import profile_entity

    profile = ProfileFactory()
    Profile.objects.filter(pk=profile.pk).update(maps_url="http://maps.exemple.cm/x")
    for url in ("http://ancien.exemple.cm", "https://bon.exemple.cm/‮page", "https://ok.exemple.cm/"):
        ProfileLink.objects.create(profile=profile, kind="website", url=url)
    profile.refresh_from_db()

    data = profile_entity(profile)

    assert data["sameAs"] == ["https://ok.exemple.cm/"]
    assert "hasMap" not in data


@pytest.mark.django_db
@pytest.mark.parametrize("url", ["https://[abc/x", "https://[::1", "https://exemple.cm:99999/"])
def test_blocks_and_dashboard_forms_reject_malformed_urls_without_500(url):
    from apps.blocks.services import clean_https_url as clean_block_url
    from apps.dashboard.forms import ContactForm, LinkForm

    with pytest.raises(ValidationError):
        clean_block_url(url)

    contact_form = ContactForm(data={"whatsapp": "+237690000001", "maps_url": url})
    assert not contact_form.is_valid()
    assert "maps_url" in contact_form.errors

    link_form = LinkForm(data={"kind": "website", "url": url})
    assert not link_form.is_valid()
    assert "url" in link_form.errors
