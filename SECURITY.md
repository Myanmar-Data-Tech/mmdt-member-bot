# Security policy

## Reporting a vulnerability

Report vulnerabilities privately through GitHub private vulnerability reporting: open the repository's **Security** tab and choose **Report a vulnerability**.

Please do not open a public issue or pull request with exploit details.

Never post member data, tokens, secrets or sheet links in a report. If you found some by accident, say where, without copying it.

## Supported version

Only the current `main` branch is supported.

## Scope

In scope:

- the bot code (webhook handling, sheet lookup, group handling)
- the deploy workflow and related GitHub Actions configuration
- the documentation, where it could lead someone to an insecure setup

Out of scope: problems in Telegram, Google Cloud or GitHub themselves, and issues that need access to a maintainer's account.
