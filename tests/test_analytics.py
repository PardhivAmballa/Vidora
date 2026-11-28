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
            {"channel_id": "ch1", "channel_title": "Python Academy", "description": "Python tutorials"}
        ],
        playlist_videos=[],
        candidate_videos=[
            {"video_id": "rec1", "title": "Asyncio event loop in Python", "description": "Python tasks"},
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
    assert result["top_categories"] == [{"category_id": "27", "count": 2}]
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
