# mmdt-member-bot

Telegram bot for MMDT members. One action: **My expiry**. The bot looks up the sender's Telegram username in the `tele_name` column of the members Google Sheet and replies with the `expired_date` only (never a name, email or status).

- Webhook ASGI app (`app.py`, Starlette) on Cloud Run; Telegram authenticated by secret header.
- Sheet read with Application Default Credentials and the `spreadsheets.readonly` scope; no key files. 60 s cache, stale data served up to 15 min if the Sheet is unreachable.
- Members only: a user is answered only if Telegram says they are in at least one registered group (`ALLOWED_GROUP_IDS`), checked with `getChatMember` (cached 5 min for yes, 30 s for no; any Telegram error counts as no).
- Works in DM and in registered private groups (`/expiry` or the **My expiry** button; the reply is the date only, as a reply to the asker). Non-members get "This bot is for MMDT group members only." in DM and silence in groups. The bot leaves any group that is not registered.
- Set-up, cutover and rollback: [docs/gcp-setup.md](docs/gcp-setup.md) (includes the accepted risk of sharing the master sheet).

## Configuration (environment)

`TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` (both from Secret Manager on Cloud Run), `SHEET_ID`, `SHEET_GID`, and `ALLOWED_GROUP_IDS` (comma-separated chat ids such as `-1001234567890,-1009876543210`; required, not secret; a bad or empty value stops startup).

### Registering a group (Khine)

1. Add the bot to the private group (no BotFather change needed; privacy mode on is enough, `/expiry` and the button still reach it).
2. Get the group's chat id: open the group in [web.telegram.org](https://web.telegram.org/k/); the number in the URL (for example `#-1234567890`) becomes `-100` + that number for supergroups (`-1001234567890`). There is no `/chatid` command on purpose, because the bot refuses to start without the list.
3. GitHub → Settings → Secrets and variables → Actions → Variables: set `ALLOWED_GROUP_IDS` (add the new id after a comma).
4. Redeploy (re-run the Deploy workflow or push to main).
5. Re-run `python scripts/set_webhook.py set "$URL/telegram"` once, so Telegram also sends `my_chat_member` updates (needed for the bot to notice being added to an unregistered group and leave).

## Develop

```bash
pip install -r requirements-dev.txt
python -m pytest -q
python scripts/demo_lookup.py alice_fake   # offline, fake data
```

`scripts/set_webhook.py` registers, inspects or removes the webhook by hand. The app never does.
