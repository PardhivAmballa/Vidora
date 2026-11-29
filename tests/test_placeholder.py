import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.provider import BaseYouTubeProvider
from src.quota import QuotaAndCacheService
from src.server import configure_services, handle_call_tool, handle_list_tools


class _StubProvider(BaseYouTubeProvider):
    def extract_video_id(self, video_id_or_url: str) -> str:
        return video_id_or_url

    def get_video_metadata(self, video_id_or_url: str) -> Dict[str, Any]:
        return {
            "video_id": video_id_or_url,
            "title": "Python basics",
            "description": "Python programming tutorial",
        }

    def search_candidate_videos(self, query: str, max_results: int = 10) -> List[Dict[str, Any]]:
        return [
            {
                "video_id": "candidate01",
                "title": "Python basics tutorial",
                "description": "Learn Python programming",
                "duration": "PT10M0S",
            }
        ][:max_results]

    def get_channel_metadata(self, channel_identifier: str) -> Dict[str, Any]:
        return {"channel_id": channel_identifier, "title": "Python Academy"}


def _configure_test_services() -> None:
    configure_services(
        provider=_StubProvider(),
        quota_service=QuotaAndCacheService(daily_limit=1000, safety_reserve=100),
    )


def test_list_tools_exposes_current_server_capabilities():
    """The server should expose the complete supported tool surface."""
    tools = asyncio.run(handle_list_tools())

    assert [tool.name for tool in tools] == [
        "get_similar_videos",
        "get_similar_channels",
        "get_recommendations",
        "analyse_library",
        "create_constrained_playlist",
        "delete_user_data",
    ]

    tool_map = {tool.name: tool for tool in tools}
    assert tool_map["get_similar_videos"].input_schema["required"] == ["video_id"]
    # Proposing still requires topic and total_duration_minutes (checked by the handler);
    # confirming needs only proposal_id and confirmed=true, so the schema requires nothing.
    assert tool_map["create_constrained_playlist"].input_schema["required"] == []
    assert tool_map["get_recommendations"].input_schema.get("required", []) == []


def test_get_similar_videos_accepts_video_id_and_returns_stub_result():
    """Current implementation supports the staged stub contract for FR-1."""
    _configure_test_services()
    response = asyncio.run(
        handle_call_tool("get_similar_videos", {"video_id": "dQw4w9WgXcQ"})
    )

    assert len(response) == 1
    data = json.loads(response[0].text)
    assert data["source_video_id"] == "dQw4w9WgXcQ"
    assert isinstance(data["similar_videos"], list) and data["similar_videos"]
    assert "similarity_score" in data["similar_videos"][0]


def test_create_constrained_playlist_requires_topic_before_writing():
    """The playlist workflow must require a topic before generating a proposal."""
    with pytest.raises(ValueError, match="Missing or invalid required parameter: topic"):
        asyncio.run(handle_call_tool("create_constrained_playlist", {"total_duration_minutes": 60}))


def test_create_constrained_playlist_returns_confirmation_required_stub():
    """Current Stage 1 implementation should show a proposal and wait for explicit user confirmation."""
    _configure_test_services()
    response = asyncio.run(
        handle_call_tool(
            "create_constrained_playlist",
            {"topic": "Python basics", "total_duration_minutes": 60},
        )
    )

    assert len(response) == 1
    data = json.loads(response[0].text)
    assert data["status"] == "awaiting_confirmation"
    assert data["proposal"]["topic"] == "Python basics"


def test_unknown_tool_raises_clear_error():
    """Unknown tool calls should fail with a clear, explicit validation error."""
    with pytest.raises(ValueError, match="Unknown tool requested"):
        asyncio.run(handle_call_tool("not_a_real_tool", {"sample": "value"}))