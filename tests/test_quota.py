from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import sqlite3
import time
import pytest

import src.quota as quota_mod
from src.quota import QuotaAndCacheService, QuotaExceededError, _pacific_day_start


def _utc(*args: int) -> float:
    return datetime(*args, tzinfo=timezone.utc).timestamp()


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


@pytest.mark.parametrize(
    ("moment", "expected_midnight"),
    [
        # Winter (PST, UTC-8): noon Jan 15 -> midnight is 08:00 UTC.
        (_utc(2026, 1, 15, 20), _utc(2026, 1, 15, 8)),
        # Late evening PST is already the next UTC day but the same Pacific day.
        (_utc(2026, 1, 16, 7, 30), _utc(2026, 1, 15, 8)),
        # Summer (PDT, UTC-7): noon Jul 4 -> midnight is 07:00 UTC.
        (_utc(2026, 7, 4, 19), _utc(2026, 7, 4, 7)),
        # DST starts Mar 8 2026: midnight was still PST.
        (_utc(2026, 3, 8, 19), _utc(2026, 3, 8, 8)),
        # DST ends Nov 1 2026: midnight was still PDT.
        (_utc(2026, 11, 1, 20), _utc(2026, 11, 1, 7)),
    ],
)
def test_pacific_day_start_follows_us_daylight_saving(moment, expected_midnight):
    assert _pacific_day_start(moment) == expected_midnight


def test_sqlite_ignores_ledger_rows_from_previous_days(tmp_path, monkeypatch):
    db_file = str(tmp_path / "vidora.db")
    today_noon = _utc(2026, 1, 15, 20)
    monkeypatch.setattr(quota_mod, "_now", lambda: today_noon)
    QuotaAndCacheService(db_path=db_file).close()

    conn = sqlite3.connect(db_file)
    with conn:
        conn.executemany(
            "INSERT INTO quota_ledger (operation, estimated_cost, actual_cost, recorded_at)"
            " VALUES (?, ?, ?, ?)",
            [
                ("yesterday", 9600, 9600, today_noon - 86400),
                ("today", 25, 25, today_noon - 3600),
            ],
        )
    conn.close()

    reopened = QuotaAndCacheService(daily_limit=10000, db_path=db_file)
    status = reopened.get_status()
    assert status["used_quota"] == 25
    assert status["remaining_quota"] == 9975
    assert status["quota_day"] == "2026-01-15"
    reopened.close()


def test_usage_resets_at_pacific_midnight_while_running(monkeypatch):
    clock = {"now": _utc(2026, 1, 16, 7, 59)}  # 23:59 PST on Jan 15
    monkeypatch.setattr(quota_mod, "_now", lambda: clock["now"])
    svc = QuotaAndCacheService(daily_limit=1000, safety_reserve=100)
    svc.reserve_usage("search.list", 800)
    with pytest.raises(QuotaExceededError):
        svc.reserve_usage("search.list", 200)
    assert svc.get_status()["quota_day"] == "2026-01-15"

    clock["now"] = _utc(2026, 1, 16, 8, 1)  # 00:01 PST on Jan 16
    assert svc.get_status()["used_quota"] == 0
    assert svc.get_status()["quota_day"] == "2026-01-16"
    svc.reserve_usage("search.list", 200)
    assert svc.remaining_quota() == 800


def test_usage_does_not_reset_within_the_same_pacific_day(monkeypatch):
    clock = {"now": _utc(2026, 7, 4, 8)}  # 01:00 PDT
    monkeypatch.setattr(quota_mod, "_now", lambda: clock["now"])
    svc = QuotaAndCacheService(daily_limit=1000, safety_reserve=0)
    svc.record_usage("videos.list", estimated_cost=300)

    clock["now"] = _utc(2026, 7, 5, 6, 59)  # 23:59 PDT, same Pacific day
    assert svc.remaining_quota() == 700
    assert svc.get_status()["quota_day"] == "2026-07-04"


def test_release_usage_refunds_without_going_negative():
    svc = QuotaAndCacheService(daily_limit=1000, safety_reserve=0)
    svc.reserve_usage("search.list", 300)
    assert svc.release_usage("search.list", 300) == 0
    assert svc.remaining_quota() == 1000

    svc.reserve_usage("search.list", 100)
    assert svc.release_usage("search.list", 500) == 0
    assert svc.release_usage("search.list", 50) == 0
    assert svc.get_status()["used_quota"] == 0


def test_sqlite_refunds_survive_reopen_and_count_in_daily_usage(tmp_path, monkeypatch):
    db_file = str(tmp_path / "vidora.db")
    monkeypatch.setattr(quota_mod, "_now", lambda: _utc(2026, 1, 15, 20))
    svc = QuotaAndCacheService(daily_limit=10000, safety_reserve=0, db_path=db_file)
    svc.reserve_usage("get_similar_videos", 106)
    svc.reserve_usage("propose_playlist", 100)
    svc.release_usage("get_similar_videos", 106)
    assert svc.get_status()["used_quota"] == 100
    svc.close()

    reopened = QuotaAndCacheService(daily_limit=10000, safety_reserve=0, db_path=db_file)
    assert reopened.get_status()["used_quota"] == 100
    reopened.close()

    conn = sqlite3.connect(db_file)
    rows = conn.execute("SELECT operation, actual_cost FROM quota_ledger ORDER BY id").fetchall()
    conn.close()
    assert rows == [
        ("get_similar_videos", 106),
        ("propose_playlist", 100),
        ("get_similar_videos:refund", -106),
    ]


def test_refund_after_midnight_never_makes_usage_negative(tmp_path, monkeypatch):
    db_file = str(tmp_path / "vidora.db")
    clock = {"now": _utc(2026, 1, 16, 7, 59)}  # 23:59 PST on Jan 15
    monkeypatch.setattr(quota_mod, "_now", lambda: clock["now"])
    svc = QuotaAndCacheService(daily_limit=1000, safety_reserve=0, db_path=db_file)
    svc.reserve_usage("search.list", 100)

    clock["now"] = _utc(2026, 1, 16, 8, 1)  # 00:01 PST on Jan 16
    assert svc.release_usage("search.list", 100) == 0
    svc.close()

    reopened = QuotaAndCacheService(daily_limit=1000, safety_reserve=0, db_path=db_file)
    assert reopened.get_status()["used_quota"] == 0
    reopened.close()


def test_sqlite_startup_total_is_never_negative(tmp_path, monkeypatch):
    db_file = str(tmp_path / "vidora.db")
    today_noon = _utc(2026, 1, 15, 20)
    monkeypatch.setattr(quota_mod, "_now", lambda: today_noon)
    QuotaAndCacheService(db_path=db_file).close()
    conn = sqlite3.connect(db_file)
    with conn:
        conn.execute(
            "INSERT INTO quota_ledger (operation, estimated_cost, actual_cost, recorded_at)"
            " VALUES ('op:refund', -80, -80, ?)",
            (today_noon,),
        )
    conn.close()

    reopened = QuotaAndCacheService(db_path=db_file)
    assert reopened.get_status()["used_quota"] == 0
    reopened.close()


def test_search_list_daily_call_bucket_is_tracked_separately_from_units():
    """SRS 2.5: search.list has its own 100-calls-per-day bucket, checked atomically."""
    svc = QuotaAndCacheService(daily_limit=100000, safety_reserve=0, search_calls_per_day=2)
    svc.reserve_usage("search_a", 100, search_calls=1)
    svc.reserve_usage("search_b", 100, search_calls=1)
    assert svc.remaining_search_calls() == 0
    with pytest.raises(QuotaExceededError, match="search.list") as exc:
        svc.reserve_usage("search_c", 100, search_calls=1)
    assert exc.value.remaining_search_calls == 0
    # The rejected request reserved nothing; non-search calls still fit the unit budget.
    assert svc.get_status()["used_quota"] == 200
    svc.reserve_usage("videos_only", 1)
    svc.release_usage("search_b", 100, search_calls=1)
    status = svc.get_status()
    assert status["search_calls_used"] == 1
    assert status["search_calls_remaining"] == 1
    assert status["search_calls_per_day"] == 2


def test_default_search_bucket_is_one_hundred_calls_per_day():
    status = QuotaAndCacheService().get_status()
    assert status["search_calls_per_day"] == 100
    assert status["search_calls_remaining"] == 100


def test_sqlite_ledger_records_remaining_budget_and_search_calls_across_restart(
    tmp_path, monkeypatch
):
    """SRS 6.1: the quota record stores method, cost, time and remaining budget."""
    db_file = str(tmp_path / "vidora.db")
    monkeypatch.setattr(quota_mod, "_now", lambda: _utc(2026, 1, 15, 20))
    svc = QuotaAndCacheService(daily_limit=1000, safety_reserve=0, db_path=db_file)
    svc.reserve_usage("get_similar_videos", 107, search_calls=1)
    svc.release_usage("get_similar_videos", 7)
    svc.close()

    conn = sqlite3.connect(db_file)
    rows = conn.execute(
        "SELECT operation, actual_cost, recorded_at, search_calls, remaining_budget"
        " FROM quota_ledger ORDER BY id"
    ).fetchall()
    conn.close()
    assert [(r[0], r[1], r[3], r[4]) for r in rows] == [
        ("get_similar_videos", 107, 1, 893),
        ("get_similar_videos:refund", -7, 0, 900),
    ]
    assert all(r[2] == _utc(2026, 1, 15, 20) for r in rows)

    reopened = QuotaAndCacheService(daily_limit=1000, safety_reserve=0, db_path=db_file)
    status = reopened.get_status()
    assert status["used_quota"] == 100
    assert status["search_calls_used"] == 1
    reopened.close()


def test_sqlite_ledger_from_older_schema_is_upgraded_in_place(tmp_path, monkeypatch):
    db_file = str(tmp_path / "old.db")
    monkeypatch.setattr(quota_mod, "_now", lambda: _utc(2026, 1, 15, 20))
    conn = sqlite3.connect(db_file)
    with conn:
        conn.execute(
            "CREATE TABLE quota_ledger (id INTEGER PRIMARY KEY AUTOINCREMENT, operation TEXT"
            " NOT NULL, estimated_cost INTEGER NOT NULL, actual_cost INTEGER NOT NULL,"
            " recorded_at REAL NOT NULL)"
        )
        conn.execute(
            "INSERT INTO quota_ledger (operation, estimated_cost, actual_cost, recorded_at)"
            " VALUES ('old', 5, 5, ?)",
            (_utc(2026, 1, 15, 20),),
        )
    conn.close()

    svc = QuotaAndCacheService(daily_limit=1000, safety_reserve=0, db_path=db_file)
    assert svc.get_status()["used_quota"] == 5
    svc.reserve_usage("new", 100, search_calls=1)
    assert svc.get_status()["search_calls_used"] == 1
    svc.close()
