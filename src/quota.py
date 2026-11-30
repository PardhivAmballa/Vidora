"""
Quota Accounting and Optional SQLite Cache/Ledger Service for Vidora.
Supports pre-flight quota budget checks, concurrency-safe accounting, and optional SQLite persistence.
"""

import os
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Optional

DEFAULT_DAILY_QUOTA = 10000
YOUTUBE_API_METHOD_COSTS = {
    "channels.list": 1,
    "playlistItems.list": 1,
    "playlists.insert": 50,
    "playlists.list": 1,
    "playlistItems.insert": 50,
    "search.list": 100,
    "subscriptions.list": 1,
    "videos.list": 1,
}


def _now() -> float:
    """Return the current time; kept separate so tests can control the clock."""
    return time.time()


def _first_sunday_on_or_after(day: date) -> date:
    """Return `day` if it is a Sunday, otherwise the next Sunday (used for US DST dates)."""
    return day + timedelta(days=(6 - day.weekday()) % 7)


def _pacific_offset_hours(moment: datetime) -> int:
    """Return the US Pacific UTC offset (-7 or -8) in effect at a UTC moment."""
    year = moment.year
    # US daylight saving time: second Sunday in March to first Sunday in November, at 02:00 local.
    dst_start_day = _first_sunday_on_or_after(date(year, 3, 1)) + timedelta(days=7)
    dst_end_day = _first_sunday_on_or_after(date(year, 11, 1))
    dst_start = datetime(year, 3, dst_start_day.day, 10, tzinfo=timezone.utc)  # 02:00 PST
    dst_end = datetime(year, 11, dst_end_day.day, 9, tzinfo=timezone.utc)  # 02:00 PDT
    return -7 if dst_start <= moment < dst_end else -8


def _pacific_day_start(timestamp: float) -> float:
    """Return the UTC timestamp of the most recent midnight in US Pacific time,
    when YouTube Data API daily quota resets."""
    moment = datetime.fromtimestamp(timestamp, tz=timezone.utc)
    local_date = (moment + timedelta(hours=_pacific_offset_hours(moment))).date()
    midnight = datetime(local_date.year, local_date.month, local_date.day, tzinfo=timezone.utc)
    # Midnight comes before the 02:00 switch, so its offset is checked separately.
    standard_guess = midnight + timedelta(hours=8)
    offset = _pacific_offset_hours(standard_guess)
    return (midnight - timedelta(hours=offset)).timestamp()


class QuotaExceededError(Exception):
    """Raised when a workflow or operation exceeds remaining daily quota budget."""

    def __init__(self, message: str, estimated_cost: int, remaining_quota: int):
        super().__init__(message)
        self.estimated_cost = estimated_cost
        self.remaining_quota = remaining_quota


class QuotaAndCacheService:
    """
    Tracks daily YouTube Data API v3 quota usage and optionally persists
    a quota ledger and metadata cache in SQLite.
    """

    def __init__(
        self,
        daily_limit: int = DEFAULT_DAILY_QUOTA,
        safety_reserve: int = 500,
        db_path: Optional[str] = None,
    ):
        self.daily_limit = max(0, int(daily_limit))
        self.safety_reserve = max(0, int(safety_reserve))
        resolved_db_path = db_path or os.getenv("VIDORA_SQLITE_PATH")
        self.db_path = resolved_db_path
        self._lock = threading.Lock()
        self._used_quota = 0
        self._day_start = _pacific_day_start(_now())
        self._conn: Optional[sqlite3.Connection] = None

        if resolved_db_path:
            self._init_sqlite(resolved_db_path)

    def _init_sqlite(self, db_path: str) -> None:
        """Open the SQLite file (creating folders) and create the quota ledger and metadata cache tables."""
        parent_dir = os.path.dirname(db_path)
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS quota_ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    operation TEXT NOT NULL,
                    estimated_cost INTEGER NOT NULL,
                    actual_cost INTEGER NOT NULL,
                    recorded_at REAL NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS metadata_cache (
                    cache_key TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    fetched_at REAL NOT NULL,
                    ttl_seconds INTEGER NOT NULL
                )
                """
            )
            # Only today's ledger rows count; older rows are kept as history.
            # Refund rows have a negative actual_cost, so the sum already includes them.
            row = self._conn.execute(
                "SELECT COALESCE(SUM(actual_cost), 0) FROM quota_ledger WHERE recorded_at >= ?",
                (self._day_start,),
            ).fetchone()
            if row and row[0] is not None:
                self._used_quota = max(0, int(row[0]))

    def _roll_over_if_new_day_locked(self) -> None:
        """Reset usage after midnight Pacific time, when YouTube quota resets."""
        day_start = _pacific_day_start(_now())
        if day_start > self._day_start:
            self._day_start = day_start
            self._used_quota = 0

    def remaining_quota(self) -> int:
        """Units left today, ignoring the safety reserve; rolls over first if a new quota day began."""
        with self._lock:
            self._roll_over_if_new_day_locked()
            return max(0, self.daily_limit - self._used_quota)

    def available_for_workflow(self) -> int:
        """Units a workflow may still spend today, after subtracting the safety reserve."""
        with self._lock:
            self._roll_over_if_new_day_locked()
            usable = self.daily_limit - self._used_quota - self.safety_reserve
            return max(0, usable)

    def preflight_check(self, estimated_cost: int) -> bool:
        """Return True if the estimated cost fits the budget, else raise QuotaExceededError (reserves nothing)."""
        cost = max(0, int(estimated_cost))
        with self._lock:
            self._roll_over_if_new_day_locked()
            usable = self.daily_limit - self._used_quota - self.safety_reserve
            if cost > max(0, usable):
                raise QuotaExceededError(
                    message="Estimated quota cost plus safety reserve exceeds available budget.",
                    estimated_cost=cost,
                    remaining_quota=max(0, self.daily_limit - self._used_quota),
                )
            return True

    def reserve_usage(self, operation: str, estimated_cost: int) -> int:
        """Atomically check the budget and reserve quota before an API operation."""
        cost = max(0, int(estimated_cost))
        with self._lock:
            self._roll_over_if_new_day_locked()
            usable = self.daily_limit - self._used_quota - self.safety_reserve
            if cost > max(0, usable):
                raise QuotaExceededError(
                    message="Estimated quota cost plus safety reserve exceeds available budget.",
                    estimated_cost=cost,
                    remaining_quota=max(0, self.daily_limit - self._used_quota),
                )
            return self._record_usage_locked(operation, cost, cost, _now())

    def record_usage(
        self,
        operation: str,
        estimated_cost: int,
        actual_cost: Optional[int] = None,
    ) -> int:
        """Add usage to today's total and the ledger; the actual cost defaults to the estimate."""
        est = max(0, int(estimated_cost))
        act = est if actual_cost is None else max(0, int(actual_cost))
        with self._lock:
            self._roll_over_if_new_day_locked()
            return self._record_usage_locked(operation, est, act, _now())

    def release_usage(self, operation: str, amount: int) -> int:
        """Return reserved quota for an operation that never reached YouTube."""
        requested = max(0, int(amount))
        with self._lock:
            self._roll_over_if_new_day_locked()
            # Never release more than today's usage, so usage cannot go negative.
            released = min(requested, self._used_quota)
            if released == 0:
                return self._used_quota
            return self._record_usage_locked(f"{operation}:refund", -released, -released, _now())

    def _record_usage_locked(
        self,
        operation: str,
        estimated_cost: int,
        actual_cost: int,
        recorded_at: float,
    ) -> int:
        """Apply usage and write a ledger row. The caller must already hold the lock."""
        self._used_quota += actual_cost
        if self._conn is not None:
            with self._conn:
                self._conn.execute(
                    """
                    INSERT INTO quota_ledger (operation, estimated_cost, actual_cost, recorded_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (operation, estimated_cost, actual_cost, recorded_at),
                )
        return self._used_quota

    def get_cached_entry(self, cache_key: str) -> Optional[str]:
        """Return the cached JSON text for a key, or None if it is missing, expired, or caching is off."""
        if self._conn is None:
            return None
        now_ts = time.time()
        with self._lock:
            row = self._conn.execute(
                """
                SELECT payload_json, fetched_at, ttl_seconds
                FROM metadata_cache
                WHERE cache_key = ?
                """,
                (cache_key,),
            ).fetchone()
            if not row:
                return None
            payload_json, fetched_at, ttl_seconds = row
            if (now_ts - float(fetched_at)) > float(ttl_seconds):
                with self._conn:
                    self._conn.execute(
                        "DELETE FROM metadata_cache WHERE cache_key = ?",
                        (cache_key,),
                    )
                return None
            return str(payload_json)

    def set_cached_entry(self, cache_key: str, payload_json: str, ttl_seconds: int = 3600) -> None:
        """Store or replace a cache entry with its fetch time and time-to-live (no-op without SQLite)."""
        if self._conn is None:
            return
        now_ts = time.time()
        with self._lock:
            with self._conn:
                self._conn.execute(
                    """
                    INSERT INTO metadata_cache (cache_key, payload_json, fetched_at, ttl_seconds)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(cache_key) DO UPDATE SET
                        payload_json = excluded.payload_json,
                        fetched_at = excluded.fetched_at,
                        ttl_seconds = excluded.ttl_seconds
                    """,
                    (cache_key, payload_json, now_ts, max(1, int(ttl_seconds))),
                )

    def get_status(self) -> Dict[str, Any]:
        """Return a snapshot of today's limit, usage, reserve and whether SQLite persistence is on."""
        with self._lock:
            self._roll_over_if_new_day_locked()
            return {
                "daily_limit": self.daily_limit,
                "used_quota": self._used_quota,
                "remaining_quota": max(0, self.daily_limit - self._used_quota),
                "safety_reserve": self.safety_reserve,
                "sqlite_enabled": self._conn is not None,
                # Midnight Pacific falls on the same calendar date in UTC.
                "quota_day": datetime.fromtimestamp(self._day_start, tz=timezone.utc)
                .date()
                .isoformat(),
            }

    def close(self) -> None:
        """Close the SQLite connection, if any; safe to call more than once."""
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
