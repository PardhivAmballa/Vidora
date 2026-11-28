from typing import Any, Dict, List

import pytest

from src.provider import YouTubeDataAPIV3Provider, YouTubeProviderError


class _Request:
    def __init__(self, value: Any = None, error: Exception | None = None):
        self.value = value
        self.error = error

    def execute(self) -> Any:
        if self.error:
            raise self.error
        return self.value


class _Channels:
    def __init__(self, rows: List[Dict[str, Any]]):
        self.rows = rows

    def list(self, **params: Any) -> _Request:
        channel_ids = set((params.get("id") or "").split(","))
        if params.get("id"):
            matches = [row for row in self.rows if row.get("id") in channel_ids]
        elif params.get("forHandle"):
            handle = params["forHandle"].lower()
            matches = [
                row for row in self.rows
                if (row.get("snippet") or {}).get("customUrl", "").lower() == handle
            ]
        elif params.get("forUsername"):
            matches = [
                row for row in self.rows
                if (row.get("snippet") or {}).get("customUrl", "").lower()
                == params["forUsername"].lower()
            ]
        else:
            matches = []
        return _Request({"items": matches})


class _Search:
    def __init__(self, rows: List[Dict[str, Any]]):
        self.rows = rows

    def list(self, **params: Any) -> _Request:
        return _Request({"items": self.rows[:params.get("maxResults", 50)]})


class _ChannelClient:
    def __init__(self, channels: List[Dict[str, Any]], search: List[Dict[str, Any]]):
        self._channels = _Channels(channels)
        self._search = _Search(search)

    def channels(self) -> _Channels:
        return self._channels

    def search(self) -> _Search:
        return self._search


def _channel(channel_id: str, title: str, handle: str) -> Dict[str, Any]:
    return {
        "id": channel_id,
        "snippet": {
            "title": title,
            "description": f"{title} educational videos",
            "customUrl": handle,
        },
        "contentDetails": {"relatedPlaylists": {"uploads": f"UU{channel_id[2:]}"}},
    }


def test_channel_resolution_accepts_supported_urls_and_aliases():
    client = _ChannelClient(
        [_channel("UC1234567890123456789012", "Math", "@math")],
        [{"id": {"channelId": "UC1234567890123456789012"}}],
    )
    provider = YouTubeDataAPIV3Provider(client=client)

    for identifier in (
        "UC1234567890123456789012",
        "@math",
        "https://www.youtube.com/channel/UC1234567890123456789012",
        "https://www.youtube.com/@math",
        "https://www.youtube.com/user/@math",
    ):
        resolved = provider.resolve_channel_identifier(identifier)
        assert resolved["channel_id"] == "UC1234567890123456789012"
        assert resolved["url"] == "https://www.youtube.com/channel/UC1234567890123456789012"
    assert provider.resolve_channel_identifier("https://www.youtube.com/c/math")["title"] == "Math"


def test_channel_resolution_reports_not_found_and_invalid_identifiers():
    provider = YouTubeDataAPIV3Provider(client=_ChannelClient([], []))
    with pytest.raises(YouTubeProviderError) as missing:
        provider.resolve_channel_identifier("UC1234567890123456789012")
    assert missing.value.code == "CHANNEL_NOT_FOUND"

    with pytest.raises(YouTubeProviderError) as invalid:
        provider.resolve_channel_identifier("https://example.com/channel/UC1234567890123456789012")
    assert invalid.value.code == "INVALID_CHANNEL_ID"


def test_search_candidate_channels_hydrates_normalized_metadata():
    first = _channel("UC1234567890123456789012", "Math", "@math")
    second = _channel("UCabcdefghijklmnopqrstuv", "Physics", "@physics")
    client = _ChannelClient(
        [first, second],
        [
            {"id": {"channelId": first["id"]}},
            {"id": {"channelId": second["id"]}},
        ],
    )
    results = YouTubeDataAPIV3Provider(client=client).search_candidate_channels("science")
    assert [item["title"] for item in results] == ["Math", "Physics"]
    assert results[0]["uploads_playlist_id"] == "UU1234567890123456789012"
    assert results[1]["url"].endswith(second["id"])


def test_user_library_requires_oauth_with_actionable_message():
    provider = YouTubeDataAPIV3Provider(api_key="public-key")
    with pytest.raises(YouTubeProviderError) as exc:
        provider.get_user_liked_videos()
    assert exc.value.code == "AUTH_REQUIRED"
    assert exc.value.message == (
        "OAuth authorization is missing, expired, or revoked. Please re-authorize."
    )


def test_expired_oauth_refresh_failure_requires_reauthorization():
    class _ExpiredCredentials:
        valid = False
        expired = True
        refresh_token = "fake-refresh-token"
        scopes = ["https://www.googleapis.com/auth/youtube.readonly"]

        def refresh(self, _request: Any) -> None:
            raise RuntimeError("invalid_grant")

    provider = YouTubeDataAPIV3Provider(oauth_credentials=_ExpiredCredentials())
    with pytest.raises(YouTubeProviderError) as exc:
        provider.get_user_liked_videos()
    assert exc.value.code == "AUTH_REQUIRED"
    assert exc.value.message == (
        "OAuth authorization is missing, expired, or revoked. Please re-authorize."
    )


def test_api_quota_and_rate_limit_errors_have_distinct_codes():
    class _APIError(Exception):
        def __init__(self, status: int, reason: str):
            super().__init__(reason)
            self.resp = type("Response", (), {"status": status})()
            self.error_details = [{"reason": reason}]

    provider = YouTubeDataAPIV3Provider(client=object(), read_retries=0)
    with pytest.raises(YouTubeProviderError) as quota:
        provider._execute_request(
            _Request(error=_APIError(403, "quotaExceeded")),
            "videos.list",
            read_only=True,
        )
    with pytest.raises(YouTubeProviderError) as limited:
        provider._execute_request(
            _Request(error=_APIError(429, "rateLimitExceeded")),
            "search.list",
            read_only=True,
        )
    assert quota.value.code == "QUOTA_EXCEEDED"
    assert limited.value.code == "RATE_LIMITED"


def test_http_error_mapping_distinguishes_non_auth_errors():
    class _FakeError(Exception):
        def __init__(self, status: int, reason: str, details: str = ""):
            super().__init__(details or reason)
            self.resp = type("Response", (), {"status": status})()
            self.error_details = [{"reason": reason, "message": details or reason}]

    # 403 Forbidden (not auth required)
    forbidden = YouTubeDataAPIV3Provider._mapped_api_error(
        _FakeError(403, "forbidden", "Private video or disabled likes"),
        "videos.list",
        authenticated=True,
    )
    assert forbidden.code == "FORBIDDEN"
    assert "forbidden" in forbidden.message.lower()

    # 403 Scope / Insufficient permissions
    scope_err = YouTubeDataAPIV3Provider._mapped_api_error(
        _FakeError(403, "insufficientPermissions", "Insufficient authentication scopes"),
        "videos.list",
        authenticated=True,
    )
    assert scope_err.code == "INSUFFICIENT_PERMISSIONS"

    # 403 Channel required on read operation (not just playlist write)
    channel_err = YouTubeDataAPIV3Provider._mapped_api_error(
        _FakeError(403, "youtubeSignupRequired", "User has no channel"),
        "videos.list",
        authenticated=True,
    )
    assert channel_err.code == "CHANNEL_REQUIRED"

    # 404 Not Found
    not_found = YouTubeDataAPIV3Provider._mapped_api_error(
        _FakeError(404, "videoNotFound", "The video was not found"),
        "videos.list",
        authenticated=True,
    )
    assert not_found.code == "NOT_FOUND"

    # 400 Bad Request
    bad_req = YouTubeDataAPIV3Provider._mapped_api_error(
        _FakeError(400, "badRequest", "Invalid parameter filter"),
        "videos.list",
        authenticated=True,
    )
    assert bad_req.code == "INVALID_REQUEST"


def test_api_client_and_user_client_isolation(monkeypatch: pytest.MonkeyPatch):
    built_services: List[Dict[str, Any]] = []

    def fake_build(service: str, version: str, **kwargs: Any) -> Any:
        built_services.append({"service": service, "kwargs": kwargs})
        client_obj = type("FakeClient", (), {})()
        return client_obj

    import googleapiclient.discovery

    monkeypatch.setattr(googleapiclient.discovery, "build", fake_build)

    class _ValidUserCreds:
        valid = True
        expired = False
        refresh_token = "dummy-refresh"
        scopes = ["https://www.googleapis.com/auth/youtube.readonly"]

    provider = YouTubeDataAPIV3Provider(
        api_key="test-api-key",
        oauth_credentials=_ValidUserCreds(),
    )

    # First initialize the API key client via public call
    api_client = provider._get_client()
    assert "developerKey" in built_services[0]["kwargs"]
    assert built_services[0]["kwargs"]["developerKey"] == "test-api-key"

    # Then initialize user client for authenticated call
    user_client = provider._get_user_client()
    assert "credentials" in built_services[1]["kwargs"]
    assert built_services[1]["kwargs"]["credentials"] is not None
    assert api_client is not user_client


class _PageResource:
    def __init__(self, pages: Dict[str, Dict[str, Any]]):
        self.pages = pages
        self.calls: List[Dict[str, Any]] = []

    def list(self, **params: Any) -> _Request:
        self.calls.append(params)
        return _Request(self.pages.get(params.get("pageToken", ""), {"items": []}))


class _LibraryClient:
    def __init__(self):
        self.video_pages = _PageResource(
            {
                "": {
                    "items": [
                        {
                            "id": "abcdefghijk",
                            "snippet": {"title": "Liked one", "publishedAt": "2024-01-01"},
                            "contentDetails": {"duration": "PT5M"},
                        }
                    ],
                    "nextPageToken": "next",
                },
                "next": {
                    "items": [
                        {
                            "id": "12345678901",
                            "snippet": {"title": "Liked two"},
                            "contentDetails": {"duration": "PT6M"},
                        }
                    ]
                },
            }
        )
        self.subscription_pages = _PageResource(
            {"": {"items": [{"id": "sub1", "snippet": {
                "title": "Math Channel",
                "description": "Math lessons",
                "publishedAt": "2024-02-01",
                "resourceId": {"channelId": "UC1234567890123456789012"},
            }}]}}
        )
        self.playlist_pages = _PageResource(
            {"": {"items": [{
                "id": "pl1",
                "snippet": {"title": "Saved lessons"},
                "contentDetails": {"itemCount": 1},
            }]}}
        )
        self.playlist_item_pages = _PageResource(
            {"": {"items": [{
                "id": "pli1",
                "snippet": {
                    "position": 0,
                    "resourceId": {"videoId": "abcdefghijk"},
                },
            }]}}
        )

    def videos(self) -> _PageResource:
        return self.video_pages

    def subscriptions(self) -> _PageResource:
        return self.subscription_pages

    def playlists(self) -> _PageResource:
        return self.playlist_pages

    def playlistItems(self) -> _PageResource:
        return self.playlist_item_pages


def test_user_collections_paginate_and_normalize_without_watch_history():
    client = _LibraryClient()
    provider = YouTubeDataAPIV3Provider(client=client)
    liked = provider.get_user_liked_videos()
    subscriptions = provider.get_user_subscriptions()
    playlists = provider.get_user_playlists(include_videos=False)

    assert [item["video_id"] for item in liked] == ["abcdefghijk", "12345678901"]
    assert liked[0]["duration"] == "PT5M"
    assert len(client.video_pages.calls) == 2
    assert client.video_pages.calls[0]["myRating"] == "like"
    assert subscriptions[0]["channel_id"] == "UC1234567890123456789012"
    assert subscriptions[0]["published_at"] == "2024-02-01"
    assert playlists[0]["playlist_id"] == "pl1"
    assert "watch_history" not in liked[0]


def test_playlist_collection_hydrates_playlist_item_video_metadata():
    class _PlaylistReadClient:
        def playlists(self) -> Any:
            return _PageResource({"": {"items": [{
                "id": "playlist1",
                "snippet": {"title": "Algorithms"},
                "contentDetails": {"itemCount": 1},
            }]}})

        def playlistItems(self) -> Any:
            return _PageResource({"": {"items": [{
                "id": "playlistItem1",
                "snippet": {
                    "position": 0,
                    "resourceId": {"videoId": "abcdefghijk"},
                },
            }]}})

        def videos(self) -> Any:
            class _HydratedVideos:
                def list(self, **params: Any) -> _Request:
                    return _Request({"items": [{
                        "id": params["id"],
                        "snippet": {
                            "title": "Algorithms lesson",
                            "channelId": "UC1234567890123456789012",
                            "channelTitle": "CS Academy",
                            "categoryId": "27",
                            "tags": ["graphs"],
                            "defaultLanguage": "en",
                        },
                        "contentDetails": {"duration": "PT8M"},
                    }]})

            return _HydratedVideos()

    playlist = YouTubeDataAPIV3Provider(client=_PlaylistReadClient()).get_user_playlists()[0]
    assert playlist["videos"][0]["video_id"] == "abcdefghijk"
    assert playlist["videos"][0]["duration"] == "PT8M"
    assert playlist["videos"][0]["category_id"] == "27"
    assert playlist["videos"][0]["default_language"] == "en"
    assert playlist["videos"][0]["playlist_position"] == 0
    assert playlist["unavailable_video_ids"] == []


class _PlaylistItems:
    def __init__(self, verify_ids: List[str], timeout_first_insert: bool):
        self.verify_ids = verify_ids
        self.timeout_first_insert = timeout_first_insert
        self.insert_calls = 0
        self.list_calls = 0

    def insert(self, **params: Any) -> _Request:
        self.insert_calls += 1
        if self.timeout_first_insert and self.insert_calls == 1:
            return _Request(error=TimeoutError("timeout"))
        return _Request({"id": f"item{self.insert_calls}"})

    def list(self, **params: Any) -> _Request:
        self.list_calls += 1
        return _Request({
            "items": [
                {"snippet": {"resourceId": {"videoId": video_id}}}
                for video_id in self.verify_ids
            ]
        })


class _WriteClient:
    def __init__(self, verify_ids: List[str], timeout_first_insert: bool):
        self.items = _PlaylistItems(verify_ids, timeout_first_insert)

    def playlists(self) -> Any:
        return type("Playlists", (), {
            "insert": lambda _self, **_params: _Request({"id": "playlist1"})
        })()

    def playlistItems(self) -> _PlaylistItems:
        return self.items


def test_uncertain_insert_is_verified_before_retry_and_avoids_duplicate():
    video_id = "abcdefghijk"
    client = _WriteClient([video_id], timeout_first_insert=True)
    result = YouTubeDataAPIV3Provider(client=client).create_playlist_and_add_videos(
        "Lessons", [video_id]
    )
    assert result["status"] == "completed"
    assert result["added_video_ids"] == [video_id]
    assert client.items.insert_calls == 1
    assert client.items.list_calls == 1


def test_uncertain_insert_retries_only_after_verification_shows_absent():
    client = _WriteClient([], timeout_first_insert=True)
    result = YouTubeDataAPIV3Provider(client=client).create_playlist_and_add_videos(
        "Lessons", ["abcdefghijk"]
    )
    assert result["status"] == "completed"
    assert result["added_video_ids"] == ["abcdefghijk"]
    assert client.items.insert_calls == 2
    assert client.items.list_calls == 1


def test_nontransient_video_failure_reports_partial_playlist_completion():
    class _PartialItems(_PlaylistItems):
        def insert(self, **params: Any) -> _Request:
            self.insert_calls += 1
            if self.insert_calls == 2:
                return _Request(
                    error=YouTubeProviderError(
                        "VIDEO_UNAVAILABLE",
                        "The selected video is unavailable.",
                    )
                )
            return _Request({"id": f"item{self.insert_calls}"})

    class _PartialClient(_WriteClient):
        def __init__(self):
            super().__init__([], timeout_first_insert=False)
            self.items = _PartialItems([], timeout_first_insert=False)

    client = _PartialClient()
    result = YouTubeDataAPIV3Provider(client=client).create_playlist_and_add_videos(
        "Lessons",
        ["abcdefghijk", "12345678901"],
    )

    assert result["status"] == "partially_completed"
    assert result["added_video_ids"] == ["abcdefghijk"]
    assert result["failed_videos"][0]["video_id"] == "12345678901"


def test_unverifiable_uncertain_insert_is_not_retried_and_reports_uncertain():
    class _UnavailableVerificationItems(_PlaylistItems):
        def list(self, **params: Any) -> _Request:
            self.list_calls += 1
            return _Request(error=TimeoutError("verification timed out"))

    class _UnavailableVerificationClient(_WriteClient):
        def __init__(self):
            super().__init__([], timeout_first_insert=False)
            self.items = _UnavailableVerificationItems(
                [],
                timeout_first_insert=True,
            )

    client = _UnavailableVerificationClient()
    result = YouTubeDataAPIV3Provider(
        client=client,
        read_retries=0,
    ).create_playlist_and_add_videos("Lessons", ["abcdefghijk"])

    assert result["status"] == "uncertain"
    assert client.items.insert_calls == 1
    assert client.items.list_calls == 1
