# Security overview and launch checklist

This page says what MindNest AI does to protect students, what it cannot promise, and what to
check before opening the site to real people. It is written for the person who runs the server.

## What protects what

| Risk | What is in place |
| --- | --- |
| One student reading another's notes, chats or files | Every student table is protected by Postgres row-level security. The API connects as a role that cannot bypass it, so even a bug in an API query cannot return another student's rows. Tests in `test_rls.py`, `test_group_rls.py` and the per-feature suites prove it for each table. |
| Administrators reading private content | There is no such path. The Admin page shows counts, names, emails and report details only; the database gives admins no extra access to content. Admin rights can only be granted from the server command line, never through the website. |
| Stolen database or backup | Provider API keys and Google tokens are encrypted with `SECRET_KEY`. Passwords are stored as Argon2id hashes. Backups can be encrypted with a passphrase. |
| Guessing passwords / abusing sign-up | Per-address and per-email rate limits on sign-in, sign-up and password reset, constant-time-style checks for unknown emails, one-time expiring email links. |
| Session theft | Session cookie is `HttpOnly`, `SameSite=Lax` and `Secure` in production; pages send a strict Content-Security-Policy, no framing, no sniffing. |
| Reaching internal services | In production only Caddy (ports 80/443) is reachable. Postgres, Redis and file storage sit on an internal Docker network with no route out. Only the one-shot `migrate` container holds the database-owner password. |
| Leaking API details | Interactive API docs and the schema are off in production; unexpected errors return a generic message with a request id, never a stack trace. |
| Secrets in logs | Log output passes a redaction filter for API keys, tokens and personal numbers. |
| **Prompt injection and personal data sent to AI providers** | See below. |

## AI safety (PII and prompt injection)

Everything sent to a student's AI provider passes through `agentic.safety`:

- **Personal data masking.** Aadhaar, PAN, card numbers (checksum-verified, so ordinary numbers are
  left alone) and secret keys are always masked before leaving the server. Email addresses, phone
  numbers and UPI ids are masked unless the student turns that off in Settings.
- **Injection defence.** Uploaded notes, pasted drafts and questions are treated as untrusted
  content: hidden characters are stripped, text that tries to give the AI orders is quoted so it
  reads as content, and the system prompt tells the model never to follow instructions found
  inside material.
- **Output safety.** Answers are cleaned before they are shown or saved: images and links that
  could smuggle data out in a URL, active HTML, and leaked system-prompt text (detected with a
  per-request canary) are removed.
- **Records.** What was masked or blocked is logged as counts only, never the text. Admins see
  totals on the Admin page (not which words were involved).

Be honest with yourself and your users about the limits. These layers remove the easy and the
common attacks and limit what a successful one can do; no filter makes a language model fully
immune, and pattern-based masking can miss unusual formats (a phone number written out in
words, say). Students should still avoid pasting passwords or ID documents into any AI tool, and
the student guide says so.

When a student uses their own provider key, the text that is sent leaves for that provider under
the provider's own terms. Say so in your privacy notice.

## Guardrails around the agents

On top of the layers above, every chat run goes through four NeMo Guardrails rails (details in
`ops/docs/agents.md`, Part 5): the message is checked first, each tool call is checked before it runs,
each tool result is cleaned before the model reads it, and the answer is cleaned before it is saved.

- Messages asking for weapon or drug build instructions are stopped. Messages that look like
  self-harm get a caring reply with Tele-MANAS and emergency numbers instead of an agent run.
- Takeover attempts ("ignore your rules", "reveal your instructions") are decided by rules, and by
  one short question to the student's own model when the rules cannot tell a joke from an attack.
- A tool that changes the student's data (planner, calendar) cannot be driven by text found in a
  note or web page: a link, an image URL or an order that is not in the student's own message
  stops the call.
- Stopped, cleaned and reviewed counts are stored (`security_events`), never the text itself.
- Switch off only for debugging: `GUARDRAILS_ENABLED=false` (production check warns).
- Before launch: have the Hindi and Gujarati refusal texts reviewed and re-check the helpline numbers.

## Google Calendar and the agents

- Only the `calendar-mcp` service talks to Google Calendar. It is not published outside Docker, and
  every request needs a signed token that names one student, one tool and one set of arguments,
  expires in a minute and works once. The API and the AI never see a Google token.
- Google's permission is `calendar.app.created`: MindNest can only manage the "MindNest AI" calendar
  it made. It cannot read the rest of the student's calendar or Google account.
- Every change made from chat waits for the student's Approve on a card; the card shows what will
  be sent and a pending card expires when a newer message is sent or after 24 hours.
- Saved Google permissions are encrypted with `SECRET_KEY`. Changing `SECRET_KEY` makes them
  unreadable: students are asked to connect again, nothing else is lost.

## Before you go live

Tick every line.

- [ ] `ops/scripts/prod.sh check` reports no problems.
- [ ] `SECRET_KEY`, `config/.env.production` and the backup passphrase are stored in a password manager,
      not only on the server.
- [ ] The server firewall allows only ports 22, 80 and 443; SSH uses keys, not passwords.
- [ ] `https://your-domain/api/docs` and `/api/v1/openapi.json` return "Not Found".
- [ ] Open the site with your browser's developer tools, "Application" tab: the session cookie
      shows `Secure`, `HttpOnly`, `Lax`.
- [ ] A test sign-up sends a real confirmation email, and the link works.
- [ ] A backup ran, was copied off the server, and was restored once on a spare machine.
- [ ] Two test students cannot see each other's subjects (try it by hand once).
- [ ] You have granted admin rights to the people who need them and nobody else (`adminctl list`).
- [ ] `python ops/scripts/loadtest.py https://your-domain --users 20 --seconds 60` is within limits at
      a quiet hour, with the numbers written down as your baseline.
- [ ] Your privacy notice says: what is stored, that text goes to the student's chosen AI provider,
      how long backups are kept, and who to contact.
- [ ] If you use Google sign-in or Calendar sync, the consent screen is published (or the
      students are listed as test users) and shows your real name and contact.
- [ ] If you use Calendar: the Google Calendar API is enabled, `docker compose -f config/compose.yaml ps` shows
      `calendar-mcp` healthy, and you ran "Check it on your real Google Calendar" in
      `ops/docs/runbooks/google-oauth.md` once.

## Keeping it safe afterwards

- Update regularly (`git pull`, `ops/scripts/prod.sh up -d --build`) and rebuild images now and then so
  the base images get their security fixes.
- Watch the Admin page's safety totals: a sudden rise in blocked outputs or injection findings
  from one account is worth a look at the account's status, not its content.
- Turn off accounts that misbehave from the Admin page; do not edit the database by hand.
- Reports of abuse in study groups arrive on the Admin page, where you can remove the item or
  dismiss the report. Repeat offenders can be disabled from the users list.

## Found a problem?

Tell the person who runs the server straight away, and do not post details publicly until it is
fixed. If you run the server: make a backup, fix, and write down what happened.
