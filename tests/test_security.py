import asyncio
import pytest

from src.provider import YouTubeDataAPIV3Provider, YouTubeProviderError
from src.quota import QuotaAndCacheService, QuotaExceededError
import src.server as server_mod


def test_unconfirmed_playlist_does_not_mutate_state():
    server_mod._pending_proposals.clear()
    server_mod.configure_services(
        provider=YouTubeDataAPIV3Provider(api_key="dummy"),
        quota_service=QuotaAndCacheService(daily_limit=50, safety_reserve=10),
    )
    with pytest.raises(ValueError):
        asyncio.run(
            server_mod.handle_call_tool(
                "create_constrained_playlist",
                {"topic": "Systems", "total_duration_minutes": 20},
            )
        )


def test_quota_exceeded_blocks_before_spend():
    svc = QuotaAndCacheService(daily_limit=200, safety_reserve=100)
    with pytest.raises(QuotaExceededError):
        svc.preflight_check(150)
    assert svc.remaining_quota() == 200


def test_malformed_video_id_rejected():
    provider = YouTubeDataAPIV3Provider(api_key="dummy")
    with pytest.raises(YouTubeProviderError) as exc:
        provider.extract_video_id("javascript:alert(1)")
    assert exc.value.code == "INVALID_VIDEO_ID"
