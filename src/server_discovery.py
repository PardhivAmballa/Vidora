"""Read-only video and channel discovery tool handlers."""

import hashlib
import json
from typing import Any, Dict

import mcp.types as types

from src import server_state as _state
from src.provider import YouTubeProviderError
from src.quota import QuotaExceededError, YOUTUBE_API_METHOD_COSTS
from src.similarity import rank_by_metadata_similarity

CHANNEL_QUERY_MAX_CHARS = 100
# FR-1.3: configurable maximum candidate count; search.list returns at most 50 results.
MAX_VIDEO_CANDIDATES = 50
CHANNEL_QUERY_DESCRIPTION_WORDS = 8


def _clean_search_words(text: Any) -> list[str]:
    """Split text into words safe for search.list q: no URLs, no | (OR) or leading - (NOT)."""
    if not isinstance(text, str):
        return []
    words = []
    for word in text.replace("|", " ").split():
        if word.lower().startswith(("http://", "https://", "www.")):
            continue
        word = word.lstrip("-")
        if word:
            words.append(word)
    return words


def _channel_search_query(source_channel: Dict[str, Any]) -> str:
    """Build a short candidate-search query: title, else first description words, else channel ID.

    Ranking still compares full titles and descriptions; only the search query is bounded.
    """
    words = _clean_search_words(source_channel.get("title"))
    if not words:
        words = _clean_search_words(source_channel.get("description"))[
            :CHANNEL_QUERY_DESCRIPTION_WORDS
        ]
    if not words:
        return str(source_channel.get("channel_id") or "")
    query = " ".join(words)
    if len(query) > CHANNEL_QUERY_MAX_CHARS:
        cut = query[:CHANNEL_QUERY_MAX_CHARS]
        # Keep whole words: drop a word cut in half unless the cut fell exactly on a space.
        if query[CHANNEL_QUERY_MAX_CHARS] != " " and " " in cut:
            cut = cut.rsplit(" ", 1)[0]
        query = cut.rstrip()
    return query


def handle_tool(name: str, arguments: Dict[str, Any]) -> list[types.TextContent]:
    """Run a video or channel discovery request."""
    _provider = _state._provider
    _quota_service = _state._quota_service
    assert _provider is not None
    assert _quota_service is not None
    SEARCH_COST_ESTIMATE = _state.SEARCH_COST_ESTIMATE
    _hydrate_video_results = _state._hydrate_video_results
    _video_result = _state._video_result
    _provider_error_result = _state._provider_error_result
    _text_result = _state._text_result
    provider = _provider
    if name == "get_similar_videos":
        # Validate and check cache before reserving quota or calling YouTube.
        raw_video_id = arguments.get("video_id")
        if not isinstance(raw_video_id, str) or not raw_video_id.strip():
            raise ValueError("Missing or invalid required parameter: video_id")

        top_k = arguments.get("top_k", 5)
        if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1 or top_k > 25:
            raise ValueError("Invalid parameter: top_k must be an integer between 1 and 25.")

        default_candidates = max(top_k * 2, 10)
        max_candidates = arguments.get("max_candidates", default_candidates)
        if (
            isinstance(max_candidates, bool)
            or not isinstance(max_candidates, int)
            or not 1 <= max_candidates <= MAX_VIDEO_CANDIDATES
        ):
            raise ValueError(
                "Invalid parameter: max_candidates must be an integer between 1 and "
                f"{MAX_VIDEO_CANDIDATES}."
            )

        try:
            video_id = _provider.extract_video_id(raw_video_id)
        except YouTubeProviderError as exc:
            raise ValueError(f"Provider error ({exc.code}): {exc.message}") from exc
        cache_key = f"similar:{video_id}:{top_k}"
        if max_candidates != default_candidates:
            cache_key += f":{max_candidates}"
        cached = _quota_service.get_cached_entry(cache_key)
        if cached is not None:
            return [types.TextContent(type="text", text=cached)]

        # Reserve quota up front: source lookup, one search, one batched candidate lookup,
        # and hydrating the top results.
        estimate = (
            YOUTUBE_API_METHOD_COSTS["videos.list"]
            + SEARCH_COST_ESTIMATE
            + YOUTUBE_API_METHOD_COSTS["videos.list"]
            + top_k * YOUTUBE_API_METHOD_COSTS["videos.list"]
        )
        requests_before = _state._requests_sent()
        try:
            _quota_service.reserve_usage("get_similar_videos", estimate, search_calls=1)
            source_meta = _provider.get_video_metadata(video_id)
            search_query = source_meta.get("title") or video_id
            candidates = _provider.search_candidate_videos(
                query=search_query,
                max_results=max_candidates,
            )
        except QuotaExceededError as exc:
            raise ValueError(f"Quota check failed: {exc}") from exc
        except YouTubeProviderError as exc:
            _state._refund_if_no_request_sent(
                "get_similar_videos", estimate, requests_before, search_calls=1
            )
            raise ValueError(f"Provider error ({exc.code}): {exc.message}") from exc

        # Drop the source video itself so it cannot appear as its own match.
        filtered_candidates = [c for c in candidates if c.get("video_id") != video_id]
        # search.list omits tags and category, so fetch them in one call before ranking (FR-1.4).
        fetch_details = getattr(_provider, "get_videos_metadata", None)
        try:
            details = (
                fetch_details([str(c.get("video_id") or "") for c in filtered_candidates])
                if callable(fetch_details)
                else []
            )
        except (NotImplementedError, YouTubeProviderError):
            details = []
        if isinstance(details, list):
            by_id = {d.get("video_id"): d for d in details if isinstance(d, dict)}
            for candidate in filtered_candidates:
                found = by_id.get(candidate.get("video_id"))
                if found:
                    for field in ("tags", "category_id", "description", "duration"):
                        if found.get(field) not in (None, "", []):
                            candidate[field] = found[field]
        # Compare only other videos, then enrich their display metadata.
        ranked = _hydrate_video_results(
            provider, rank_by_metadata_similarity(source_meta, filtered_candidates, top_k=top_k)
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
        # Validate identifiers locally so malformed input costs no API quota.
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

        cache_token = hashlib.sha256(raw_channel_id.strip().casefold().encode("utf-8")).hexdigest()[
            :16
        ]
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
            SEARCH_COST_ESTIMATE + resolution_cost + 2 * YOUTUBE_API_METHOD_COSTS["channels.list"]
        )
        # Candidate search, plus a second search when a handle must be resolved by search.
        search_calls = 2 if channel_kind == "alias" else 1
        requests_before = _state._requests_sent()
        try:
            _quota_service.reserve_usage(
                "get_similar_channels", estimate, search_calls=search_calls
            )
            source_channel = _provider.resolve_channel_identifier(raw_channel_id)
            channel_id = source_channel["channel_id"]
            query = _channel_search_query(source_channel) or channel_id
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
            _state._refund_if_no_request_sent(
                "get_similar_channels", estimate, requests_before, search_calls=search_calls
            )
            return _provider_error_result(exc)

        filtered = [item for item in candidates if item.get("channel_id") != channel_id]
        # Similarity uses only public channel titles and descriptions.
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
                    "url": item.get("url")
                    or (
                        f"https://www.youtube.com/channel/{item.get('channel_id')}"
                        if item.get("channel_id")
                        else ""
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
        source_url = source_channel.get("url") or (f"https://www.youtube.com/channel/{channel_id}")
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
    raise ValueError(f"Unknown tool requested: {name}")
