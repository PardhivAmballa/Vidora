"""Shared mutable state and response helpers for the Vidora MCP server."""

import hashlib
import json
import logging
import re
import sys
import threading
from typing import Any, Dict, List, Optional

import mcp.types as types

from src.provider import BaseYouTubeProvider, YouTubeDataAPIV3Provider, YouTubeProviderError
from src.quota import YOUTUBE_API_METHOD_COSTS, QuotaAndCacheService

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger("vidora-mcp-server")

_provider: Optional[BaseYouTubeProvider] = None
_quota_service: Optional[QuotaAndCacheService] = None
# Proposal and snapshot state is shared in memory but owned by an MCP session.
_pending_proposals: Dict[str, Dict[str, Any]] = {}
_proposal_lock = threading.Lock()
_library_snapshots: List[Dict[str, Any]] = []
_LOCAL_REQUESTER = object()
PROPOSAL_TTL_SECONDS = 900
LIBRARY_READ_ESTIMATE = 10 * YOUTUBE_API_METHOD_COSTS["videos.list"]
SEARCH_COST_ESTIMATE = YOUTUBE_API_METHOD_COSTS["search.list"]
PLAYLIST_WRITE_COST_ESTIMATE = YOUTUBE_API_METHOD_COSTS["playlists.insert"]


def configure_services(
    provider: Optional[BaseYouTubeProvider] = None,
    quota_service: Optional[QuotaAndCacheService] = None,
) -> None:
    """Set the YouTube provider and quota/cache service used by tool handlers."""
    global _provider, _quota_service
    if provider is not None:
        _provider = provider
    elif _provider is None:
        _provider = YouTubeDataAPIV3Provider()

    if quota_service is not None:
        _quota_service = quota_service
    elif _quota_service is None:
        _quota_service = QuotaAndCacheService()


def _parse_iso_duration_minutes(duration_str: str) -> Optional[float]:
    """Parse an ISO-8601 duration into minutes."""
    seconds = _parse_iso_duration_seconds(duration_str)
    return seconds / 60.0 if seconds is not None else None


def _parse_iso_duration_seconds(duration_str: str) -> Optional[int]:
    """Parse an ISO-8601 duration into whole seconds."""
    if not duration_str or not isinstance(duration_str, str):
        return None

    match = re.fullmatch(
        r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?",
        duration_str.strip(),
    )
    if not match or not any(match.groups()):
        return None
    days = int(match.group(1) or 0)
    hours = int(match.group(2) or 0)
    minutes = int(match.group(3) or 0)
    seconds = int(match.group(4) or 0)
    return (((days * 24 + hours) * 60 + minutes) * 60) + seconds


def _video_duration_minutes(item: Dict[str, Any]) -> Optional[float]:
    """Read duration from the available field and return it in minutes."""
    duration = item.get("duration")
    if isinstance(duration, str):
        parsed = _parse_iso_duration_minutes(duration)
        if parsed is not None:
            return parsed
    seconds = item.get("duration_seconds")
    if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and seconds >= 0:
        return float(seconds) / 60.0
    minutes = item.get("duration_minutes")
    if isinstance(minutes, (int, float)) and not isinstance(minutes, bool) and minutes >= 0:
        return float(minutes)
    return None


def _format_duration(seconds: Optional[int]) -> Optional[str]:
    """Format seconds as a readable minutes:seconds or hours:minutes:seconds value."""
    if seconds is None:
        return None
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds_part = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds_part:02d}"
    return f"{minutes}:{seconds_part:02d}"


def _video_result(item: Dict[str, Any], reason: Optional[str] = None) -> Dict[str, Any]:
    """Add canonical URLs and consistent duration fields to a video result."""
    result = dict(item)
    video_id = result.get("video_id")
    if isinstance(video_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        result["url"] = f"https://www.youtube.com/watch?v={video_id}"
    channel_id = result.get("channel_id")
    if isinstance(channel_id, str) and re.fullmatch(r"UC[A-Za-z0-9_-]{22}", channel_id):
        result["channel_url"] = f"https://www.youtube.com/channel/{channel_id}"

    raw_duration = result.get("duration")
    seconds_value = result.get("duration_seconds")
    if isinstance(seconds_value, (int, float)) and not isinstance(seconds_value, bool):
        seconds = max(0, int(seconds_value))
    elif isinstance(raw_duration, str):
        seconds = _parse_iso_duration_seconds(raw_duration)
    else:
        minutes_value = result.get("duration_minutes")
        seconds = (
            max(0, int(float(minutes_value) * 60))
            if isinstance(minutes_value, (int, float))
            and not isinstance(minutes_value, bool)
            and minutes_value >= 0
            else None
        )
    result["duration_seconds"] = seconds
    result["duration_minutes"] = round(seconds / 60.0, 2) if seconds is not None else None
    result["duration_formatted"] = _format_duration(seconds)
    if reason is not None:
        result["reason"] = reason
    return result


def _hydrate_video_results(
    provider: BaseYouTubeProvider,
    items: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Fill in missing public metadata without changing a candidate's ranking."""
    hydrated: List[Dict[str, Any]] = []
    for item in items:
        result = dict(item)
        video_id = result.get("video_id")
        if isinstance(video_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
            try:
                details = provider.get_video_metadata(video_id)
                if details.get("video_id") in (None, "", video_id):
                    for field in (
                        "duration",
                        "channel_id",
                        "channel_title",
                        "category_id",
                        "published_at",
                        "tags",
                    ):
                        if details.get(field) not in (None, ""):
                            result[field] = details[field]
            except YouTubeProviderError as exc:
                result["metadata_note"] = (
                    f"Additional metadata was unavailable ({exc.code}); the ranking is unchanged."
                )
        hydrated.append(_video_result(result))
    return hydrated


def _requester_from_context(context: Any) -> object:
    """Return the MCP session identity used to isolate private in-memory data."""
    session = getattr(context, "session", None)
    if session is None:
        return _LOCAL_REQUESTER
    # MCP SDK 2.x builds a new ServerSession per request; its connection is stable per client.
    connection = getattr(session, "_connection", None)
    return connection if connection is not None else session


def _text_result(payload: Dict[str, Any]) -> list[types.TextContent]:
    """Encode a dictionary as the text content returned by MCP tools."""
    return [types.TextContent(type="text", text=json.dumps(payload, indent=2))]


def _authorization_error_result(
    exc: YouTubeProviderError, write: bool = False
) -> list[types.TextContent]:
    """Return an actionable response when a user must re-authorize OAuth."""
    next_step = (
        "Run `python -m src.oauth_auth --authorize --write` locally, then confirm the same proposal again."
        if write
        else "Run `python -m src.oauth_auth --authorize` locally, then retry."
    )
    return _text_result(
        {
            "status": "authorization_required",
            "code": "AUTH_REQUIRED",
            "message": exc.message,
            "next_step": next_step,
        }
    )


def _provider_error_result(exc: YouTubeProviderError) -> list[types.TextContent]:
    """Return a structured response for a provider error."""
    return _text_result(
        {
            "status": "error",
            "code": exc.code,
            "message": exc.message,
        }
    )


def _requests_sent() -> Optional[int]:
    """Read the provider's YouTube request counter, if it has one."""
    count = getattr(_provider, "requests_sent", None)
    return count if isinstance(count, int) and not isinstance(count, bool) else None


def _refund_if_no_request_sent(
    operation: str, cost: int, before: Optional[int], search_calls: int = 0
) -> None:
    """Release a reservation when no YouTube request was made since `before`."""
    assert _quota_service is not None
    if before is not None and _requests_sent() == before:
        _quota_service.release_usage(operation, cost, search_calls=search_calls)


def _units_sent() -> Optional[int]:
    """Read the provider's YouTube quota-unit counter, if it has one."""
    count = getattr(_provider, "units_sent", None)
    return count if isinstance(count, int) and not isinstance(count, bool) else None


def _charge_library_overrun(
    operation: str, read_estimate: int, units_before: Optional[int]
) -> None:
    """Charge library-read units that exceeded the up-front estimate (never refunds)."""
    assert _quota_service is not None
    units_now = _units_sent()
    if units_before is None or units_now is None:
        return
    overrun = (units_now - units_before) - read_estimate
    # An overrun implies requests were sent, so a Step 2 refund cannot have happened.
    if overrun > 0:
        _quota_service.record_usage(
            f"{operation}:library_overrun", estimated_cost=0, actual_cost=overrun
        )


def _check_user_authorization(write: bool = False) -> None:
    """Require the configured provider to have the requested OAuth access."""
    assert _provider is not None
    try:
        _provider.check_authorization(write=write)
    except NotImplementedError:
        return


def _playlist_video_items(playlists: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Flatten videos from playlist records into one analysis collection."""
    return [
        video
        for playlist in playlists
        for video in playlist.get("videos", [])
        if isinstance(video, dict)
    ]
