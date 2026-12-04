from datetime import datetime, timezone

import pytest

from src.analytics import analyze_user_engagement, build_user_interest_profile


def test_interest_profile_ranks_candidates_with_collection_grounded_reasons():
    profile = build_user_interest_profile(
        liked_videos=[
            {
                "video_id": "liked1",
                "title": "Python concurrency and asyncio",
                "description": "Tasks, coroutines, event loops",
                "tags": ["python", "asyncio"],
            }
        ],
        subscriptions=[
            {
                "channel_id": "ch1",
                "channel_title": "Python Academy",
                "description": "Python tutorials",
            }
        ],
        playlist_videos=[],
        candidate_videos=[
            {
                "video_id": "rec1",
                "title": "Asyncio event loop in Python",
                "description": "Python tasks",
            },
            {"video_id": "rec2", "title": "Home gardening", "description": "Growing tomatoes"},
            {"video_id": "liked1", "title": "Already liked"},
        ],
    )
    recommendations = profile["recommendations"]
    assert [item["video_id"] for item in recommendations] == ["rec1", "rec2"]
    assert "liked videos" in recommendations[0]["reason"]
    assert profile["watch_history_used"] is False
    assert "asyncio" in profile["interest_keywords"]


def test_engagement_metrics_use_upload_dates_and_report_empty_data():
    result = analyze_user_engagement(
        liked_videos=[
            {
                "video_id": "v1",
                "channel_id": "c1",
                "channel_title": "Math",
                "category_id": "27",
                "duration": "PT4M30S",
                "published_at": "2023-02-10T00:00:00Z",
            },
            {
                "video_id": "v2",
                "channel_id": "c1",
                "channel_title": "Math",
                "category_id": "27",
                "duration": "PT25M",
                "published_at": "2024-03-10T00:00:00Z",
            },
        ],
        subscriptions=[],
        playlist_videos=None,
    )
    assert result["top_channels"][0]["count"] == 2
    assert result["top_categories"] == [
        {"category_id": "27", "category_name": "Education", "count": 2}
    ]
    assert result["duration_preferences"]["average_minutes"] == 14.75
    assert result["duration_preferences"]["bucket_distribution"] == {
        "<5m": 1,
        "5-20m": 0,
        "20-60m": 1,
        ">60m": 0,
    }
    assert result["publish_trends"]["by_year"] == {"2023": 1, "2024": 1}
    assert "upload date" in result["publish_trends"]["date_semantics"]
    assert result["data_availability"]["playlist_videos"] == "inaccessible_or_not_supplied"
    assert result["period_comparison"]["status"] == "not_performed"


def test_period_comparison_requires_complete_saved_snapshots():
    result = analyze_user_engagement(
        [],
        [],
        [],
        current_snapshot={
            "liked_videos": [],
            "subscriptions": [],
            "playlist_videos": [],
        },
        previous_snapshot={
            "liked_videos": [],
            "subscriptions": [],
            "playlist_videos": [],
            "coverage_complete": False,
        },
    )
    assert result["period_comparison"]["status"] == "incomplete"
    assert "part of the requested period" in result["period_comparison"]["message"]


def test_period_comparison_uses_only_supplied_snapshots():
    empty = {"liked_videos": [], "subscriptions": [], "playlist_videos": []}
    current = {
        "liked_videos": [{"video_id": "v1", "duration": "PT10M"}],
        "subscriptions": [],
        "playlist_videos": [],
    }
    result = analyze_user_engagement(
        [],
        [],
        [],
        current_snapshot=current,
        previous_snapshot=empty,
    )
    assert result["period_comparison"]["status"] == "completed"
    assert result["period_comparison"]["item_count_change"] == 1


_NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)


def _added(video_id: str, added_at: str, duration: str = "PT10M", channel=("UCalpha", "Alpha")):
    return {
        "video_id": video_id,
        "added_to_playlist_at": added_at,
        "published_at": "2019-05-01T00:00:00Z",
        "duration": duration,
        "channel_id": channel[0],
        "channel_title": channel[1],
    }


def test_date_period_comparison_counts_each_activity_in_exactly_one_utc_period():
    beta = ("UCbeta", "Beta")
    playlist_videos = [
        _added("a", "2026-11-20T00:00:00Z", "PT10M"),
        _added("c", "2026-10-29T12:00:01Z", "PT20M"),  # just after the boundary -> current
        _added("g", "2026-11-28T12:00:00Z", "PT30M", beta),  # exactly now -> current
        _added("b", "2026-10-29T12:00:00Z", "PT5M", beta),  # exactly the boundary -> previous
        _added("d", "2026-10-10T00:00:00+00:00", "PT15M", beta),
        _added("e", "2026-08-01T00:00:00Z"),  # older than both periods
        _added("f", "2026-12-01T00:00:00Z"),  # in the future
    ]
    subscriptions = [
        {"channel_id": "UC1", "subscribed_at": "2026-11-01T00:00:00Z"},
        {"channel_id": "UC2", "subscribed_at": "2026-10-01T00:00:00Z"},
        {"channel_id": "UC3", "subscribed_at": "2026-10-15T00:00:00Z"},
    ]
    result = analyze_user_engagement(None, subscriptions, playlist_videos, now=_NOW)
    comparison = result["date_period_comparison"]

    assert comparison["status"] == "completed"
    assert comparison["current_period"] == {
        "start_exclusive": "2026-10-29T12:00:00+00:00",
        "end_inclusive": "2026-11-28T12:00:00+00:00",
    }
    assert comparison["previous_period"]["end_inclusive"] == "2026-10-29T12:00:00+00:00"

    additions = comparison["playlist_additions"]
    assert (additions["current_count"], additions["previous_count"], additions["change"]) == (
        3,
        2,
        1,
    )
    assert additions["outside_periods_count"] == 2
    assert additions["undated_count"] == 0
    total = (
        additions["current_count"]
        + additions["previous_count"]
        + additions["outside_periods_count"]
        + additions["undated_count"]
    )
    assert total == len(playlist_videos)
    assert additions["current_average_duration_minutes"] == 20.0
    assert additions["previous_average_duration_minutes"] == 10.0
    assert additions["current_top_channels"] == [
        {"channel_id": "UCalpha", "channel_title": "Alpha", "count": 2},
        {"channel_id": "UCbeta", "channel_title": "Beta", "count": 1},
    ]
    assert additions["previous_top_channels"] == [
        {"channel_id": "UCbeta", "channel_title": "Beta", "count": 2},
    ]

    subs = comparison["new_subscriptions"]
    assert (subs["current_count"], subs["previous_count"], subs["change"]) == (1, 2, -1)


def test_date_period_comparison_never_places_liked_videos_in_a_period():
    liked = [
        {
            "video_id": "liked1",
            "published_at": "2026-11-20T00:00:00Z",
            "added_to_playlist_at": "2026-11-20T00:00:00Z",
            "subscribed_at": "2026-11-20T00:00:00Z",
        }
    ]
    comparison = analyze_user_engagement(liked, [], [], now=_NOW)["date_period_comparison"]

    # Empty collections are available and genuinely zero; liked videos add nothing.
    assert comparison["status"] == "completed"
    assert comparison["playlist_additions"]["current_count"] == 0
    assert comparison["new_subscriptions"]["current_count"] == 0
    assert "does not report when a video was liked" in comparison["excluded"]["liked_videos"]


def test_date_period_comparison_reports_undated_and_unavailable_without_zeroing():
    playlist_videos = [
        {"video_id": "x1"},
        {"video_id": "x2", "added_to_playlist_at": "not-a-date"},
        {"video_id": "x3", "added_to_playlist_at": ""},
        _added("x4", "2026-11-20T00:00:00Z"),
    ]
    result = analyze_user_engagement(None, None, playlist_videos, now=_NOW)
    comparison = result["date_period_comparison"]

    assert comparison["status"] == "incomplete"
    assert comparison["playlist_additions"]["undated_count"] == 3
    assert comparison["playlist_additions"]["current_count"] == 1
    subs = comparison["new_subscriptions"]
    assert subs["status"] == "unavailable"
    assert "current_count" not in subs and "previous_count" not in subs
    assert "new_subscriptions was unavailable and is not counted as zero" in comparison["message"]

    neither = analyze_user_engagement([], None, None, now=_NOW)["date_period_comparison"]
    assert neither["status"] == "not_available"
    assert neither["playlist_additions"]["status"] == "unavailable"

    # Existing snapshot comparison output is unchanged by the new section.
    assert result["period_comparison"]["status"] == "not_performed"
    with pytest.raises(ValueError, match="period_days"):
        analyze_user_engagement(None, None, None, period_days=0, now=_NOW)


def test_date_trends_by_month_use_activity_dates_not_upload_dates():
    playlist_videos = [
        _added("m1", "2026-11-02T00:00:00Z"),
        _added("m2", "2026-11-25T00:00:00Z"),
        _added("m3", "2026-09-10T00:00:00Z"),
    ]
    subscriptions = [{"channel_id": "UC1", "subscribed_at": "2026-10-05T00:00:00Z"}]
    result = analyze_user_engagement(None, subscriptions, playlist_videos, now=_NOW)
    comparison = result["date_period_comparison"]

    assert comparison["playlist_additions"]["by_month"] == {"2026-09": 1, "2026-11": 2}
    assert comparison["new_subscriptions"]["by_month"] == {"2026-10": 1}
    # The existing upload-date trend is unchanged and still uses published_at.
    assert result["publish_trends"]["by_year"] == {"2019": 3}


def test_interest_keywords_are_ranked_by_frequency_without_noise():
    """D-08 regression (FR-3.2/FR-3.3): keywords were alphabetical and kept numbers."""
    profile = build_user_interest_profile(
        [
            {"video_id": "v1", "title": "Raft consensus explained", "description": "MIT 6.824 2020"},
            {"video_id": "v2", "title": "Raft leader election", "description": "about raft"},
            {"video_id": "v3", "title": "Paxos and consensus", "description": "https://x.io/a"},
        ],
        [],
        [],
    )
    keywords = profile["interest_keywords"]
    assert keywords[:2] == ["raft", "consensus"]
    assert not any(word.isdigit() for word in keywords)
    assert not {"about", "and"} & set(keywords)
    assert not {"https", "io"} & set(keywords)
    # Ties keep a deterministic alphabetical order.
    assert keywords.index("election") < keywords.index("paxos")


def test_top_categories_report_readable_names_and_tolerate_unknown_ids():
    result = analyze_user_engagement(
        liked_videos=[
            {"video_id": "a", "category_id": "28"},
            {"video_id": "b", "category_id": "999"},
        ],
        subscriptions=[],
        playlist_videos=[],
    )
    assert result["top_categories"] == [
        {"category_id": "28", "category_name": "Science & Technology", "count": 1},
        {"category_id": "999", "category_name": None, "count": 1},
    ]
