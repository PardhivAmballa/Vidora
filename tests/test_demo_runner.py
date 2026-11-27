from pathlib import Path

import pytest

from src.demo_runner import (
    SecretRedactor,
    _pytest_summary,
    build_parser,
    load_env_file,
    resolve_output_path,
)


def test_load_env_file_preserves_existing_values_and_strips_quotes(tmp_path: Path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\n"
        "KEEP=from-file\n"
        "OVERRIDE=\"quoted value\"\n"
        "UNQUOTED=value # inline comment\n"
        "export EXPORTED='one two'\n",
        encoding="utf-8",
    )
    environ = {"KEEP": "from-process", "OVERRIDE": ""}

    load_env_file(env_file, environ)

    assert environ == {
        "KEEP": "from-process",
        "OVERRIDE": "quoted value",
        "UNQUOTED": "value",
        "EXPORTED": "one two",
    }


def test_secret_redactor_removes_configured_values_and_credential_patterns():
    redactor = SecretRedactor(["placeholder-secret-value"])

    result = redactor.text(
        "placeholder-secret-value api_key=abc123 Bearer oauth-value person@example.com"
    )

    assert "placeholder-secret-value" not in result
    assert "abc123" not in result
    assert "oauth-value" not in result
    assert "person@example.com" not in result
    assert "[REDACTED]" in result


def test_report_path_stays_inside_logs(tmp_path: Path):
    resolved = resolve_output_path(
        "logs/report.json",
        tmp_path,
        "20261127_120000",
    )
    assert resolved == (tmp_path / "logs" / "report.json").resolve()

    with pytest.raises(ValueError, match="inside the repository logs"):
        resolve_output_path("../report.json", tmp_path, "20261127_120000")


def test_parser_and_pytest_summary_support_evaluator_modes():
    args = build_parser().parse_args(["--all", "--authorize", "--confirm-playlist"])
    assert args.all is True
    assert args.authorize is True
    assert args.confirm_playlist is True
    assert _pytest_summary(
        "================ 64 passed in 3.2s ================\n"
    ) == "64 passed in 3.2s"


def test_needs_browser_authorization_detection(monkeypatch: pytest.MonkeyPatch):
    from src.demo_runner import needs_browser_authorization
    import src.oauth_auth as oauth_mod

    # If valid credentials load, no browser authorization needed
    class _ValidCreds:
        valid = True
        expired = False

    monkeypatch.setattr(oauth_mod, "load_saved_credentials", lambda *a, **kw: _ValidCreds())
    assert needs_browser_authorization() is False

    # If credentials raise or are invalid, browser authorization is needed
    monkeypatch.setattr(
        oauth_mod,
        "load_saved_credentials",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("missing token")),
    )
    assert needs_browser_authorization() is True
