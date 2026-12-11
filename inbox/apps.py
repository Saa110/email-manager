import os
import sys

from django.apps import AppConfig


class InboxConfig(AppConfig):
    name = "inbox"

    def ready(self):
        # Start the auto-sync timer only in the process that serves pages: not during
        # migrate/shell/tests, and not in runserver's file-watching parent process.
        if "runserver" not in sys.argv:
            return
        if "--noreload" not in sys.argv and os.environ.get("RUN_MAIN") != "true":
            return
        from inbox.services import jobs

        jobs.start_auto_sync()
