from django.conf import settings
from django.db import models


class Account(models.Model):
    """One IMAP mailbox. The password lives in the OS password store (via `keyring`)."""

    name = models.CharField(max_length=80, help_text="Display name, e.g. Work")
    email = models.EmailField(unique=True)
    imap_host = models.CharField(max_length=200)
    imap_port = models.PositiveIntegerField(default=993)
    username = models.CharField(max_length=200)
    color = models.CharField(max_length=7, default="#6366f1")
    enabled = models.BooleanField(default=True)

    # Sync bookkeeping for INBOX.
    uidvalidity = models.BigIntegerField(null=True, blank=True)
    last_uid = models.BigIntegerField(default=0)
    last_synced = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} <{self.email}>"

    # Password-store helpers (macOS Keychain / Windows Credential Manager / Secret Service)
    def set_password(self, password: str) -> None:
        import keyring

        keyring.set_password(settings.MAILHUB_KEYRING_SERVICE, self.email, password)

    def get_password(self) -> str | None:
        import keyring

        return keyring.get_password(settings.MAILHUB_KEYRING_SERVICE, self.email)

    def delete_password(self) -> None:
        import keyring
        from keyring.errors import PasswordDeleteError

        try:
            keyring.delete_password(settings.MAILHUB_KEYRING_SERVICE, self.email)
        except PasswordDeleteError:
            pass


class Filter(models.Model):
    """A label that Claude applies when an email matches the description."""

    name = models.CharField(max_length=60, unique=True)
    description = models.TextField(
        help_text="Plain-English rule, e.g. 'Replies from companies about my job applications'"
    )
    color = models.CharField(max_length=7, default="#0ea5e9")
    enabled = models.BooleanField(default=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Category(models.TextChoices):
    PRIMARY = "primary", "Primary"
    PROMOTIONS = "promotions", "Promotions"
    SPAM = "spam", "Spam"


class SenderRule(models.Model):
    """'Always put mail from this sender in X', created when you move an email."""

    address = models.CharField(max_length=300, unique=True)  # lower-cased email address
    category = models.CharField(max_length=12, choices=Category.choices)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["address"]

    def __str__(self):
        return f"{self.address} → {self.category}"


class Message(models.Model):
    class AIStatus(models.TextChoices):
        PENDING = "pending"
        DONE = "done"
        ERROR = "error"

    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="messages")
    uidvalidity = models.BigIntegerField()
    uid = models.BigIntegerField()
    message_id = models.CharField(max_length=500, blank=True)

    from_name = models.CharField(max_length=300, blank=True)
    from_addr = models.CharField(max_length=300, blank=True)
    to = models.TextField(blank=True)
    subject = models.TextField(blank=True)
    date = models.DateTimeField(db_index=True)
    snippet = models.CharField(max_length=300, blank=True)
    text_body = models.TextField(blank=True)
    html_body = models.TextField(blank=True)
    attachments = models.JSONField(default=list, blank=True)
    # Sender-authentication and bulk-mail signals from the headers (see imap_sync.signals).
    signals = models.JSONField(null=True, blank=True)
    is_read = models.BooleanField(default=False)

    # AI results.
    ai_status = models.CharField(
        max_length=10, choices=AIStatus.choices, default=AIStatus.PENDING, db_index=True
    )
    ai_error = models.TextField(blank=True)
    # Final folder. Pending mail has no category yet and shows in Primary.
    category = models.CharField(max_length=12, choices=Category.choices, null=True, blank=True, db_index=True)
    confidence = models.FloatField(null=True, blank=True)
    ai_reason = models.TextField(blank=True)
    labels = models.ManyToManyField(Filter, blank=True, related_name="messages")

    # Set when you move an email yourself; it wins over Claude and teaches it.
    user_category = models.CharField(max_length=12, choices=Category.choices, null=True, blank=True)
    user_category_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-date"]
        constraints = [
            models.UniqueConstraint(
                fields=["account", "uidvalidity", "uid"], name="unique_imap_message"
            )
        ]

    def __str__(self):
        return self.subject or "(no subject)"

    @property
    def spam(self) -> bool:
        return self.category == Category.SPAM

    @property
    def confidence_pct(self) -> int:
        return round((self.confidence or 0) * 100)

    @property
    def sender(self) -> str:
        return self.from_name or self.from_addr


class AIUsage(models.Model):
    """One `claude` CLI call: what it was for and the tokens it used."""

    class Purpose(models.TextChoices):
        SORT = "sort", "Sorting email"
        SUGGEST = "suggest", "Filter suggestions"

    created = models.DateTimeField(auto_now_add=True, db_index=True)
    purpose = models.CharField(max_length=10, choices=Purpose.choices)
    model = models.CharField(max_length=60, blank=True)
    emails = models.PositiveIntegerField(default=0)
    input_tokens = models.PositiveIntegerField(default=0)
    cache_write_tokens = models.PositiveIntegerField(default=0)
    cache_read_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    # What the same call would cost on the paid API. Not billed on a subscription,
    # but a fair way to compare calls; it counts toward your plan's usage limits.
    api_cost_usd = models.FloatField(default=0)
    duration_ms = models.PositiveIntegerField(default=0)
    ok = models.BooleanField(default=True)
    error = models.TextField(blank=True)

    class Meta:
        ordering = ["-created"]

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.cache_write_tokens + self.cache_read_tokens + self.output_tokens
