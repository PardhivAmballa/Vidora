import json as _json
from typing import Any, Dict, List

from googleapiclient.errors import HttpError
import httplib2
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
                row
                for row in self.rows
                if (row.get("snippet") or {}).get("customUrl", "").lower() == handle
            ]
        elif params.get("forUsername"):
            matches = [
                row
                for row in self.rows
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
        return _Request({"items": self.rows[: params.get("maxResults", 50)]})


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


def test_configured_timeout_is_used_for_api_key_and_oauth_transports(
    monkeypatch: pytest.MonkeyPatch,
):
    built_services: List[Dict[str, Any]] = []

    def fake_build(service: str, version: str, **kwargs: Any) -> Any:
        built_services.append({"service": service, "version": version, "kwargs": kwargs})
        return object()

    import googleapiclient.discovery
    import src.provider
    from google.oauth2.credentials import Credentials
    from google_auth_httplib2 import AuthorizedHttp

    monkeypatch.setenv("YOUTUBE_API_TIMEOUT_SECONDS", "12.5")
    monkeypatch.setattr(googleapiclient.discovery, "build", fake_build)
    monkeypatch.setattr(src.provider, "refresh_credentials", lambda credentials: credentials)

    api_provider = YouTubeDataAPIV3Provider(api_key="placeholder")
    api_provider._get_client()
    api_transport = built_services[0]["kwargs"]["http"]
    assert isinstance(api_transport, httplib2.Http)
    assert api_transport.timeout == 12.5

    credentials = Credentials(
        token="offline-test-token",
        scopes=["https://www.googleapis.com/auth/youtube.readonly"],
    )
    oauth_provider = YouTubeDataAPIV3Provider(oauth_credentials=credentials)
    oauth_provider._get_user_client()
    oauth_transport = built_services[1]["kwargs"]["http"]
    assert isinstance(oauth_transport, AuthorizedHttp)
    assert oauth_transport.http.timeout == 12.5


@pytest.mark.parametrize("timeout", ["invalid", "0", "-1", "inf", "nan"])
def test_invalid_configured_request_timeout_is_rejected(
    monkeypatch: pytest.MonkeyPatch, timeout: str
):
    monkeypatch.setenv("YOUTUBE_API_TIMEOUT_SECONDS", timeout)

    with pytest.raises(ValueError, match="positive finite number"):
        YouTubeDataAPIV3Provider(api_key="placeholder")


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
            {
                "": {
                    "items": [
                        {
                            "id": "sub1",
                            "snippet": {
                                "title": "Math Channel",
                                "description": "Math lessons",
                                "publishedAt": "2024-02-01",
                                "resourceId": {"channelId": "UC1234567890123456789012"},
                            },
                        }
                    ]
                }
            }
        )
        self.playlist_pages = _PageResource(
            {
                "": {
                    "items": [
                        {
                            "id": "pl1",
                            "snippet": {"title": "Saved lessons"},
                            "contentDetails": {"itemCount": 1},
                        }
                    ]
                }
            }
        )
        self.playlist_item_pages = _PageResource(
            {
                "": {
                    "items": [
                        {
                            "id": "pli1",
                            "snippet": {
                                "position": 0,
                                "resourceId": {"videoId": "abcdefghijk"},
                            },
                        }
                    ]
                }
            }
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
            return _PageResource(
                {
                    "": {
                        "items": [
                            {
                                "id": "playlist1",
                                "snippet": {"title": "Algorithms"},
                                "contentDetails": {"itemCount": 1},
                            }
                        ]
                    }
                }
            )

        def playlistItems(self) -> Any:
            return _PageResource(
                {
                    "": {
                        "items": [
                            {
                                "id": "playlistItem1",
                                "snippet": {
                                    "position": 0,
                                    "resourceId": {"videoId": "abcdefghijk"},
                                },
                            }
                        ]
                    }
                }
            )

        def videos(self) -> Any:
            class _HydratedVideos:
                def list(self, **params: Any) -> _Request:
                    return _Request(
                        {
                            "items": [
                                {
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
                                }
                            ]
                        }
                    )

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
        return _Request(
            {
                "items": [
                    {"snippet": {"resourceId": {"videoId": video_id}}}
                    for video_id in self.verify_ids
                ]
            }
        )


class _WriteClient:
    def __init__(self, verify_ids: List[str], timeout_first_insert: bool):
        self.items = _PlaylistItems(verify_ids, timeout_first_insert)

    def playlists(self) -> Any:
        return type(
            "Playlists", (), {"insert": lambda _self, **_params: _Request({"id": "playlist1"})}
        )()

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


def test_units_sent_uses_method_costs_and_counts_retries():
    class _ServerError(Exception):
        def __init__(self):
            super().__init__("backend error")
            self.resp = type("Response", (), {"status": 503})()

    class _FlakyRequest:
        def __init__(self):
            self.calls = 0

        def execute(self) -> Any:
            self.calls += 1
            if self.calls == 1:
                raise _ServerError()
            return {"items": []}

    provider = YouTubeDataAPIV3Provider(client=object(), read_retries=1)
    provider._execute_request(_Request({"items": []}), "search.list", read_only=True)
    provider._execute_request(_Request({"items": []}), "videos.list", read_only=True)
    assert provider.requests_sent == 2
    assert provider.units_sent == 101

    flaky = _FlakyRequest()
    provider._execute_request(flaky, "videos.list", read_only=True)
    assert flaky.calls == 2
    assert provider.requests_sent == 4
    assert provider.units_sent == 103


def test_playlist_and_subscription_activity_dates_are_kept_separately_from_upload_dates():
    class _DatedClient:
        def playlists(self) -> Any:
            return _PageResource(
                {"": {"items": [{"id": "playlist1", "snippet": {"title": "Systems"}}]}}
            )

        def playlistItems(self) -> Any:
            return _PageResource(
                {
                    "": {
                        "items": [
                            {
                                "id": "playlistItem1",
                                "snippet": {
                                    "position": 0,
                                    "publishedAt": "2026-11-01T10:00:00Z",  # when it was added to the playlist
                                    "resourceId": {"videoId": "abcdefghijk"},
                                },
                            }
                        ]
                    }
                }
            )

        def videos(self) -> Any:
            class _Videos:
                def list(self, **params: Any) -> _Request:
                    return _Request(
                        {
                            "items": [
                                {
                                    "id": params["id"],
                                    "snippet": {
                                        "title": "Raft",
                                        "publishedAt": "2019-05-01T00:00:00Z",
                                    },
                                    "contentDetails": {"duration": "PT8M"},
                                }
                            ]
                        }
                    )

            return _Videos()

    provider = YouTubeDataAPIV3Provider(client=_DatedClient())
    video = provider.get_user_playlists()[0]["videos"][0]
    assert video["added_to_playlist_at"] == "2026-11-01T10:00:00Z"
    assert video["published_at"] == "2019-05-01T00:00:00Z"

    subscription = YouTubeDataAPIV3Provider._normalize_subscription(
        {
            "id": "sub1",
            "snippet": {
                "title": "Systems Lab",
                "publishedAt": "2026-10-05T08:00:00Z",
                "resourceId": {"channelId": "UC1234567890123456789012"},
            },
        }
    )
    assert subscription["subscribed_at"] == "2026-10-05T08:00:00Z"
    assert subscription["published_at"] == "2026-10-05T08:00:00Z"


# --- NFR-SEC-1: provider error messages must not leak request URLs or credentials -----

# Built at runtime so no credential-shaped literal exists in source (keeps the CI secret scan clean).
_FAKE_API_KEY = "AIza" + "Q" * 35
_FAKE_ACCESS_TOKEN = "ya29" + "." + "FakeAccessToken_for-tests.123"
_REQUEST_URI = (
    "https://youtube.googleapis.com/youtube/v3/videos"
    f"?part=snippet%2CcontentDetails&id=abcdefghijk&key={_FAKE_API_KEY}&alt=json"
)


def _http_error(status: int, content: bytes, reason: str = "") -> HttpError:
    info: Dict[str, Any] = {"status": status}
    if reason:
        info["reason"] = reason
    return HttpError(httplib2.Response(info), content, uri=_REQUEST_URI)


def _assert_no_leak(text: str) -> None:
    assert _FAKE_API_KEY not in text
    assert "key=" + _FAKE_API_KEY[:4] not in text
    assert "https://" not in text and "http://" not in text


def test_non_json_http_error_does_not_leak_key_or_url():
    error = _http_error(502, b"<html><body>Bad Gateway</body></html>", reason="Bad Gateway")
    assert _FAKE_API_KEY in str(error)  # Google's own text contains the key-bearing URL
    mapped = YouTubeDataAPIV3Provider._mapped_api_error(error, "videos.list")
    assert mapped.code == "YOUTUBE_API_ERROR"
    assert mapped.recoverable is True
    assert "502" in mapped.message and "Bad Gateway" in mapped.message
    assert "videos.list" in mapped.message
    _assert_no_leak(mapped.message)


def test_json_http_errors_keep_codes_and_messages_without_leaking():
    quota = _http_error(
        403,
        _json.dumps(
            {
                "error": {
                    "code": 403,
                    "message": "The request cannot be completed because you have exceeded your quota.",
                    "errors": [{"reason": "quotaExceeded"}],
                }
            }
        ).encode(),
    )
    not_found = _http_error(
        404,
        _json.dumps(
            {
                "error": {
                    "code": 404,
                    "message": "Video not found.",
                    "errors": [{"reason": "notFound"}],
                }
            }
        ).encode(),
    )
    no_message = _http_error(500, _json.dumps({"error": {"code": 500}}).encode())

    mapped_quota = YouTubeDataAPIV3Provider._mapped_api_error(quota, "search.list")
    mapped_not_found = YouTubeDataAPIV3Provider._mapped_api_error(not_found, "videos.list")
    mapped_no_message = YouTubeDataAPIV3Provider._mapped_api_error(no_message, "videos.list")

    assert mapped_quota.code == "QUOTA_EXCEEDED"
    assert mapped_not_found.code == "NOT_FOUND"
    assert "Video not found." in mapped_not_found.message
    assert mapped_no_message.code == "YOUTUBE_API_ERROR"
    status, reasons, _ = YouTubeDataAPIV3Provider._error_details(quota)
    assert (status, reasons) == (403, {"quotaexceeded"})
    for mapped in (mapped_quota, mapped_not_found, mapped_no_message):
        _assert_no_leak(mapped.message)


def test_generic_exception_with_key_url_and_bare_key_is_sanitized():
    error = RuntimeError(
        f"connection reset while requesting {_REQUEST_URI}; retry key={_FAKE_API_KEY[::-1]} "
        f"configured key {_FAKE_API_KEY}"
    )
    mapped = YouTubeDataAPIV3Provider._mapped_api_error(error, "videos.list")
    assert mapped.code == "YOUTUBE_API_ERROR"
    _assert_no_leak(mapped.message)
    assert _FAKE_API_KEY[::-1] not in mapped.message
    assert "[request URL removed]" in mapped.message
    assert "key=[REDACTED]" in mapped.message


def test_tool_error_output_contains_no_secret_or_request_url():
    import asyncio

    import src.server as server_mod
    from src.quota import QuotaAndCacheService

    class _FailingClient:
        def videos(self) -> "_FailingClient":
            return self

        def list(self, **_params: Any) -> _Request:
            return _Request(
                error=_http_error(502, b"<html>Bad Gateway</html>", reason="Bad Gateway")
            )

    provider = YouTubeDataAPIV3Provider(client=_FailingClient(), read_retries=0)
    server_mod.configure_services(
        provider=provider, quota_service=QuotaAndCacheService(daily_limit=10000, safety_reserve=0)
    )
    with pytest.raises(ValueError) as raised:
        asyncio.run(server_mod.handle_call_tool("get_similar_videos", {"video_id": "abcdefghijk"}))
    message = str(raised.value)
    assert message.startswith("Provider error (YOUTUBE_API_ERROR)")
    _assert_no_leak(message)


def test_error_type_detection_still_works_after_sanitizing():
    quota_text = _http_error(403, b"Daily Limit Exceeded: quota exhausted for this project")
    signup_text = _http_error(403, b"youtubeSignupRequired: create a channel first")
    mapped_quota = YouTubeDataAPIV3Provider._mapped_api_error(quota_text, "search.list")
    mapped_signup = YouTubeDataAPIV3Provider._mapped_api_error(signup_text, "playlists.insert")
    assert mapped_quota.code == "QUOTA_EXCEEDED"
    assert mapped_signup.code == "CHANNEL_REQUIRED"


def test_fake_oauth_access_token_is_redacted():
    error = RuntimeError(f"token refresh failed: Bearer {_FAKE_ACCESS_TOKEN} was rejected")
    mapped = YouTubeDataAPIV3Provider._mapped_api_error(
        error, "playlists.insert", authenticated=True
    )
    assert _FAKE_ACCESS_TOKEN not in mapped.message
    assert "ya29" + "." not in mapped.message
    assert "[REDACTED]" in mapped.message


class _RecordingSearch(_Search):
    def __init__(self, rows: List[Dict[str, Any]]):
        super().__init__(rows)
        self.calls: List[Dict[str, Any]] = []

    def list(self, **params: Any) -> _Request:
        self.calls.append(params)
        return super().list(**params)


class _RecordingChannels(_Channels):
    def __init__(self, rows: List[Dict[str, Any]]):
        super().__init__(rows)
        self.calls: List[Dict[str, Any]] = []

    def list(self, **params: Any) -> _Request:
        self.calls.append(params)
        return super().list(**params)


def _recording_channel_client(
    channels: List[Dict[str, Any]], search: List[Dict[str, Any]]
) -> _ChannelClient:
    client = _ChannelClient([], [])
    client._channels = _RecordingChannels(channels)
    client._search = _RecordingSearch(search)
    return client


def test_search_candidate_channels_builds_channel_search_request():
    client = _recording_channel_client(
        [_channel("UC1234567890123456789012", "Math", "@math")],
        [{"id": {"kind": "youtube#channel", "channelId": "UC1234567890123456789012"}}],
    )
    provider = YouTubeDataAPIV3Provider(client=client)
    provider.search_candidate_channels("  Google Developers  ", max_results=500)

    assert client._search.calls == [
        {"part": "snippet", "q": "Google Developers", "type": "channel", "maxResults": 50}
    ]
    assert client._channels.calls == [
        {"part": "snippet,contentDetails", "id": "UC1234567890123456789012"}
    ]


def test_search_candidate_channels_empty_search_skips_hydration():
    client = _recording_channel_client([_channel("UC1234567890123456789012", "Math", "@math")], [])
    provider = YouTubeDataAPIV3Provider(client=client)

    assert provider.search_candidate_channels("nothing matches") == []
    assert len(client._search.calls) == 1
    assert client._channels.calls == []
    assert provider.requests_sent == 1


def test_search_candidate_channels_keeps_search_order_drops_missing_and_duplicates():
    first, second, missing = (
        "UCbbbbbbbbbbbbbbbbbbbbbb",
        "UCaaaaaaaaaaaaaaaaaaaaaa",
        "UCcccccccccccccccccccccc",
    )
    client = _recording_channel_client(
        # Hydration returns channels in a different order and omits the terminated one.
        [_channel(second, "Second", "@second"), _channel(first, "First", "@first")],
        [
            {"id": {"channelId": first}},
            {"id": {"channelId": missing}},
            {"id": {"channelId": second}},
            {"id": {"channelId": first}},
            {"id": {"kind": "youtube#channel"}},
        ],
    )
    results = YouTubeDataAPIV3Provider(client=client).search_candidate_channels("science")

    assert [item["channel_id"] for item in results] == [first, second]
    assert [call["id"] for call in client._channels.calls] == [f"{first},{missing},{second}"]


def test_rejected_access_token_is_refreshed_and_request_retried(monkeypatch, tmp_path):
    """D-14 regression (NFR-SEC-3): a 401 on real Google credentials refreshes once and retries."""
    from google.oauth2.credentials import Credentials

    monkeypatch.setenv("GOOGLE_OAUTH_TOKEN_FILE", str(tmp_path / "token.json"))
    refreshes: List[bool] = []

    def fake_refresh(self: Any, _request: Any) -> None:
        refreshes.append(True)
        self.token = "new-token"

    monkeypatch.setattr(Credentials, "refresh", fake_refresh)

    class _Unauthorized(Exception):
        resp = type("Response", (), {"status": 401})()

    class _RejectOnce:
        calls = 0

        def execute(self) -> Dict[str, Any]:
            self.calls += 1
            if self.calls == 1:
                raise _Unauthorized("Invalid Credentials")
            return {"items": []}

    provider = YouTubeDataAPIV3Provider(
        oauth_credentials=Credentials(token="old-token", refresh_token="fake-refresh")
    )
    request = _RejectOnce()
    assert provider._execute_request(request, "videos.list", authenticated=True) == {"items": []}
    assert refreshes == [True]
    assert request.calls == 2
    assert provider.requests_sent == 2
