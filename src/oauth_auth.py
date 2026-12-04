"""Local Google OAuth 2.0 authorization and token lifecycle helpers."""

import argparse
import os
from pathlib import Path
import sys
import tempfile
from typing import Any, List, Optional, Union

from src.env_file import PROJECT_ENV_FILE, load_env_file

# The CLI loads this .env file like the MCP server does; tests point it at a temp file.
ENV_FILE = PROJECT_ENV_FILE

READ_SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
PLAYLIST_WRITE_SCOPE = "https://www.googleapis.com/auth/youtube"
# Minimum scopes: read-only by default; the youtube scope (which also allows reading)
# is requested only with --write, when the user intends to create a playlist.
READ_ONLY_SCOPES = (READ_SCOPE,)
PLAYLIST_WRITE_SCOPES = (PLAYLIST_WRITE_SCOPE,)
OAUTH_SCOPES = READ_ONLY_SCOPES

CLIENT_SECRETS_ENV = "GOOGLE_OAUTH_CLIENT_SECRETS_FILE"
TOKEN_FILE_ENV = "GOOGLE_OAUTH_TOKEN_FILE"
REAUTH_REQUIRED_MESSAGE = (
    "OAuth authorization is missing, expired, or revoked. "
    "Please re-authorize by running `python -m src.oauth_auth --authorize`."
)
WRITE_ACCESS_REQUIRED_MESSAGE = (
    "Playlist creation needs YouTube write access, which the saved authorization does not "
    "include. Run `python -m src.oauth_auth --authorize --write`, then confirm the same "
    "proposal again."
)

PathInput = Optional[Union[str, os.PathLike[str]]]


class OAuthReauthRequiredError(RuntimeError):
    """Raised when saved OAuth authorization is missing or can no longer refresh."""


class OAuthConfigurationError(RuntimeError):
    """Raised when local OAuth configuration or storage is unavailable."""


def _default_token_path() -> Path:
    """Return the per-user token location outside the repository (never inside the project)."""
    if os.name == "nt":
        local_app_data = os.getenv("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data) / "Vidora" / "oauth-token.json"
    config_home = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    return config_home / "vidora" / "oauth-token.json"


def _resolve_token_path(token_path: PathInput = None) -> Path:
    """Pick the token file: explicit argument, then environment variable, then the default."""
    configured_path = token_path or os.getenv(TOKEN_FILE_ENV)
    if configured_path:
        return Path(configured_path).expanduser()
    return _default_token_path()


def _resolve_client_secrets_path(client_secrets_path: PathInput = None) -> Path:
    """Locate the user's local OAuth client file; fail clearly if it is unset or missing."""
    configured_path = client_secrets_path or os.getenv(CLIENT_SECRETS_ENV)
    if not configured_path:
        raise OAuthConfigurationError(
            f"Set {CLIENT_SECRETS_ENV} to your local Google OAuth Desktop-app client file."
        )
    path = Path(configured_path).expanduser()
    if not path.is_file():
        raise OAuthConfigurationError(
            f"The configured OAuth client secrets file does not exist: {path}"
        )
    return path


def _read_credentials_file(token_path: Path) -> Any:
    """Read saved credentials. Google imports stay local so modules load without the libraries."""
    from google.oauth2.credentials import Credentials

    return Credentials.from_authorized_user_file(str(token_path))


def _installed_app_flow_class() -> Any:
    """Return the browser-flow class (a separate function so tests can substitute a fake)."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    return InstalledAppFlow


def _write_credentials(credentials: Any, token_path: Path) -> Path:
    """Save credentials atomically: write a temp file, restrict it, then replace the target."""
    token_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Optional[Path] = None
    try:
        serialized = credentials.to_json()
        if not isinstance(serialized, str):
            raise TypeError("OAuth credentials did not serialize to text.")
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f"token-{token_path.stem}.",
            suffix=".json",
            dir=str(token_path.parent),
        )
        temporary_path = Path(temporary_name)
        with os.fdopen(descriptor, "w", encoding="utf-8") as token_file:
            token_file.write(serialized)
        # Owner-only permissions on POSIX; Windows relies on the per-user profile folder.
        if os.name == "posix":
            os.chmod(temporary_path, 0o600)
        os.replace(temporary_path, token_path)
        if os.name == "posix":
            os.chmod(token_path, 0o600)
        return token_path
    except Exception:
        # Clean up the temp file, and hide the original error so no token text is leaked.
        if temporary_path is not None and temporary_path.exists():
            try:
                temporary_path.unlink()
            except OSError:
                pass
        raise OAuthConfigurationError(
            "Unable to securely save the local OAuth token file."
        ) from None


def refresh_credentials(
    credentials: Any,
    token_output_path: PathInput = None,
    force: bool = False,
) -> Any:
    """Refresh expired credentials and optionally persist the updated token.

    `force` refreshes even credentials that look valid, for use after the API rejects them.
    """
    # Already valid: no network call needed.
    is_expired = bool(getattr(credentials, "expired", False))
    is_valid = bool(getattr(credentials, "valid", True))
    if is_valid and not is_expired and not force:
        return credentials
    # Without a refresh token the user must authorize again.
    if not getattr(credentials, "refresh_token", None):
        raise OAuthReauthRequiredError(REAUTH_REQUIRED_MESSAGE)

    try:
        from google.auth.transport.requests import Request

        credentials.refresh(Request())
    except Exception:
        raise OAuthReauthRequiredError(REAUTH_REQUIRED_MESSAGE) from None

    # A refresh that still leaves the credentials unusable counts as a failure.
    if bool(getattr(credentials, "expired", False)) or not bool(
        getattr(credentials, "valid", True)
    ):
        raise OAuthReauthRequiredError(REAUTH_REQUIRED_MESSAGE)

    # Persist the refreshed token so the next run does not refresh again.
    if token_output_path is not None:
        _write_credentials(credentials, _resolve_token_path(token_output_path))
    return credentials


def load_saved_credentials(token_path: PathInput = None) -> Any:
    """Load and refresh the locally saved OAuth authorization, if available."""
    resolved_path = _resolve_token_path(token_path)
    if not resolved_path.is_file():
        raise OAuthReauthRequiredError(REAUTH_REQUIRED_MESSAGE)
    try:
        credentials = _read_credentials_file(resolved_path)
    except Exception:
        raise OAuthReauthRequiredError(REAUTH_REQUIRED_MESSAGE) from None
    return refresh_credentials(credentials, token_output_path=resolved_path)


def run_local_oauth_flow(
    client_secrets_path: PathInput = None,
    token_output_path: PathInput = None,
    write: bool = False,
) -> Any:
    """Run the installed-app browser flow and save credentials outside source code.

    Requests read-only access unless ``write`` is set for playlist creation.
    """
    resolved_client_path = _resolve_client_secrets_path(client_secrets_path)
    resolved_token_path = _resolve_token_path(token_output_path)
    scopes = PLAYLIST_WRITE_SCOPES if write else READ_ONLY_SCOPES
    try:
        flow = _installed_app_flow_class().from_client_secrets_file(
            str(resolved_client_path),
            scopes=list(scopes),
        )
        credentials = flow.run_local_server(port=0)
    except Exception:
        raise OAuthConfigurationError(
            "Google OAuth browser authorization failed. Check the local Desktop-app "
            "configuration and retry."
        ) from None
    _write_credentials(credentials, resolved_token_path)
    return credentials


def main(argv: Optional[List[str]] = None) -> int:
    """Command-line entry point for `python -m src.oauth_auth --authorize [--write]`."""
    parser = argparse.ArgumentParser(description="Authorize Vidora with YouTube OAuth.")
    parser.add_argument(
        "--authorize",
        action="store_true",
        help="Open a local browser flow and save read-only OAuth credentials.",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="With --authorize: grant YouTube write access, needed only to create playlists.",
    )
    args = parser.parse_args(argv)
    if args.write and not args.authorize:
        parser.error("--write must be used together with --authorize.")
    if not args.authorize:
        parser.error("Use --authorize to start the local browser authorization flow.")
    # Read GOOGLE_OAUTH_* paths from .env (values already set in the shell take precedence),
    # so the CLI and the MCP server use the same client secrets and token file.
    load_env_file(ENV_FILE)
    try:
        run_local_oauth_flow(write=args.write)
    except (OAuthConfigurationError, OAuthReauthRequiredError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    access = "read and playlist-write" if args.write else "read-only"
    print(f"Google OAuth {access} authorization was saved to the configured local token file.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
