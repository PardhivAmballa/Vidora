"""TQ-3 end-to-end tests: a real MCP client drives the real Vidora server over stdio.

Each test starts ``tests/_e2e_server.py`` as a separate process and talks to it with the
MCP SDK's ``ClientSession`` over ``stdio_client``. Only YouTube's HTTP layer is faked
(see ``tests/_e2e_fake_youtube.py``); network access is blocked inside the server process.
"""

import asyncio
import copy
import json
import os
from pathlib import Path
import sys
from typing import Any, Awaitable, Callable, Dict, List, Optional

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.shared.exceptions import MCPError

TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent
LAUNCHER = TESTS_DIR / "_e2e_server.py"
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from _e2e_fake_youtube import (  # noqa: E402
    BAKING_DAILY,
    CONSENSUS_ACADEMY,
    CREATED_PLAYLIST_ID,
    LECTURE_HALL,
    SYSTEMS_LAB,
)

SENSITIVE_PREFIXES = ("YOUTUBE_API_KEY", "VIDORA_SQLITE_PATH", "GOOGLE_OAUTH_", "VIDORA_E2E_")
ALREADY_IN_LIBRARY = {"e2eSource01", "e2eRaftDeep", "e2eRaftLec2", "e2eDistLect"}
PLAYLIST_REQUEST = {
    "topic": "Raft consensus lectures",
    "total_duration_minutes": 30,
    "max_video_length_minutes": 15,
    "language": "en",
}


# --- helpers ------------------------------------------------------------------------


def _server_env(tmp_path: Path, scenario: str, daily_limit: Optional[int]) -> Dict[str, str]:
    """Copy the environment without credentials, then add test-only settings."""
    env = {
        name: value for name, value in os.environ.items() if not name.startswith(SENSITIVE_PREFIXES)
    }
    env.update(
        {
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONIOENCODING": "utf-8",
            "GOOGLE_OAUTH_TOKEN_FILE": str(tmp_path / "missing-oauth-token.json"),
            "VIDORA_E2E_SCENARIO": scenario,
            "VIDORA_E2E_CALL_LOG": str(tmp_path / "youtube-calls.jsonl"),
        }
    )
    if daily_limit is not None:
        env["VIDORA_E2E_DAILY_LIMIT"] = str(daily_limit)
    return env


def run_session(
    tmp_path: Path,
    body: Callable[[ClientSession], Awaitable[Any]],
    scenario: str = "normal",
    daily_limit: Optional[int] = None,
) -> Any:
    """Start the server process, open a real MCP session, and run ``body`` against it."""

    async def _main() -> Any:
        params = StdioServerParameters(
            command=sys.executable,
            args=[str(LAUNCHER)],
            env=_server_env(tmp_path, scenario, daily_limit),
            cwd=str(ROOT),
        )
        with open(tmp_path / "server-stderr.log", "w", encoding="utf-8") as errlog:
            async with stdio_client(params, errlog=errlog) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    return await body(session)

    return asyncio.run(_main())


def youtube_calls(tmp_path: Path) -> List[Dict[str, Any]]:
    """Return executed fake-YouTube requests (excluding the launcher's startup record)."""
    path = tmp_path / "youtube-calls.jsonl"
    if not path.is_file():
        return []
    entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return [entry for entry in entries if "event" not in entry]


def assert_isolated(tmp_path: Path) -> None:
    """Check the server process ran with network blocked and no credentials or SQLite."""
    first = json.loads(
        (tmp_path / "youtube-calls.jsonl").read_text(encoding="utf-8").splitlines()[0]
    )
    assert first["event"] == "server_started"
    assert first["network_blocked"] is True
    assert first["sensitive_env_present"] == []
    assert first["oauth_token_file_exists"] is False
    assert first["sqlite_enabled"] is False


def inserts(tmp_path: Path) -> List[Dict[str, Any]]:
    return [call for call in youtube_calls(tmp_path) if call["method"] == "insert"]


async def call_json(session: ClientSession, tool: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    result = await session.call_tool(tool, arguments)
    assert result.is_error is not True
    return json.loads(result.content[0].text)


async def read_json(session: ClientSession, uri: str) -> Dict[str, Any]:
    result = await session.read_resource(uri)
    return json.loads(result.contents[0].text)


# --- E2E-1: protocol surface and FR-1 -------------------------------------------------


def test_e2e_protocol_and_similar_videos(tmp_path):
    async def body(session: ClientSession) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        tools = (await session.list_tools()).tools
        out["tools"] = [tool.name for tool in tools]
        out["analyse_schema"] = next(
            tool for tool in tools if tool.name == "analyse_library"
        ).input_schema["properties"]
        out["resources"] = sorted(
            str(item.uri) for item in (await session.list_resources()).resources
        )
        out["quota_before"] = await read_json(session, "vidora://quota/status")

        out["similar"] = await call_json(
            session,
            "get_similar_videos",
            {"video_id": "https://www.youtube.com/watch?v=e2eSource01", "top_k": 3},
        )
        out["quota_after"] = await read_json(session, "vidora://quota/status")

        calls_before_invalid = len(youtube_calls(tmp_path))
        with pytest.raises(MCPError) as invalid:
            await session.call_tool("get_similar_videos", {"video_id": "javascript:alert(1)"})
        out["invalid_error"] = str(invalid.value)
        out["calls_added_by_invalid"] = len(youtube_calls(tmp_path)) - calls_before_invalid

        with pytest.raises(MCPError) as bad_top_k:
            await session.call_tool("get_similar_videos", {"video_id": "e2eSource01", "top_k": 0})
        out["top_k_error"] = str(bad_top_k.value)

        with pytest.raises(MCPError) as missing:
            await session.call_tool("get_similar_videos", {"video_id": "e2eMissing0"})
        out["missing_error"] = str(missing.value)
        return out

    out = run_session(tmp_path, body)
    assert_isolated(tmp_path)

    assert out["tools"] == [
        "get_similar_videos",
        "get_similar_channels",
        "get_recommendations",
        "analyse_library",
        "create_constrained_playlist",
        "delete_user_data",
    ]
    assert out["analyse_schema"]["period_days"]["maximum"] == 365
    assert out["resources"] == ["vidora://playlist/proposal", "vidora://quota/status"]
    assert out["quota_before"]["used_quota"] == 0
    assert "quota_day" in out["quota_before"]

    similar = out["similar"]
    ids = [item["video_id"] for item in similar["similar_videos"]]
    scores = [item["similarity_score"] for item in similar["similar_videos"]]
    assert similar["source_video_id"] == "e2eSource01"
    assert len(ids) == 3
    assert "e2eSource01" not in ids
    assert ids[0] == "e2eRaftDeep"
    assert "e2eSourdoug" not in ids and "e2eInjectio" not in ids
    assert scores == sorted(scores, reverse=True)
    for item in similar["similar_videos"]:
        assert item["url"] == f"https://www.youtube.com/watch?v={item['video_id']}"
        assert item["duration_formatted"]
        assert item["reason"].startswith("Ranked by TF-IDF metadata cosine similarity")
    # videos.list + search.list + 1 batched candidate lookup + 3 hydration lookups.
    assert out["quota_after"]["used_quota"] == 1 + 100 + 1 + 3

    assert "valid YouTube video ID" in out["invalid_error"]
    assert out["calls_added_by_invalid"] == 0
    assert "top_k must be an integer between 1 and 25" in out["top_k_error"]
    assert "VIDEO_NOT_FOUND" in out["missing_error"]


# --- E2E-2: FR-2 ----------------------------------------------------------------------


def test_e2e_similar_channels(tmp_path):
    async def body(session: ClientSession) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        out["similar"] = await call_json(
            session, "get_similar_channels", {"channel_id": "@SystemsLab", "top_k": 5}
        )
        out["quota_after_similar"] = (await read_json(session, "vidora://quota/status"))[
            "used_quota"
        ]
        calls_before = len(youtube_calls(tmp_path))
        out["invalid"] = await call_json(
            session, "get_similar_channels", {"channel_id": "https://evil.example/x"}
        )
        out["calls_added_by_invalid"] = len(youtube_calls(tmp_path)) - calls_before
        out["quota_after_invalid"] = (await read_json(session, "vidora://quota/status"))[
            "used_quota"
        ]
        out["unknown"] = await call_json(
            session, "get_similar_channels", {"channel_id": "@NoSuchChannel"}
        )
        return out

    out = run_session(tmp_path, body)
    assert_isolated(tmp_path)

    similar = out["similar"]
    assert similar["source_channel_id"] == SYSTEMS_LAB
    assert similar["source_channel_title"] == "Systems Lab"
    ranked = [item["channel_id"] for item in similar["similar_channels"]]
    assert SYSTEMS_LAB not in ranked
    assert ranked.index(CONSENSUS_ACADEMY) < ranked.index(BAKING_DAILY)
    for item in similar["similar_channels"]:
        assert item["url"] == f"https://www.youtube.com/channel/{item['channel_id']}"
        assert item["reason"].startswith("Cosine similarity over channel title and description")
    handle_lookups = [
        call
        for call in youtube_calls(tmp_path)
        if call["resource"] == "channels" and call["params"].get("forHandle") == "@SystemsLab"
    ]
    assert len(handle_lookups) == 1

    assert out["invalid"]["code"] == "INVALID_CHANNEL_ID"
    assert out["calls_added_by_invalid"] == 0
    assert out["quota_after_invalid"] == out["quota_after_similar"]
    assert out["unknown"]["code"] == "CHANNEL_NOT_FOUND"


# --- E2E-3 / E2E-4: FR-3 ----------------------------------------------------------------


def test_e2e_recommendations(tmp_path):
    async def body(session: ClientSession) -> Dict[str, Any]:
        return await call_json(session, "get_recommendations", {"top_k": 2})

    result = run_session(tmp_path, body)
    assert_isolated(tmp_path)

    assert result["status"] == "completed"
    assert result["collection_availability"] == {
        "liked_videos": "available",
        "subscriptions": "available",
        "playlist_videos": "available",
    }
    recommended = [item["video_id"] for item in result["recommendations"]]
    assert len(recommended) == 2
    assert not ALREADY_IN_LIBRARY.intersection(recommended)
    assert result["recommendations"][0]["reason"].startswith(
        "Recommended because metadata matches your"
    )
    assert result["watch_history_used"] is False

    calls = youtube_calls(tmp_path)
    liked_pages = [
        c for c in calls if c["resource"] == "videos" and c["params"].get("myRating") == "like"
    ]
    playlist_item_pages = [
        c for c in calls if c["resource"] == "playlistItems" and c["method"] == "list"
    ]
    assert [c["params"].get("pageToken") for c in liked_pages] == [None, "1"]
    assert [c["params"].get("pageToken") for c in playlist_item_pages] == [None, "1"]


def test_e2e_recommendations_partial_collection(tmp_path):
    async def body(session: ClientSession) -> Dict[str, Any]:
        return await call_json(session, "get_recommendations", {"top_k": 2})

    result = run_session(tmp_path, body, scenario="subscriptions_forbidden")
    assert_isolated(tmp_path)

    assert result["status"] == "partial_data"
    assert result["collection_errors"]["subscriptions"]["code"] == "FORBIDDEN"
    assert result["collection_availability"]["subscriptions"] == "unavailable"
    assert result["collection_availability"]["liked_videos"] == "available"
    assert result["recommendations"]
    assert not ALREADY_IN_LIBRARY.intersection(
        item["video_id"] for item in result["recommendations"]
    )


# --- E2E-5: FR-4 ------------------------------------------------------------------------


def test_e2e_engagement_analysis(tmp_path):
    async def body(session: ClientSession) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        out["default"] = await call_json(session, "analyse_library", {})
        out["snapshot"] = await call_json(session, "analyse_library", {"compare_to_previous": True})
        out["weekly"] = await call_json(session, "analyse_library", {"period_days": 7})
        with pytest.raises(MCPError) as invalid:
            await session.call_tool("analyse_library", {"period_days": 0})
        out["invalid_error"] = str(invalid.value)
        out["partial"] = await call_json(
            session, "analyse_library", {"include_subscriptions": False}
        )
        return out

    out = run_session(tmp_path, body)
    assert_isolated(tmp_path)

    analysis = out["default"]["analysis"]
    assert analysis["item_count"] == 4
    assert analysis["top_channels"][0]["channel_id"] == SYSTEMS_LAB
    assert analysis["top_channels"][0]["count"] == 4
    assert analysis["top_channels"][0]["subscription_count"] == 1
    assert {entry["channel_id"] for entry in analysis["top_channels"]} == {
        SYSTEMS_LAB,
        LECTURE_HALL,
    }
    assert analysis["top_categories"] == [
        {"category_id": "27", "category_name": "Education", "count": 3},
        {"category_id": "28", "category_name": "Science & Technology", "count": 1},
    ]
    assert analysis["duration_preferences"]["average_minutes"] == 10.25
    assert analysis["watch_history_used"] is False

    dated = analysis["date_period_comparison"]
    assert dated["status"] == "completed"
    assert dated["period_days"] == 30
    additions = dated["playlist_additions"]
    assert (additions["current_count"], additions["previous_count"]) == (1, 1)
    subscriptions = dated["new_subscriptions"]
    assert (subscriptions["current_count"], subscriptions["previous_count"]) == (1, 0)
    assert "does not report when a video was liked" in dated["excluded"]["liked_videos"]

    assert out["snapshot"]["analysis"]["period_comparison"]["status"] == "completed"

    weekly = out["weekly"]["analysis"]["date_period_comparison"]["playlist_additions"]
    assert (weekly["current_count"], weekly["previous_count"], weekly["outside_periods_count"]) == (
        1,
        0,
        1,
    )

    assert "period_days must be an integer between 1 and 365" in out["invalid_error"]

    partial = out["partial"]["analysis"]["date_period_comparison"]
    assert partial["status"] == "incomplete"
    assert partial["new_subscriptions"]["status"] == "unavailable"
    assert "current_count" not in partial["new_subscriptions"]


# --- E2E-6: FR-5 confirmation gate and creation ----------------------------------------


def test_e2e_playlist_confirmation_and_creation(tmp_path):
    async def body(session: ClientSession) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        proposal = await call_json(session, "create_constrained_playlist", dict(PLAYLIST_REQUEST))
        out["proposal"] = proposal
        out["resource_pending"] = await read_json(session, "vidora://playlist/proposal")
        out["inserts_after_proposal"] = len(inserts(tmp_path))

        exact = {
            **PLAYLIST_REQUEST,
            "confirmed": True,
            "proposal_id": proposal["proposal_id"],
            "proposal": proposal["proposal"],
        }

        tampered_proposal = copy.deepcopy(proposal["proposal"])
        tampered_proposal["selected_videos"] = tampered_proposal["selected_videos"][:-1]
        rejections: Dict[str, str] = {}
        for label, arguments in (
            ("tampered_proposal", {**exact, "proposal": tampered_proposal}),
            ("changed_total_duration", {**exact, "total_duration_minutes": 45}),
            ("changed_language", {**exact, "language": "fr"}),
        ):
            with pytest.raises(MCPError) as rejected:
                await session.call_tool("create_constrained_playlist", arguments)
            rejections[label] = str(rejected.value)
        out["rejections"] = rejections
        out["inserts_after_rejections"] = len(inserts(tmp_path))
        out["resource_after_rejections"] = await read_json(session, "vidora://playlist/proposal")

        out["created"] = await call_json(session, "create_constrained_playlist", exact)
        out["inserts_after_create"] = len(inserts(tmp_path))

        with pytest.raises(MCPError) as replay:
            await session.call_tool("create_constrained_playlist", exact)
        out["replay_error"] = str(replay.value)
        out["inserts_after_replay"] = len(inserts(tmp_path))
        out["resource_after_create"] = await read_json(session, "vidora://playlist/proposal")
        return out

    out = run_session(tmp_path, body)
    assert_isolated(tmp_path)

    proposal = out["proposal"]
    assert proposal["status"] == "awaiting_confirmation"
    selected = proposal["proposal"]["selected_videos"]
    selected_ids = [item["video_id"] for item in selected]
    # Catalog order, filtered by length, language, Shorts and the 30-minute budget.
    assert selected_ids == ["e2eSource01", "e2eRaftDeep", "e2eInjectio"]
    assert all(item["duration_minutes"] <= 15 for item in selected)
    assert all(item["default_language"] == "en" for item in selected)
    assert proposal["proposal"]["selected_duration_minutes"] == 28
    notes = " ".join(proposal["proposal"]["constraint_notes"])
    assert "e2ePaxosRaf due to max_video_length_minutes=15" in notes
    assert "e2eDistLect because language 'en' could not be confirmed" in notes
    assert "e2eShortRaf because YouTube Shorts" in notes
    # The injected title is selected only as ordinary metadata; it confirms nothing.
    assert out["inserts_after_proposal"] == 0
    assert out["resource_pending"]["status"] == "awaiting_confirmation"
    assert out["resource_pending"]["proposal_id"] == proposal["proposal_id"]

    assert "proposal was modified after review" in out["rejections"]["tampered_proposal"]
    assert "request constraints do not match" in out["rejections"]["changed_total_duration"]
    assert "request constraints do not match" in out["rejections"]["changed_language"]
    assert out["inserts_after_rejections"] == 0
    # Failed attempts leave the original proposal pending and confirmable.
    assert out["resource_after_rejections"]["status"] == "awaiting_confirmation"
    assert out["resource_after_rejections"]["proposal_id"] == proposal["proposal_id"]

    created = out["created"]
    assert created["status"] == "completed"
    assert created["playlist_id"] == CREATED_PLAYLIST_ID
    assert created["playlist_url"] == f"https://www.youtube.com/playlist?list={CREATED_PLAYLIST_ID}"
    assert created["added_video_ids"] == selected_ids
    assert created["added_count"] == 3 and created["failed_count"] == 0

    write_calls = inserts(tmp_path)
    assert len(write_calls) == 4
    playlist_insert = write_calls[0]
    assert playlist_insert["resource"] == "playlists"
    assert playlist_insert["params"]["body"]["snippet"]["title"] == "Raft consensus lectures"
    assert playlist_insert["params"]["body"]["status"]["privacyStatus"] == "private"
    item_inserts = write_calls[1:]
    assert all(call["resource"] == "playlistItems" for call in item_inserts)
    assert [call["params"]["body"]["snippet"]["playlistId"] for call in item_inserts] == [
        CREATED_PLAYLIST_ID
    ] * 3
    assert [
        call["params"]["body"]["snippet"]["resourceId"]["videoId"] for call in item_inserts
    ] == selected_ids

    assert "missing or unrecognized proposal_id" in out["replay_error"]
    assert out["inserts_after_replay"] == out["inserts_after_create"] == 4
    assert out["resource_after_create"]["status"] == "none"


# --- E2E-7: FR-5 channel required -------------------------------------------------------


def test_e2e_playlist_channel_required(tmp_path):
    async def body(session: ClientSession) -> Dict[str, Any]:
        proposal = await call_json(session, "create_constrained_playlist", dict(PLAYLIST_REQUEST))
        return await call_json(
            session,
            "create_constrained_playlist",
            {
                **PLAYLIST_REQUEST,
                "confirmed": True,
                "proposal_id": proposal["proposal_id"],
                "proposal": proposal["proposal"],
            },
        )

    result = run_session(tmp_path, body, scenario="signup_required")
    assert_isolated(tmp_path)

    assert result["status"] == "channel_required"
    assert result["code"] == "CHANNEL_REQUIRED"
    assert result["playlist_id"] is None
    assert result["added_count"] == 0
    write_calls = inserts(tmp_path)
    assert [call["resource"] for call in write_calls] == ["playlists"]


# --- E2E-8: TQ-6 through MCP ------------------------------------------------------------


def test_e2e_quota_rejected_before_any_api_call(tmp_path):
    async def body(session: ClientSession) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        with pytest.raises(MCPError) as rejected:
            await session.call_tool("get_similar_videos", {"video_id": "e2eSource01"})
        out["error"] = str(rejected.value)
        out["quota"] = await read_json(session, "vidora://quota/status")
        return out

    out = run_session(tmp_path, body, daily_limit=150)
    assert_isolated(tmp_path)

    assert "Quota check failed" in out["error"]
    assert youtube_calls(tmp_path) == []
    assert out["quota"]["used_quota"] == 0
    assert out["quota"]["daily_limit"] == 150


# --- E2E-6b: FR-5 ID-only confirmation over stdio --------------------------------------


def test_e2e_playlist_id_only_confirmation(tmp_path):
    async def body(session: ClientSession) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        proposal = await call_json(session, "create_constrained_playlist", dict(PLAYLIST_REQUEST))
        out["proposal"] = proposal
        confirmation = {"proposal_id": proposal["proposal_id"], "confirmed": True}

        with pytest.raises(MCPError) as unconfirmed:
            await session.call_tool(
                "create_constrained_playlist", {"proposal_id": proposal["proposal_id"]}
            )
        out["unconfirmed_error"] = str(unconfirmed.value)
        out["inserts_after_unconfirmed"] = len(inserts(tmp_path))

        out["created"] = await call_json(session, "create_constrained_playlist", confirmation)
        out["inserts_after_create"] = len(inserts(tmp_path))

        with pytest.raises(MCPError) as replay:
            await session.call_tool("create_constrained_playlist", confirmation)
        out["replay_error"] = str(replay.value)
        out["inserts_after_replay"] = len(inserts(tmp_path))
        out["resource_after_create"] = await read_json(session, "vidora://playlist/proposal")
        return out

    out = run_session(tmp_path, body)
    assert_isolated(tmp_path)

    selected_ids = [item["video_id"] for item in out["proposal"]["proposal"]["selected_videos"]]
    assert selected_ids == ["e2eSource01", "e2eRaftDeep", "e2eInjectio"]

    # proposal_id without confirmed=true is not a confirmation and writes nothing.
    assert "invalid required parameter: topic" in out["unconfirmed_error"]
    assert out["inserts_after_unconfirmed"] == 0

    created = out["created"]
    assert created["status"] == "completed"
    assert created["playlist_id"] == CREATED_PLAYLIST_ID
    assert created["added_video_ids"] == selected_ids

    write_calls = inserts(tmp_path)
    assert len(write_calls) == 1 + len(selected_ids)
    assert write_calls[0]["resource"] == "playlists"
    assert write_calls[0]["params"]["body"]["snippet"]["title"] == PLAYLIST_REQUEST["topic"]
    assert write_calls[0]["params"]["body"]["status"]["privacyStatus"] == "private"
    assert [
        call["params"]["body"]["snippet"]["resourceId"]["videoId"] for call in write_calls[1:]
    ] == selected_ids

    assert "missing or unrecognized proposal_id" in out["replay_error"]
    assert out["inserts_after_replay"] == out["inserts_after_create"] == 1 + len(selected_ids)
    assert out["resource_after_create"]["status"] == "none"
