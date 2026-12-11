"""Django settings for MailHub, a local, single-user email manager.

Runs on your own machine only. Mail passwords live in your system's password
store (macOS Keychain, Windows Credential Manager, or the Linux Secret Service),
never in the database or in this file.
"""

import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)


def _secret_key() -> str:
    """Generate a secret key on first run and keep it in data/ (git-ignored)."""
    if os.environ.get("MAILHUB_SECRET_KEY"):
        return os.environ["MAILHUB_SECRET_KEY"]
    key_file = DATA_DIR / ".secret_key"
    if not key_file.exists():
        key_file.write_text(secrets.token_urlsafe(50))
        key_file.chmod(0o600)
    return key_file.read_text().strip()


SECRET_KEY = _secret_key()
DEBUG = os.environ.get("MAILHUB_DEBUG", "0") == "1"

# Local app: only answer on loopback.
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "inbox",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "mailhub.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.messages.context_processors.messages",
                "inbox.context_processors.sidebar",
            ],
        },
    },
]

WSGI_APPLICATION = "mailhub.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DATA_DIR / "mailhub.sqlite3",
        # The background sync thread and web requests share the DB.
        "OPTIONS": {"timeout": 30, "init_command": "PRAGMA journal_mode=WAL;"},
    }
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = os.environ.get("MAILHUB_TIME_ZONE", "UTC")
USE_I18N = False
USE_TZ = True

STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
MESSAGE_STORAGE = "django.contrib.messages.storage.session.SessionStorage"

# --- MailHub settings -------------------------------------------------------

# Name the IMAP app passwords are stored under in the system password store.
MAILHUB_KEYRING_SERVICE = "mailhub-imap"

# How many of the newest messages to pull from each inbox on first sync.
MAILHUB_INITIAL_FETCH = int(os.environ.get("MAILHUB_INITIAL_FETCH", "200"))

# Fetch and sort new mail automatically while the server runs (0 = only by hand).
MAILHUB_AUTO_SYNC_MINUTES = float(os.environ.get("MAILHUB_AUTO_SYNC_MINUTES", "5"))

# Claude (via the `claude` CLI, which uses your Claude subscription login).
MAILHUB_CLAUDE_BIN = os.environ.get("MAILHUB_CLAUDE_BIN", "claude")
# Haiku is plenty for classification and goes easy on your usage limits.
MAILHUB_CLAUDE_MODEL = os.environ.get("MAILHUB_CLAUDE_MODEL", "haiku")
MAILHUB_AI_BATCH_SIZE = int(os.environ.get("MAILHUB_AI_BATCH_SIZE", "15"))
MAILHUB_AI_TIMEOUT = int(os.environ.get("MAILHUB_AI_TIMEOUT", "180"))
# Characters of each email body sent to Claude.
MAILHUB_AI_BODY_CHARS = int(os.environ.get("MAILHUB_AI_BODY_CHARS", "1500"))
