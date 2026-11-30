"""Test-only launcher: run the real Vidora MCP server over stdio with a fake YouTube client.

Started as a separate process by tests/test_e2e_mcp.py. Everything above YouTube's HTTP
layer is production code: the real YouTubeDataAPIV3Provider (given a fake client through its
existing ``client=`` argument), quota service, tool handlers, similarity, analytics, and the
playlist confirmation gate.
"""

import asyncio
import json
import os
from pathlib import Path
import socket
import sys

TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent
for path in (str(ROOT), str(TESTS_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

SENSITIVE_ENV = ("YOUTUBE_API_KEY", "VIDORA_SQLITE_PATH", "GOOGLE_OAUTH_CLIENT_SECRETS_FILE")


LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


def _block_network() -> None:
    """Fail loudly on any non-loopback connection; stdio uses pipes, not sockets.

    Loopback stays allowed because asyncio on Windows builds its internal self-pipe with a
    127.0.0.1 socket pair. Nothing can reach YouTube or any other external host.
    """
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex

    def _is_loopback(address) -> bool:
        return isinstance(address, tuple) and str(address[0]) in LOOPBACK_HOSTS

    def _refuse(address) -> None:
        raise RuntimeError(f"Network access to {address!r} is disabled in Vidora end-to-end tests.")

    def _guarded_connect(sock, address):
        if not _is_loopback(address):
            _refuse(address)
        return original_connect(sock, address)

    def _guarded_connect_ex(sock, address):
        if not _is_loopback(address):
            _refuse(address)
        return original_connect_ex(sock, address)

    def _guarded_create_connection(address, *_args, **_kwargs):
        _refuse(address)

    socket.socket.connect = _guarded_connect  # type: ignore[method-assign]
    socket.socket.connect_ex = _guarded_connect_ex  # type: ignore[method-assign]
    socket.create_connection = _guarded_create_connection  # type: ignore[assignment]


def main() -> None:
    for name in SENSITIVE_ENV:
        os.environ.pop(name, None)
    _block_network()

    from _e2e_fake_youtube import FakeYouTubeClient
    from src import server
    from src.provider import YouTubeDataAPIV3Provider
    from src.quota import QuotaAndCacheService

    scenario = os.environ.get("VIDORA_E2E_SCENARIO", "normal")
    call_log = os.environ.get("VIDORA_E2E_CALL_LOG")
    daily_limit = int(os.environ.get("VIDORA_E2E_DAILY_LIMIT", "10000"))

    quota = QuotaAndCacheService(daily_limit=daily_limit, db_path=None)
    provider = YouTubeDataAPIV3Provider(
        client=FakeYouTubeClient(scenario, call_log), read_retries=0
    )
    server.configure_services(provider=provider, quota_service=quota)

    if call_log:
        # Evidence record for the tests: isolation settings in effect in this process.
        with open(call_log, "a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(
                    {
                        "event": "server_started",
                        "scenario": scenario,
                        "network_blocked": socket.create_connection.__name__
                        == "_guarded_create_connection"
                        and socket.socket.connect.__name__ == "_guarded_connect",
                        "sensitive_env_present": [
                            name for name in SENSITIVE_ENV if os.environ.get(name)
                        ],
                        "oauth_token_file_exists": Path(
                            os.environ.get("GOOGLE_OAUTH_TOKEN_FILE", "")
                        ).is_file(),
                        "sqlite_enabled": quota.get_status()["sqlite_enabled"],
                    },
                    sort_keys=True,
                )
                + "\n"
            )

    asyncio.run(server.main())


if __name__ == "__main__":
    main()
