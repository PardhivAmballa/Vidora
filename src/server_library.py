"""Authorized library analysis, recommendations, and privacy cleanup handlers."""

import re
import time
import uuid
from typing import Any, Dict, List

import mcp.types as types

from src import server_state as _state
from src.provider import YouTubeProviderError
from src.quota import QuotaExceededError, YOUTUBE_API_METHOD_COSTS
from src.analytics import analyze_user_engagement, build_user_interest_profile

# A search query mixing many unrelated interests can return nothing. Search the top 5
# interest keywords first, then fall back once to the top 2.
RECOMMENDATION_QUERY_SIZES = (5, 2)


def handle_tool(name: str, arguments: Dict[str, Any], requester: object) -> list[types.TextContent]:
    """Run a recommendation, library analysis, or privacy cleanup request."""
    # Read shared services at call time so tests and configure_services() can swap them.
    _provider = _state._provider
    _quota_service = _state._quota_service
    assert _provider is not None
    assert _quota_service is not None
    _pending_proposals = _state._pending_proposals
    _proposal_lock = _state._proposal_lock
    _library_snapshots = _state._library_snapshots
    LIBRARY_READ_ESTIMATE = _state.LIBRARY_READ_ESTIMATE
    SEARCH_COST_ESTIMATE = _state.SEARCH_COST_ESTIMATE
    _hydrate_video_results = _state._hydrate_video_results
    _text_result = _state._text_result
    _authorization_error_result = _state._authorization_error_result
    _check_user_authorization = _state._check_user_authorization
    _playlist_video_items = _state._playlist_video_items
    provider = _provider
    if name == "get_recommendations":
        # User library access always requires OAuth and never reads watch history.
        top_k = arguments.get("top_k", 5)
        if isinstance(top_k, bool) or not isinstance(top_k, int) or not 1 <= top_k <= 25:
            raise ValueError("Invalid parameter: top_k must be an integer between 1 and 25.")
        try:
            _check_user_authorization()
        except YouTubeProviderError as exc:
            if exc.code == "AUTH_REQUIRED":
                return _authorization_error_result(exc)
            raise ValueError(f"Provider error ({exc.code}): {exc.message}") from exc

        # Reserve quota for three library reads, one search, and hydrating the top results.
        # A fallback search, if needed, is reserved separately just before it is sent.
        estimate = (
            3 * LIBRARY_READ_ESTIMATE
            + SEARCH_COST_ESTIMATE
            + top_k * YOUTUBE_API_METHOD_COSTS["videos.list"]
        )
        requests_before = _state._requests_sent()
        try:
            _quota_service.reserve_usage("get_recommendations", estimate, search_calls=1)
        except QuotaExceededError as exc:
            raise ValueError(f"Quota check failed: {exc}") from exc

        collection_errors: Dict[str, Dict[str, str]] = {}

        def read_collection(label: str, operation: Any) -> Any:
            """Keep one inaccessible collection from hiding the other results."""
            try:
                return operation()
            except YouTubeProviderError as exc:
                if exc.code == "AUTH_REQUIRED":
                    raise
                if exc.code == "QUOTA_EXCEEDED":
                    raise ValueError(f"Quota check failed: {exc.message}") from exc
                collection_errors[label] = {"code": exc.code, "message": exc.message}
                return None

        units_before_reads = _state._units_sent()
        try:
            liked_videos = read_collection("liked_videos", _provider.get_user_liked_videos)
            subscriptions = read_collection("subscriptions", _provider.get_user_subscriptions)
            playlists = read_collection(
                "playlists",
                lambda: provider.get_user_playlists(include_videos=True),
            )
        except YouTubeProviderError as exc:
            if exc.code == "AUTH_REQUIRED":
                _state._refund_if_no_request_sent(
                    "get_recommendations", estimate, requests_before, search_calls=1
                )
                return _authorization_error_result(exc)
            raise ValueError(f"Provider error ({exc.code}): {exc.message}") from exc
        finally:
            # Library size is unknown up front; charge pages read beyond the estimate.
            _state._charge_library_overrun(
                "get_recommendations", 3 * LIBRARY_READ_ESTIMATE, units_before_reads
            )

        playlist_videos = _playlist_video_items(playlists) if playlists is not None else None
        profile = build_user_interest_profile(
            liked_videos,
            subscriptions,
            playlist_videos,
        )
        recommendations: List[Dict[str, Any]] = []
        keywords = profile["interest_keywords"]
        # With few keywords both sizes give the same query, so duplicates are dropped.
        queries = list(
            dict.fromkeys(
                " ".join(keywords[:size]) for size in RECOMMENDATION_QUERY_SIZES if keywords
            )
        )
        if not queries:
            # No search is sent, so return the reserved units and search.list call.
            _quota_service.release_usage("get_recommendations", SEARCH_COST_ESTIMATE, search_calls=1)
        for attempt, query in enumerate(queries):
            if attempt:
                try:
                    _quota_service.reserve_usage(
                        "get_recommendations", SEARCH_COST_ESTIMATE, search_calls=1
                    )
                except QuotaExceededError:
                    break  # keep the empty result; there is no budget for another search
            before_search = _state._requests_sent()
            try:
                candidates = _provider.search_candidate_videos(
                    query=query,
                    max_results=max(top_k * 4, 10),
                )
            except YouTubeProviderError as exc:
                if attempt:
                    _state._refund_if_no_request_sent(
                        "get_recommendations", SEARCH_COST_ESTIMATE, before_search, search_calls=1
                    )
                if exc.code == "AUTH_REQUIRED":
                    if not attempt:
                        _state._refund_if_no_request_sent(
                            "get_recommendations", estimate, requests_before, search_calls=1
                        )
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
            # Stop at the first query that finds something not already in the library.
            if recommendations:
                break
        recommendations = _hydrate_video_results(provider, recommendations)

        availability = {
            "liked_videos": (
                "unavailable" if liked_videos is None else "available" if liked_videos else "empty"
            ),
            "subscriptions": (
                "unavailable"
                if subscriptions is None
                else "available"
                if subscriptions
                else "empty"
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
                        else "YouTube search found no new videos for your main interests."
                        if not returned_count
                        else f"Returned {returned_count} ranked recommendations from authorized collections."
                    ),
                },
                "watch_history_used": False,
                "note": "Recommendations use liked videos, subscriptions, and playlists; watch history is not available or used.",
                "quota": _quota_service.get_status(),
            }
        )

    if name == "analyse_library":
        # Read only requested collections and report missing data explicitly.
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
        period_days = arguments.get("period_days", 30)
        if (
            isinstance(period_days, bool)
            or not isinstance(period_days, int)
            or not 1 <= period_days <= 365
        ):
            raise ValueError("Invalid parameter: period_days must be an integer between 1 and 365.")

        try:
            _check_user_authorization()
        except YouTubeProviderError as exc:
            if exc.code == "AUTH_REQUIRED":
                return _authorization_error_result(exc)
            raise ValueError(f"Provider error ({exc.code}): {exc.message}") from exc

        included_count = sum((include_liked, include_subscriptions, include_playlists))
        estimate = included_count * LIBRARY_READ_ESTIMATE
        requests_before = _state._requests_sent()
        try:
            if estimate:
                _quota_service.reserve_usage("analyse_library", estimate)
        except QuotaExceededError as exc:
            raise ValueError(f"Quota check failed: {exc}") from exc

        collection_errors: Dict[str, Dict[str, str]] = {}

        def read_library_collection(label: str, operation: Any, include: bool) -> Any:
            """Skip excluded collections and collect errors for inaccessible ones."""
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

        units_before_reads = _state._units_sent()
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
                _state._refund_if_no_request_sent("analyse_library", estimate, requests_before)
                return _authorization_error_result(exc)
            raise ValueError(f"Provider error ({exc.code}): {exc.message}") from exc
        finally:
            # Library size is unknown up front; charge pages read beyond the estimate.
            _state._charge_library_overrun("analyse_library", estimate, units_before_reads)

        playlist_videos = _playlist_video_items(playlists) if playlists is not None else None
        snapshot = {
            "snapshot_id": f"snapshot-{uuid.uuid4().hex[:12]}",
            "created_at": time.time(),
            "coverage_complete": all(
                values is not None for values in (liked_videos, subscriptions, playlist_videos)
            ),
            "collections": {
                "liked_videos": liked_videos,
                "subscriptions": subscriptions,
                "playlist_videos": playlist_videos,
            },
        }
        # Keep a bounded, per-session history for explicit period comparisons.
        with _proposal_lock:
            requester_entries = [
                entry for entry in _library_snapshots if entry.get("requester") is requester
            ]
            previous_snapshot = requester_entries[-1]["snapshot"] if requester_entries else None
            _library_snapshots.append({"requester": requester, "snapshot": snapshot})
            excess = len(requester_entries) + 1 - 20
            if excess > 0:
                expired_entry_ids = {id(entry) for entry in requester_entries[:excess]}
                _library_snapshots[:] = [
                    entry for entry in _library_snapshots if id(entry) not in expired_entry_ids
                ]
        analysis = analyze_user_engagement(
            liked_videos,
            subscriptions,
            playlist_videos,
            current_snapshot=snapshot if compare_to_previous else None,
            previous_snapshot=previous_snapshot if compare_to_previous else None,
            period_days=period_days,
        )
        for channel in analysis.get("top_channels", []):
            channel_id = channel.get("channel_id")
            if isinstance(channel_id, str) and re.fullmatch(r"UC[A-Za-z0-9_-]{22}", channel_id):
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
                    "period_comparison_status": analysis.get("period_comparison", {}).get("status"),
                    "date_period_comparison_status": analysis.get("date_period_comparison", {}).get(
                        "status"
                    ),
                    "message": (
                        "Library analysis completed with unavailable collection data."
                        if collection_errors
                        else "Library analysis completed from the requested collections."
                    ),
                },
                "quota": _quota_service.get_status(),
            }
        )

    if name == "delete_user_data":
        # Delete only this session's local state; library data is not cached here.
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
                entry for entry in _library_snapshots if entry.get("requester") is not requester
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
