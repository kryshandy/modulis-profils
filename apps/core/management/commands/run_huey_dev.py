"""Development worker: Huey consumer restarted automatically when the code changes.

Without it, the `worker` container keeps running stale code after an edit while `web` reloads, and the
two can disagree on a task signature (seen on 2026-11-11: an OTP task received a cache key as code).
Production keeps the plain `run_huey` command (deployments restart every process).
"""

import threading

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import autoreload


def _run_huey() -> None:
    if threading.current_thread() is not threading.main_thread():
        # Django's autoreloader invokes this in a worker thread, where Python refuses signal.signal().
        from huey.consumer import Consumer

        Consumer._set_signal_handlers = lambda self: None
    call_command("run_huey")


class Command(BaseCommand):
    help = "Lance le worker Huey avec rechargement automatique (développement uniquement)."

    def handle(self, *args, **options):
        autoreload.run_with_reloader(_run_huey)
