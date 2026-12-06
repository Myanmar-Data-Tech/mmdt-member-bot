# mmdt-member-bot

Telegram bot for MMDT members. One action: **My expiry**. The bot looks up the sender's Telegram username in the `tele_name` column of the members Google Sheet and replies with the `expired_date` only (never a name, email or status).

- Webhook ASGI app (`app.py`, Starlette) on Cloud Run; Telegram authenticated by secret header.
- Sheet read with Application Default Credentials and the `spreadsheets.readonly` scope; no key files. 60 s cache, stale data served up to 15 min if the Sheet is unreachable.
- Who may ask is decided by the Sheet: the sender's Telegram username must be in `tele_name`. The bot does not check group membership and needs **no admin rights**. Names not in the Sheet (or users without a username) get "Your Telegram name is not registered. Please reach out to the admin team."
- Works in DM and in registered private groups (`ALLOWED_GROUP_IDS`; `/expiry` or the **My expiry** button; the reply is the date only, as a reply to the asker). The bot ignores and leaves any group that is not registered.
- **Accepted risk:** access is by username in the Sheet, so a person who takes over a former member's @username, or a person still listed in the Sheet who left the group, can still read that row's expiry date (date only). The admin team keeps the Sheet correct.
- Set-up, cutover and rollback: [docs/gcp-setup.md](docs/gcp-setup.md) (includes the accepted risk of sharing the master sheet).

## Configuration (environment)

`TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` (both from Secret Manager on Cloud Run), `SHEET_ID`, `SHEET_GID`, and `ALLOWED_GROUP_IDS` (comma-separated chat ids such as `-1001234567890,-1009876543210`; required, not secret; a bad or empty value stops startup).

### Registering a group (Khine)

1. Add the bot to the private group as a normal member. **No admin rights are needed.** No BotFather change is needed; privacy mode on is enough, `/expiry` and the button still reach it.
2. Get the group's chat id: open the group in [web.telegram.org](https://web.telegram.org/k/); the number in the URL (for example `#-2474907607`) becomes `-100` + that number for supergroups (`-1002474907607`). There is no `/chatid` command on purpose, because the bot refuses to start without the list.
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
