"""Sync all accounts and sort new mail with Claude on a timer.

    python manage.py mailhub_worker              # every 5 minutes
    python manage.py mailhub_worker --interval 10
    python manage.py mailhub_worker --once
"""

import time

from django.core.management.base import BaseCommand

from inbox.services import ai, imap_sync


class Command(BaseCommand):
    help = "Fetch new mail from every account and let Claude sort it, repeatedly."

    def add_arguments(self, parser):
        parser.add_argument("--interval", type=float, default=5, help="Minutes between runs")
        parser.add_argument("--once", action="store_true", help="Run a single time and exit")

    def handle(self, *args, interval, once, **options):
        while True:
            started = time.strftime("%H:%M:%S")
            for email, result in imap_sync.sync_all().items():
                self.stdout.write(f"[{started}] {email}: {result}")
            try:
                n = ai.classify_pending(progress=lambda m: self.stdout.write(f"  {m}"))
                self.stdout.write(f"[{started}] Claude sorted {n} email(s)")
            except ai.ClaudeError as exc:
                self.stderr.write(f"[{started}] Claude error: {exc}")
            if once:
                return
            time.sleep(interval * 60)
