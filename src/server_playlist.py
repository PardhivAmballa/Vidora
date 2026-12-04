"""Constrained playlist proposal and confirmation handlers."""

import hashlib
import json
import re
import time
import uuid
from typing import Any, Dict, List

import mcp.types as types

from src import server_state as _state
from src.provider import YouTubeProviderError
from src.quota import QuotaExceededError, YOUTUBE_API_METHOD_COSTS

# Language names accepted in place of a code. YouTube reports snippet.defaultLanguage and
# snippet.defaultAudioLanguage as BCP-47 codes (for example "en" or "en-US").
LANGUAGE_NAME_CODES = {
    "english": "en",
    "french": "fr",
    "spanish": "es",
    "german": "de",
    "hindi": "hi",
    "telugu": "te",
    "tamil": "ta",
    "japanese": "ja",
}
# A primary language subtag (2-3 letters) with optional subtags such as en-US, pt-BR, zh-Hant.
# search.list returns at most 50 results per call; each may need one videos.list lookup.
PROPOSAL_MAX_CANDIDATES = 50

_LANGUAGE_CODE_PATTERN = re.compile(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*")


def _normalize_language(language: Any) -> str:
    """Return the language code for a supported name or a well-formed code, or raise ValueError."""
    if not isinstance(language, str) or not language.strip():
        raise ValueError("Invalid parameter: language must be a non-empty string.")
    value = language.strip()
    named = LANGUAGE_NAME_CODES.get(value.casefold())
    if named is not None:
        return named
    if not _LANGUAGE_CODE_PATTERN.fullmatch(value):
        supported = ", ".join(name.capitalize() for name in LANGUAGE_NAME_CODES)
        raise ValueError(
            "Invalid parameter: language must be a code such as 'en', 'en-US' or 'pt-BR', "
            f"or one of these names: {supported}."
        )
    primary, *subtags = value.split("-")
    normalized = [primary.lower()]
    for subtag in subtags:
        if len(subtag) == 2:
            normalized.append(subtag.upper())  # region, e.g. US
        elif len(subtag) == 4 and subtag.isalpha():
            normalized.append(subtag.title())  # script, e.g. Hant
        else:
            normalized.append(subtag.lower())
    return "-".join(normalized)


def _proposal_digest(proposal: Dict[str, Any]) -> str:
    """Hash a normalized proposal so confirmation can detect any edits."""
    canonical = json.dumps(proposal, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def handle_tool(name: str, arguments: Dict[str, Any], requester: object) -> list[types.TextContent]:
    """Create a playlist proposal or confirm its reviewed contents."""
    _provider = _state._provider
    _quota_service = _state._quota_service
    assert _provider is not None
    assert _quota_service is not None
    _pending_proposals = _state._pending_proposals
    _proposal_lock = _state._proposal_lock
    PROPOSAL_TTL_SECONDS = _state.PROPOSAL_TTL_SECONDS
    SEARCH_COST_ESTIMATE = _state.SEARCH_COST_ESTIMATE
    PLAYLIST_WRITE_COST_ESTIMATE = _state.PLAYLIST_WRITE_COST_ESTIMATE
    _video_duration_minutes = _state._video_duration_minutes
    _format_duration = _state._format_duration
    _text_result = _state._text_result
    _authorization_error_result = _state._authorization_error_result
    _provider_error_result = _state._provider_error_result
    _check_user_authorization = _state._check_user_authorization
    if name == "create_constrained_playlist":
        # Confirmation must match the exact, recent proposal saved by Vidora.
        # Only confirmed=true selects confirmation; then the stored proposal supplies the
        # constraints, so topic and total_duration_minutes become optional cross-checks.
        is_confirmation = arguments.get("confirmed") is True
        topic = arguments.get("topic")
        if (topic is not None or not is_confirmation) and (
            not isinstance(topic, str) or not topic.strip()
        ):
            raise ValueError("Missing or invalid required parameter: topic")

        total_duration = arguments.get("total_duration_minutes")
        if (total_duration is not None or not is_confirmation) and (
            isinstance(total_duration, bool)
            or not isinstance(total_duration, int)
            or total_duration <= 0
        ):
            raise ValueError(
                "Invalid parameter: total_duration_minutes must be a positive integer."
            )

        max_video_len = arguments.get("max_video_length_minutes")
        if max_video_len is not None and (
            isinstance(max_video_len, bool)
            or not isinstance(max_video_len, int)
            or max_video_len <= 0
        ):
            raise ValueError(
                "Invalid parameter: max_video_length_minutes must be a positive integer."
            )
        language = arguments.get("language")
        if language is not None:
            # Normalize once, before any quota or API use; later steps compare this code.
            language = _normalize_language(language)
        if "confirmed" in arguments and not isinstance(arguments["confirmed"], bool):
            raise ValueError("Invalid parameter: confirmed must be a boolean.")

        confirmed = arguments.get("confirmed") is True
        proposal_id = arguments.get("proposal_id")
        supplied_proposal = arguments.get("proposal")

        if confirmed:
            if not isinstance(proposal_id, str) or not proposal_id.strip():
                raise ValueError("Confirmation rejected: proposal_id is required.")
            if supplied_proposal is not None and not isinstance(supplied_proposal, dict):
                raise ValueError(
                    "Confirmation rejected: proposal, when supplied, must be the exact proposal object."
                )
            now = time.time()
            with _proposal_lock:
                entry = _pending_proposals.get(proposal_id)
                if entry is None or entry.get("requester") is not requester:
                    raise ValueError("Confirmation rejected: missing or unrecognized proposal_id.")
                if now >= entry["expires_at"]:
                    del _pending_proposals[proposal_id]
                    raise ValueError(
                        "Confirmation rejected: proposal has expired; create a new proposal."
                    )
                if entry.get("consuming"):
                    raise ValueError(
                        "Confirmation rejected: proposal confirmation is already being processed."
                    )
                expected_digest = entry["digest"]
                # The server's stored copy is what gets written; verify it is still the reviewed one.
                stored_proposal = entry["proposal"]
                if _proposal_digest(stored_proposal) != expected_digest:
                    del _pending_proposals[proposal_id]
                    raise ValueError(
                        "Confirmation rejected: stored proposal failed its integrity check; "
                        "generate a new proposal."
                    )
                # A resubmitted proposal is optional, but if present it must be the exact one.
                if (
                    supplied_proposal is not None
                    and _proposal_digest(supplied_proposal) != expected_digest
                ):
                    raise ValueError(
                        "Confirmation rejected: proposal was modified after review; generate a new proposal."
                    )
                if (
                    (topic is not None and stored_proposal.get("topic") != topic.strip())
                    or (
                        total_duration is not None
                        and stored_proposal.get("total_duration_minutes") != total_duration
                    )
                    or (
                        max_video_len is not None
                        and stored_proposal.get("max_video_length_minutes") != max_video_len
                    )
                    or (language is not None and stored_proposal.get("language") != language)
                ):
                    raise ValueError(
                        "Confirmation rejected: request constraints do not match the reviewed proposal."
                    )
                entry["consuming"] = True

            try:
                # Check write access and quota before making any account changes.
                _check_user_authorization(write=True)
                raw_selected = stored_proposal.get("selected_videos")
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
                estimated_write_cost = PLAYLIST_WRITE_COST_ESTIMATE + len(selected_videos) * (
                    2 * YOUTUBE_API_METHOD_COSTS["playlistItems.insert"]
                    + 2 * YOUTUBE_API_METHOD_COSTS["playlistItems.list"]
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
                    # The proposal is still pending, so it can be confirmed after --write.
                    return _authorization_error_result(exc, write=True)
                return _provider_error_result(exc)

            with _proposal_lock:
                # Consume the proposal before the write so it cannot be replayed.
                _pending_proposals.pop(proposal_id, None)
            requests_before = _state._requests_sent()
            try:
                result = _provider.create_playlist_and_add_videos(
                    title=str(stored_proposal.get("topic") or "").strip(),
                    selected_videos=selected_videos,
                )
            except YouTubeProviderError as exc:
                _state._refund_if_no_request_sent(
                    "create_playlist_and_add_videos", estimated_write_cost, requests_before
                )
                if exc.code == "AUTH_REQUIRED":
                    return _authorization_error_result(exc)
                if exc.code == "CHANNEL_REQUIRED":
                    status = "channel_required"
                elif exc.code == "QUOTA_EXCEEDED":
                    status = "quota_exceeded"
                else:
                    status = (
                        "uncertain" if exc.code in {"TIMEOUT", "YOUTUBE_API_ERROR"} else "error"
                    )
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
                        if playlist_id
                        else None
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
            # Build a preview only; this branch never writes to the YouTube account.
            # Reserve every planned call before the first one (FR-5.5, NFR-PERF-2): one search
            # plus one videos.list lookup per candidate. Lookups that are not needed are
            # refunded after review, so the ledger matches what was actually sent.
            hydration_cost = YOUTUBE_API_METHOD_COSTS["videos.list"]
            hydration_reserved = PROPOSAL_MAX_CANDIDATES * hydration_cost
            proposal_estimate = SEARCH_COST_ESTIMATE + hydration_reserved
            requests_before = _state._requests_sent()
            try:
                _quota_service.reserve_usage(
                    "propose_playlist",
                    proposal_estimate,
                    search_calls=1,
                )
                # search.list costs the same for 1-50 results, so request the maximum.
                candidates = _provider.search_candidate_videos(
                    query=topic.strip(), max_results=PROPOSAL_MAX_CANDIDATES
                )
            except QuotaExceededError as exc:
                raise ValueError(f"Quota check failed: {exc}") from exc
            except YouTubeProviderError as exc:
                # No candidate was looked up; the search is refunded only if it was never sent.
                _quota_service.release_usage("propose_playlist", hydration_reserved)
                _state._refund_if_no_request_sent(
                    "propose_playlist", SEARCH_COST_ESTIMATE, requests_before, search_calls=1
                )
                raise ValueError(f"Provider error ({exc.code}): {exc.message}") from exc
            hydrations_sent = 0

            selected: List[Dict[str, Any]] = []
            used_minutes = 0.0
            unmet_notes: List[str] = []
            seen_video_ids: set[str] = set()
            topic_requests_shorts = "#shorts" in topic.lower() or "shorts" in topic.lower().split()
            # Shortest video that can pass the filters: any length when Shorts are requested;
            # otherwise 119.5 s, which rounds to the 120 s minimum used by the Shorts filter.
            min_eligible_seconds = 0.0 if topic_requests_shorts else 119.5

            for index, item in enumerate(candidates):
                remaining_seconds = (total_duration - used_minutes) * 60
                if remaining_seconds <= 0 or remaining_seconds < min_eligible_seconds:
                    # No further eligible video can fit, so skip the remaining lookups.
                    unmet_notes.append(
                        f"Stopped reviewing {len(candidates) - index} remaining candidates "
                        "because the duration budget is full."
                    )
                    break
                candidate = dict(item)
                video_id = candidate.get("video_id")
                if not isinstance(video_id, str) or not video_id:
                    unmet_notes.append("Excluded a candidate with no video ID.")
                    continue
                if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
                    unmet_notes.append("Excluded a candidate with an invalid YouTube video ID.")
                    continue
                if video_id in seen_video_ids:
                    unmet_notes.append(f"Excluded duplicate candidate {video_id}.")
                    continue
                seen_video_ids.add(video_id)

                needs_hydration = _video_duration_minutes(candidate) is None or (
                    language is not None
                    and not (
                        candidate.get("default_language")
                        or candidate.get("default_audio_language")
                        or candidate.get("defaultLanguage")
                        or candidate.get("defaultAudioLanguage")
                    )
                    # Fetch authoritative duration/language fields before applying limits.
                )
                if needs_hydration:
                    if hydrations_sent >= PROPOSAL_MAX_CANDIDATES:
                        unmet_notes.append(
                            f"Excluded {video_id} because quota was insufficient to verify its constraints."
                        )
                        continue
                    requests_before = _state._requests_sent()
                    try:
                        # Already paid for by the up-front proposal reservation.
                        hydrations_sent += 1
                        details = _provider.get_video_metadata(video_id)
                        if details.get("video_id") and details["video_id"] != video_id:
                            unmet_notes.append(
                                f"Excluded {video_id} because hydrated metadata did not match its ID."
                            )
                            continue
                        for key, value in details.items():
                            if value not in (None, ""):
                                candidate[key] = value
                    except YouTubeProviderError as exc:
                        if requests_before is not None and _state._requests_sent() == requests_before:
                            hydrations_sent -= 1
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
                if not topic_requests_shorts:
                    # Ignore Shorts and very short clips unless the topic requests them.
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
                    # Prefer the audio language; metadata language is only a fallback.
                    requested_language = language.casefold()
                    observed_language = str(
                        candidate.get("default_audio_language")
                        or candidate.get("defaultAudioLanguage")
                        or candidate.get("default_language")
                        or candidate.get("defaultLanguage")
                        or ""
                    ).casefold()
                    confirmed_language = (
                        observed_language == requested_language
                        or (
                            "-" not in requested_language
                            and observed_language.startswith(requested_language + "-")
                        )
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
                candidate["duration_formatted"] = _format_duration(candidate["duration_seconds"])
                candidate["rank"] = len(selected) + 1
                candidate["selection_reason"] = (
                    "Matched the requested topic and passed the confirmed duration and language constraints."
                )
                candidate.setdefault("url", f"https://www.youtube.com/watch?v={video_id}")
                selected.append(candidate)
                used_minutes += dur_mins

            unused_hydration = hydration_reserved - hydrations_sent * hydration_cost
            if unused_hydration > 0:
                _quota_service.release_usage("propose_playlist", unused_hydration)

            proposal_obj = {
                "topic": topic.strip(),
                "total_duration_minutes": total_duration,
                "max_video_length_minutes": max_video_len,
                "language": language,
                "selected_videos": selected,
                "selected_duration_minutes": round(used_minutes, 2),
                "selected_duration_seconds": int(round(used_minutes * 60)),
                "constraint_notes": unmet_notes,
            }
            digest = _proposal_digest(proposal_obj)
            new_proposal_id = f"prop-{digest[:12]}-{uuid.uuid4().hex[:8]}"
            created_at = time.time()
            with _proposal_lock:
                # Expire stale proposals and save this exact proposal for confirmation.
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
    raise ValueError(f"Unknown tool requested: {name}")
