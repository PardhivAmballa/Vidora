"""TQ-5 live YouTube Data API v3 tests, run only in the scheduled/manual CI job.

Live scenarios (L1-L6) are skipped unless VIDORA_LIVE_TESTS=1 and YOUTUBE_API_KEY are set,
so the normal offline suite never touches the network. They use only the API key (no
OAuth), are read-only, and share one quota service capped by VIDORA_LIVE_QUOTA_CAP
(default 500 units) so Vidora's own pre-flight check rejects any call over the budget
before it is sent. The always-on tests at the end verify the safety guards offline.
"""

import asyncio
import json
import logging
import os
import re
from types import SimpleNamespace
from typing import Any, Callable, Dict, Iterator, Tuple

import pytest

from src import server_state
from src.provider import YouTubeDataAPIV3Provider, YouTubeProviderError
from src.quota import QuotaAndCacheService
import src.server as server_mod

# Logger guard: googleapiclient logs request URLs (which include key=...) at DEBUG.
# Pin its loggers to WARNING at import time, before any client is built or request sent.
for _logger_name in ("googleapiclient", "googleapiclient.discovery", "googleapiclient.http"):
    logging.getLogger(_logger_name).setLevel(logging.WARNING)

LIVE_ENABLED = os.environ.get("VIDORA_LIVE_TESTS") == "1" and bool(
    os.environ.get("YOUTUBE_API_KEY", "").strip()
)
live = pytest.mark.skipif(
    not LIVE_ENABLED,
    reason="Live YouTube API tests skipped: set VIDORA_LIVE_TESTS=1 and YOUTUBE_API_KEY to run them.",
)

SEED_VIDEO_ID = "cQP8WApzIQQ"  # public MIT 6.824 lecture already used by the demo runner
SEED_CHANNEL_HANDLE = "@GoogleDevelopers"
NONEXISTENT_VIDEO_ID = "Vidora00000"  # well-formed ID that should not exist
CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{22}$")


class ForbiddenLiveAccess(AssertionError):
    """Raised if a live test reaches a write or OAuth user-data path."""


# --- safety helpers ---------------------------------------------------------------------


def _redact(text: str) -> str:
    """Remove the API key from any text before it can reach pytest output."""
    secret = os.environ.get("YOUTUBE_API_KEY", "")
    if secret:
        text = text.replace(secret, "[REDACTED]")
    return re.sub(r"(?i)(key=)[^&\s\"'>]+", r"\1[REDACTED]", text)


def _quota_cap() -> int:
    cap = int(os.environ.get("VIDORA_LIVE_QUOTA_CAP", "500"))
    if cap <= 0:
        raise ValueError("VIDORA_LIVE_QUOTA_CAP must be a positive integer.")
    return cap


def build_guarded_services(provider: YouTubeDataAPIV3Provider, cap: int) -> SimpleNamespace:
    """Install write/OAuth guards on the provider and a capped, in-memory quota service."""
    guard_hits = []

    def _forbidden(name: str) -> Callable[..., Any]:
        def _guard(*_args: Any, **_kwargs: Any) -> Any:
            guard_hits.append(name)
            raise ForbiddenLiveAccess(f"Live tests must never call {name}.")

        return _guard

    # Read-only, API-key-only: block playlist writes and any OAuth user-client access.
    provider.create_playlist_and_add_videos = _forbidden("create_playlist_and_add_videos")  # type: ignore[method-assign]
    provider._get_user_client = _forbidden("_get_user_client")  # type: ignore[method-assign]
    provider.oauth_credentials = None

    saved_sqlite_path = os.environ.pop("VIDORA_SQLITE_PATH", None)
    try:
        quota = QuotaAndCacheService(daily_limit=cap, safety_reserve=0, db_path=None)
    finally:
        if saved_sqlite_path is not None:
            os.environ["VIDORA_SQLITE_PATH"] = saved_sqlite_path
    server_mod.configure_services(provider=provider, quota_service=quota)
    return SimpleNamespace(provider=provider, quota=quota, cap=cap, guard_hits=guard_hits)


def call_tool(tool: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Call a Vidora tool; re-raise failures with the key redacted and the chain dropped."""
    try:
        response = asyncio.run(server_mod.handle_call_tool(tool, arguments))
    except Exception as exc:  # noqa: BLE001 - every failure must be sanitized
        raise AssertionError(_redact(f"{tool} failed: {type(exc).__name__}: {exc}")) from None
    return json.loads(response[0].text)


def provider_call(
    services: SimpleNamespace, operation: str, cost: int, func: Callable[[], Dict[str, Any]]
) -> Tuple[Dict[str, Any] | None, str | None]:
    """Reserve quota first (budget enforced before the request), then call the provider."""
    services.quota.reserve_usage(operation, cost)
    try:
        return func(), None
    except YouTubeProviderError as exc:
        return None, f"{exc.code}: {_redact(exc.message)}"


# --- live scenarios (L1-L6) -------------------------------------------------------------


@pytest.fixture(scope="module")
def live_services() -> Iterator[SimpleNamespace]:
    saved = (server_state._provider, server_state._quota_service)
    # The provider reads YOUTUBE_API_KEY from the environment; the test never holds it.
    services = build_guarded_services(YouTubeDataAPIV3Provider(), _quota_cap())
    assert services.quota.get_status()["sqlite_enabled"] is False
    yield services
    server_mod.configure_services(provider=saved[0], quota_service=saved[1])
    services.quota.close()


@live
def test_live_l1_credential_and_metadata_normalization(live_services):
    metadata, error = provider_call(
        live_services,
        "live_l1_videos.list",
        1,
        lambda: live_services.provider.get_video_metadata(SEED_VIDEO_ID),
    )
    assert error is None, f"Live credential check failed: {error}"
    assert metadata["video_id"] == SEED_VIDEO_ID
    assert isinstance(metadata["title"], str) and metadata["title"].strip()
    assert CHANNEL_ID_RE.match(metadata["channel_id"])
    seconds = server_state._parse_iso_duration_seconds(metadata["duration"])
    assert seconds is not None and seconds > 0


@live
def test_live_l2_similar_videos(live_services):
    data = call_tool(
        "get_similar_videos",
        {"video_id": f"https://www.youtube.com/watch?v={SEED_VIDEO_ID}", "top_k": 3},
    )
    assert data["source_video_id"] == SEED_VIDEO_ID
    results = data["similar_videos"]
    assert 1 <= len(results) <= 3
    assert SEED_VIDEO_ID not in [item["video_id"] for item in results]
    scores = [item["similarity_score"] for item in results]
    assert scores == sorted(scores, reverse=True)
    for item in results:
        assert 0.0 <= item["similarity_score"] <= 1.0
        assert item["url"] == f"https://www.youtube.com/watch?v={item['video_id']}"
        if item["duration_seconds"] is not None:
            assert item["duration_formatted"]


@live
def test_live_l3_similar_channels(live_services):
    data = call_tool("get_similar_channels", {"channel_id": SEED_CHANNEL_HANDLE, "top_k": 3})
    assert "code" not in data, (
        f"Channel lookup returned an error: {data.get('code')}: {data.get('message')}"
    )
    source = data["source_channel_id"]
    assert CHANNEL_ID_RE.match(source)
    channels = data["similar_channels"]
    assert len(channels) <= 3
    assert source not in [item["channel_id"] for item in channels]
    for item in channels:
        assert item["url"] == f"https://www.youtube.com/channel/{item['channel_id']}"


@live
def test_live_l4_nonexistent_video_maps_to_not_found(live_services):
    metadata, error = provider_call(
        live_services,
        "live_l4_videos.list",
        1,
        lambda: live_services.provider.get_video_metadata(NONEXISTENT_VIDEO_ID),
    )
    assert metadata is None
    assert error is not None and error.startswith("VIDEO_NOT_FOUND"), f"Unexpected result: {error}"


@live
def test_live_l5_playlist_preview_is_constrained_and_never_writes(live_services):
    assert live_services.guard_hits == []
    data = call_tool(
        "create_constrained_playlist",
        {
            "topic": "Raft consensus algorithm lecture",
            "total_duration_minutes": 20,
            "max_video_length_minutes": 15,
        },
    )
    proposal = data["proposal"]
    assert data["status"] == "awaiting_confirmation"
    assert proposal["selected_duration_minutes"] <= 20
    for item in proposal["selected_videos"]:
        assert item["duration_minutes"] <= 15
        assert item["duration_seconds"] >= 120  # Shorts and clips under 2 minutes excluded
        assert "#shorts" not in str(item.get("title", "")).lower()
    assert live_services.guard_hits == []  # no write and no OAuth access was attempted
    call_tool("delete_user_data", {})  # drop the local pending proposal (no API request)


@live
def test_live_l6_actual_units_stay_within_cap(live_services):
    status = live_services.quota.get_status()
    units = live_services.provider.units_sent
    print(
        f"Live run used {units} actual YouTube units across "
        f"{live_services.provider.requests_sent} requests; ledger {status['used_quota']}/{live_services.cap}."
    )
    assert live_services.provider.requests_sent > 0
    assert units <= live_services.cap
    assert status["used_quota"] <= live_services.cap
    assert live_services.guard_hits == []


# --- always-on offline checks of the safety guards ---------------------------------------


class _CountingClient:
    """Fake YouTube client that records requests and can fail with a key-bearing message."""

    def __init__(self, failure_message: str | None = None):
        self.executed = 0
        self.failure_message = failure_message

    def videos(self) -> "_CountingClient":
        return self

    def search(self) -> "_CountingClient":
        return self

    def list(self, **_params: Any) -> "_CountingClient":
        return self

    def execute(self) -> Dict[str, Any]:
        self.executed += 1
        if self.failure_message:
            raise RuntimeError(self.failure_message)
        return {"items": []}


@pytest.fixture
def restore_services() -> Iterator[None]:
    saved = (server_state._provider, server_state._quota_service)
    yield
    server_mod.configure_services(provider=saved[0], quota_service=saved[1])


def test_guard_cap_rejects_before_any_request(restore_services):
    client = _CountingClient()
    build_guarded_services(YouTubeDataAPIV3Provider(client=client), cap=50)
    with pytest.raises(AssertionError, match="Quota check failed"):
        call_tool("get_similar_videos", {"video_id": SEED_VIDEO_ID})
    assert client.executed == 0


def test_guard_blocks_playlist_writes_and_oauth_access(restore_services):
    services = build_guarded_services(YouTubeDataAPIV3Provider(client=_CountingClient()), cap=500)
    with pytest.raises(ForbiddenLiveAccess):
        services.provider.create_playlist_and_add_videos(title="x", video_ids=[])
    with pytest.raises(ForbiddenLiveAccess):
        services.provider.get_user_liked_videos()
    assert services.guard_hits == ["create_playlist_and_add_videos", "_get_user_client"]


def test_guard_redacts_key_and_drops_exception_chain(restore_services, monkeypatch):
    fake_key = "FAKE-TEST-KEY-0123456789"
    monkeypatch.setenv("YOUTUBE_API_KEY", fake_key)
    client = _CountingClient(
        failure_message=f"<HttpError 502 when requesting https://example.invalid/v3/videos?key={fake_key}&alt=json>"
    )
    build_guarded_services(YouTubeDataAPIV3Provider(client=client, read_retries=0), cap=500)
    with pytest.raises(AssertionError) as raised:
        call_tool("get_similar_videos", {"video_id": SEED_VIDEO_ID})
    assert fake_key not in str(raised.value)
    # The provider now strips request URLs itself (NFR-SEC-1); either layer may leave its marker.
    assert "key=[REDACTED]" in str(raised.value) or "[request URL removed]" in str(raised.value)
    assert raised.value.__cause__ is None and raised.value.__suppress_context__ is True
    assert logging.getLogger("googleapiclient.discovery").getEffectiveLevel() >= logging.WARNING


def test_guard_redact_helper_removes_key_value_and_parameter(monkeypatch):
    fake_key = "FAKE-TEST-KEY-0123456789"
    monkeypatch.setenv("YOUTUBE_API_KEY", fake_key)
    redacted = _redact(
        f"GET https://example.invalid/v3/videos?id=abc&key={fake_key}&alt=json; configured {fake_key}"
    )
    assert fake_key not in redacted
    assert "key=[REDACTED]" in redacted
    assert redacted.endswith("configured [REDACTED]")
