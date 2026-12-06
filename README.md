# mmdt-member-bot

Telegram bot for MMDT members. One action: **My expiry**. The bot looks up the sender's Telegram username in the `tele_name` column of the members Google Sheet and replies with the `expired_date` only (never a name, email or status).

- Webhook ASGI app (`app.py`, Starlette) on Cloud Run; Telegram authenticated by secret header.
- Sheet read with Application Default Credentials and the `spreadsheets.readonly` scope; no key files. 60 s cache, stale data served up to 15 min if the Sheet is unreachable.
- Private chats only.
- Set-up, cutover and rollback: [docs/gcp-setup.md](docs/gcp-setup.md) (includes the accepted risk of sharing the master sheet).

## Configuration (environment)

`TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` (both from Secret Manager on Cloud Run), `SHEET_ID`, `SHEET_GID`.

## Develop

```bash
pip install -r requirements-dev.txt
python -m pytest -q
python scripts/demo_lookup.py alice_fake   # offline, fake data
```

`scripts/set_webhook.py` registers, inspects or removes the webhook by hand. The app never does.
