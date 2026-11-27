"""
Core Model Context Protocol (MCP) Server implementation for Vidora.
Handles server lifecycle, tool routing, input validation, quota checks, and confirmation gates.
"""

import asyncio
import hashlib
import inspect
import json
import logging
import re
import sys
import threading
import time
import uuid
from typing import Any, Dict, List, Optional
from mcp.server.stdio import stdio_server
import mcp.types as types

try:
    from mcp.server.lowlevel import Server  # type: ignore
except ImportError:
    from mcp.server import Server  # type: ignore

from src.provider import BaseYouTubeProvider, YouTubeDataAPIV3Provider, YouTubeProviderError
from src.quota import (
    YOUTUBE_API_METHOD_COSTS,
    QuotaAndCacheService,
    QuotaExceededError,
)
from src.similarity import rank_by_metadata_similarity
from src.analytics import analyze_user_engagement, build_user_interest_profile

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger("vidora-mcp-server")

_provider: Optional[BaseYouTubeProvider] = None
_quota_service: Optional[QuotaAndCacheService] = None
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
    """Configure or override provider and quota/cache service instances (useful for testing)."""
    global _provider, _quota_service
    if provider is not None:
        _provider = provider
    elif _provider is None:
        _provider = YouTubeDataAPIV3Provider()

    if quota_service is not None:
        _quota_service = quota_service
    elif _quota_service is None:
        _quota_service = QuotaAndCacheService()


def _proposal_digest(proposal: Dict[str, Any]) -> str:
    canonical = json.dumps(proposal, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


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
    if seconds is None:
        return None
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds_part = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds_part:02d}"
    return f"{minutes}:{seconds_part:02d}"


def _video_result(item: Dict[str, Any], reason: Optional[str] = None) -> Dict[str, Any]:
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
    session = getattr(context, "session", None)
    return session if session is not None else _LOCAL_REQUESTER


def _text_result(payload: Dict[str, Any]) -> list[types.TextContent]:
    return [types.TextContent(type="text", text=json.dumps(payload, indent=2))]


def _authorization_error_result(exc: YouTubeProviderError) -> list[types.TextContent]:
    return _text_result(
        {
            "status": "authorization_required",
            "code": "AUTH_REQUIRED",
            "message": exc.message,
            "next_step": (
                "Run `python -m src.oauth_auth --authorize` locally, then retry."
            ),
        }
    )


def _provider_error_result(exc: YouTubeProviderError) -> list[types.TextContent]:
    return _text_result(
        {
            "status": "error",
            "code": exc.code,
            "message": exc.message,
        }
    )


def _check_user_authorization(write: bool = False) -> None:
    assert _provider is not None
    try:
        _provider.check_authorization(write=write)
    except NotImplementedError:
        return


def _playlist_video_items(playlists: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [
        video
        for playlist in playlists
        for video in playlist.get("videos", [])
        if isinstance(video, dict)
    ]


async def handle_list_tools(*_args: Any, **_kwargs: Any) -> list[types.Tool]:
    """Expose available Vidora tools to the connected MCP client."""
    return [
        types.Tool(
            name="get_similar_videos",
            description="Compute and return a ranked list of similar videos using metadata feature vectors.",
            input_schema={
                "type": "object",
                "properties": {
                    "video_id": {"type": "string", "description": "YouTube video ID or URL"},
                    "top_k": {"type": "integer", "description": "Maximum number of ranked similar videos"},
                },
                "required": ["video_id"],
            },
        ),
        types.Tool(
            name="get_similar_channels",
            description="Find channels similar by title and description metadata.",
            input_schema={
                "type": "object",
                "properties": {
                    "channel_id": {"type": "string", "description": "YouTube channel URL, @handle, or ID"},
                    "top_k": {"type": "integer", "description": "Maximum number of similar channels"},
                },
                "required": ["channel_id"],
            },
        ),
        types.Tool(
            name="get_recommendations",
            description="Recommend videos using authorized liked videos, subscriptions, and playlists; never watch history.",
            input_schema={
                "type": "object",
                "properties": {
                    "top_k": {"type": "integer", "description": "Maximum number of recommendations"},
                },
            },
        ),
        types.Tool(
            name="analyse_library",
            description="Summarize authorized YouTube collections and optionally compare saved Vidora snapshots.",
            input_schema={
                "type": "object",
                "properties": {
                    "include_liked": {"type": "boolean", "default": True},
                    "include_subscriptions": {"type": "boolean", "default": True},
                    "include_playlists": {"type": "boolean", "default": True},
                    "compare_to_previous": {"type": "boolean", "default": False},
                    "compare_periods": {"type": "boolean"},
                    "compare_snapshots": {"type": "boolean"},
                },
            },
        ),
        types.Tool(
            name="create_constrained_playlist",
            description="Build a playlist proposal or execute creation only after explicit user confirmation.",
            input_schema={
                "type": "object",
                "properties": {
                    "topic": {"type": "string", "description": "Subject or topic for the playlist"},
                    "total_duration_minutes": {"type": "integer", "description": "Maximum total duration budget"},
                    "max_video_length_minutes": {"type": "integer", "description": "Maximum length per video"},
                    "language": {"type": "string", "description": "Required confirmed video language"},
                    "confirmed": {"type": "boolean", "description": "Explicit user confirmation flag"},
                    "proposal_id": {"type": "string", "description": "Identifier of the reviewed proposal"},
                    "proposal": {"type": "object", "description": "Exact proposal payload being confirmed"},
                },
                "required": ["topic", "total_duration_minutes"],
            },
        ),
        types.Tool(
            name="delete_user_data",
            description="Delete this MCP session's Vidora snapshots and pending playlist proposals.",
            input_schema={"type": "object", "properties": {}},
        ),
    ]


async def handle_list_resources(*_args: Any, **_kwargs: Any) -> list[types.Resource]:
    """Expose read-only quota and pending-playlist-proposal resources."""
    return [
        types.Resource(
            uri="vidora://quota/status",
            name="Quota status",
            description="Current daily YouTube API quota accounting status.",
            mime_type="application/json",
        ),
        types.Resource(
            uri="vidora://playlist/proposal",
            name="Current playlist proposal",
            description="Current pending playlist proposal and confirmation status.",
            mime_type="application/json",
        ),
    ]


async def handle_read_resource(
    uri: Any,
    *_args: Any,
    **_kwargs: Any,
) -> list[types.TextResourceContents]:
    """Read quota status or the current proposal without changing server state."""
    resource_uri = getattr(uri, "uri", uri)
    requester = _kwargs.get("_requester", _LOCAL_REQUESTER)
    if not isinstance(resource_uri, str):
        raise ValueError("Resource URI must be a string.")
    configure_services()
    assert _quota_service is not None

    if resource_uri == "vidora://quota/status":
        payload = _quota_service.get_status()
    elif resource_uri == "vidora://playlist/proposal":
        now = time.time()
        with _proposal_lock:
            pending = max(
                (
                    (proposal_id, entry)
                    for proposal_id, entry in _pending_proposals.items()
                    if entry.get("requester") is requester
                ),
                key=lambda pair: pair[1]["created_at"],
                default=None,
            )
            if pending is None:
                payload = {"status": "none", "proposal_id": None, "proposal": None}
            else:
                proposal_id, entry = pending
                expired = now >= entry["expires_at"]
                payload = {
                    "status": "expired" if expired else "awaiting_confirmation",
                    "proposal_id": proposal_id,
                    "created_at": entry["created_at"],
                    "expires_at": entry["expires_at"],
                    "proposal": entry["proposal"],
                }
    else:
        raise ValueError(f"Unknown resource URI: {resource_uri}")
    return [
        types.TextResourceContents(
            uri=resource_uri,
            mime_type="application/json",
            text=json.dumps(payload, indent=2),
        )
    ]


async def handle_call_tool(
    name: str,
    arguments: Optional[Dict[str, Any]] = None,
    *_args: Any,
    **_kwargs: Any,
) -> list[types.TextContent]:
    """Handle tool execution requests with input validation, quota checks, and confirmation gates."""
    logger.info("Received tool execution request: %s", name)
    configure_services()

    if not isinstance(arguments, dict):
        raise ValueError("Invalid arguments: Tool arguments must be an object.")

    assert _provider is not None
    assert _quota_service is not None
    provider = _provider
    requester = _kwargs.get("_requester", _LOCAL_REQUESTER)

    if name == "get_similar_videos":
        raw_video_id = arguments.get("video_id")
        if not isinstance(raw_video_id, str) or not raw_video_id.strip():
            raise ValueError("Missing or invalid required parameter: video_id")

        top_k = arguments.get("top_k", 5)
        if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1 or top_k > 25:
            raise ValueError("Invalid parameter: top_k must be an integer between 1 and 25.")

        video_id = _provider.extract_video_id(raw_video_id)
        cache_key = f"similar:{video_id}:{top_k}"
        cached = _quota_service.get_cached_entry(cache_key)
        if cached is not None:
            return [types.TextContent(type="text", text=cached)]

        estimate = (
            YOUTUBE_API_METHOD_COSTS["videos.list"]
            + SEARCH_COST_ESTIMATE
            + top_k * YOUTUBE_API_METHOD_COSTS["videos.list"]
        )
        try:
            _quota_service.reserve_usage("get_similar_videos", estimate)
            source_meta = _provider.get_video_metadata(video_id)
            search_query = source_meta.get("title") or video_id
            candidates = _provider.search_candidate_videos(
                query=search_query,
                max_results=max(top_k * 2, 10),
            )
        except QuotaExceededError as exc:
            raise ValueError(f"Quota check failed: {exc}") from exc
        except YouTubeProviderError as exc:
            raise ValueError(f"Provider error ({exc.code}): {exc.message}") from exc

        filtered_candidates = [c for c in candidates if c.get("video_id") != video_id]
        ranked = _hydrate_video_results(
            provider,
            rank_by_metadata_similarity(source_meta, filtered_candidates, top_k=top_k)
        )
        for item in ranked:
            score = float(item.get("similarity_score", 0.0))
            item["reason"] = (
                f"Ranked by TF-IDF metadata cosine similarity to the source video (score {score:.3f})."
            )
        source_video = _video_result(source_meta)
        payload = json.dumps(
            {
                "source_video_id": video_id,
                "source_video_url": source_video.get("url"),
                "source_video": source_video,
                "similar_videos": ranked,
                "summary": {
                    "returned_count": len(ranked),
                    "top_k": top_k,
                },
                "quota": _quota_service.get_status(),
            },
            indent=2,
        )
        _quota_service.set_cached_entry(cache_key, payload, ttl_seconds=900)
        return [types.TextContent(type="text", text=payload)]

    if name == "get_similar_channels":
        raw_channel_id = arguments.get("channel_id")
        if not isinstance(raw_channel_id, str) or not raw_channel_id.strip():
            return _provider_error_result(
                YouTubeProviderError(
                    "INVALID_CHANNEL_ID",
                    "Channel identifier must be a non-empty string.",
                )
            )
        top_k = arguments.get("top_k", 5)
        if isinstance(top_k, bool) or not isinstance(top_k, int) or not 1 <= top_k <= 25:
            raise ValueError("Invalid parameter: top_k must be an integer between 1 and 25.")
        try:
            channel_kind = _provider.validate_channel_identifier(raw_channel_id)
        except YouTubeProviderError as exc:
            return _provider_error_result(exc)

        cache_token = hashlib.sha256(
            raw_channel_id.strip().casefold().encode("utf-8")
        ).hexdigest()[:16]
        cache_key = f"similar_channels:{cache_token}:{top_k}"
        cached = _quota_service.get_cached_entry(cache_key)
        if cached is not None:
            return [types.TextContent(type="text", text=cached)]
        resolution_cost = (
            SEARCH_COST_ESTIMATE
            if channel_kind == "alias"
            else YOUTUBE_API_METHOD_COSTS["channels.list"]
        )
        estimate = (
            SEARCH_COST_ESTIMATE
            + resolution_cost
            + 2 * YOUTUBE_API_METHOD_COSTS["channels.list"]
        )
        try:
            _quota_service.reserve_usage("get_similar_channels", estimate)
            source_channel = _provider.resolve_channel_identifier(raw_channel_id)
            channel_id = source_channel["channel_id"]
            query = " ".join(
                field for field in (source_channel.get("title"), source_channel.get("description")) if field
            ) or channel_id
            candidates = _provider.search_candidate_channels(
                query=query,
                max_results=max(top_k * 2, 10),
            )
        except QuotaExceededError as exc:
            return _text_result(
                {
                    "status": "quota_exceeded",
                    "code": "QUOTA_EXCEEDED",
                    "message": str(exc),
                }
            )
        except YouTubeProviderError as exc:
            return _provider_error_result(exc)

        filtered = [
            item for item in candidates
            if item.get("channel_id") != channel_id
        ]
        ranked = rank_by_metadata_similarity(
            source_channel,
            filtered,
            top_k=top_k,
        )
        similar_channels = []
        for item in ranked:
            similar_channels.append(
                {
                    "channel_id": item.get("channel_id", ""),
                    "url": item.get("url") or (
                        f"https://www.youtube.com/channel/{item.get('channel_id')}"
                        if item.get("channel_id") else ""
                    ),
                    "title": item.get("title", ""),
                    "similarity_score": item.get("similarity_score", 0.0),
                    "rank": item.get("rank"),
                    "reason": (
                        "Cosine similarity over channel title and description metadata "
                        f"(score {float(item.get('similarity_score', 0.0)):.3f})."
                    ),
                }
            )
        source_url = source_channel.get("url") or (
            f"https://www.youtube.com/channel/{channel_id}"
        )
        payload = json.dumps(
            {
                "source_channel_id": channel_id,
                "source_channel_url": source_url,
                "source_channel_title": source_channel.get("title", ""),
                "similar_channels": similar_channels,
                "summary": {
                    "returned_count": len(similar_channels),
                    "top_k": top_k,
                },
                "quota": _quota_service.get_status(),
            },
            indent=2,
        )
        _quota_service.set_cached_entry(cache_key, payload, ttl_seconds=900)
        return [types.TextContent(type="text", text=payload)]

    if name == "get_recommendations":
        top_k = arguments.get("top_k", 5)
        if isinstance(top_k, bool) or not isinstance(top_k, int) or not 1 <= top_k <= 25:
            raise ValueError("Invalid parameter: top_k must be an integer between 1 and 25.")
        try:
            _check_user_authorization()
        except YouTubeProviderError as exc:
            if exc.code == "AUTH_REQUIRED":
                return _authorization_error_result(exc)
            raise ValueError(f"Provider error ({exc.code}): {exc.message}") from exc

        estimate = (
            3 * LIBRARY_READ_ESTIMATE
            + SEARCH_COST_ESTIMATE
            + top_k * YOUTUBE_API_METHOD_COSTS["videos.list"]
        )
        try:
            _quota_service.reserve_usage("get_recommendations", estimate)
        except QuotaExceededError as exc:
            raise ValueError(f"Quota check failed: {exc}") from exc

        collection_errors: Dict[str, Dict[str, str]] = {}

        def read_collection(label: str, operation: Any) -> Any:
            try:
                return operation()
            except YouTubeProviderError as exc:
                if exc.code == "AUTH_REQUIRED":
                    raise
                if exc.code == "QUOTA_EXCEEDED":
                    raise ValueError(f"Quota check failed: {exc.message}") from exc
                collection_errors[label] = {"code": exc.code, "message": exc.message}
                return None

        try:
            liked_videos = read_collection("liked_videos", _provider.get_user_liked_videos)
            subscriptions = read_collection("subscriptions", _provider.get_user_subscriptions)
            playlists = read_collection(
                "playlists",
                lambda: provider.get_user_playlists(include_videos=True),
            )
        except YouTubeProviderError as exc:
            if exc.code == "AUTH_REQUIRED":
                return _authorization_error_result(exc)
            raise ValueError(f"Provider error ({exc.code}): {exc.message}") from exc

        playlist_videos = (
            _playlist_video_items(playlists) if playlists is not None else None
        )
        profile = build_user_interest_profile(
            liked_videos,
            subscriptions,
            playlist_videos,
        )
        recommendations: List[Dict[str, Any]] = []
        query_terms = profile["interest_keywords"][:10]
        if query_terms:
            try:
                candidates = _provider.search_candidate_videos(
                    query=" ".join(query_terms),
                    max_results=max(top_k * 4, 10),
                )
            except YouTubeProviderError as exc:
                if exc.code == "AUTH_REQUIRED":
                    return _authorization_error_result(exc)
                if exc.code == "QUOTA_EXCEEDED":
                    raise ValueError(f"Quota check failed: {exc.message}") from exc
                return _text_result(
                    {
                        "status": "error",
                        "code": exc.code,
                        "message": exc.message,
                        "recommendations": [],
                    }
                )
            recommendations = build_user_interest_profile(
                liked_videos,
                subscriptions,
                playlist_videos,
                candidate_videos=candidates,
                top_k=top_k,
            )["recommendations"]
            recommendations = _hydrate_video_results(provider, recommendations)

        availability = {
            "liked_videos": (
                "unavailable" if liked_videos is None else "available" if liked_videos else "empty"
            ),
            "subscriptions": (
                "unavailable" if subscriptions is None else "available" if subscriptions else "empty"
            ),
            "playlist_videos": (
                "unavailable"
                if playlist_videos is None
                else "available"
                if playlist_videos
                else "empty"
            ),
        }
        returned_count = len(recommendations)
        used_collections = [
            collection_name
            for collection_name, state in availability.items()
            if state == "available"
        ]
        return _text_result(
            {
                "status": "partial_data" if collection_errors else "completed",
                "recommendations": recommendations,
                "collection_availability": availability,
                "collection_errors": collection_errors,
                "summary": {
                    "returned_count": returned_count,
                    "top_k": top_k,
                    "collections_used": used_collections,
                    "message": (
                        "No accessible library collection data was available for recommendations."
                        if not used_collections
                        else f"Returned {returned_count} ranked recommendations from authorized collections."
                    ),
                },
                "watch_history_used": False,
                "note": "Recommendations use liked videos, subscriptions, and playlists; watch history is not available or used.",
                "quota": _quota_service.get_status(),
            }
        )

    if name == "analyse_library":
        include_liked = arguments.get("include_liked", True)
        include_subscriptions = arguments.get("include_subscriptions", True)
        include_playlists = arguments.get("include_playlists", True)
        compare_to_previous = arguments.get("compare_to_previous", False)
        if "compare_periods" in arguments:
            compare_to_previous = arguments["compare_periods"]
        if "compare_snapshots" in arguments:
            compare_to_previous = arguments["compare_snapshots"]
        for key, value in (
            ("include_liked", include_liked),
            ("include_subscriptions", include_subscriptions),
            ("include_playlists", include_playlists),
            ("compare_to_previous", compare_to_previous),
        ):
            if not isinstance(value, bool):
                raise ValueError(f"Invalid parameter: {key} must be a boolean.")

        try:
            _check_user_authorization()
        except YouTubeProviderError as exc:
            if exc.code == "AUTH_REQUIRED":
                return _authorization_error_result(exc)
            raise ValueError(f"Provider error ({exc.code}): {exc.message}") from exc

        included_count = sum((include_liked, include_subscriptions, include_playlists))
        estimate = included_count * LIBRARY_READ_ESTIMATE
        try:
            if estimate:
                _quota_service.reserve_usage("analyse_library", estimate)
        except QuotaExceededError as exc:
            raise ValueError(f"Quota check failed: {exc}") from exc

        collection_errors: Dict[str, Dict[str, str]] = {}

        def read_library_collection(label: str, operation: Any, include: bool) -> Any:
            if not include:
                return None
            try:
                return operation()
            except YouTubeProviderError as exc:
                if exc.code == "AUTH_REQUIRED":
                    raise
                if exc.code == "QUOTA_EXCEEDED":
                    raise ValueError(f"Quota check failed: {exc.message}") from exc
                collection_errors[label] = {"code": exc.code, "message": exc.message}
                return None

        try:
            liked_videos = read_library_collection(
                "liked_videos", _provider.get_user_liked_videos, include_liked
            )
            subscriptions = read_library_collection(
                "subscriptions", _provider.get_user_subscriptions, include_subscriptions
            )
            playlists = read_library_collection(
                "playlists",
                lambda: provider.get_user_playlists(include_videos=True),
                include_playlists,
            )
        except YouTubeProviderError as exc:
            if exc.code == "AUTH_REQUIRED":
                return _authorization_error_result(exc)
            raise ValueError(f"Provider error ({exc.code}): {exc.message}") from exc

        playlist_videos = (
            _playlist_video_items(playlists) if playlists is not None else None
        )
        snapshot = {
            "snapshot_id": f"snapshot-{uuid.uuid4().hex[:12]}",
            "created_at": time.time(),
            "coverage_complete": all(
                values is not None
                for values in (liked_videos, subscriptions, playlist_videos)
            ),
            "collections": {
                "liked_videos": liked_videos,
                "subscriptions": subscriptions,
                "playlist_videos": playlist_videos,
            },
        }
        with _proposal_lock:
            requester_entries = [
                entry
                for entry in _library_snapshots
                if entry.get("requester") is requester
            ]
            previous_snapshot = (
                requester_entries[-1]["snapshot"] if requester_entries else None
            )
            _library_snapshots.append({"requester": requester, "snapshot": snapshot})
            excess = len(requester_entries) + 1 - 20
            if excess > 0:
                expired_entry_ids = {
                    id(entry) for entry in requester_entries[:excess]
                }
                _library_snapshots[:] = [
                    entry
                    for entry in _library_snapshots
                    if id(entry) not in expired_entry_ids
                ]
        analysis = analyze_user_engagement(
            liked_videos,
            subscriptions,
            playlist_videos,
            current_snapshot=snapshot if compare_to_previous else None,
            previous_snapshot=previous_snapshot if compare_to_previous else None,
        )
        for channel in analysis.get("top_channels", []):
            channel_id = channel.get("channel_id")
            if isinstance(channel_id, str) and re.fullmatch(
                r"UC[A-Za-z0-9_-]{22}", channel_id
            ):
                channel["url"] = f"https://www.youtube.com/channel/{channel_id}"
        if not compare_to_previous:
            analysis["period_comparison"] = {
                "status": "not_requested",
                "message": "Snapshot comparison was not requested.",
            }
        collection_availability = {
            "liked_videos": (
                "not_requested"
                if not include_liked
                else "unavailable"
                if liked_videos is None
                else "empty"
                if not liked_videos
                else "available"
            ),
            "subscriptions": (
                "not_requested"
                if not include_subscriptions
                else "unavailable"
                if subscriptions is None
                else "empty"
                if not subscriptions
                else "available"
            ),
            "playlist_videos": (
                "not_requested"
                if not include_playlists
                else "unavailable"
                if playlist_videos is None
                else "empty"
                if not playlist_videos
                else "available"
            ),
        }
        return _text_result(
            {
                "status": "partial_data" if collection_errors else "completed",
                "snapshot_id": snapshot["snapshot_id"],
                "collection_availability": collection_availability,
                "collection_errors": collection_errors,
                "analysis": analysis,
                "summary": {
                    "item_count": analysis.get("item_count", 0),
                    "period_comparison_status": analysis.get(
                        "period_comparison", {}
                    ).get("status"),
                    "message": (
                        "Library analysis completed with unavailable collection data."
                        if collection_errors
                        else "Library analysis completed from the requested collections."
                    ),
                },
                "quota": _quota_service.get_status(),
            }
        )

    if name == "create_constrained_playlist":
        topic = arguments.get("topic")
        if not isinstance(topic, str) or not topic.strip():
            raise ValueError("Missing or invalid required parameter: topic")

        total_duration = arguments.get("total_duration_minutes")
        if isinstance(total_duration, bool) or not isinstance(total_duration, int) or total_duration <= 0:
            raise ValueError("Invalid parameter: total_duration_minutes must be a positive integer.")

        max_video_len = arguments.get("max_video_length_minutes")
        if max_video_len is not None and (
            isinstance(max_video_len, bool)
            or not isinstance(max_video_len, int)
            or max_video_len <= 0
        ):
            raise ValueError("Invalid parameter: max_video_length_minutes must be a positive integer.")
        language = arguments.get("language")
        if language is not None and (
            not isinstance(language, str) or not language.strip()
        ):
            raise ValueError("Invalid parameter: language must be a non-empty string.")
        if "confirmed" in arguments and not isinstance(arguments["confirmed"], bool):
            raise ValueError("Invalid parameter: confirmed must be a boolean.")

        confirmed = arguments.get("confirmed") is True
        proposal_id = arguments.get("proposal_id")
        supplied_proposal = arguments.get("proposal")

        if confirmed:
            if not isinstance(proposal_id, str) or not isinstance(supplied_proposal, dict):
                raise ValueError(
                    "Confirmation rejected: proposal_id and the exact proposal object are required."
                )
            now = time.time()
            with _proposal_lock:
                entry = _pending_proposals.get(proposal_id)
                if entry is None or entry.get("requester") is not requester:
                    raise ValueError("Confirmation rejected: missing or unrecognized proposal_id.")
                if now >= entry["expires_at"]:
                    del _pending_proposals[proposal_id]
                    raise ValueError("Confirmation rejected: proposal has expired; create a new proposal.")
                if entry.get("consuming"):
                    raise ValueError("Confirmation rejected: proposal confirmation is already being processed.")
                expected_digest = entry["digest"]
                actual_digest = _proposal_digest(supplied_proposal)
                if actual_digest != expected_digest:
                    raise ValueError(
                        "Confirmation rejected: proposal was modified after review; generate a new proposal."
                    )
                if (
                    supplied_proposal.get("topic") != topic.strip()
                    or supplied_proposal.get("total_duration_minutes") != total_duration
                    or (
                        max_video_len is not None
                        and supplied_proposal.get("max_video_length_minutes") != max_video_len
                    )
                    or (
                        language is not None
                        and supplied_proposal.get("language") != language.strip()
                    )
                ):
                    raise ValueError(
                        "Confirmation rejected: request constraints do not match the reviewed proposal."
                    )
                entry["consuming"] = True

            try:
                _check_user_authorization(write=True)
                raw_selected = supplied_proposal.get("selected_videos")
                if not isinstance(raw_selected, list):
                    raise ValueError("Confirmation rejected: proposal has no selected video list.")
                selected_videos: List[Dict[str, Any]] = []
                video_ids: List[str] = []
                for item in raw_selected:
                    if not isinstance(item, dict):
                        raise ValueError(
                            "Confirmation rejected: proposal contains invalid video entries."
                        )
                    selected_video: Dict[str, Any] = {}
                    for key, value in item.items():
                        if not isinstance(key, str):
                            raise ValueError(
                                "Confirmation rejected: proposal contains invalid video entries."
                            )
                        selected_video[key] = value
                    video_id = selected_video.get("video_id")
                    if not isinstance(video_id, str) or not re.fullmatch(
                        r"[A-Za-z0-9_-]{11}", video_id
                    ):
                        raise ValueError(
                            "Confirmation rejected: proposal contains invalid video entries."
                        )
                    selected_videos.append(selected_video)
                    video_ids.append(video_id)
                estimated_write_cost = (
                    PLAYLIST_WRITE_COST_ESTIMATE
                    + len(selected_videos)
                    * (
                        2 * YOUTUBE_API_METHOD_COSTS["playlistItems.insert"]
                        + 2 * YOUTUBE_API_METHOD_COSTS["playlistItems.list"]
                    )
                )
                _quota_service.reserve_usage(
                    "create_playlist_and_add_videos",
                    estimated_write_cost,
                )
            except QuotaExceededError as exc:
                with _proposal_lock:
                    if proposal_id in _pending_proposals:
                        _pending_proposals[proposal_id]["consuming"] = False
                raise ValueError(f"Quota check failed: {exc}") from exc
            except YouTubeProviderError as exc:
                with _proposal_lock:
                    if proposal_id in _pending_proposals:
                        _pending_proposals[proposal_id]["consuming"] = False
                if exc.code == "AUTH_REQUIRED":
                    return _authorization_error_result(exc)
                return _provider_error_result(exc)

            with _proposal_lock:
                _pending_proposals.pop(proposal_id, None)
            try:
                result = _provider.create_playlist_and_add_videos(
                    title=topic.strip(),
                    selected_videos=selected_videos,
                )
            except YouTubeProviderError as exc:
                if exc.code == "AUTH_REQUIRED":
                    return _authorization_error_result(exc)
                if exc.code == "CHANNEL_REQUIRED":
                    status = "channel_required"
                elif exc.code == "QUOTA_EXCEEDED":
                    status = "quota_exceeded"
                else:
                    status = "uncertain" if exc.code in {"TIMEOUT", "YOUTUBE_API_ERROR"} else "error"
                return _text_result(
                    {
                        "status": status,
                        "code": exc.code,
                        "message": exc.message,
                        "playlist_id": None,
                        "playlist_url": None,
                        "summary": {
                            "message": exc.message,
                            "added_count": 0,
                            "failed_count": len(video_ids),
                        },
                        "added_count": 0,
                        "failed_count": len(video_ids),
                    }
                )

            status = result.get("status")
            if status not in {"completed", "partially_completed", "uncertain"}:
                status = "uncertain"
            playlist_id = result.get("playlist_id")
            added_video_ids = result.get("added_video_ids") or []
            failed_videos = result.get("failed_videos") or []
            return _text_result(
                {
                    "status": status,
                    "proposal_id": proposal_id,
                    "playlist_id": playlist_id,
                    "playlist_url": (
                        f"https://www.youtube.com/playlist?list={playlist_id}"
                        if playlist_id else None
                    ),
                    "added_video_ids": added_video_ids,
                    "failed_videos": failed_videos,
                    "added_count": result.get("added_count", len(added_video_ids)),
                    "failed_count": result.get("failed_count", len(failed_videos)),
                    "item_count": len(video_ids),
                    "summary": {
                        "message": {
                            "completed": "Playlist created and all selected videos were confirmed.",
                            "partially_completed": "Playlist created with some videos not added.",
                            "uncertain": "Playlist write outcome is uncertain; check the playlist before retrying.",
                        }[status],
                        "added_count": result.get("added_count", len(added_video_ids)),
                        "failed_count": result.get("failed_count", len(failed_videos)),
                    },
                }
            )

        if not confirmed:
            try:
                _quota_service.reserve_usage(
                    "propose_playlist",
                    SEARCH_COST_ESTIMATE,
                )
                candidates = _provider.search_candidate_videos(query=topic.strip(), max_results=10)
            except QuotaExceededError as exc:
                raise ValueError(f"Quota check failed: {exc}") from exc
            except YouTubeProviderError as exc:
                raise ValueError(f"Provider error ({exc.code}): {exc.message}") from exc

            selected: List[Dict[str, Any]] = []
            used_minutes = 0.0
            unmet_notes: List[str] = []
            seen_video_ids: set[str] = set()

            for item in candidates:
                candidate = dict(item)
                video_id = candidate.get("video_id")
                if not isinstance(video_id, str) or not video_id:
                    unmet_notes.append("Excluded a candidate with no video ID.")
                    continue
                if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
                    unmet_notes.append(
                        "Excluded a candidate with an invalid YouTube video ID."
                    )
                    continue
                if video_id in seen_video_ids:
                    unmet_notes.append(f"Excluded duplicate candidate {video_id}.")
                    continue
                seen_video_ids.add(video_id)

                needs_hydration = (
                    _video_duration_minutes(candidate) is None
                    or (
                        language is not None
                        and not (
                            candidate.get("default_language")
                            or candidate.get("default_audio_language")
                            or candidate.get("defaultLanguage")
                            or candidate.get("defaultAudioLanguage")
                        )
                    )
                )
                if needs_hydration:
                    try:
                        _quota_service.reserve_usage(
                            "hydrate_playlist_candidate",
                            YOUTUBE_API_METHOD_COSTS["videos.list"],
                        )
                        details = _provider.get_video_metadata(video_id)
                        if details.get("video_id") and details["video_id"] != video_id:
                            unmet_notes.append(
                                f"Excluded {video_id} because hydrated metadata did not match its ID."
                            )
                            continue
                        for key, value in details.items():
                            if value not in (None, ""):
                                candidate[key] = value
                    except QuotaExceededError:
                        unmet_notes.append(
                            f"Excluded {video_id} because quota was insufficient to verify its constraints."
                        )
                        continue
                    except YouTubeProviderError as exc:
                        unmet_notes.append(
                            f"Excluded {video_id} because metadata could not be verified ({exc.code})."
                        )
                        continue

                dur_mins = _video_duration_minutes(candidate)
                if dur_mins is None:
                    unmet_notes.append(
                        f"Excluded {video_id} because its duration could not be confirmed."
                    )
                    continue
                dur_seconds = int(round(dur_mins * 60))
                topic_requests_shorts = "#shorts" in topic.lower() or "shorts" in topic.lower().split()
                if not topic_requests_shorts:
                    title_lower = str(candidate.get("title") or "").lower()
                    desc_lower = str(candidate.get("description") or "").lower()
                    tags_lower = [
                        str(tag).strip().lower()
                        for tag in (candidate.get("tags") or [])
                        if isinstance(tag, str)
                    ]
                    is_short = (
                        dur_seconds < 120
                        or "#shorts" in title_lower
                        or "#shorts" in desc_lower
                        or any(tag in {"shorts", "#shorts"} for tag in tags_lower)
                    )
                    if is_short:
                        unmet_notes.append(
                            f"Excluded {video_id} because YouTube Shorts and clips under 120 seconds are filtered out."
                        )
                        continue
                if max_video_len is not None and dur_mins > max_video_len:
                    unmet_notes.append(
                        f"Excluded {video_id} due to max_video_length_minutes={max_video_len}."
                    )
                    continue
                if language is not None:
                    requested_language = language.strip().casefold()
                    observed_languages = [
                        str(candidate.get(field) or "").casefold()
                        for field in (
                            "default_language",
                            "default_audio_language",
                            "defaultLanguage",
                            "defaultAudioLanguage",
                        )
                    ]
                    confirmed_language = any(
                        observed == requested_language
                        or (
                            "-" not in requested_language
                            and observed.startswith(requested_language + "-")
                        )
                        for observed in observed_languages
                        if observed
                    )
                    if not confirmed_language:
                        unmet_notes.append(
                            f"Excluded {video_id} because language '{language}' could not be confirmed."
                        )
                        continue
                if used_minutes + dur_mins > total_duration:
                    unmet_notes.append(
                        f"Excluded {video_id} because it exceeds the remaining total_duration_minutes budget."
                    )
                    continue
                candidate["duration_minutes"] = round(dur_mins, 2)
                candidate["duration_seconds"] = int(round(dur_mins * 60))
                candidate["duration_formatted"] = _format_duration(
                    candidate["duration_seconds"]
                )
                candidate["rank"] = len(selected) + 1
                candidate["selection_reason"] = (
                    "Matched the requested topic and passed the confirmed duration and language constraints."
                )
                candidate.setdefault("url", f"https://www.youtube.com/watch?v={video_id}")
                selected.append(candidate)
                used_minutes += dur_mins

            proposal_obj = {
                "topic": topic.strip(),
                "total_duration_minutes": total_duration,
                "max_video_length_minutes": max_video_len,
                "language": language.strip() if language is not None else None,
                "selected_videos": selected,
                "selected_duration_minutes": round(used_minutes, 2),
                "selected_duration_seconds": int(round(used_minutes * 60)),
                "constraint_notes": unmet_notes,
            }
            digest = _proposal_digest(proposal_obj)
            new_proposal_id = f"prop-{digest[:12]}-{uuid.uuid4().hex[:8]}"
            created_at = time.time()
            with _proposal_lock:
                expired_ids = [
                    proposal_id
                    for proposal_id, entry in _pending_proposals.items()
                    if created_at >= entry["expires_at"]
                ]
                for expired_id in expired_ids:
                    del _pending_proposals[expired_id]
                _pending_proposals[new_proposal_id] = {
                    "digest": digest,
                    "created_at": created_at,
                    "expires_at": created_at + PROPOSAL_TTL_SECONDS,
                    "proposal": proposal_obj,
                    "requester": requester,
                    "consuming": False,
                }

            response_payload = {
                "status": "awaiting_confirmation",
                "proposal_id": new_proposal_id,
                "created_at": created_at,
                "expires_at": created_at + PROPOSAL_TTL_SECONDS,
                "proposal": proposal_obj,
                "summary": {
                    "selected_count": len(selected),
                    "selected_duration_minutes": round(used_minutes, 2),
                    "constraint_note_count": len(unmet_notes),
                },
            }
            return [types.TextContent(type="text", text=json.dumps(response_payload, indent=2))]

    if name == "delete_user_data":
        with _proposal_lock:
            proposal_ids = [
                proposal_id
                for proposal_id, entry in _pending_proposals.items()
                if entry.get("requester") is requester
            ]
            for proposal_id in proposal_ids:
                del _pending_proposals[proposal_id]
            previous_snapshot_count = len(_library_snapshots)
            _library_snapshots[:] = [
                entry
                for entry in _library_snapshots
                if entry.get("requester") is not requester
            ]
            deleted_snapshots = previous_snapshot_count - len(_library_snapshots)
        return _text_result(
            {
                "status": "deleted",
                "deleted_snapshots": deleted_snapshots,
                "deleted_pending_proposals": len(proposal_ids),
                "deleted_user_cache_entries": 0,
                "cache_note": (
                    "User library data is not stored in the shared public metadata cache."
                ),
                "summary": (
                    "This session's Vidora snapshots and pending playlist proposals were deleted."
                ),
            }
        )

    raise ValueError(f"Unknown tool requested: {name}")


async def _sdk_list_tools(*args: Any, **kwargs: Any) -> Any:
    tools = await handle_list_tools(*args, **kwargs)
    return types.ListToolsResult(tools=tools)


async def _sdk_call_tool(*args: Any, **kwargs: Any) -> Any:
    context = args[0] if args else kwargs.get("context")
    if len(args) >= 2:
        params = args[1]
    else:
        params = kwargs.get("params")
    tool_name = getattr(params, "name", None)
    tool_arguments = getattr(params, "arguments", None)
    if tool_name is None and isinstance(params, dict):
        tool_name = params.get("name")
        tool_arguments = params.get("arguments")
    if not isinstance(tool_name, str):
        raise ValueError("MCP call_tool request is missing a tool name.")
    content = await handle_call_tool(
        tool_name,
        tool_arguments or {},
        _requester=_requester_from_context(context),
    )
    content_blocks: list[types.ContentBlock] = []
    content_blocks.extend(content)
    return types.CallToolResult(content=content_blocks)


async def _sdk_list_resources(*args: Any, **kwargs: Any) -> Any:
    resources = await handle_list_resources(*args, **kwargs)
    return types.ListResourcesResult(resources=resources)


async def _sdk_read_resource(*args: Any, **kwargs: Any) -> Any:
    context = args[0] if args else kwargs.get("context")
    params = args[1] if len(args) >= 2 else kwargs.get("params")
    uri = getattr(params, "uri", params)
    if isinstance(params, dict):
        uri = params.get("uri", uri)
    contents = await handle_read_resource(
        uri,
        _requester=_requester_from_context(context),
    )
    resource_contents: list[
        types.TextResourceContents | types.BlobResourceContents
    ] = []
    resource_contents.extend(contents)
    return types.ReadResourceResult(contents=resource_contents)


def build_server() -> Server:
    """Create and configure the MCP Server instance across SDK v1/v2 APIs."""
    try:
        constructor_parameters = inspect.signature(Server).parameters
    except (TypeError, ValueError):
        constructor_parameters = {}
    if "on_list_tools" in constructor_parameters:
        try:
            return Server(
                "vidora-youtube-intelligence",
                on_list_tools=_sdk_list_tools,
                on_call_tool=_sdk_call_tool,
                on_list_resources=_sdk_list_resources,
                on_read_resource=_sdk_read_resource,
            )
        except TypeError:
            pass

    server_instance = Server("vidora-youtube-intelligence")
    registrations = (
        ("list_tools", handle_list_tools),
        ("call_tool", handle_call_tool),
        ("list_resources", handle_list_resources),
        ("read_resource", handle_read_resource),
    )
    for method_name, handler in registrations:
        register = getattr(server_instance, method_name, None)
        if callable(register):
            decorator = register()
            if callable(decorator):
                decorator(handler)
    return server_instance


app = build_server()


async def main() -> None:
    """Run the MCP server using standard input/output transport."""
    configure_services()
    logger.info("Starting Vidora MCP Server via stdio transport...")
    server_instance = build_server()
    async with stdio_server() as (read_stream, write_stream):
        await server_instance.run(
            read_stream,
            write_stream,
            server_instance.create_initialization_options(),
        )


if __name__ == "__main__":
    asyncio.run(main())
