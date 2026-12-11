"""Pull new mail from each account's INBOX over IMAP (read-only).

The mailbox is opened read-only and bodies are fetched with BODY.PEEK, so
syncing never marks anything as read or changes anything on the server.
"""

import email
import imaplib
import logging
import re
from datetime import datetime, timezone as dt_timezone
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.policy import default as default_policy
from email.utils import getaddresses, parseaddr, parsedate_to_datetime

from django.conf import settings
from django.utils import timezone
from django.utils.html import strip_tags

from inbox.models import Account, Message

log = logging.getLogger(__name__)

FETCH_CHUNK = 25

# Common providers, so the "add account" form can fill in the server.
IMAP_PRESETS = {
    "gmail.com": "imap.gmail.com",
    "googlemail.com": "imap.gmail.com",
    "outlook.com": "outlook.office365.com",
    "hotmail.com": "outlook.office365.com",
    "live.com": "outlook.office365.com",
    "msn.com": "outlook.office365.com",
    "yahoo.com": "imap.mail.yahoo.com",
    "icloud.com": "imap.mail.me.com",
    "me.com": "imap.mail.me.com",
    "mac.com": "imap.mail.me.com",
    "aol.com": "imap.aol.com",
    "zoho.com": "imap.zoho.com",
    "proton.me": "127.0.0.1",  # Proton Mail Bridge
    "fastmail.com": "imap.fastmail.com",
}


def guess_imap_host(address: str) -> str:
    domain = address.rsplit("@", 1)[-1].lower()
    return IMAP_PRESETS.get(domain, f"imap.{domain}")


def connect(account: Account, password: str | None = None) -> imaplib.IMAP4:
    password = password or account.get_password()
    if not password:
        raise RuntimeError("No password stored for this account in the system password store; re-add it.")
    conn = imaplib.IMAP4_SSL(account.imap_host, account.imap_port, timeout=60)
    conn.login(account.username, password)
    return conn


def test_login(account: Account, password: str) -> None:
    """Raise if we can't log in and open INBOX."""
    conn = connect(account, password)
    try:
        typ, _ = conn.select("INBOX", readonly=True)
        if typ != "OK":
            raise RuntimeError("Logged in, but could not open INBOX.")
    finally:
        _logout(conn)


def _logout(conn):
    try:
        conn.logout()
    except Exception:  # noqa: BLE001 - best effort
        pass


# --- Parsing -----------------------------------------------------------------

def _decode(value) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(str(value))))
    except Exception:  # noqa: BLE001 - malformed headers are common
        return str(value)


def _part_text(part) -> str:
    try:
        return part.get_content()
    except Exception:  # noqa: BLE001
        payload = part.get_payload(decode=True) or b""
        return payload.decode(part.get_content_charset() or "utf-8", errors="replace")


def _bodies(msg: EmailMessage) -> tuple[str, str, list[str]]:
    text, html, attachments = "", "", []
    for part in msg.walk():
        if part.is_multipart():
            continue
        disposition = (part.get_content_disposition() or "").lower()
        filename = part.get_filename()
        if disposition == "attachment" or (filename and disposition != "inline"):
            attachments.append(_decode(filename) or "attachment")
            continue
        ctype = part.get_content_type()
        if ctype == "text/plain" and not text:
            text = _part_text(part)
        elif ctype == "text/html" and not html:
            html = _part_text(part)
    return text, html, attachments


def html_to_text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|head).*?</\1>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", html)
    return re.sub(r"[ \t\r\f\v]+", " ", strip_tags(html)).strip()


def _snippet(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()[:200]


def _date(msg) -> datetime:
    try:
        dt = parsedate_to_datetime(msg["Date"])
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=dt_timezone.utc)
        return dt
    except Exception:  # noqa: BLE001
        return timezone.now()


def _auth_result(auth: str, mech: str) -> str:
    m = re.search(rf"\b{mech}=(\w+)", auth, re.I)
    return m.group(1).lower() if m else "none"


def _domain(addr: str) -> str:
    return addr.rsplit("@", 1)[-1].lower().strip(">") if "@" in addr else ""


_SECOND_LEVEL = {"co", "com", "org", "net", "bank", "ac", "gov", "edu", "nic", "ltd", "plc"}


def _base_domain(domain: str) -> str:
    """mails.pepperfry.com -> pepperfry.com, alerts.kotak.bank.in -> kotak.bank.in"""
    parts = domain.split(".")
    keep = 3 if len(parts) >= 3 and parts[-2] in _SECOND_LEVEL else 2
    return ".".join(parts[-keep:])


def signals(msg) -> dict:
    """Facts from the headers that tell Claude who really sent this and whether it's bulk.

    Gmail/Outlook record SPF/DKIM/DMARC checks in Authentication-Results. dmarc=pass
    means the From: domain is genuine, which is far more reliable than judging a
    domain by how it looks.
    """
    auth = " ".join(str(h) for h in (msg.get_all("Authentication-Results") or []))
    _, from_addr = parseaddr(_decode(msg["From"]))
    _, reply_to = parseaddr(_decode(msg["Reply-To"]))
    precedence = str(msg["Precedence"] or "").lower()
    from_domain, reply_domain = _domain(from_addr), _domain(reply_to)
    return {
        "dmarc": _auth_result(auth, "dmarc"),
        "spf": _auth_result(auth, "spf"),
        "dkim": _auth_result(auth, "dkim"),
        "bulk": bool(msg["List-Unsubscribe"] or msg["List-Id"] or precedence in ("bulk", "list", "junk")),
        "reply_to_other_domain": bool(
            from_domain and reply_domain and _base_domain(from_domain) != _base_domain(reply_domain)
        ),
        "is_reply": bool(msg["In-Reply-To"]),
    }


def parse_message(raw: bytes) -> dict:
    msg = email.message_from_bytes(raw, policy=default_policy)
    text, html, attachments = _bodies(msg)
    plain = text or (html_to_text(html) if html else "")
    from_name, from_addr = parseaddr(_decode(msg["From"]))
    to = ", ".join(a for _, a in getaddresses([_decode(msg["To"])]) if a)
    return {
        "message_id": _decode(msg["Message-ID"])[:500],
        "from_name": from_name[:300],
        "from_addr": from_addr[:300],
        "to": to,
        "subject": _decode(msg["Subject"]),
        "date": _date(msg),
        "snippet": _snippet(plain),
        "text_body": plain,
        "html_body": html,
        "attachments": attachments,
        "signals": signals(msg),
    }


# --- Sync --------------------------------------------------------------------

def _new_uids(conn, account: Account) -> list[int]:
    if account.last_uid:
        typ, data = conn.uid("SEARCH", None, f"UID {account.last_uid + 1}:*")
    else:
        typ, data = conn.uid("SEARCH", None, "ALL")
    if typ != "OK":
        raise RuntimeError(f"UID SEARCH failed: {data!r}")
    uids = sorted(int(u) for u in (data[0] or b"").split())
    # "n:*" always returns the newest message even if its UID < n.
    uids = [u for u in uids if u > account.last_uid]
    if not account.last_uid:
        uids = uids[-settings.MAILHUB_INITIAL_FETCH:]
    return uids


def _fetch(conn, uids: list[int]):
    """Yield (uid, flags_bytes, raw_message) for each UID."""
    for i in range(0, len(uids), FETCH_CHUNK):
        chunk = ",".join(str(u) for u in uids[i : i + FETCH_CHUNK])
        typ, data = conn.uid("FETCH", chunk, "(UID FLAGS BODY.PEEK[])")
        if typ != "OK":
            raise RuntimeError(f"FETCH failed: {data!r}")
        for item in data:
            if not isinstance(item, tuple):
                continue
            meta, raw = item
            m = re.search(rb"UID (\d+)", meta)
            if m:
                flags = re.search(rb"FLAGS \(([^)]*)\)", meta)
                yield int(m.group(1)), (flags.group(1) if flags else b""), raw


def backfill_signals(conn, account: Account) -> int:
    """Fill in header signals for mail synced before signals existed."""
    missing = dict(
        account.messages.filter(signals__isnull=True, uidvalidity=account.uidvalidity)
        .values_list("uid", "id")
    )
    uids = sorted(missing)
    for i in range(0, len(uids), 100):
        chunk = ",".join(str(u) for u in uids[i : i + 100])
        typ, data = conn.uid("FETCH", chunk, "(UID BODY.PEEK[HEADER])")
        if typ != "OK":
            raise RuntimeError(f"FETCH headers failed: {data!r}")
        for item in data:
            if isinstance(item, tuple) and (m := re.search(rb"UID (\d+)", item[0])):
                hdr = email.message_from_bytes(item[1], policy=default_policy)
                Message.objects.filter(id=missing[int(m.group(1))]).update(signals=signals(hdr))
    return len(uids)


def sync_account(account: Account) -> int:
    """Fetch new INBOX mail for one account. Returns number of new messages."""
    conn = connect(account)
    added = 0
    try:
        typ, _ = conn.select("INBOX", readonly=True)
        if typ != "OK":
            raise RuntimeError("Could not open INBOX.")
        uv = conn.untagged_responses.get("UIDVALIDITY", [b"0"])[0]
        uidvalidity = int(uv)
        if account.uidvalidity != uidvalidity:
            # Server renumbered the mailbox: old UIDs are meaningless, start over.
            account.messages.exclude(uidvalidity=uidvalidity).delete()
            account.uidvalidity = uidvalidity
            account.last_uid = 0

        backfill_signals(conn, account)
        uids = _new_uids(conn, account)
        for uid, flags, raw in _fetch(conn, uids):
            try:
                fields = parse_message(raw)
            except Exception as exc:  # noqa: BLE001
                log.warning("Could not parse UID %s for %s: %s", uid, account.email, exc)
                fields = {"subject": "(could not parse message)", "date": timezone.now()}
            _, created = Message.objects.get_or_create(
                account=account,
                uidvalidity=uidvalidity,
                uid=uid,
                defaults={**fields, "is_read": b"\\Seen" in flags},
            )
            added += int(created)
            # Save progress as we go, so an interrupted sync resumes here.
            if uid > account.last_uid:
                account.last_uid = uid
                account.save(update_fields=["uidvalidity", "last_uid"])
    finally:
        _logout(conn)

    account.last_synced = timezone.now()
    account.last_error = ""
    account.save(update_fields=["uidvalidity", "last_uid", "last_synced", "last_error"])
    return added


def sync_all() -> dict:
    results = {}
    for account in Account.objects.filter(enabled=True):
        try:
            results[account.email] = sync_account(account)
        except Exception as exc:  # noqa: BLE001 - keep going with other accounts
            log.exception("Sync failed for %s", account.email)
            account.last_error = str(exc)[:1000]
            account.save(update_fields=["last_error"])
            results[account.email] = f"error: {exc}"
    return results
