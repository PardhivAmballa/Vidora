"""Offline recommendation and engagement analytics for Vidora user collections."""

from collections import Counter
from datetime import datetime, timedelta, timezone
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS

from src.similarity import build_metadata_text, category_name, rank_by_metadata_similarity

_URL_PATTERN = re.compile(r"(?:https?://|www\.)\S+")


# Collections that make up a user's library, and the caveats reported with every analysis.
COLLECTION_NAMES = ("liked_videos", "subscriptions", "playlist_videos")
WATCH_HISTORY_NOTE = "Watch history is not available from the YouTube Data API and is not used."
PUBLISH_DATE_NOTE = (
    "published_at is the video's upload date; it is not the date the user liked, "
    "subscribed to, or saved the item."
)
LIKED_DATE_NOTE = (
    "Excluded: YouTube does not report when a video was liked, so liked videos "
    "cannot be placed in a period."
)
ACTIVITY_DATE_NOTE = (
    "playlist_additions uses the date each video was added to a playlist; "
    "new_subscriptions uses the date each subscription was created. YouTube returns only "
    "current subscriptions and playlist contents, so removed items are not counted. "
    "Periods are in UTC: current = (now - period_days, now], "
    "previous = (now - 2 * period_days, now - period_days]."
)


def _records(values: Optional[Sequence[Mapping[str, Any]]]) -> List[Dict[str, Any]]:
    """Copy valid mapping items into plain dicts; None or non-mappings are dropped."""
    if values is None:
        return []
    return [dict(value) for value in values if isinstance(value, Mapping)]


def _profile_record(collections: Mapping[str, Sequence[Mapping[str, Any]]]) -> Dict[str, Any]:
    """Merge every item's text fields into one metadata record that stands for the collections."""
    titles: List[str] = []
    descriptions: List[str] = []
    channel_titles: List[str] = []
    tags: List[str] = []
    for collection in collections.values():
        for item in collection:
            title = item.get("title") or item.get("channel_title")
            description = item.get("description")
            channel_title = item.get("channel_title")
            if isinstance(title, str) and title.strip():
                titles.append(title.strip())
            if isinstance(description, str) and description.strip():
                descriptions.append(description.strip())
            if isinstance(channel_title, str) and channel_title.strip():
                channel_titles.append(channel_title.strip())
            item_tags = item.get("tags")
            if isinstance(item_tags, list):
                tags.extend(
                    tag.strip() for tag in item_tags if isinstance(tag, str) and tag.strip()
                )
    return {
        "title": " ".join(titles),
        "description": " ".join(descriptions),
        "channel_title": " ".join(channel_titles),
        "tags": tags,
    }


def _interest_keywords(profile: Mapping[str, Any]) -> List[str]:
    """List the profile's meaningful words, most frequent first (ties alphabetical).

    Stop words, pure numbers and URL text are dropped, so the first words are the
    user's main interests and can be used as the recommendation search query (FR-3).
    """
    text = _URL_PATTERN.sub(" ", build_metadata_text(dict(profile)).lower())
    counts = Counter(
        word
        for word in re.findall(r"\b[a-z0-9][a-z0-9'-]{1,}\b", text)
        if word not in ENGLISH_STOP_WORDS and not word.isdigit()
    )
    return [word for word, _ in sorted(counts.items(), key=lambda entry: (-entry[1], entry[0]))]


def _score_candidate(
    source: Mapping[str, Any], candidates: Sequence[Mapping[str, Any]]
) -> Dict[str, float]:
    """Score candidates against a source and return {video_id: similarity} (empty if no text)."""
    if not candidates or not build_metadata_text(dict(source)):
        return {}
    try:
        ranked = rank_by_metadata_similarity(
            dict(source),
            [dict(candidate) for candidate in candidates],
        )
    except ValueError:
        return {}
    return {
        str(item.get("video_id") or f"candidate-{index}"): float(item.get("similarity_score", 0.0))
        for index, item in enumerate(ranked)
    }


def build_user_interest_profile(
    liked_videos: Optional[Sequence[Mapping[str, Any]]],
    subscriptions: Optional[Sequence[Mapping[str, Any]]],
    playlist_videos: Optional[Sequence[Mapping[str, Any]]],
    candidate_videos: Optional[Sequence[Mapping[str, Any]]] = None,
    top_k: Optional[int] = None,
) -> Dict[str, Any]:
    """Build collection-grounded interests and rank optional candidates offline.

    Candidate recommendations are ranked only from liked-video, subscription, and
    playlist metadata. Existing liked or playlist video IDs are not recommended again.
    """
    # Normalize inputs, then build one combined profile from all collections.
    collections = {
        "liked_videos": _records(liked_videos),
        "subscriptions": _records(subscriptions),
        "playlist_videos": _records(playlist_videos),
    }
    profile = _profile_record(collections)
    available_collections = [name for name, items in collections.items() if items]
    candidates = _records(candidate_videos)

    # Never recommend something the user already liked or saved, nor the same candidate twice.
    already_in_library = {
        str(item.get("video_id"))
        for name in ("liked_videos", "playlist_videos")
        for item in collections[name]
        if item.get("video_id")
    }
    unique_candidates: List[Dict[str, Any]] = []
    seen_candidate_ids: set[str] = set()
    for candidate in candidates:
        video_id = str(candidate.get("video_id") or "")
        if video_id and (video_id in already_in_library or video_id in seen_candidate_ids):
            continue
        if video_id:
            seen_candidate_ids.add(video_id)
        unique_candidates.append(candidate)

    # Score once against the whole profile, and once per collection to explain each match.
    overall_scores = _score_candidate(profile, unique_candidates)
    collection_scores: Dict[str, Dict[str, float]] = {}
    for name in available_collections:
        collection_profile = _profile_record({name: collections[name]})
        collection_scores[name] = _score_candidate(collection_profile, unique_candidates)

    scored: List[Dict[str, Any]] = []
    for index, candidate in enumerate(unique_candidates):
        key = str(candidate.get("video_id") or f"candidate-{index}")
        source_scores = [
            (name, scores.get(key, 0.0))
            for name, scores in collection_scores.items()
            if scores.get(key, 0.0) > 0
        ]
        # Cite at most the two best-matching collections in the human-readable reason.
        source_scores.sort(key=lambda pair: pair[1], reverse=True)
        if source_scores:
            reasons = [
                f"metadata matches your {name.replace('_', ' ')} (TF-IDF {score:.2f})"
                for name, score in source_scores[:2]
            ]
            reason = "Recommended because " + " and ".join(reasons) + "."
        elif not available_collections:
            reason = "No accessible liked videos, subscriptions, or playlist videos were available for matching."
        else:
            reason = "No textual metadata match was found in the available user collections."
        enriched = dict(candidate)
        enriched["similarity_score"] = overall_scores.get(key, 0.0)
        enriched["reason"] = reason
        scored.append(enriched)

    scored.sort(key=lambda item: item["similarity_score"], reverse=True)
    for rank, item in enumerate(scored, start=1):
        item["rank"] = rank
    if top_k is not None:
        scored = scored[: max(0, int(top_k))]

    return {
        "interest_keywords": _interest_keywords(profile),
        "collections_used": available_collections,
        "collection_counts": {name: len(items) for name, items in collections.items()},
        "watch_history_used": False,
        "note": WATCH_HISTORY_NOTE,
        "recommendations": scored,
    }


def recommend_videos(
    liked_videos: Optional[Sequence[Mapping[str, Any]]],
    subscriptions: Optional[Sequence[Mapping[str, Any]]],
    playlist_videos: Optional[Sequence[Mapping[str, Any]]],
    candidate_videos: Sequence[Mapping[str, Any]],
    top_k: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Return only the ranked recommendation list from a user-interest profile."""
    return build_user_interest_profile(
        liked_videos,
        subscriptions,
        playlist_videos,
        candidate_videos=candidate_videos,
        top_k=top_k,
    )["recommendations"]


def _duration_minutes(item: Mapping[str, Any]) -> Optional[float]:
    """Return an item's length in minutes from seconds, a number, or an ISO 8601 duration."""
    seconds = item.get("duration_seconds")
    if isinstance(seconds, (int, float)) and seconds >= 0:
        return float(seconds) / 60.0
    duration = item.get("duration")
    if isinstance(duration, (int, float)) and duration >= 0:
        return float(duration) / 60.0
    if not isinstance(duration, str):
        return None
    match = re.fullmatch(
        r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?",
        duration.strip(),
    )
    if not match or not any(match.groups()):
        return None
    days, hours, minutes, seconds_part = match.groups()
    total_seconds = ((int(days or 0) * 24 + int(hours or 0)) * 60 + int(minutes or 0)) * 60 + float(
        seconds_part or 0
    )
    return total_seconds / 60.0


def _published_date(item: Mapping[str, Any]) -> Optional[datetime]:
    """Parse a video's upload date (not when the user liked or saved it); None if invalid."""
    value = item.get("published_at") or item.get("publishedAt")
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def _collection_values(
    liked_videos: Optional[Sequence[Mapping[str, Any]]],
    subscriptions: Optional[Sequence[Mapping[str, Any]]],
    playlist_videos: Optional[Sequence[Mapping[str, Any]]],
) -> Dict[str, Optional[List[Dict[str, Any]]]]:
    """Copy the three collections, keeping None to mean "inaccessible or not supplied"."""
    return {
        "liked_videos": None if liked_videos is None else _records(liked_videos),
        "subscriptions": None if subscriptions is None else _records(subscriptions),
        "playlist_videos": None if playlist_videos is None else _records(playlist_videos),
    }


def _engagement_metrics(
    collections: Mapping[str, Optional[Sequence[Mapping[str, Any]]]],
) -> Dict[str, Any]:
    """Count channels, categories, durations and upload dates across the supplied collections."""
    channel_counts: Counter[tuple[str, str]] = Counter()
    channel_subscriptions: Counter[tuple[str, str]] = Counter()
    category_counts: Counter[str] = Counter()
    durations: List[float] = []
    years: Counter[str] = Counter()
    months: Counter[str] = Counter()
    video_count = 0

    for source_name in ("liked_videos", "playlist_videos"):
        for item in collections.get(source_name) or []:
            video_count += 1
            channel_id = str(item.get("channel_id") or "")
            channel_title = str(item.get("channel_title") or "")
            if channel_id or channel_title:
                channel_counts[(channel_id, channel_title)] += 1
            category_id = item.get("category_id")
            if category_id not in (None, ""):
                category_counts[str(category_id)] += 1
            minutes = _duration_minutes(item)
            if minutes is not None:
                durations.append(minutes)
            date = _published_date(item)
            if date is not None:
                years[str(date.year)] += 1
                months[f"{date.year:04d}-{date.month:02d}"] += 1

    for item in collections.get("subscriptions") or []:
        channel_id = str(item.get("channel_id") or "")
        channel_title = str(item.get("channel_title") or item.get("title") or "")
        if channel_id or channel_title:
            key = (channel_id, channel_title)
            channel_counts[key] += 1
            channel_subscriptions[key] += 1

    bucket_counts = {
        "<5m": 0,
        "5-20m": 0,
        "20-60m": 0,
        ">60m": 0,
    }
    for minutes in durations:
        if minutes < 5:
            bucket_counts["<5m"] += 1
        elif minutes < 20:
            bucket_counts["5-20m"] += 1
        elif minutes <= 60:
            bucket_counts["20-60m"] += 1
        else:
            bucket_counts[">60m"] += 1

    top_channels = [
        {
            "channel_id": channel_id,
            "channel_title": title,
            "count": count,
            "subscription_count": channel_subscriptions[(channel_id, title)],
            "video_item_count": count - channel_subscriptions[(channel_id, title)],
        }
        for (channel_id, title), count in sorted(
            channel_counts.items(), key=lambda entry: (-entry[1], entry[0][1].lower(), entry[0][0])
        )
    ]
    top_categories = [
        {
            "category_id": category_id,
            "category_name": category_name({"category_id": category_id}),
            "count": count,
        }
        for category_id, count in sorted(
            category_counts.items(), key=lambda entry: (-entry[1], entry[0])
        )
    ]
    return {
        "item_count": video_count,
        "top_channels": top_channels,
        "top_categories": top_categories,
        "duration_preferences": {
            "average_minutes": round(sum(durations) / len(durations), 2) if durations else None,
            "video_count_with_duration": len(durations),
            "bucket_distribution": bucket_counts,
        },
        "publish_trends": {
            "by_year": dict(sorted(years.items())),
            "by_month": dict(sorted(months.items())),
            "date_semantics": PUBLISH_DATE_NOTE,
        },
    }


def _snapshot_collections(snapshot: Mapping[str, Any]) -> Dict[str, Optional[List[Dict[str, Any]]]]:
    """Read collections from a snapshot, accepting both nested and flat layouts."""
    source = snapshot.get("collections")
    if not isinstance(source, Mapping):
        source = snapshot
    return {
        name: None if source.get(name) is None else _records(source.get(name))
        for name in COLLECTION_NAMES
    }


def _compare_snapshots(
    current_snapshot: Optional[Mapping[str, Any]],
    previous_snapshot: Optional[Mapping[str, Any]],
) -> Dict[str, Any]:
    """Compare two saved snapshots; reports what is missing instead of guessing."""
    if current_snapshot is None or previous_snapshot is None:
        missing = []
        if previous_snapshot is None:
            missing.append("previous_snapshot")
        if current_snapshot is None:
            missing.append("current_snapshot")
        return {
            "status": "not_performed",
            "missing_snapshots": missing,
            "message": "Period comparison requires saved current and previous Vidora snapshots.",
        }

    for label, snapshot in (
        ("current_snapshot", current_snapshot),
        ("previous_snapshot", previous_snapshot),
    ):
        complete = snapshot.get(
            "coverage_complete",
            snapshot.get("complete", snapshot.get("covers_period", True)),
        )
        if complete is False:
            return {
                "status": "incomplete",
                "message": f"{label} covers only part of the requested period; comparison was not performed.",
            }

    snapshot_collections = {
        "current_snapshot": _snapshot_collections(current_snapshot),
        "previous_snapshot": _snapshot_collections(previous_snapshot),
    }
    incomplete = {
        label: [name for name, items in data.items() if items is None]
        for label, data in snapshot_collections.items()
    }
    incomplete = {label: names for label, names in incomplete.items() if names}
    if incomplete:
        return {
            "status": "incomplete",
            "missing_collections": incomplete,
            "message": "One or more saved snapshots omit collections; period comparison was not performed.",
        }

    current = _engagement_metrics(snapshot_collections["current_snapshot"])
    previous = _engagement_metrics(snapshot_collections["previous_snapshot"])
    return {
        "status": "completed",
        "current_item_count": current["item_count"],
        "previous_item_count": previous["item_count"],
        "item_count_change": current["item_count"] - previous["item_count"],
        "average_duration_minutes_change": (
            round(
                current["duration_preferences"]["average_minutes"]
                - previous["duration_preferences"]["average_minutes"],
                2,
            )
            if current["duration_preferences"]["average_minutes"] is not None
            and previous["duration_preferences"]["average_minutes"] is not None
            else None
        ),
        "message": "Comparison uses only the supplied saved Vidora snapshots.",
    }


def _activity_date(item: Mapping[str, Any], field: str) -> Optional[datetime]:
    """Parse a user-activity timestamp as UTC; return None when missing or invalid."""
    value = item.get(field)
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _top_channels(items: Sequence[Mapping[str, Any]], limit: int = 3) -> List[Dict[str, Any]]:
    """Return the most frequent channels as dicts, limited to `limit` entries."""
    counts: Counter[tuple[str, str]] = Counter(
        (str(item.get("channel_id") or ""), str(item.get("channel_title") or ""))
        for item in items
        if item.get("channel_id") or item.get("channel_title")
    )
    ranked = sorted(counts.items(), key=lambda entry: (-entry[1], entry[0][1].lower(), entry[0][0]))
    return [
        {"channel_id": channel_id, "channel_title": title, "count": count}
        for (channel_id, title), count in ranked[:limit]
    ]


def _average_minutes(items: Sequence[Mapping[str, Any]]) -> Optional[float]:
    """Average length in minutes of the items that report a duration, or None if none do."""
    durations = [
        minutes for minutes in (_duration_minutes(item) for item in items) if minutes is not None
    ]
    return round(sum(durations) / len(durations), 2) if durations else None


def _activity_series(
    items: Optional[List[Dict[str, Any]]],
    date_field: str,
    current_start: datetime,
    previous_start: datetime,
    now: datetime,
    include_video_details: bool,
) -> Dict[str, Any]:
    """Split dated activity into the two periods; unavailable data is never counted as zero."""
    if items is None:
        return {
            "status": "unavailable",
            "message": "This collection was not requested or could not be read; "
            "it is excluded from the comparison rather than counted as zero activity.",
        }
    current: List[Dict[str, Any]] = []
    previous: List[Dict[str, Any]] = []
    by_month: Counter[str] = Counter()
    undated = 0
    outside = 0
    for item in items:
        moment = _activity_date(item, date_field)
        if moment is None:
            undated += 1
            continue
        by_month[f"{moment.year:04d}-{moment.month:02d}"] += 1
        # Half-open periods: each dated activity falls into at most one of them.
        if current_start < moment <= now:
            current.append(item)
        elif previous_start < moment <= current_start:
            previous.append(item)
        else:
            outside += 1
    series: Dict[str, Any] = {
        "status": "available",
        "current_count": len(current),
        "previous_count": len(previous),
        "change": len(current) - len(previous),
        "undated_count": undated,
        "outside_periods_count": outside,
        "by_month": dict(sorted(by_month.items())),
    }
    if include_video_details:
        series["current_average_duration_minutes"] = _average_minutes(current)
        series["previous_average_duration_minutes"] = _average_minutes(previous)
        series["current_top_channels"] = _top_channels(current)
        series["previous_top_channels"] = _top_channels(previous)
    return series


def _date_period_comparison(
    subscriptions: Optional[List[Dict[str, Any]]],
    playlist_videos: Optional[List[Dict[str, Any]]],
    period_days: int,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Compare two equal UTC periods using dates YouTube reports for user activity."""
    if (
        isinstance(period_days, bool)
        or not isinstance(period_days, int)
        or not 1 <= period_days <= 365
    ):
        raise ValueError("period_days must be an integer between 1 and 365.")
    end = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    current_start = end - timedelta(days=period_days)
    previous_start = current_start - timedelta(days=period_days)
    playlist_series = _activity_series(
        playlist_videos, "added_to_playlist_at", current_start, previous_start, end, True
    )
    subscription_series = _activity_series(
        subscriptions, "subscribed_at", current_start, previous_start, end, False
    )
    available = [
        name
        for name, series in (
            ("playlist_additions", playlist_series),
            ("new_subscriptions", subscription_series),
        )
        if series["status"] == "available"
    ]
    # A series that could not be built is reported as unavailable, never counted as zero.
    unavailable = [
        name for name in ("playlist_additions", "new_subscriptions") if name not in available
    ]
    if not available:
        status = "not_available"
        message = (
            "Neither playlist videos nor subscriptions were available, so no dated "
            "activity could be compared."
        )
    elif unavailable:
        status = "incomplete"
        message = (
            f"Comparison uses only {', '.join(available)}; {', '.join(unavailable)} "
            "was unavailable and is not counted as zero."
        )
    else:
        status = "completed"
        message = "Compared playlist additions and new subscriptions across both periods."
    return {
        "status": status,
        "message": message,
        "period_days": period_days,
        "current_period": {
            "start_exclusive": current_start.isoformat(),
            "end_inclusive": end.isoformat(),
        },
        "previous_period": {
            "start_exclusive": previous_start.isoformat(),
            "end_inclusive": current_start.isoformat(),
        },
        "playlist_additions": playlist_series,
        "new_subscriptions": subscription_series,
        "excluded": {"liked_videos": LIKED_DATE_NOTE},
        "date_semantics": ACTIVITY_DATE_NOTE,
    }


def analyze_user_engagement(
    liked_videos: Optional[Sequence[Mapping[str, Any]]],
    subscriptions: Optional[Sequence[Mapping[str, Any]]],
    playlist_videos: Optional[Sequence[Mapping[str, Any]]],
    current_snapshot: Optional[Mapping[str, Any]] = None,
    previous_snapshot: Optional[Mapping[str, Any]] = None,
    period_days: int = 30,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Summarize supplied collections without inferring user interaction dates."""
    collections = _collection_values(liked_videos, subscriptions, playlist_videos)
    # Distinguish "not supplied" (None) from "supplied but empty" so the report stays honest.
    availability = {
        name: (
            "inaccessible_or_not_supplied" if items is None else "available" if items else "empty"
        )
        for name, items in collections.items()
    }
    missing_or_empty = [
        f"{name} ({status})" for name, status in availability.items() if status != "available"
    ]
    metrics = _engagement_metrics(collections)
    comparison = _compare_snapshots(current_snapshot, previous_snapshot)
    if missing_or_empty:
        availability_message = (
            "Available data: "
            + (
                ", ".join(name for name, status in availability.items() if status == "available")
                or "none"
            )
            + ". Missing, empty, or inaccessible data: "
            + ", ".join(missing_or_empty)
            + "."
        )
    else:
        availability_message = "All three user collections were available and non-empty."
    return {
        **metrics,
        "data_availability": availability,
        "availability_message": availability_message,
        "period_comparison": comparison,
        "date_period_comparison": _date_period_comparison(
            collections["subscriptions"],
            collections["playlist_videos"],
            period_days,
            now,
        ),
        "watch_history_used": False,
        "watch_history_note": WATCH_HISTORY_NOTE,
    }
