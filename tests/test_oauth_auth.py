import asyncio
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
from google.auth.exceptions import RefreshError

import src.oauth_auth as oauth_auth
import src.provider as provider_module
import src.server as server_module
from src.oauth_auth import OAuthReauthRequiredError
from src.provider import YouTubeDataAPIV3Provider, YouTubeProviderError
from src.quota import QuotaAndCacheService


class _Credentials:
    def __init__(self, *, valid: bool, scopes: List[str]):
        self.valid = valid
        self.expired = not valid
        self.refresh_token = "refresh-placeholder"
        self.scopes = scopes
        self.refresh_count = 0

    def refresh(self, _request: Any) -> None:
        self.refresh_count += 1
        self.valid = True
        self.expired = False

    def to_json(self) -> str:
        return json.dumps({"fixture": "redacted-placeholder"})


def test_load_saved_credentials_reads_env_and_persists_refreshed_token(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    token_file = tmp_path / "nested" / "oauth-token.json"
    credentials = _Credentials(valid=False, scopes=list(oauth_auth.OAUTH_SCOPES))
    token_file.parent.mkdir(parents=True)
    token_file.write_text("{}", encoding="utf-8")
    monkeypatch.setenv(oauth_auth.TOKEN_FILE_ENV, str(token_file))
    monkeypatch.setattr(oauth_auth, "_read_credentials_file", lambda _path: credentials)

    loaded = oauth_auth.load_saved_credentials()

    assert loaded is credentials
    assert credentials.refresh_count == 1
    assert json.loads(token_file.read_text(encoding="utf-8")) == {"fixture": "redacted-placeholder"}


def test_missing_or_revoked_credentials_require_reauthorization(tmp_path: Path):
    with pytest.raises(OAuthReauthRequiredError, match="Please re-authorize") as missing:
        oauth_auth.load_saved_credentials(tmp_path / "missing-token.json")
    assert "python -m src.oauth_auth --authorize" in str(missing.value)

    credentials = _Credentials(valid=False, scopes=list(oauth_auth.OAUTH_SCOPES))

    def fail_refresh(_request: Any) -> None:
        raise RuntimeError("sensitive-placeholder refresh failed: invalid_grant")

    credentials.refresh = fail_refresh
    with pytest.raises(OAuthReauthRequiredError) as revoked:
        oauth_auth.refresh_credentials(credentials)
    assert "sensitive-placeholder" not in str(revoked.value)
    assert "Please re-authorize" in str(revoked.value)


def test_local_oauth_flow_uses_desktop_scopes_and_saves_credentials(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    secrets_file = tmp_path / "desktop-oauth-client.fixture"
    secrets_file.write_text("{}", encoding="utf-8")
    token_file = tmp_path / "nested" / "token.json"
    credentials = _Credentials(valid=True, scopes=list(oauth_auth.OAUTH_SCOPES))
    captured: Dict[str, Any] = {}

    class _Flow:
        @classmethod
        def from_client_secrets_file(
            cls,
            client_secrets_file: str,
            scopes: List[str],
        ) -> "_Flow":
            captured["client_secrets_file"] = client_secrets_file
            captured["scopes"] = scopes
            return cls()

        def run_local_server(self, *, port: int) -> _Credentials:
            captured["port"] = port
            return credentials

    monkeypatch.setattr(oauth_auth, "_installed_app_flow_class", lambda: _Flow)

    result = oauth_auth.run_local_oauth_flow(secrets_file, token_file)

    assert result is credentials
    assert captured == {
        "client_secrets_file": str(secrets_file),
        "scopes": list(oauth_auth.OAUTH_SCOPES),
        "port": 0,
    }
    assert json.loads(token_file.read_text(encoding="utf-8")) == {"fixture": "redacted-placeholder"}


def test_provider_loads_saved_credentials_and_enforces_write_scope(
    monkeypatch: pytest.MonkeyPatch,
):
    credentials = _Credentials(valid=True, scopes=[oauth_auth.READ_SCOPE])
    built_clients: List[Dict[str, Any]] = []
    user_client = object()

    monkeypatch.setattr(provider_module, "load_saved_credentials", lambda: credentials)

    def fake_build(service: str, version: str, *, credentials: Any) -> object:
        built_clients.append({"service": service, "version": version, "credentials": credentials})
        return user_client

    import googleapiclient.discovery

    monkeypatch.setattr(googleapiclient.discovery, "build", fake_build)
    provider = YouTubeDataAPIV3Provider()

    provider.check_authorization()
    assert provider.oauth_credentials is credentials
    assert built_clients[-1]["credentials"] is credentials
    with pytest.raises(YouTubeProviderError) as exc:
        provider.check_authorization(write=True)
    assert exc.value.code == "AUTH_REQUIRED"


def test_playlist_signup_required_maps_to_actionable_channel_error():
    class _APIError(Exception):
        def __init__(self):
            super().__init__("youtubeSignupRequired")
            self.resp = type("Response", (), {"status": 403})()
            self.error_details = [{"reason": "youtubeSignupRequired"}]

    mapped = YouTubeDataAPIV3Provider._mapped_api_error(
        _APIError(),
        "playlists.insert",
        authenticated=True,
    )
    assert mapped.code == "CHANNEL_REQUIRED"
    assert "Create one" in mapped.message


def test_server_prompts_local_reauthorization_without_live_api(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv(
        oauth_auth.TOKEN_FILE_ENV,
        str(tmp_path / "missing-token.json"),
    )
    server_module.configure_services(
        provider=YouTubeDataAPIV3Provider(api_key="placeholder"),
        quota_service=QuotaAndCacheService(daily_limit=1000, safety_reserve=100),
    )

    response = asyncio.run(server_module.handle_call_tool("get_recommendations", {}))
    payload = json.loads(response[0].text)

    assert payload["code"] == "AUTH_REQUIRED"
    assert "python -m src.oauth_auth --authorize" in payload["next_step"]


@pytest.mark.parametrize("refresh_failure", ["invalid_grant", "revoked"])
def test_server_prompts_reauthorization_for_expired_or_revoked_tokens(
    refresh_failure: str,
):
    class _ExpiredCredentials:
        valid = False
        expired = True
        refresh_token = "refresh-placeholder"
        scopes = list(oauth_auth.OAUTH_SCOPES)

        def refresh(self, _request: Any) -> None:
            raise RefreshError(f"sensitive-placeholder: {refresh_failure}")

    server_module.configure_services(
        provider=YouTubeDataAPIV3Provider(
            oauth_credentials=_ExpiredCredentials(),
        ),
        quota_service=QuotaAndCacheService(daily_limit=1000, safety_reserve=100),
    )
    response = asyncio.run(server_module.handle_call_tool("get_recommendations", {}))
    payload = json.loads(response[0].text)

    assert payload["status"] == "authorization_required"
    assert payload["code"] == "AUTH_REQUIRED"
    assert "re-authorize" in payload["message"]
    assert "python -m src.oauth_auth --authorize" in payload["next_step"]
    assert "sensitive-placeholder" not in response[0].text


# --- Step 10: minimum scopes (read-only by default, write only with --write) ------------


class _ScopedCredentials:
    """Valid fake OAuth credentials with fixed scopes and identity."""

    def __init__(self, scopes: List[str], client_id: str = "client-1", account: str = ""):
        self.valid = True
        self.expired = False
        self.refresh_token = "refresh-placeholder"
        self.scopes = scopes
        self.client_id = client_id
        self.account = account


def _capture_flow(monkeypatch: pytest.MonkeyPatch, captured: Dict[str, Any]) -> None:
    class _Flow:
        @classmethod
        def from_client_secrets_file(cls, client_secrets_file: str, scopes: List[str]) -> "_Flow":
            captured["scopes"] = scopes
            return cls()

        def run_local_server(self, port: int) -> Any:
            return _Credentials(valid=True, scopes=captured["scopes"])

    monkeypatch.setattr(oauth_auth, "_installed_app_flow_class", lambda: _Flow)


def _record_builds(monkeypatch: pytest.MonkeyPatch) -> List[Any]:
    built: List[Any] = []

    def fake_build(service: str, version: str, *, credentials: Any) -> object:
        built.append(credentials)
        return object()

    import googleapiclient.discovery

    monkeypatch.setattr(googleapiclient.discovery, "build", fake_build)
    return built


def test_default_authorization_requests_exactly_readonly_scope(tmp_path: Path, monkeypatch):
    captured: Dict[str, Any] = {}
    _capture_flow(monkeypatch, captured)
    secrets_file = tmp_path / "client.json"
    secrets_file.write_text("{}", encoding="utf-8")

    oauth_auth.run_local_oauth_flow(secrets_file, tmp_path / "token.json")

    assert captured["scopes"] == ["https://www.googleapis.com/auth/youtube.readonly"]
    assert oauth_auth.OAUTH_SCOPES == oauth_auth.READ_ONLY_SCOPES


def test_write_authorization_requests_exactly_youtube_scope(tmp_path: Path, monkeypatch):
    captured: Dict[str, Any] = {}
    _capture_flow(monkeypatch, captured)
    secrets_file = tmp_path / "client.json"
    secrets_file.write_text("{}", encoding="utf-8")

    oauth_auth.run_local_oauth_flow(secrets_file, tmp_path / "token.json", write=True)

    assert captured["scopes"] == ["https://www.googleapis.com/auth/youtube"]


def test_cli_authorize_and_write_flags(monkeypatch, capsys, tmp_path):
    calls: List[bool] = []
    # Keep the test hermetic: never read the developer's real .env file.
    monkeypatch.setattr(oauth_auth, "ENV_FILE", tmp_path / "absent.env")
    monkeypatch.setattr(oauth_auth, "run_local_oauth_flow", lambda write=False: calls.append(write))

    assert oauth_auth.main(["--authorize"]) == 0
    assert "read-only authorization" in capsys.readouterr().out
    assert oauth_auth.main(["--authorize", "--write"]) == 0
    assert "read and playlist-write authorization" in capsys.readouterr().out
    assert calls == [False, True]

    for argv in (["--write"], []):
        with pytest.raises(SystemExit) as usage:
            oauth_auth.main(argv)
        assert usage.value.code == 2
    assert "--write must be used together with --authorize" in capsys.readouterr().err
    assert calls == [False, True]


def test_cli_authorize_loads_oauth_paths_from_env_file(monkeypatch, capsys, tmp_path):
    """Regression for D-05: `python -m src.oauth_auth --authorize` ignored .env settings."""
    client_file = tmp_path / "client_secret_test.json"
    token_file = tmp_path / "token.json"
    env_file = tmp_path / ".env"
    env_file.write_text(
        f'{oauth_auth.CLIENT_SECRETS_ENV}="{client_file}"\n'
        f"{oauth_auth.TOKEN_FILE_ENV}={token_file}\n",
        encoding="utf-8",
    )
    # delenv records the variables as absent so monkeypatch removes them again afterwards.
    monkeypatch.delenv(oauth_auth.CLIENT_SECRETS_ENV, raising=False)
    monkeypatch.delenv(oauth_auth.TOKEN_FILE_ENV, raising=False)
    monkeypatch.setattr(oauth_auth, "ENV_FILE", env_file)
    seen: List[tuple] = []

    def _record_paths(write: bool = False) -> None:
        seen.append(
            (os.environ.get(oauth_auth.CLIENT_SECRETS_ENV), os.environ.get(oauth_auth.TOKEN_FILE_ENV))
        )

    monkeypatch.setattr(oauth_auth, "run_local_oauth_flow", _record_paths)

    assert oauth_auth.main(["--authorize"]) == 0
    assert seen == [(str(client_file), str(token_file))]


def test_cli_env_file_does_not_override_shell_values(monkeypatch, capsys, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(f"{oauth_auth.CLIENT_SECRETS_ENV}=from-dotenv.json\n", encoding="utf-8")
    monkeypatch.setenv(oauth_auth.CLIENT_SECRETS_ENV, "from-shell.json")
    monkeypatch.setattr(oauth_auth, "ENV_FILE", env_file)
    seen: List[Optional[str]] = []
    monkeypatch.setattr(
        oauth_auth,
        "run_local_oauth_flow",
        lambda write=False: seen.append(os.environ.get(oauth_auth.CLIENT_SECRETS_ENV)),
    )

    assert oauth_auth.main(["--authorize"]) == 0
    assert seen == ["from-shell.json"]


def test_read_only_token_reads_but_rejects_playlist_writes(monkeypatch):
    read_only = _ScopedCredentials([oauth_auth.READ_SCOPE])
    _record_builds(monkeypatch)
    # The saved token file still holds the same read-only grant.
    monkeypatch.setattr(provider_module, "load_saved_credentials", lambda: read_only)
    provider = YouTubeDataAPIV3Provider(oauth_credentials=read_only)

    provider.check_authorization()
    with pytest.raises(YouTubeProviderError) as denied:
        provider.check_authorization(write=True)
    assert denied.value.code == "AUTH_REQUIRED"
    assert "python -m src.oauth_auth --authorize --write" in denied.value.message


@pytest.mark.parametrize(
    "scopes",
    [
        [oauth_auth.PLAYLIST_WRITE_SCOPE],  # new --write token: youtube scope only
        [oauth_auth.READ_SCOPE, oauth_auth.PLAYLIST_WRITE_SCOPE],  # existing two-scope tokens
    ],
)
def test_write_authorized_token_permits_reading_and_writing(monkeypatch, scopes):
    _record_builds(monkeypatch)
    provider = YouTubeDataAPIV3Provider(oauth_credentials=_ScopedCredentials(scopes))
    provider.check_authorization()  # read check accepts the youtube scope
    provider.check_authorization(write=True)


def test_running_provider_reloads_newly_authorized_write_token(monkeypatch):
    read_only = _ScopedCredentials([oauth_auth.READ_SCOPE], client_id="client-1")
    write_token = _ScopedCredentials([oauth_auth.PLAYLIST_WRITE_SCOPE], client_id="client-1")
    built = _record_builds(monkeypatch)
    provider = YouTubeDataAPIV3Provider(oauth_credentials=read_only)
    provider.check_authorization()
    assert built[-1] is read_only

    # The user ran `--authorize --write` in another terminal; the token file changed.
    monkeypatch.setattr(provider_module, "load_saved_credentials", lambda: write_token)
    provider.check_authorization(write=True)

    assert provider.oauth_credentials is write_token
    assert built[-1] is write_token  # write client built from the reloaded token
    provider.check_authorization()
    assert built[-1] is write_token  # read client rebuilt from the reloaded token too


@pytest.mark.parametrize(
    "reload_result",
    ["missing", "still_read_only", "other_client", "other_account"],
)
def test_failed_reload_keeps_read_only_credentials_usable(monkeypatch, reload_result):
    read_only = _ScopedCredentials(
        [oauth_auth.READ_SCOPE], client_id="client-1", account="a@example.invalid"
    )
    candidates = {
        "still_read_only": _ScopedCredentials([oauth_auth.READ_SCOPE], client_id="client-1"),
        "other_client": _ScopedCredentials([oauth_auth.PLAYLIST_WRITE_SCOPE], client_id="client-2"),
        "other_account": _ScopedCredentials(
            [oauth_auth.PLAYLIST_WRITE_SCOPE], client_id="client-1", account="b@example.invalid"
        ),
    }

    def reload() -> Any:
        if reload_result == "missing":
            raise OAuthReauthRequiredError(oauth_auth.REAUTH_REQUIRED_MESSAGE)
        return candidates[reload_result]

    _record_builds(monkeypatch)
    monkeypatch.setattr(provider_module, "load_saved_credentials", reload)
    provider = YouTubeDataAPIV3Provider(oauth_credentials=read_only)

    with pytest.raises(YouTubeProviderError) as denied:
        provider.check_authorization(write=True)
    assert denied.value.code == "AUTH_REQUIRED"
    assert "--authorize --write" in denied.value.message
    assert provider.oauth_credentials is read_only  # identity not switched
    provider.check_authorization()  # read-only access still works
