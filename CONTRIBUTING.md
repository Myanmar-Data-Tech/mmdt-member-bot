# Contributing

Thanks for helping. This bot handles member data, so a few rules are strict.

## Flow

1. Fork the repository and clone your fork.
2. Create a branch from `main`.
3. Make a small change: one topic per pull request.
4. Open a pull request against `main` and fill in the template.
5. The maintainers review and merge. Contributors cannot deploy: deployment runs only on a push to `main`.

## Set up and test

Python 3.12:

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest -q
```

The tests must pass. Add or adjust tests with your change, and update the docs if behaviour or setup changes.

## Rules

- Tests use fake data only (see `tests/fakes.py`). Never add real names, usernames, emails, sheet ids or group ids.
- Never commit secrets, tokens, key files or `.env` files. Use [.env.example](.env.example) for variable names.
- Never put member data or tokens in issues, pull requests or screenshots.
- Do not change the answers a member sees or what the bot reads from the sheet without discussing it in an issue first.

## Commit messages

A short, imperative subject line, for example `Fix points message for whole numbers`. Add a body if the reason is not obvious.

## Questions and ideas

Open an issue. For security problems, do not open an issue: see [SECURITY.md](SECURITY.md).
