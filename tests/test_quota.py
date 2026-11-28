from concurrent.futures import ThreadPoolExecutor
import time
import pytest

from src.quota import QuotaAndCacheService, QuotaExceededError


def test_preflight_and_usage_accounting():
    svc = QuotaAndCacheService(daily_limit=1000, safety_reserve=200)
    assert svc.available_for_workflow() == 800
    assert svc.preflight_check(500) is True
    svc.record_usage("search", estimated_cost=100, actual_cost=100)
    assert svc.remaining_quota() == 900
    assert svc.available_for_workflow() == 700


def test_preflight_exceeds_budget_raises():
    svc = QuotaAndCacheService(daily_limit=500, safety_reserve=100)
    with pytest.raises(QuotaExceededError) as exc:
        svc.preflight_check(450)
    assert exc.value.remaining_quota == 500


def test_sqlite_persistence_and_cache_ttl(tmp_path):
    db_file = str(tmp_path / "vidora.db")
    svc = QuotaAndCacheService(daily_limit=2000, safety_reserve=100, db_path=db_file)
    svc.record_usage("videos.list", estimated_cost=1, actual_cost=1)
    svc.set_cached_entry("k1", '{"ok": true}', ttl_seconds=1)
    assert svc.get_cached_entry("k1") == '{"ok": true}'
    svc.close()

    reopened = QuotaAndCacheService(daily_limit=2000, safety_reserve=100, db_path=db_file)
    assert reopened.remaining_quota() == 1999
    assert reopened.get_cached_entry("k1") == '{"ok": true}'
    time.sleep(1.1)
    assert reopened.get_cached_entry("k1") is None
    reopened.close()


def test_sqlite_environment_path_and_unset_fallback(tmp_path, monkeypatch):
    db_file = tmp_path / "nested" / "vidora.sqlite"
    monkeypatch.setenv("VIDORA_SQLITE_PATH", str(db_file))

    persistent = QuotaAndCacheService(daily_limit=100, safety_reserve=0)
    assert persistent.db_path == str(db_file)
    assert persistent.get_status()["sqlite_enabled"] is True
    persistent.record_usage("test", estimated_cost=1, actual_cost=1)
    persistent.set_cached_entry("public", '{"ok": true}')
    persistent.close()

    reopened = QuotaAndCacheService(daily_limit=100, safety_reserve=0)
    assert reopened.remaining_quota() == 99
    assert reopened.get_cached_entry("public") == '{"ok": true}'
    reopened.close()

    monkeypatch.delenv("VIDORA_SQLITE_PATH")
    in_memory = QuotaAndCacheService(daily_limit=100, safety_reserve=0)
    assert in_memory.db_path is None
    assert in_memory.get_status()["sqlite_enabled"] is False
    in_memory.set_cached_entry("public", '{"ok": true}')
    assert in_memory.get_cached_entry("public") is None
    in_memory.close()


def test_concurrent_record_usage():
    svc = QuotaAndCacheService(daily_limit=10000, safety_reserve=0)

    def _worker(_: int) -> None:
        svc.record_usage("op", estimated_cost=10, actual_cost=10)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(_worker, range(50)))

    assert svc.remaining_quota() == 9500


def test_concurrent_reservations_cannot_spend_the_same_remaining_quota():
    svc = QuotaAndCacheService(daily_limit=100, safety_reserve=0)

    def _worker(index: int) -> bool:
        try:
            svc.reserve_usage(f"op-{index}", estimated_cost=60)
            return True
        except QuotaExceededError:
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_worker, range(8)))

    assert sum(results) == 1
    assert svc.remaining_quota() == 40
