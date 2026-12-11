# MailHub

A local email manager that runs on your own machine:

1. **One inbox for many accounts.** It reads Gmail, Outlook, Yahoo, iCloud, Fastmail or any other IMAP account.
2. **AI filters.** You write a rule in plain English, and Claude labels the emails that match. Claude can also suggest filters for you.
3. **AI sorting into Primary, Promotions and Spam.**
   - **Primary:** people, replies, receipts, bank alerts, orders, account notices.
   - **Promotions:** marketing, newsletters, job alerts and other bulk mail.
   - **Spam:** scams and phishing only.

   Claude decides using the email's content plus the sender checks your mail provider already ran (SPF/DKIM/DMARC) and the bulk-mail headers. When you move an email, you can tick "all mail from this sender" to create a sender rule. Sender rules always win over Claude, and your recent moves are shown to Claude as examples.

The AI runs on your **Claude subscription** through the `claude` CLI from Claude Code. No API key is needed.

## Setup

Works on macOS, Windows and Linux. You need [uv](https://docs.astral.sh/uv/) and [Claude Code](https://claude.com/claude-code), installed and logged in (run `claude` once). On Windows, prefer Claude Code's native installer; an `npm` install also works.

**macOS / Linux**

```bash
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py runserver 127.0.0.1:8000
```

**Windows (PowerShell)**

```powershell
uv venv --python 3.13 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py runserver 127.0.0.1:8000
```

In the commands below, Windows users replace `.venv/bin/python` with `.venv\Scripts\python`.

Then open http://127.0.0.1:8000:

1. Go to **Accounts** and add each email address with an **app password**. The page explains where to get one.
2. Go to **AI filters** and write a few filters, or click **Suggest filters**.
3. Click **Sync & sort**.

While the server runs, MailHub fetches and sorts new mail every 5 minutes on its own, and the open page reloads when new mail arrives. You can still click **Sync & sort** for an immediate check.

If you want to sort mail without the web page open, run the worker instead of the server. Don't run both at once:

```bash
.venv/bin/python manage.py mailhub_worker --interval 5   # minutes
```

## Claude usage

Every Claude call is logged with its model, token counts, duration and the equivalent paid-API cost. The **Claude usage** page shows totals for today, the last 7 and 30 days and all time, a per-day table and the recent calls. The sidebar shows today's token count. On a subscription nothing is billed per token, but these calls count toward your plan's usage limits.

## Safety

- **Read-only.** MailHub opens each inbox read-only. It never deletes, moves or marks anything on your mail server. Folders and labels exist only inside MailHub.
- **Passwords** are kept in your system's password store under the name `mailhub-imap`, never in the database. That's the Keychain on macOS, Credential Manager on Windows (Control Panel → Credential Manager → Windows Credentials) and the Secret Service (GNOME Keyring/KWallet) on Linux. A Linux server with no desktop has no password store, so it would need a different `keyring` backend.
- **Claude has no tools.** Every call runs `claude -p --tools ""` with no MCP servers, settings, hooks or saved session, from an empty folder. If an email tries to trick Claude with injected instructions, the worst it can do is mislabel that one email. It can't run commands or read your files.
- **Email HTML** is cleaned with `nh3`, served with a strict Content-Security-Policy, and shown in a sandboxed iframe. Remote images, which senders use as tracking pixels, are blocked until you click **Load images**.
- The server only answers on `127.0.0.1`, and there is no login. Don't expose it to a network.

## Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `MAILHUB_AUTO_SYNC_MINUTES` | `5` | How often the server fetches new mail (`0` turns auto-sync off) |
| `MAILHUB_CLAUDE_MODEL` | `haiku` | Model used to sort email. Filter suggestions always use `sonnet`. |
| `MAILHUB_AI_BATCH_SIZE` | `15` | Emails sent to Claude per call |
| `MAILHUB_AI_BODY_CHARS` | `1500` | Characters of each email body Claude sees |
| `MAILHUB_INITIAL_FETCH` | `200` | Newest emails fetched per account on the first sync |
| `MAILHUB_TIME_ZONE` | `UTC` | Time zone used to display dates |

## Layout

- `inbox/services/imap_sync.py`: IMAP fetching and parsing
- `inbox/services/ai.py`: Claude CLI calls (classification and filter suggestions)
- `inbox/services/sanitize.py`: safe email HTML
- `inbox/models.py` → `AIUsage`: one row per Claude call
- `inbox/services/jobs.py`: background sync/sort thread for the UI
- `inbox/management/commands/mailhub_worker.py`: timed sync

## Using more than one computer

Each computer has its own `data/` folder (database and downloaded mail) and its own stored passwords. On a new machine, add your accounts again; MailHub then downloads and sorts the mail there.
