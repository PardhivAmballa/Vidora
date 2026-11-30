"""Direct unit tests for ISO 8601 duration parsing used by FR-4 and FR-5 (TQ-1)."""

import pytest

from src.analytics import _duration_minutes as analytics_duration_minutes
from src.server_state import (
    _format_duration,
    _parse_iso_duration_minutes,
    _parse_iso_duration_seconds,
    _video_duration_minutes,
    _video_result,
)

# Formats YouTube returns in contentDetails.duration: PT#H#M#S, P#DT#H#M#S, and P0D for live/upcoming.
VALID_YOUTUBE_DURATIONS = [
    ("PT15S", 15),
    ("PT4M30S", 270),
    ("PT1H2M3S", 3723),
    ("PT2H", 7200),
    ("P1DT2H", 93600),
    ("P2DT0H0M1S", 172801),
    ("P0D", 0),
    ("PT0S", 0),
    (" PT5M ", 300),
]

INVALID_DURATIONS = ["", "PT", "P", "pt5m", "PT-5M", "5:00", "PT5M30", "P1W", None, 300]


@pytest.mark.parametrize(("duration", "expected_seconds"), VALID_YOUTUBE_DURATIONS)
def test_parse_iso_duration_seconds_accepts_youtube_formats(duration, expected_seconds):
    seconds = _parse_iso_duration_seconds(duration)
    # Zero durations such as P0D must be 0, never None.
    assert seconds is not None
    assert seconds == expected_seconds


@pytest.mark.parametrize("duration", INVALID_DURATIONS)
def test_parse_iso_duration_seconds_returns_none_for_invalid_input(duration):
    assert _parse_iso_duration_seconds(duration) is None


@pytest.mark.parametrize(
    ("duration", "expected_minutes"),
    [("PT4M30S", 4.5), ("PT1H2M3S", 62.05), ("P0D", 0.0), ("", None), ("PT", None), ("5:00", None)],
)
def test_parse_iso_duration_minutes(duration, expected_minutes):
    minutes = _parse_iso_duration_minutes(duration)
    if expected_minutes is None:
        assert minutes is None
    else:
        assert minutes is not None
        assert minutes == pytest.approx(expected_minutes)


@pytest.mark.parametrize(
    ("item", "expected_minutes"),
    [
        # A valid ISO duration wins over the other fields, including a valid zero.
        ({"duration": "PT2M", "duration_seconds": 600, "duration_minutes": 30}, 2.0),
        ({"duration": "P0D", "duration_seconds": 90, "duration_minutes": 30}, 0.0),
        # An invalid ISO string falls back to duration_seconds, then duration_minutes.
        ({"duration": "bad", "duration_seconds": 90, "duration_minutes": 30}, 1.5),
        ({"duration": "bad", "duration_minutes": 2.5}, 2.5),
        ({"duration_seconds": 0}, 0.0),
        # Booleans and negative numbers are rejected rather than treated as durations.
        ({"duration_seconds": True, "duration_minutes": 3}, 3.0),
        ({"duration_seconds": -5}, None),
        ({"duration_minutes": -1}, None),
        ({"duration_minutes": False}, None),
        ({}, None),
    ],
)
def test_video_duration_minutes_fallback_order(item, expected_minutes):
    minutes = _video_duration_minutes(item)
    if expected_minutes is None:
        assert minutes is None
    else:
        assert minutes is not None
        assert minutes == pytest.approx(expected_minutes)


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (None, None),
        (0, "0:00"),
        (59, "0:59"),
        (60, "1:00"),
        (3599, "59:59"),
        (3600, "1:00:00"),
        (3661, "1:01:01"),
        (90061, "25:01:01"),
    ],
)
def test_format_duration_boundaries(seconds, expected):
    assert _format_duration(seconds) == expected


@pytest.mark.parametrize(("duration", "expected_seconds"), VALID_YOUTUBE_DURATIONS)
def test_analytics_parser_agrees_with_playlist_parser_for_youtube_formats(
    duration, expected_seconds
):
    analytics_minutes = analytics_duration_minutes({"duration": duration})
    playlist_minutes = _parse_iso_duration_minutes(duration)
    assert analytics_minutes is not None and playlist_minutes is not None
    assert analytics_minutes == pytest.approx(expected_seconds / 60.0)
    assert analytics_minutes == pytest.approx(playlist_minutes)


@pytest.mark.parametrize(
    "duration", [value for value in INVALID_DURATIONS if isinstance(value, str)]
)
def test_analytics_parser_returns_none_for_invalid_strings(duration):
    assert analytics_duration_minutes({"duration": duration}) is None


def test_analytics_parser_uses_numeric_duration_seconds():
    assert analytics_duration_minutes({"duration_seconds": 90}) == pytest.approx(1.5)
    assert analytics_duration_minutes({"duration_seconds": 0}) == 0.0


def test_video_result_adds_consistent_duration_fields():
    result = _video_result({"video_id": "abcdefghijk", "duration": "PT1H2M3S"})
    assert result["duration_seconds"] == 3723
    assert result["duration_minutes"] == 62.05
    assert result["duration_formatted"] == "1:02:03"
    assert result["url"] == "https://www.youtube.com/watch?v=abcdefghijk"

    zero = _video_result({"video_id": "abcdefghijk", "duration": "P0D"})
    assert (zero["duration_seconds"], zero["duration_minutes"], zero["duration_formatted"]) == (
        0,
        0.0,
        "0:00",
    )

    invalid = _video_result({"video_id": "abcdefghijk", "duration": "not-a-duration"})
    assert invalid["duration_seconds"] is None
    assert invalid["duration_minutes"] is None
    assert invalid["duration_formatted"] is None
