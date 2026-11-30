from typing import Any, Dict, List
import pytest

from src.provider import YouTubeDataAPIV3Provider, YouTubeProviderError


class _FakeRequest:
    def __init__(self, payload: Dict[str, Any]):
        self._payload = payload

    def execute(self) -> Dict[str, Any]:
        return self._payload


class _FakeVideosResource:
    def __init__(self, items: List[Dict[str, Any]]):
        self._items = items

    def list(self, part: str, id: str) -> _FakeRequest:
        matching = [item for item in self._items if item.get("id") == id]
        return _FakeRequest({"items": matching})


class _FakeSearchResource:
    def __init__(self, items: List[Dict[str, Any]]):
        self._items = items

    def list(self, part: str, q: str, type: str, maxResults: int) -> _FakeRequest:
        return _FakeRequest({"items": self._items[:maxResults]})


class _FakeChannelsResource:
    def __init__(self, items: List[Dict[str, Any]]):
        self._items = items

    def list(self, part: str, id: str | None = None, forHandle: str | None = None) -> _FakeRequest:
        if id:
            matching = [item for item in self._items if item.get("id") == id]
        elif forHandle:
            matching = [
                item
                for item in self._items
                if (item.get("snippet") or {}).get("customUrl", "").lower() == forHandle.lower()
            ]
        else:
            matching = []
        return _FakeRequest({"items": matching})


class _FakeYouTubeClient:
    def __init__(
        self,
        video_items: List[Dict[str, Any]] | None = None,
        search_items: List[Dict[str, Any]] | None = None,
        channel_items: List[Dict[str, Any]] | None = None,
    ):
        self._video_items = video_items or []
        self._search_items = search_items or []
        self._channel_items = channel_items or []

    def videos(self) -> _FakeVideosResource:
        return _FakeVideosResource(self._video_items)

    def search(self) -> _FakeSearchResource:
        return _FakeSearchResource(self._search_items)

    def channels(self) -> _FakeChannelsResource:
        return _FakeChannelsResource(self._channel_items)


def test_extract_video_id_formats():
    provider = YouTubeDataAPIV3Provider(api_key="test-key", client=_FakeYouTubeClient())
    assert provider.extract_video_id("dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert (
        provider.extract_video_id(
            "[https://www.youtube.com/watch?v=dQw4w9WgXcQ](https://www.youtube.com/watch?v=dQw4w9WgXcQ)"
        )
        == "dQw4w9WgXcQ"
    )
    assert (
        provider.extract_video_id("[https://youtu.be/dQw4w9WgXcQ](https://youtu.be/dQw4w9WgXcQ)")
        == "dQw4w9WgXcQ"
    )
    assert (
        provider.extract_video_id(
            "[https://www.youtube.com/shorts/dQw4w9WgXcQ](https://www.youtube.com/shorts/dQw4w9WgXcQ)"
        )
        == "dQw4w9WgXcQ"
    )


def test_extract_video_id_invalid_raises():
    provider = YouTubeDataAPIV3Provider(api_key="test-key", client=_FakeYouTubeClient())
    with pytest.raises(YouTubeProviderError) as exc:
        provider.extract_video_id("not-a-valid-id")
    assert exc.value.code == "INVALID_VIDEO_ID"


def test_get_video_metadata_normalizes_fields():
    client = _FakeYouTubeClient(
        video_items=[
            {
                "id": "abc12345678",
                "snippet": {
                    "title": "Intro to Graphs",
                    "description": "Graph traversal basics",
                    "channelId": "UC1234567890123456789012",
                    "channelTitle": "CS Academy",
                    "tags": ["graphs", "bfs"],
                },
                "contentDetails": {"duration": "PT15M0S"},
            }
        ]
    )
    provider = YouTubeDataAPIV3Provider(api_key="test-key", client=client)
    meta = provider.get_video_metadata("abc12345678")
    assert meta["video_id"] == "abc12345678"
    assert meta["title"] == "Intro to Graphs"
    assert meta["duration"] == "PT15M0S"
    assert meta["tags"] == ["graphs", "bfs"]


def test_get_video_metadata_missing_raises_not_found():
    provider = YouTubeDataAPIV3Provider(
        api_key="test-key", client=_FakeYouTubeClient(video_items=[])
    )
    with pytest.raises(YouTubeProviderError) as exc:
        provider.get_video_metadata("missing1234")
    assert exc.value.code == "VIDEO_NOT_FOUND"


def test_get_channel_metadata_by_handle():
    client = _FakeYouTubeClient(
        channel_items=[
            {
                "id": "UC1234567890123456789012",
                "snippet": {
                    "title": "CS Academy",
                    "description": "Algorithms and systems",
                    "customUrl": "@csacademy",
                },
                "contentDetails": {"relatedPlaylists": {"uploads": "UU1234567890123456789012"}},
            }
        ]
    )
    provider = YouTubeDataAPIV3Provider(api_key="test-key", client=client)
    channel = provider.get_channel_metadata("@csacademy")
    assert channel["channel_id"] == "UC1234567890123456789012"
    assert channel["uploads_playlist_id"] == "UU1234567890123456789012"
