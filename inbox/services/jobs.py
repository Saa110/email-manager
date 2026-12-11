"""A tiny in-process job runner so the UI can kick off sync/AI work and poll it.

One job at a time is plenty for a single-user local app.
"""

import logging
import threading
import time

from django.db import close_old_connections

log = logging.getLogger(__name__)

_lock = threading.Lock()
_state = {"running": False, "name": "", "message": "Idle", "error": "", "finished_at": None}


def status() -> dict:
    return dict(_state)


def _progress(msg: str) -> None:
    _state["message"] = msg


def start(name: str, fn) -> bool:
    """Run fn(progress) in a background thread. Returns False if a job is running."""
    if not _lock.acquire(blocking=False):
        return False
    _state.update(running=True, name=name, message=f"{name}…", error="")

    def runner():
        try:
            close_old_connections()
            result = fn(_progress)
            _state["message"] = result or f"{name} finished"
        except Exception as exc:  # noqa: BLE001 - surfaced in the UI
            log.exception("Job %s failed", name)
            _state["error"] = str(exc)[:500]
            _state["message"] = f"{name} failed"
        finally:
            close_old_connections()
            _state.update(running=False, finished_at=time.time())
            _lock.release()

    threading.Thread(target=runner, name=f"mailhub-{name}", daemon=True).start()
    return True


# --- Job bodies ----------------------------------------------------------------

def sync_and_classify(progress) -> str:
    from inbox.services import ai, imap_sync

    progress("Fetching new mail…")
    results = imap_sync.sync_all()
    new = sum(v for v in results.values() if isinstance(v, int))
    errors = [k for k, v in results.items() if not isinstance(v, int)]
    classified = ai.classify_pending(progress=progress)
    msg = f"{new} new email(s), {classified} sorted by Claude"
    if errors:
        msg += f". Sync failed for: {', '.join(errors)}"
    return msg


def classify_only(progress) -> str:
    from inbox.services import ai

    return f"{ai.classify_pending(progress=progress)} email(s) sorted by Claude"


# --- Auto-sync -----------------------------------------------------------------

_auto_started = False


def start_auto_sync() -> None:
    """Fetch and sort new mail every MAILHUB_AUTO_SYNC_MINUTES while the server runs."""
    global _auto_started
    from django.conf import settings

    minutes = settings.MAILHUB_AUTO_SYNC_MINUTES
    if _auto_started or minutes <= 0:
        return
    _auto_started = True

    def loop():
        time.sleep(15)  # let the server finish starting
        while True:
            # Skips quietly if a sync you started by hand is still running.
            start("Auto-sync", sync_and_classify)
            time.sleep(minutes * 60)

    threading.Thread(target=loop, name="mailhub-auto-sync", daemon=True).start()
    log.info("Auto-sync every %s minute(s)", minutes)
