"""
YouTube Data API v3 Provider Adapter for Vidora.
Isolates external API calls, normalizes metadata, and handles errors safely.
"""

from abc import ABC, abstractmethod
import json
import logging
import math
import os
import re
import socket
import time
from typing import Any, Dict, List, Optional
from urllib.parse import unquote, urlparse

from src.oauth_auth import (
    WRITE_ACCESS_REQUIRED_MESSAGE,
    OAuthConfigurationError,
    OAuthReauthRequiredError,
    _resolve_token_path,
    load_saved_credentials,
    refresh_credentials,
)
from src.quota import YOUTUBE_API_METHOD_COSTS

logger = logging.getLogger("vidora-youtube-provider")

VIDEO_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")
CHANNEL_ID_PATTERN = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
_URL_PATTERN = re.compile(r"https?://\S+", re.IGNORECASE)
_SECRET_PARAM_PATTERN = re.compile(
    r"(?i)\b(key|api_key|access_token|refresh_token|client_secret)=[^&\s\"'<>]+"
)
_SECRET_TOKEN_PATTERN = re.compile(r"AIza[0-9A-Za-z_-]{35}|ya29\.[0-9A-Za-z_.-]+")


def _sanitize_error_text(text: str) -> str:
    """Remove request URLs and credential values from error text (NFR-SEC-1)."""
    text = _URL_PATTERN.sub("[request URL removed]", text)
    text = _SECRET_PARAM_PATTERN.sub(r"\1=[REDACTED]", text)
    return _SECRET_TOKEN_PATTERN.sub("[REDACTED]", text)


def _parse_channel_identifier(channel_identifier: str) -> tuple[str, str]:
    """Classify a channel ID, @handle, username or URL as (kind, value); reject invalid input."""
    if not channel_identifier or not isinstance(channel_identifier, str):
        raise YouTubeProviderError(
            "INVALID_CHANNEL_ID",
            "Channel identifier must be a non-empty string.",
            recoverable=False,
        )

    cleaned = channel_identifier.strip()
    if CHANNEL_ID_PATTERN.fullmatch(cleaned):
        return "channel_id", cleaned
    if cleaned.startswith("@"):
        if not re.fullmatch(r"@[A-Za-z0-9._-]+", cleaned):
            raise YouTubeProviderError(
                "INVALID_CHANNEL_ID", "Provide a valid YouTube @handle.", recoverable=False
            )
        return "handle", cleaned

    if re.match(r"^(?:www\.|m\.)?youtube\.com/", cleaned, re.IGNORECASE):
        cleaned = f"https://{cleaned}"
    parsed = urlparse(
        cleaned if "://" in cleaned else f"https://www.youtube.com/{cleaned.lstrip('/')}"
    )
    if parsed.netloc and not (
        parsed.netloc.lower() == "youtube.com" or parsed.netloc.lower().endswith(".youtube.com")
    ):
        raise YouTubeProviderError(
            "INVALID_CHANNEL_ID", "Channel URL must be a YouTube URL.", recoverable=False
        )

    path = unquote(parsed.path).strip("/")
    if path.startswith("@"):
        if not re.fullmatch(r"@[A-Za-z0-9._-]+", path):
            raise YouTubeProviderError(
                "INVALID_CHANNEL_ID", "Provide a valid YouTube @handle.", recoverable=False
            )
        return "handle", path
    segments = path.split("/") if path else []
    if len(segments) == 2 and segments[0].lower() == "channel":
        if not CHANNEL_ID_PATTERN.fullmatch(segments[1]):
            raise YouTubeProviderError(
                "INVALID_CHANNEL_ID",
                "Channel URL contains an invalid channel ID.",
                recoverable=False,
            )
        return "channel_id", segments[1]
    if len(segments) == 2 and segments[0].lower() in {"user", "c"} and segments[1]:
        kind = "username" if segments[0].lower() == "user" else "alias"
        return kind, segments[1]
    raise YouTubeProviderError(
        "INVALID_CHANNEL_ID",
        "Provide a channel ID, /channel/UC... URL, /@handle, /c/... URL, or /user/... URL.",
        recoverable=False,
    )


class YouTubeProviderError(Exception):
    """Base error raised for provider-level validation or API failures."""

    def __init__(self, code: str, message: str, recoverable: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.recoverable = recoverable


class BaseYouTubeProvider(ABC):
    """Abstract interface isolating YouTube operations from core server logic."""

    # Number of HTTP requests sent to YouTube; None when a provider does not count them.
    requests_sent: Optional[int] = None
    # Quota units those requests cost, from YOUTUBE_API_METHOD_COSTS.
    units_sent: Optional[int] = None

    @abstractmethod
    def extract_video_id(self, video_id_or_url: str) -> str:
        """Validate and extract a canonical 11-character YouTube video ID."""

    @abstractmethod
    def get_video_metadata(self, video_id_or_url: str) -> Dict[str, Any]:
        """Retrieve normalized metadata for a single video."""

    @abstractmethod
    def search_candidate_videos(self, query: str, max_results: int = 10) -> List[Dict[str, Any]]:
        """Search candidate videos using documented YouTube Data API search."""

    def get_videos_metadata(self, video_ids: List[str]) -> List[Dict[str, Any]]:
        """Fetch normalized metadata for up to 50 videos in one videos.list call."""
        raise NotImplementedError

    @abstractmethod
    def get_channel_metadata(self, channel_identifier: str) -> Dict[str, Any]:
        """Retrieve normalized metadata for a channel by ID, handle, or URL."""

    def resolve_channel_identifier(self, channel_identifier: str) -> Dict[str, Any]:
        """Resolve a YouTube channel ID, handle, or URL to normalized metadata."""
        raise NotImplementedError

    def validate_channel_identifier(self, channel_identifier: str) -> str:
        """Validate an identifier locally and return its resolution strategy."""
        kind, _ = _parse_channel_identifier(channel_identifier)
        return kind

    def search_candidate_channels(self, query: str, max_results: int = 10) -> List[Dict[str, Any]]:
        """Search and hydrate candidate channels using the official Data API."""
        raise NotImplementedError

    def get_user_liked_videos(self) -> List[Dict[str, Any]]:
        """Read all videos the authorized user has liked."""
        raise NotImplementedError

    def check_authorization(self, write: bool = False) -> None:
        """Validate that an authorized OAuth client is available for a user operation."""
        raise NotImplementedError

    def get_user_subscriptions(self) -> List[Dict[str, Any]]:
        """Read all channels the authorized user subscribes to."""
        raise NotImplementedError

    def get_user_playlists(self, include_videos: bool = True) -> List[Dict[str, Any]]:
        """Read all authorized-user playlists, optionally including their videos."""
        raise NotImplementedError

    def create_playlist_and_add_videos(
        self,
        title: str,
        video_ids: Optional[List[str]] = None,
        description: str = "",
        privacy_status: str = "private",
        selected_videos: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Create a playlist and add videos after caller-side confirmation."""
        raise NotImplementedError

    def verify_playlist_contents(self, playlist_id: str) -> List[str]:
        """Return video IDs currently present in a playlist."""
        raise NotImplementedError


class YouTubeDataAPIV3Provider(BaseYouTubeProvider):
    """Official YouTube Data API v3 adapter using google-api-python-client."""

    requests_sent: int
    units_sent: int
    DEFAULT_REQUEST_TIMEOUT_SECONDS = 30.0
    AUTH_REQUIRED_MESSAGE = (
        "OAuth authorization is missing, expired, or revoked. Please re-authorize."
    )
    WRITE_SCOPES = {
        "https://www.googleapis.com/auth/youtube",
        "https://www.googleapis.com/auth/youtube.force-ssl",
    }
    READ_SCOPES = WRITE_SCOPES | {
        "https://www.googleapis.com/auth/youtube.readonly",
    }

    def __init__(
        self,
        api_key: Optional[str] = None,
        client: Optional[Any] = None,
        oauth_credentials: Optional[Any] = None,
        read_retries: int = 2,
        request_timeout_seconds: Optional[float] = None,
    ):
        timeout_value: Any = (
            request_timeout_seconds
            if request_timeout_seconds is not None
            else os.getenv(
                "YOUTUBE_API_TIMEOUT_SECONDS",
                str(self.DEFAULT_REQUEST_TIMEOUT_SECONDS),
            )
        )
        try:
            parsed_timeout = float(timeout_value)
        except (OverflowError, TypeError, ValueError) as exc:
            raise ValueError(
                "YOUTUBE_API_TIMEOUT_SECONDS must be a positive finite number of seconds."
            ) from exc
        if not math.isfinite(parsed_timeout) or parsed_timeout <= 0:
            raise ValueError(
                "YOUTUBE_API_TIMEOUT_SECONDS must be a positive finite number of seconds."
            )

        self.api_key = api_key or os.getenv("YOUTUBE_API_KEY")
        self._injected_client = client is not None
        self._client = client
        self._api_client: Optional[Any] = None
        self._user_client: Optional[Any] = None
        self._user_client_write: Optional[Any] = None
        self.oauth_credentials = oauth_credentials
        self._read_retries = max(0, int(read_retries))
        self.request_timeout_seconds = parsed_timeout
        self.requests_sent = 0
        self.units_sent = 0

    def _new_http_transport(self) -> Any:
        """Create an HTTP transport that stops requests after the configured timeout."""
        import httplib2

        return httplib2.Http(timeout=self.request_timeout_seconds)

    def _get_client(self) -> Any:
        """Return the API-key client, building it on first use; raise if no key is configured."""
        if self._injected_client:
            return self._client
        if self._api_client is not None:
            return self._api_client
        if not self.api_key:
            raise YouTubeProviderError(
                code="MISSING_API_KEY",
                message="YouTube API key is not configured.",
                recoverable=False,
            )
        try:
            from googleapiclient.discovery import build

            self._api_client = build(
                "youtube",
                "v3",
                developerKey=self.api_key,
                http=self._new_http_transport(),
            )
            return self._api_client
        except Exception as exc:
            logger.error("Failed to initialize YouTube API client: %s", type(exc).__name__)
            raise YouTubeProviderError(
                code="CLIENT_INIT_FAILED",
                message="Unable to initialize YouTube Data API v3 client.",
                recoverable=True,
            ) from exc

    @staticmethod
    def _error_details(exc: Exception) -> tuple[Optional[int], set[str], str]:
        """Extract (HTTP status, error reasons, message text) from a Google API exception."""
        response = getattr(exc, "resp", None)
        status = getattr(response, "status", None) or getattr(exc, "status_code", None)
        reasons: set[str] = set()
        details = getattr(exc, "error_details", None) or []
        for detail in details:
            if isinstance(detail, dict) and detail.get("reason"):
                reasons.add(str(detail["reason"]).lower())
        content = getattr(exc, "content", None)
        if content:
            try:
                if isinstance(content, bytes):
                    content = content.decode("utf-8", errors="replace")
                payload = json.loads(content)
                error = payload.get("error") or {}
                for detail in error.get("errors") or []:
                    if detail.get("reason"):
                        reasons.add(str(detail["reason"]).lower())
                if error.get("status"):
                    reasons.add(str(error["status"]).lower())
                if error.get("message"):
                    message = str(error["message"])
                else:
                    message = str(exc)
            except (TypeError, ValueError):
                message = str(exc)
        else:
            message = str(exc)
        # str(exc) of an HttpError includes the request URL and its key= parameter.
        return (int(status) if status is not None else None, reasons, _sanitize_error_text(message))

    @classmethod
    def _mapped_api_error(
        cls,
        exc: Exception,
        operation: str,
        *,
        authenticated: bool = False,
    ) -> YouTubeProviderError:
        """Translate an API exception into a YouTubeProviderError with a specific, non-misleading code."""
        if isinstance(exc, YouTubeProviderError):
            return exc
        status, reasons, details = cls._error_details(exc)
        normalized = details.lower()
        channel_markers = ("youtubesignuprequired", "channelrequired", "channelnotfound")
        if any(marker in reason for reason in reasons for marker in channel_markers) or any(
            marker in normalized for marker in channel_markers
        ):
            return YouTubeProviderError(
                "CHANNEL_REQUIRED",
                "This Google account does not have a YouTube channel. Create one, then retry.",
                recoverable=False,
            )
        if authenticated and (
            status == 401
            or "invalidcredentials" in reasons
            or "unauthorized" in reasons
            or "invalid_grant" in normalized
            or "token has been expired or revoked" in normalized
        ):
            return YouTubeProviderError(
                "AUTH_REQUIRED",
                cls.AUTH_REQUIRED_MESSAGE,
                recoverable=False,
            )
        if (status == 403 and reasons.intersection({"quotaexceeded", "dailylimitexceeded"})) or (
            "quota" in normalized and ("exceeded" in normalized or "limit" in normalized)
        ):
            return YouTubeProviderError(
                "QUOTA_EXCEEDED",
                "YouTube Data API quota has been exceeded.",
                recoverable=False,
            )
        if status == 429 or reasons.intersection({"ratelimitexceeded", "userratelimitexceeded"}):
            return YouTubeProviderError(
                "RATE_LIMITED",
                "YouTube Data API rate limit was reached.",
                recoverable=True,
            )
        if status in (408, 504) or isinstance(exc, (TimeoutError, socket.timeout)):
            return YouTubeProviderError(
                "TIMEOUT",
                f"The YouTube Data API request timed out during {operation}.",
                recoverable=True,
            )
        if status == 403:
            if (
                reasons.intersection({"insufficientpermissions", "insufficientauthentication"})
                or ("insufficient" in normalized and "permission" in normalized)
                or ("scope" in normalized and "insufficient" in normalized)
            ):
                return YouTubeProviderError(
                    "INSUFFICIENT_PERMISSIONS",
                    f"OAuth credentials lack required permissions or scopes for {operation}: {details}",
                    recoverable=False,
                )
            return YouTubeProviderError(
                "FORBIDDEN",
                f"Access forbidden during {operation}: {details}",
                recoverable=False,
            )
        if status == 404:
            return YouTubeProviderError(
                "NOT_FOUND",
                f"Requested YouTube resource was not found during {operation}: {details}",
                recoverable=False,
            )
        if status == 400:
            return YouTubeProviderError(
                "INVALID_REQUEST",
                f"Bad request during {operation}: {details}",
                recoverable=False,
            )
        return YouTubeProviderError(
            "YOUTUBE_API_ERROR",
            f"YouTube Data API request failed during {operation}: {details}",
            recoverable=True,
        )

    def _execute_request(
        self,
        request: Any,
        operation: str,
        *,
        authenticated: bool = False,
        read_only: bool = False,
    ) -> Dict[str, Any]:
        """Run one API request, counting quota, retrying safe reads, and mapping failures to provider errors."""
        attempts = self._read_retries + 1 if read_only else 1
        refreshed_auth = False
        for attempt in range(attempts):
            try:
                # Count before executing: YouTube bills a request even when it fails.
                self.requests_sent += 1
                self.units_sent += YOUTUBE_API_METHOD_COSTS.get(operation, 1)
                return request.execute()
            except YouTubeProviderError:
                raise
            except Exception as exc:
                status, _, _ = self._error_details(exc)
                if (
                    authenticated
                    and status == 401
                    and not refreshed_auth
                    and self.oauth_credentials is not None
                    and getattr(self.oauth_credentials, "refresh_token", None)
                ):
                    refreshed_auth = True
                    try:
                        from src.oauth_auth import refresh_credentials, _resolve_token_path

                        setattr(self.oauth_credentials, "expired", True)
                        self.oauth_credentials = refresh_credentials(
                            self.oauth_credentials,
                            token_output_path=_resolve_token_path(),
                        )
                        http = getattr(request, "http", None)
                        if http is not None:
                            self.oauth_credentials.authorize(http)
                        self.requests_sent += 1
                        self.units_sent += YOUTUBE_API_METHOD_COSTS.get(operation, 1)
                        return request.execute()
                    except Exception:
                        pass
                mapped = self._mapped_api_error(exc, operation, authenticated=authenticated)
                if (
                    read_only
                    and mapped.recoverable
                    and mapped.code in {"RATE_LIMITED", "TIMEOUT", "YOUTUBE_API_ERROR"}
                    and attempt + 1 < attempts
                ):
                    time.sleep(min(0.05 * (2**attempt), 0.2))
                    continue
                logger.error("YouTube %s failed: %s", operation, type(exc).__name__)
                raise mapped from exc
        raise RuntimeError("Request retry loop exited unexpectedly.")

    @classmethod
    def _auth_error(cls) -> YouTubeProviderError:
        """Build the standard AUTH_REQUIRED error that tells the user to authorize again."""
        return YouTubeProviderError("AUTH_REQUIRED", cls.AUTH_REQUIRED_MESSAGE, recoverable=False)

    def _get_user_client(self, *, write: bool = False) -> Any:
        """Return an OAuth-backed client for the user's own data, refreshing credentials; `write` needs write scope."""
        if self._injected_client:
            return self._client
        credentials = self.oauth_credentials
        try:
            if credentials is None:
                credentials = load_saved_credentials()
            else:
                try:
                    credentials = refresh_credentials(
                        credentials, token_output_path=_resolve_token_path()
                    )
                except TypeError:
                    credentials = refresh_credentials(credentials)
            self.oauth_credentials = credentials
            if not getattr(credentials, "valid", True):
                raise self._auth_error()

            permitted = self.WRITE_SCOPES if write else self.READ_SCOPES
            if not self._has_any_scope(credentials, permitted):
                if not write:
                    raise self._auth_error()
                # Valid read-only credentials: the user may have just run --authorize --write.
                reloaded = self._reload_write_credentials(credentials)
                if reloaded is None:
                    # Keep the read-only credentials usable; ask for write access explicitly.
                    raise YouTubeProviderError(
                        "AUTH_REQUIRED", WRITE_ACCESS_REQUIRED_MESSAGE, recoverable=False
                    )
                credentials = reloaded
                self.oauth_credentials = credentials
                # Clients built from the previous credentials are rebuilt on next use.
                self._user_client = None
                self._user_client_write = None

            cached = self._user_client_write if write else self._user_client
            if cached is not None:
                return cached

            from googleapiclient.discovery import build
            from google.auth.credentials import Credentials as GoogleCredentials

            if isinstance(credentials, GoogleCredentials):
                from google_auth_httplib2 import AuthorizedHttp

                user_http = AuthorizedHttp(credentials, http=self._new_http_transport())
                user_client = build("youtube", "v3", http=user_http)
            else:
                # Keep injected/legacy credential doubles supported in offline tests.
                user_client = build("youtube", "v3", credentials=credentials)
            if write:
                self._user_client_write = user_client
            else:
                self._user_client = user_client
            return user_client
        except YouTubeProviderError:
            raise
        except OAuthReauthRequiredError:
            raise self._auth_error() from None
        except OAuthConfigurationError as exc:
            raise YouTubeProviderError(
                "OAUTH_STORAGE_ERROR",
                str(exc),
                recoverable=False,
            ) from None
        except Exception as exc:
            logger.error("OAuth client initialization failed: %s", type(exc).__name__)
            raise self._auth_error() from None

    @staticmethod
    def _has_any_scope(credentials: Any, permitted: set[str]) -> bool:
        """True if the credentials were granted at least one of the permitted scopes."""
        scopes = getattr(credentials, "granted_scopes", None) or getattr(
            credentials, "scopes", None
        )
        if isinstance(scopes, str):
            scope_set = set(scopes.split())
        elif scopes:
            scope_set = set(scopes)
        else:
            scope_set = set()
        has_scopes = getattr(credentials, "has_scopes", None)
        if callable(has_scopes):
            return any(has_scopes([scope]) for scope in permitted)
        return bool(scope_set.intersection(permitted))

    def _reload_write_credentials(self, current: Any) -> Optional[Any]:
        """Reload the saved token once; return it only if valid, write-capable, same identity."""
        try:
            candidate = load_saved_credentials()
        except Exception as exc:  # missing, revoked, or unreadable token file
            logger.info("Saved OAuth token could not be reloaded: %s", type(exc).__name__)
            return None
        if candidate is current or not getattr(candidate, "valid", True):
            return None
        if not self._has_any_scope(candidate, self.WRITE_SCOPES):
            return None
        for attribute in ("client_id", "account"):
            before, after = getattr(current, attribute, None), getattr(candidate, attribute, None)
            if before and after and before != after:
                logger.warning(
                    "Saved OAuth token has a different %s; keeping current credentials.", attribute
                )
                return None
        return candidate

    def check_authorization(self, write: bool = False) -> None:
        """Validate user credentials and requested scope without making an API call."""
        self._get_user_client(write=write)

    def _list_all(
        self,
        resource: Any,
        operation: str,
        *,
        authenticated: bool = False,
        **params: Any,
    ) -> List[Dict[str, Any]]:
        """Fetch every page of a list endpoint (50 per page) and return the combined items."""
        items: List[Dict[str, Any]] = []
        page_token: Optional[str] = None
        while True:
            request_params = dict(params)
            request_params["maxResults"] = min(int(request_params.get("maxResults", 50)), 50)
            if page_token:
                request_params["pageToken"] = page_token
            response = self._execute_request(
                resource.list(**request_params),
                operation,
                authenticated=authenticated,
                read_only=True,
            )
            items.extend(response.get("items") or [])
            page_token = response.get("nextPageToken")
            if not page_token:
                return items

    def extract_video_id(self, video_id_or_url: str) -> str:
        """Return the 11-character video ID from a bare ID or a watch, embed, shorts or youtu.be URL."""
        if not video_id_or_url or not isinstance(video_id_or_url, str):
            raise YouTubeProviderError(
                code="INVALID_VIDEO_ID",
                message="Video identifier or URL must be a non-empty string.",
                recoverable=False,
            )

        candidate = video_id_or_url.strip()
        if VIDEO_ID_PATTERN.match(candidate):
            return candidate

        patterns = [
            r"(?:v=|/v/|/embed/|/shorts/)([A-Za-z0-9_-]{11})",
            r"youtu\.be/([A-Za-z0-9_-]{11})",
        ]
        for pattern in patterns:
            match = re.search(pattern, candidate)
            if match:
                return match.group(1)

        raise YouTubeProviderError(
            code="INVALID_VIDEO_ID",
            message="Could not extract a valid YouTube video ID from the provided input.",
            recoverable=False,
        )

    def _normalize_video_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        """Flatten a raw videos.list item into Vidora's metadata dict, using empty defaults."""
        snippet = item.get("snippet") or {}
        content_details = item.get("contentDetails") or {}
        return {
            "video_id": item.get("id", ""),
            "title": snippet.get("title") or "",
            "description": snippet.get("description") or "",
            "channel_id": snippet.get("channelId") or "",
            "channel_title": snippet.get("channelTitle") or "",
            "category_id": snippet.get("categoryId") or "",
            "published_at": snippet.get("publishedAt") or "",
            "tags": list(snippet.get("tags") or []),
            "duration": content_details.get("duration") or "",
            "default_language": snippet.get("defaultLanguage") or "",
            "default_audio_language": snippet.get("defaultAudioLanguage") or "",
        }

    def get_video_metadata(self, video_id_or_url: str) -> Dict[str, Any]:
        """Fetch normalized metadata for one video by ID or URL (videos.list)."""
        video_id = self.extract_video_id(video_id_or_url)
        client = self._get_client()
        try:
            response = self._execute_request(
                client.videos().list(part="snippet,contentDetails", id=video_id),
                "videos.list",
                read_only=True,
            )
        except YouTubeProviderError:
            raise
        except Exception as exc:
            raise YouTubeProviderError(
                code="YOUTUBE_API_ERROR",
                message="Failed to retrieve video metadata from YouTube Data API v3.",
                recoverable=True,
            ) from exc

        items = response.get("items") or []
        if not items:
            raise YouTubeProviderError(
                code="VIDEO_NOT_FOUND",
                message="Requested video was not found or is unavailable/private.",
                recoverable=False,
            )
        return self._normalize_video_item(items[0])

    def get_videos_metadata(self, video_ids: List[str]) -> List[Dict[str, Any]]:
        """Fetch normalized metadata (tags, category, duration) for up to 50 videos in one call."""
        ids = [vid for vid in video_ids if isinstance(vid, str) and VIDEO_ID_PATTERN.match(vid)]
        ids = list(dict.fromkeys(ids))[:50]
        if not ids:
            return []
        client = self._get_client()
        try:
            response = self._execute_request(
                client.videos().list(part="snippet,contentDetails", id=",".join(ids)),
                "videos.list",
                read_only=True,
            )
        except YouTubeProviderError:
            raise
        except Exception as exc:
            raise YouTubeProviderError(
                code="YOUTUBE_API_ERROR",
                message="Failed to retrieve video metadata from YouTube Data API v3.",
                recoverable=True,
            ) from exc
        return [self._normalize_video_item(item) for item in response.get("items") or []]

    def search_candidate_videos(self, query: str, max_results: int = 10) -> List[Dict[str, Any]]:
        """Search for videos matching a query (search.list); returns snippet fields only, not durations."""
        if not query or not query.strip():
            raise YouTubeProviderError(
                code="INVALID_QUERY",
                message="Search query must not be empty.",
                recoverable=False,
            )
        bounded_limit = max(1, min(int(max_results), 50))
        client = self._get_client()
        try:
            response = self._execute_request(
                client.search().list(
                    part="snippet",
                    q=query.strip(),
                    type="video",
                    maxResults=bounded_limit,
                ),
                "search.list",
                read_only=True,
            )
        except YouTubeProviderError:
            raise
        except Exception as exc:
            raise YouTubeProviderError(
                code="YOUTUBE_API_ERROR",
                message="Failed to search candidate videos via YouTube Data API v3.",
                recoverable=True,
            ) from exc

        results: List[Dict[str, Any]] = []
        for item in response.get("items") or []:
            id_obj = item.get("id") or {}
            vid = id_obj.get("videoId")
            snippet = item.get("snippet") or {}
            if vid:
                results.append(
                    {
                        "video_id": vid,
                        "title": snippet.get("title") or "",
                        "description": snippet.get("description") or "",
                        "channel_id": snippet.get("channelId") or "",
                        "channel_title": snippet.get("channelTitle") or "",
                        "published_at": snippet.get("publishedAt") or "",
                    }
                )
        return results

    def get_channel_metadata(self, channel_identifier: str) -> Dict[str, Any]:
        """Return normalized metadata for a channel ID, @handle, username or URL."""
        return self.resolve_channel_identifier(channel_identifier)

    def _normalize_channel_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        """Flatten a raw channels.list item into Vidora's channel metadata dict."""
        snippet = item.get("snippet") or {}
        content_details = item.get("contentDetails") or {}
        related_playlists = content_details.get("relatedPlaylists") or {}
        channel_id = item.get("id") or ""
        return {
            "channel_id": channel_id,
            "url": f"https://www.youtube.com/channel/{channel_id}" if channel_id else "",
            "title": snippet.get("title") or "",
            "description": snippet.get("description") or "",
            "custom_url": snippet.get("customUrl") or "",
            "published_at": snippet.get("publishedAt") or "",
            "country": snippet.get("country") or "",
            "uploads_playlist_id": related_playlists.get("uploads") or "",
        }

    def _lookup_channel(
        self,
        *,
        channel_id: Optional[str] = None,
        handle: Optional[str] = None,
        username: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Look up one channel by exactly one of ID, handle or username (channels.list)."""
        client = self._get_client()
        params: Dict[str, str] = {"part": "snippet,contentDetails"}
        if channel_id:
            params["id"] = channel_id
        elif handle:
            params["forHandle"] = handle
        elif username:
            params["forUsername"] = username
        else:
            raise YouTubeProviderError(
                "INVALID_CHANNEL_ID",
                "Provide a YouTube channel ID, URL, handle, or username.",
                recoverable=False,
            )
        try:
            response = self._execute_request(
                client.channels().list(**params),
                "channels.list",
                read_only=True,
            )
        except YouTubeProviderError:
            raise
        except Exception as exc:
            raise self._mapped_api_error(exc, "channels.list") from exc
        items = response.get("items") or []
        if not items:
            raise YouTubeProviderError(
                "CHANNEL_NOT_FOUND",
                "Requested channel was not found or is inaccessible.",
                recoverable=False,
            )
        return self._normalize_channel_item(items[0])

    def _search_channel_alias(self, alias: str) -> Dict[str, Any]:
        """Resolve a free-text channel name by searching and taking the top channel result."""
        client = self._get_client()
        try:
            response = self._execute_request(
                client.search().list(
                    part="snippet",
                    q=alias,
                    type="channel",
                    maxResults=5,
                ),
                "search.list",
                read_only=True,
            )
        except YouTubeProviderError:
            raise
        except Exception as exc:
            raise self._mapped_api_error(exc, "search.list") from exc
        ids = [
            str((item.get("id") or {}).get("channelId") or "")
            for item in response.get("items") or []
        ]
        ids = [channel_id for channel_id in ids if channel_id]
        if not ids:
            raise YouTubeProviderError(
                "CHANNEL_NOT_FOUND",
                "Requested channel was not found or is inaccessible.",
                recoverable=False,
            )
        channels = self._lookup_channels_by_ids(ids[:1])
        if not channels:
            raise YouTubeProviderError(
                "CHANNEL_NOT_FOUND",
                "Requested channel was not found or is inaccessible.",
                recoverable=False,
            )
        return channels[0]

    def resolve_channel_identifier(self, channel_identifier: str) -> Dict[str, Any]:
        """Resolve any supported channel identifier to normalized channel metadata."""
        kind, identifier = _parse_channel_identifier(channel_identifier)
        if kind == "channel_id":
            return self._lookup_channel(channel_id=identifier)
        if kind == "handle":
            return self._lookup_channel(handle=identifier)
        if kind == "username":
            return self._lookup_channel(username=identifier)
        return self._search_channel_alias(identifier)

    def _lookup_channels_by_ids(self, channel_ids: List[str]) -> List[Dict[str, Any]]:
        """Fetch channel metadata for many IDs, 50 per request (channels.list)."""
        if not channel_ids:
            return []
        client = self._get_client()
        result: List[Dict[str, Any]] = []
        for offset in range(0, len(channel_ids), 50):
            batch = channel_ids[offset : offset + 50]
            try:
                response = self._execute_request(
                    client.channels().list(
                        part="snippet,contentDetails",
                        id=",".join(batch),
                    ),
                    "channels.list",
                    read_only=True,
                )
            except YouTubeProviderError:
                raise
            except Exception as exc:
                raise self._mapped_api_error(exc, "channels.list") from exc
            result.extend(
                self._normalize_channel_item(item) for item in response.get("items") or []
            )
        return result

    def search_candidate_channels(self, query: str, max_results: int = 10) -> List[Dict[str, Any]]:
        """Search for channels matching a query and return their normalized metadata."""
        if not isinstance(query, str) or not query.strip():
            raise YouTubeProviderError(
                "INVALID_QUERY", "Channel search query must not be empty.", recoverable=False
            )
        bounded_limit = max(1, min(int(max_results), 50))
        client = self._get_client()
        try:
            response = self._execute_request(
                client.search().list(
                    part="snippet",
                    q=query.strip(),
                    type="channel",
                    maxResults=bounded_limit,
                ),
                "search.list",
                read_only=True,
            )
        except YouTubeProviderError:
            raise
        except Exception as exc:
            raise self._mapped_api_error(exc, "search.list") from exc
        ids = [
            str((item.get("id") or {}).get("channelId") or "")
            for item in response.get("items") or []
        ]
        ids = list(dict.fromkeys(channel_id for channel_id in ids if channel_id))
        hydrated = self._lookup_channels_by_ids(ids)
        by_id = {item["channel_id"]: item for item in hydrated}
        return [by_id[channel_id] for channel_id in ids if channel_id in by_id]

    @staticmethod
    def _normalize_subscription(item: Dict[str, Any]) -> Dict[str, Any]:
        """Flatten a raw subscriptions.list item into the shared metadata shape."""
        snippet = item.get("snippet") or {}
        resource = snippet.get("resourceId") or {}
        return {
            "subscription_id": item.get("id") or "",
            "channel_id": resource.get("channelId") or "",
            "channel_title": snippet.get("title") or "",
            "title": snippet.get("title") or "",
            "description": snippet.get("description") or "",
            "published_at": snippet.get("publishedAt") or "",
            # For a subscription, snippet.publishedAt is when the user subscribed.
            "subscribed_at": snippet.get("publishedAt") or "",
            "duration": "",
            "category_id": "",
            "tags": [],
            "default_language": "",
            "default_audio_language": "",
        }

    def get_user_liked_videos(self) -> List[Dict[str, Any]]:
        """Return the signed-in user's liked videos (requires OAuth, read-only scope)."""
        client = self._get_user_client()
        items = self._list_all(
            client.videos(),
            "videos.list",
            authenticated=True,
            part="snippet,contentDetails",
            myRating="like",
        )
        return [self._normalize_video_item(item) for item in items]

    def get_user_subscriptions(self) -> List[Dict[str, Any]]:
        """Return the signed-in user's subscriptions (requires OAuth, read-only scope)."""
        client = self._get_user_client()
        items = self._list_all(
            client.subscriptions(),
            "subscriptions.list",
            authenticated=True,
            part="snippet,contentDetails",
            mine=True,
        )
        return [self._normalize_subscription(item) for item in items]

    def get_user_playlists(self, include_videos: bool = True) -> List[Dict[str, Any]]:
        """Return the user's playlists, optionally with their videos (requires OAuth)."""
        client = self._get_user_client()
        raw_playlists = self._list_all(
            client.playlists(),
            "playlists.list",
            authenticated=True,
            part="snippet,contentDetails,status",
            mine=True,
        )
        playlists: List[Dict[str, Any]] = []
        for item in raw_playlists:
            snippet = item.get("snippet") or {}
            content = item.get("contentDetails") or {}
            playlist: Dict[str, Any] = {
                "playlist_id": item.get("id") or "",
                "title": snippet.get("title") or "",
                "description": snippet.get("description") or "",
                "channel_id": snippet.get("channelId") or "",
                "channel_title": snippet.get("channelTitle") or "",
                "published_at": snippet.get("publishedAt") or "",
                "item_count": content.get("itemCount", 0),
            }
            if include_videos:
                playlist["videos"], playlist["unavailable_video_ids"] = self._get_playlist_videos(
                    client, playlist["playlist_id"]
                )
            playlists.append(playlist)
        return playlists

    def _get_playlist_videos(
        self, client: Any, playlist_id: str
    ) -> tuple[List[Dict[str, Any]], List[str]]:
        """Return a playlist's videos in order plus the IDs that could not be resolved."""
        playlist_items = self._list_all(
            client.playlistItems(),
            "playlistItems.list",
            authenticated=True,
            part="snippet,contentDetails",
            playlistId=playlist_id,
        )
        ordered_ids: List[str] = []
        item_by_id: Dict[str, Dict[str, Any]] = {}
        for item in playlist_items:
            snippet = item.get("snippet") or {}
            resource = snippet.get("resourceId") or {}
            video_id = resource.get("videoId")
            if video_id and video_id not in item_by_id:
                ordered_ids.append(video_id)
                item_by_id[video_id] = item
        hydrated: Dict[str, Dict[str, Any]] = {}
        for offset in range(0, len(ordered_ids), 50):
            batch = ordered_ids[offset : offset + 50]
            response = self._execute_request(
                client.videos().list(part="snippet,contentDetails", id=",".join(batch)),
                "videos.list",
                authenticated=True,
                read_only=True,
            )
            for item in response.get("items") or []:
                normalized = self._normalize_video_item(item)
                hydrated[normalized["video_id"]] = normalized
        videos: List[Dict[str, Any]] = []
        for video_id in ordered_ids:
            if video_id not in hydrated:
                continue
            normalized = hydrated[video_id]
            playlist_item = item_by_id[video_id]
            snippet = playlist_item.get("snippet") or {}
            normalized["playlist_item_id"] = playlist_item.get("id") or ""
            normalized["playlist_position"] = snippet.get("position")
            # The playlist item's publishedAt is when the video was added to the playlist.
            normalized["added_to_playlist_at"] = snippet.get("publishedAt") or ""
            videos.append(normalized)
        unavailable = [video_id for video_id in ordered_ids if video_id not in hydrated]
        return videos, unavailable

    def _require_write_scope(self) -> Any:
        """Return a client allowed to write, requiring the write OAuth scope."""
        if self._client is not None:
            return self._client
        client = self._get_user_client(write=True)
        return client

    def verify_playlist_contents(self, playlist_id: str) -> List[str]:
        """Return the video IDs actually present in a playlist, to confirm a write succeeded."""
        if not isinstance(playlist_id, str) or not playlist_id.strip():
            raise ValueError("playlist_id must be a non-empty string.")
        client = self._get_user_client()
        items = self._list_all(
            client.playlistItems(),
            "playlistItems.list",
            authenticated=True,
            part="snippet,contentDetails",
            playlistId=playlist_id,
        )
        return [
            str((item.get("snippet", {}).get("resourceId") or {}).get("videoId"))
            for item in items
            if (item.get("snippet", {}).get("resourceId") or {}).get("videoId")
        ]

    def create_playlist_and_add_videos(
        self,
        title: str,
        video_ids: Optional[List[str]] = None,
        description: str = "",
        privacy_status: str = "private",
        selected_videos: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Create a playlist and add videos to it. Call only after the user confirmed the exact proposal."""
        if not isinstance(title, str) or not title.strip():
            raise ValueError("Playlist title must be a non-empty string.")
        if selected_videos is not None:
            if any(not isinstance(item, dict) for item in selected_videos):
                raise ValueError("selected_videos must contain video metadata objects.")
            video_ids = [item.get("video_id") or "" for item in selected_videos]
        if video_ids is not None and (
            not isinstance(video_ids, list)
            or any(not isinstance(video_id, str) for video_id in video_ids)
        ):
            raise ValueError("video_ids must be a list of video ID strings.")
        requested = list(dict.fromkeys(video_ids or []))
        if any(not VIDEO_ID_PATTERN.fullmatch(video_id) for video_id in requested):
            raise YouTubeProviderError(
                "INVALID_VIDEO_ID", "Playlist contains an invalid video ID.", recoverable=False
            )
        if privacy_status not in {"private", "unlisted", "public"}:
            raise ValueError("privacy_status must be private, unlisted, or public.")

        client = self._require_write_scope()
        try:
            playlist_response = self._execute_request(
                client.playlists().insert(
                    part="snippet,status",
                    body={
                        "snippet": {"title": title.strip(), "description": description},
                        "status": {"privacyStatus": privacy_status},
                    },
                ),
                "playlists.insert",
                authenticated=True,
            )
        except YouTubeProviderError as exc:
            if exc.code in {"TIMEOUT", "RATE_LIMITED", "YOUTUBE_API_ERROR"}:
                return {
                    "status": "uncertain",
                    "playlist_id": None,
                    "added_video_ids": [],
                    "failed_videos": [],
                    "added_count": 0,
                    "failed_count": 0,
                    "message": "Playlist creation timed out and its outcome could not be verified.",
                }
            raise

        playlist_id = (playlist_response.get("id") or "").strip()
        if not playlist_id:
            return {
                "status": "uncertain",
                "playlist_id": None,
                "added_video_ids": [],
                "failed_videos": [],
                "added_count": 0,
                "failed_count": 0,
                "message": "Playlist creation returned no ID; its outcome could not be verified.",
            }

        added_video_ids: List[str] = []
        failed_videos: List[Dict[str, str]] = []
        uncertain = False
        for video_id in requested:
            request = client.playlistItems().insert(
                part="snippet",
                body={
                    "snippet": {
                        "playlistId": playlist_id,
                        "resourceId": {
                            "kind": "youtube#video",
                            "videoId": video_id,
                        },
                    }
                },
            )
            try:
                self._execute_request(request, "playlistItems.insert", authenticated=True)
                added_video_ids.append(video_id)
                continue
            except YouTubeProviderError as exc:
                if exc.code in {"AUTH_REQUIRED", "CHANNEL_REQUIRED", "QUOTA_EXCEEDED"}:
                    raise
                if exc.code not in {"TIMEOUT", "RATE_LIMITED", "YOUTUBE_API_ERROR"}:
                    failed_videos.append(
                        {"video_id": video_id, "error_code": exc.code, "message": exc.message}
                    )
                    continue
                try:
                    present = set(self.verify_playlist_contents(playlist_id))
                except YouTubeProviderError as verify_exc:
                    if verify_exc.code in {
                        "AUTH_REQUIRED",
                        "CHANNEL_REQUIRED",
                        "QUOTA_EXCEEDED",
                    }:
                        raise
                    uncertain = True
                    failed_videos.append(
                        {"video_id": video_id, "error_code": "UNCERTAIN", "message": exc.message}
                    )
                    continue
                if video_id in present:
                    added_video_ids.append(video_id)
                    continue

                retry_request = client.playlistItems().insert(
                    part="snippet",
                    body={
                        "snippet": {
                            "playlistId": playlist_id,
                            "resourceId": {
                                "kind": "youtube#video",
                                "videoId": video_id,
                            },
                        }
                    },
                )
                try:
                    self._execute_request(retry_request, "playlistItems.insert", authenticated=True)
                    added_video_ids.append(video_id)
                except YouTubeProviderError as retry_exc:
                    if retry_exc.code in {
                        "AUTH_REQUIRED",
                        "CHANNEL_REQUIRED",
                        "QUOTA_EXCEEDED",
                    }:
                        raise
                    if retry_exc.code in {"TIMEOUT", "RATE_LIMITED", "YOUTUBE_API_ERROR"}:
                        try:
                            present_after_retry = set(self.verify_playlist_contents(playlist_id))
                        except YouTubeProviderError as verify_exc:
                            if verify_exc.code in {
                                "AUTH_REQUIRED",
                                "CHANNEL_REQUIRED",
                                "QUOTA_EXCEEDED",
                            }:
                                raise
                            present_after_retry = set()
                            uncertain = True
                        if video_id in present_after_retry:
                            added_video_ids.append(video_id)
                        else:
                            uncertain = True
                            failed_videos.append(
                                {
                                    "video_id": video_id,
                                    "error_code": "UNCERTAIN",
                                    "message": retry_exc.message,
                                }
                            )
                    else:
                        failed_videos.append(
                            {
                                "video_id": video_id,
                                "error_code": retry_exc.code,
                                "message": retry_exc.message,
                            }
                        )

        if uncertain:
            status = "uncertain"
        elif len(added_video_ids) == len(requested):
            status = "completed"
        else:
            status = "partially_completed"
        return {
            "status": status,
            "playlist_id": playlist_id,
            "added_video_ids": added_video_ids,
            "failed_videos": failed_videos,
            "added_count": len(added_video_ids),
            "failed_count": len(failed_videos),
        }
