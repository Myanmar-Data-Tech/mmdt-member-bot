# mmdt-member-bot

Telegram bot for MMDT members. Two actions: **My expiry** (`/expiry`) and **My MMDT point** (`/points`). The bot looks up the sender's Telegram username in the `tele_name` column of the members Google Sheet and replies with the sender's own `expired_date` or `mem_points` only (never a name, email or status). A past expiry date reads "Your membership expired on ...", otherwise "expires on ...". Points read "You have 19 MMDT points." (whole numbers without decimals, "1 MMDT point", "1.5 MMDT points"). Below 20 points, the reply also reminds the member to reach 20 before next April or they cannot extend their subscription; a missing or invalid value gets "No points are recorded for you yet. Please reach out to the admin team."

## Sheet layout

The first row of the tab must contain these headers (order is free; columns are found by header name, never by position):

`id | full_name | email | cohort_id | tele_name | country | first_joined_date | latest_renew_date | expired_date | status | mem_points`

The bot reads only the header row plus `tele_name`, `expired_date` and `mem_points`. `tele_name` is the Telegram username without `@`, matched case-insensitively. `expired_date` is text such as `10-Mar-2025` (real date cells also work). `mem_points` is a number such as `19.0` or `1.5`; empty, non-numeric or negative values count as "no points". If a username appears on several rows with different values, the bot asks the member to contact the admin team instead of guessing. A missing or duplicated `tele_name`, `expired_date` or `mem_points` header makes the bot answer "try again later".

`SHEET_ID` and `SHEET_GID` are GitHub Actions **variables** (Settings → Secrets and variables → Actions → Variables), passed to Cloud Run on deploy. Switching sheets needs no code change; see [Switching to a new sheet](docs/gcp-setup.md#switching-to-a-new-sheet).

- Webhook ASGI app (`app.py`, Starlette) on Cloud Run; Telegram authenticated by secret header.
- Sheet read with Application Default Credentials and the `spreadsheets.readonly` scope; no key files. 60 s cache, stale data served up to 15 min if the Sheet is unreachable.
- Who may ask is decided by the Sheet: the sender's Telegram username must be in `tele_name`. The bot does not check group membership and needs **no admin rights**. Names not in the Sheet (or users without a username) get "Your Telegram name is not registered. Please reach out to the admin team."
- Works in DM and in registered private groups (`ALLOWED_GROUP_IDS`; `/expiry`, `/points` or the **My expiry** / **My MMDT point** buttons; the reply is the asker's own value only, as a reply to the asker). The bot ignores and leaves any group that is not registered.
- **Accepted risk:** access is by username in the Sheet, so a person who takes over a former member's @username, or a person still listed in the Sheet who left the group, can still read that row's expiry date and points (those two values only). The admin team keeps the Sheet correct.
- Set-up, cutover and rollback: [docs/gcp-setup.md](docs/gcp-setup.md) (includes the accepted risk of sharing the master sheet).

## Configuration (environment)

`TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` (both from Secret Manager on Cloud Run), `SHEET_ID`, `SHEET_GID`, and `ALLOWED_GROUP_IDS` (comma-separated chat ids such as `-1001234567890,-1009876543210`; required, not secret; a bad or empty value stops startup).

### Registering a group (maintainer)

1. Add the bot to the private group as a normal member. **No admin rights are needed.** No BotFather change is needed; privacy mode on is enough, `/expiry`, `/points` and the buttons still reach it.
2. Get the group's chat id: open the group in [web.telegram.org](https://web.telegram.org/k/); the number in the URL (for example `#-1234567890`) becomes `-100` + that number for supergroups (`-1001234567890`). There is no `/chatid` command on purpose, because the bot refuses to start without the list.
3. GitHub → Settings → Secrets and variables → Actions → Variables: set `ALLOWED_GROUP_IDS` (add the new id after a comma).
4. Redeploy (re-run the Deploy workflow or push to main).
5. Re-run `python scripts/set_webhook.py set "$URL/telegram"` once, so Telegram also sends `my_chat_member` updates (needed for the bot to notice being added to an unregistered group and leave).

Warnings:
- A wrong `ALLOWED_GROUP_IDS` value, or a group that is later upgraded to a supergroup (it gets a new id), makes the bot treat that group as unregistered and **leave it**; an admin must then re-add it. Add the new id to the variable before or right after upgrading a group, and redeploy.
- Smoke test after setting up a group: send `/expiry` as a listed user in the group and expect your date as a reply; if nothing comes back, check that the id is right.

## Develop

```bash
pip install -r requirements-dev.txt
python -m pytest -q
python scripts/demo_lookup.py alice_fake   # offline, fake data
```

`scripts/set_webhook.py` registers, inspects or removes the webhook by hand. The app never does.
