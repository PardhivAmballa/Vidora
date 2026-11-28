"""
Quota Accounting and Optional SQLite Cache/Ledger Service for Vidora.
Supports pre-flight quota budget checks, concurrency-safe accounting, and optional SQLite persistence.
"""

import os
import sqlite3
import threading
import time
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
        self._conn: Optional[sqlite3.Connection] = None

        if resolved_db_path:
            self._init_sqlite(resolved_db_path)

    def _init_sqlite(self, db_path: str) -> None:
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
            row = self._conn.execute(
                "SELECT COALESCE(SUM(actual_cost), 0) FROM quota_ledger"
            ).fetchone()
            if row and row[0] is not None:
                self._used_quota = int(row[0])

    def remaining_quota(self) -> int:
        with self._lock:
            return max(0, self.daily_limit - self._used_quota)

    def available_for_workflow(self) -> int:
        with self._lock:
            usable = self.daily_limit - self._used_quota - self.safety_reserve
            return max(0, usable)

    def preflight_check(self, estimated_cost: int) -> bool:
        cost = max(0, int(estimated_cost))
        with self._lock:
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
            usable = self.daily_limit - self._used_quota - self.safety_reserve
            if cost > max(0, usable):
                raise QuotaExceededError(
                    message="Estimated quota cost plus safety reserve exceeds available budget.",
                    estimated_cost=cost,
                    remaining_quota=max(0, self.daily_limit - self._used_quota),
                )
            return self._record_usage_locked(operation, cost, cost, time.time())

    def record_usage(
        self,
        operation: str,
        estimated_cost: int,
        actual_cost: Optional[int] = None,
    ) -> int:
        est = max(0, int(estimated_cost))
        act = est if actual_cost is None else max(0, int(actual_cost))
        with self._lock:
            return self._record_usage_locked(operation, est, act, time.time())

    def _record_usage_locked(
        self,
        operation: str,
        estimated_cost: int,
        actual_cost: int,
        recorded_at: float,
    ) -> int:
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
        with self._lock:
            return {
                "daily_limit": self.daily_limit,
                "used_quota": self._used_quota,
                "remaining_quota": max(0, self.daily_limit - self._used_quota),
                "safety_reserve": self.safety_reserve,
                "sqlite_enabled": self._conn is not None,
            }

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
