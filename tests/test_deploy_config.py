"""The deploy workflow must pass every setting the bot reads.

`gcloud run deploy --set-env-vars` replaces all variables on the service, so a setting that
is documented in .env.example but missing from the workflow silently never reaches production.
This is a text check only: it needs no network, tokens or GitHub.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _documented_settings() -> set[str]:
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    return set(re.findall(r"^([A-Z][A-Z0-9_]*)=", text, flags=re.MULTILINE))


def _deploy_text() -> str:
    return (ROOT / ".github" / "workflows" / "deploy.yaml").read_text(encoding="utf-8")


def _secret_names(deploy: str) -> set[str]:
    """Names passed with --set-secrets (Secret Manager), which are not Actions variables."""
    match = re.search(r'--set-secrets\s+"([^"]*)"', deploy)
    if not match:
        return set()
    return set(re.findall(r"(?:^|,)([A-Z][A-Z0-9_]*)=", match.group(1)))


def test_env_example_lists_the_settings_we_expect():
    # Guards the parsers: if a file changes shape, this fails loudly instead of the checks
    # below passing on an empty set.
    assert {"SHEET_ID", "SHEET_GID", "ALLOWED_GROUP_IDS", "EVENTS_URL"} <= _documented_settings()
    assert {"TELEGRAM_BOT_TOKEN", "TELEGRAM_WEBHOOK_SECRET"} <= _secret_names(_deploy_text())


def test_secret_names_are_read_from_set_secrets():
    sample = ('gcloud run deploy x --set-secrets "A_TOKEN=a-token:${V1},'
              'B_SECRET=b-secret:${V2}" --set-env-vars "C=1"')
    assert _secret_names(sample) == {"A_TOKEN", "B_SECRET"}
    assert _secret_names("no secrets here") == set()


def test_every_documented_setting_reaches_cloud_run():
    deploy = _deploy_text()
    secrets = _secret_names(deploy)
    for name in sorted(_documented_settings()):
        assert name in secrets or f"{name}=" in deploy, (
            f"{name} is in .env.example but not passed by deploy.yaml"
        )


def test_every_documented_variable_is_read_from_a_github_variable():
    deploy = _deploy_text()
    secrets = _secret_names(deploy)
    for name in sorted(_documented_settings() - secrets):
        assert f"{name}: ${{{{ vars.{name} }}}}" in deploy, (
            f"{name} is not read from vars in deploy.yaml"
        )
