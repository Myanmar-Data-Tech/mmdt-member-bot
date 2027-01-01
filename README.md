# mmdt-member-bot

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

A Telegram bot for Myanmar Data Tech (MMDT) members. A member asks about their own membership in Telegram, and the answer comes from a Google Sheet kept by the admin team.

Two actions, in a direct message or in a registered private group:

- **My expiry** (`/expiry`): shows the member's own membership expiry date and the days left, counted by the Myanmar date. In the last 30 days the reply also points to `/points`; after the expiry date it points to the admin team.
- **My MMDT point** (`/points`): shows the member's balance and a progress bar toward the 20-point renewal goal. Below the goal, the reply suggests ways to earn the remaining points. While the membership is still valid, it also shows a **pace**: how often to attend an event to reach the goal before the membership expires, for example "1 event every 2 weeks" or "2 events a week", with the weeks left above it (see [Points pace](#points-pace)). The message ends with a link to MMDT Events. In a direct message, the My expiry and My MMDT point buttons stay available below the reply.

`/help` shows a short guide to the commands and when to contact the admin team. It works in the same chats, never reads the sheet, and anyone there can use it, even if they are not in the sheet. In a direct message, an unknown command such as `/point` gets the same guide; in groups the bot ignores it, because it may be meant for another bot.

`/myid` shows the sender's own Telegram ID, for the `tele_id` column. It works only in a direct message, with the "Lookup/Update Profile" button below the reply; in a registered group the bot asks the sender, including an anonymous admin, to send it there. It never reads the sheet.

For member data, the bot only ever replies with the asker's own `expired_date` or `mem_points`, never a name, email or status. Someone who is not in the sheet gets a "not registered" message.

## How it works

```
Telegram  --webhook-->  Starlette app (app.py) on Cloud Run  --read-only-->  Google Sheets API
```

- Telegram sends updates to a webhook; the request is authenticated by a secret header (`TELEGRAM_WEBHOOK_SECRET`).
- The app reads the members sheet with Application Default Credentials and the `spreadsheets.readonly` scope (no key files). Results are cached for 60 s, and stale data is served for up to 15 min if the sheet is unreachable.
- **Who may ask** is decided only by the sheet: the sender's Telegram username (case-insensitive, without `@`) must appear in the `tele_name` column, or their Telegram ID in the optional `tele_id` column (see [Sheet layout](#sheet-layout)). The bot does not check group membership and needs no admin rights in groups.
- **Registered groups**: the bot answers in groups listed in `ALLOWED_GROUP_IDS` and leaves any group that is not listed.
- **Group buttons**: the buttons on the group `/start` reply only work for the member who sent `/start`. Anyone else who taps them gets a private pop-up telling them to run `/start`, `/expiry` or `/points` themselves; nothing is looked up or posted in the group. Direct messages are not affected.
- **Logging**: logs are written to `stdout` as single-line JSON with Cloud Run's `severity` field (`INFO`, `WARNING`, `ERROR`) and never contain usernames, chat ids, dates, points or tokens.
- Accepted risk, for rows without a `tele_id`: a person who takes over a former member's `@username`, or who is still listed in the sheet after leaving the group, can still read that row's expiry date and points (those two values only). The admin team keeps the sheet correct.

### Sheet layout

The first row of the tab must contain these headers (order is free; columns are found by header name, never by position):

`id | full_name | email | cohort_id | tele_name | country | first_joined_date | latest_renew_date | expired_date | status | mem_points`

An optional `tele_id` column holds each member's numeric Telegram ID. An admin fills it in by hand, after confirming with the member through a known contact: a wrong ID locks the member out and shows their row to the other account. The bot reads only the header row plus `tele_name`, `expired_date`, `mem_points` and `tele_id`. `expired_date` is text such as `10-Mar-2025` (real date cells also work). `mem_points` is a number such as `19.0` or `1.5`; empty, non-numeric or negative values count as "no points". If a username appears on several rows with different values, the bot asks the member to contact the admin team. A missing or duplicated required header makes the bot answer "try again later".

How a sender is matched to a row:

- **`tele_id` filled in**: only that Telegram ID matches. The username is ignored.
- **`tele_id` empty**: the username matches. If the same username is on several rows and one has a `tele_id`, only that ID matches.
- **`tele_id` not a valid ID** (such as `-`, `N/A` or the ID of an anonymous group admin): nobody matches until it is fixed, and the log shows how many there are. Leave the cell empty when there is no ID.

### Points pace

Below the goal, `/points` also shows the weeks left and how often to attend an event to reach 20 points before expiry, using only `mem_points` and `expired_date`. The pace is rounded so that following it never falls short; above 4 events a week it adds a note that it may be hard to reach in time. No pace is shown at or above the goal, after expiry, or without a clear date.

## Quick start (local)

Requires Python 3.12. Tests need no network, tokens or environment variables: they use a fake Sheets session (`tests/fakes.py`).

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest -q
python scripts/demo_lookup.py alice_fake   # offline demo with fake data
```

To try the bot against Telegram for real, create your own test bot with [BotFather](https://t.me/BotFather) and your own test sheet with fake rows and the headers above, then use your own values for the variables below. Never point a test setup at real member data.

## Configuration

Environment variable names (see [.env.example](.env.example)):

| Name | Purpose |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Bot token from BotFather (secret) |
| `TELEGRAM_WEBHOOK_SECRET` | Secret the webhook header is checked against (secret) |
| `SHEET_ID` | Id of the members Google Sheet |
| `SHEET_GID` | `gid` of the members tab |
| `ALLOWED_GROUP_IDS` | Comma-separated chat ids of registered groups, for example `-1001234567890,-1009876543210`. Required; a bad or empty value stops startup |
| `EVENTS_URL` | Optional `https://` link shown under the My MMDT point reply. Defaults to the MMDT Events site when unset |
| `PROFILE_LOOKUP_URL` | Optional `https://` link for the "Lookup/Update Profile" button on the private `/start` and `/myid` replies. The button is hidden when unset, or when the value is not `https://`, contains `@` or has spaces |
| `WALKING_STEPS_URL` | Optional `https://` link for the "Fill Walking Steps" button on the private `/start` reply. Same rules as `PROFILE_LOOKUP_URL` |

`PORT` is set by Cloud Run. `scripts/set_webhook.py` registers, inspects or removes the webhook by hand; the app never does.

### Registering a group

1. Add the bot to the private group as a normal member. No admin rights are needed.
2. Get the group's chat id: open the group in [web.telegram.org](https://web.telegram.org/k/); the number in the URL (for example `#-1234567890`) becomes `-100` + that number for supergroups (`-1001234567890`).
3. Add the id to `ALLOWED_GROUP_IDS` (after a comma), redeploy, and re-run `python scripts/set_webhook.py set "$URL/telegram"` once so Telegram also sends `my_chat_member` updates.

A wrong id, or a group that is later upgraded to a supergroup (it gets a new id), makes the bot treat that group as unregistered and leave it. Add the new id before or right after upgrading.

## Deployment

Deploys run from GitHub Actions on every push to `main` (never from forks or pull requests), authenticate to Google Cloud with Workload Identity Federation (no keys), and secrets live in Secret Manager. See [docs/gcp-setup.md](docs/gcp-setup.md) for the full one-time GCP setup, including the accepted risk of sharing the master sheet, and for switching to a new sheet.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md). This project follows the [Code of Conduct](CODE_OF_CONDUCT.md).

## Privacy and data

Never put member data, tokens, secrets or sheet links in issues, pull requests, tests, logs or screenshots. Tests use fake data only.

## License

[MIT](LICENSE)
