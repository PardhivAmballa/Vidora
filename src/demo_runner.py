"""Evaluator-friendly offline and live demo runner for Vidora."""

import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from datetime import datetime, timezone
import tempfile
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

from src.env_file import load_env_file  # noqa: F401  (re-exported for callers and tests)


ROOT = Path(__file__).resolve().parents[1]
LINK_INPUTS = (
    "https://www.youtube.com/watch?v=cQP8WApzIQQ",
    "https://www.youtube.com/watch?v=gA4YXUJX7t8",
)
CHANNEL_INPUT = "https://www.youtube.com/@GoogleDevelopers"
SEED_VIDEO_IDS = ("cQP8WApzIQQ", "gA4YXUJX7t8")
DEFAULT_PLAYLIST_TOPIC = "Distributed Systems and Operating Systems Lectures"
SENSITIVE_NAME_PATTERN = re.compile(
    r"(?:api.?key|client.?secret|access.?token|refresh.?token|credential|password)",
    re.IGNORECASE,
)


class SecretRedactor:
    """Redact configured secrets and common credential-shaped strings."""

    def __init__(self, values: Iterable[str] = ()) -> None:
        """Store configured secret values in longest-first replacement order."""
        self._values = sorted(
            {value for value in values if isinstance(value, str) and len(value) >= 4},
            key=len,
            reverse=True,
        )

    @classmethod
    def from_environment(cls, environ: Mapping[str, str]) -> "SecretRedactor":
        """Collect values from environment variables with sensitive names."""
        return cls(value for name, value in environ.items() if SENSITIVE_NAME_PATTERN.search(name))

    def text(self, value: Any) -> str:
        """Remove credentials, bearer tokens, and email addresses from text."""
        result = str(value)
        for secret in self._values:
            result = result.replace(secret, "[REDACTED]")
        result = re.sub(
            r"(?i)(api[_-]?key|client[_-]?secret|access[_-]?token|refresh[_-]?token)"
            r"\s*[:=]\s*[^\s&,;]+",
            r"\1=[REDACTED]",
            result,
        )
        result = re.sub(r"(?i)\bBearer\s+\S+", "Bearer [REDACTED]", result)
        result = re.sub(
            r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b",
            "[REDACTED_EMAIL]",
            result,
        )
        return result

    def value(self, value: Any) -> Any:
        """Redact strings and sensitive dictionary fields in nested report data."""
        if isinstance(value, dict):
            return {
                self.text(key): (
                    "[REDACTED]" if SENSITIVE_NAME_PATTERN.search(str(key)) else self.value(item)
                )
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [self.value(item) for item in value]
        if isinstance(value, tuple):
            return [self.value(item) for item in value]
        if isinstance(value, str):
            return self.text(value)
        return value


def resolve_output_path(output: Optional[str], root: Path, timestamp: str) -> Path:
    """Choose a report filename and prevent writing it outside the logs directory."""
    logs_dir = (root / "logs").resolve()
    candidate = (
        Path(output).expanduser() if output else Path("logs") / f"evaluator_demo_{timestamp}.json"
    )
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if resolved == logs_dir:
        raise ValueError("The report output path must name a file inside logs/.")
    try:
        resolved.relative_to(logs_dir)
    except ValueError as exc:
        raise ValueError(
            "The report output path must be inside the repository logs/ directory."
        ) from exc
    return resolved


def build_parser() -> argparse.ArgumentParser:
    """Define the supported offline, live, OAuth, and report options."""
    parser = argparse.ArgumentParser(
        description="Run Vidora's offline suite and/or live YouTube demo checks."
    )
    parser.add_argument("--offline", action="store_true", help="Run pytest -v.")
    parser.add_argument(
        "--links",
        action="store_true",
        help="Run live video and Google Developers channel similarity checks.",
    )
    parser.add_argument(
        "--authorize",
        action="store_true",
        help="Open the local Google OAuth browser flow before other selected checks.",
    )
    parser.add_argument(
        "--recommendations",
        action="store_true",
        help="Run live get_recommendations using configured OAuth credentials.",
    )
    parser.add_argument(
        "--oauth-checks",
        action="store_true",
        help="Run live library analysis, recommendations, and an unconfirmed playlist preview.",
    )
    parser.add_argument(
        "--confirm-playlist",
        action="store_true",
        help="Show the playlist proposal during oauth checks and create it only after you type 'yes'.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Run offline, links, and OAuth checks; add --authorize to open a browser.",
    )
    parser.add_argument(
        "--output",
        help="JSON report path inside logs/ (default: timestamped evaluator_demo_*.json).",
    )
    return parser


def _pytest_summary(output: str) -> str:
    """Pick the final one-line pass/fail summary from verbose pytest output."""
    lines = [line.strip("= ") for line in output.splitlines() if " in " in line and "=" in line]
    return lines[-1] if lines else "Pytest finished without a parseable summary."


def ask_playlist_approval(proposal: Mapping[str, Any]) -> bool:
    """Show the exact proposal and return True only if the user types `yes`."""
    print("\nProposed private playlist:", proposal.get("topic", ""))
    for item in proposal.get("selected_videos", []):
        print(
            f"  {item.get('rank')}. {item.get('title')} "
            f"({item.get('duration_formatted')}) {item.get('url')}"
        )
    print(f"Total: {proposal.get('selected_duration_minutes')} minutes")
    try:
        answer = input("Type 'yes' to create this playlist on your YouTube account: ")
    except (EOFError, KeyboardInterrupt):
        return False
    return answer.strip().lower() == "yes"


class DemoRunner:
    """Run selected Vidora checks and collect a sanitized report."""

    def __init__(
        self,
        root: Path,
        redactor: SecretRedactor,
        approve: Callable[[Mapping[str, Any]], bool] = ask_playlist_approval,
    ) -> None:
        """Set the project root, redactor, and empty report state."""
        self.root = root
        self.redactor = redactor
        self._approve = approve
        self._provider: Any = None
        self._quota: Any = None
        self.report: Dict[str, Any] = {
            "started_at_utc": datetime.now(timezone.utc).isoformat(),
            "verification": "Vidora demo runner",
            "checks": [],
        }

    def _ensure_live_services(self) -> None:
        """Configure the real YouTube provider with a fresh in-memory quota cache."""
        if self._provider is not None:
            return
        from src.provider import YouTubeDataAPIV3Provider
        from src.quota import QuotaAndCacheService
        from src.server import configure_services

        self._provider = YouTubeDataAPIV3Provider()
        # A fresh in-memory ledger forces live discovery calls past any prior cache.
        self._quota = QuotaAndCacheService(db_path=":memory:")
        configure_services(provider=self._provider, quota_service=self._quota)

    def _record(self, check: Dict[str, Any]) -> Dict[str, Any]:
        """Redact a check before adding it to the report."""
        safe = self.redactor.value(check)
        self.report["checks"].append(safe)
        return safe

    def run_offline(self) -> Dict[str, Any]:
        """Run pytest without exposing live credentials or using persistent SQLite."""
        try:
            # Keep offline tests independent from local OAuth, API-key, and database state.
            test_environment = os.environ.copy()
            for name in list(test_environment):
                if SENSITIVE_NAME_PATTERN.search(name) or name in {
                    "YOUTUBE_API_KEY",
                    "VIDORA_SQLITE_PATH",
                }:
                    test_environment.pop(name, None)
            with tempfile.TemporaryDirectory(prefix="vidora-offline-") as temp_dir:
                test_environment["GOOGLE_OAUTH_TOKEN_FILE"] = str(
                    Path(temp_dir) / "missing-offline-token.json"
                )
                completed = subprocess.run(
                    [sys.executable, "-m", "pytest", "-v"],
                    cwd=str(self.root),
                    env=test_environment,
                    capture_output=True,
                    text=True,
                    check=False,
                )
        except OSError as exc:
            return self._record(
                {
                    "name": "offline_pytest",
                    "status": "error",
                    "error_type": type(exc).__name__,
                    "message": self.redactor.text(exc),
                }
            )

        output = f"{completed.stdout}\n{completed.stderr}"
        summary = self.redactor.text(_pytest_summary(output))
        return self._record(
            {
                "name": "offline_pytest",
                "status": "passed" if completed.returncode == 0 else "failed",
                "return_code": completed.returncode,
                "summary": summary,
            }
        )

    def run_authorization(self, write: bool = False) -> Dict[str, Any]:
        """Run the local browser flow and record only its safe completion status."""
        from src.oauth_auth import run_local_oauth_flow

        try:
            # Write access is requested only when the run will confirm a playlist.
            run_local_oauth_flow(write=write)
            return self._record(
                {
                    "name": "oauth_authorization",
                    "status": "completed",
                    "message": "Local OAuth authorization completed.",
                }
            )
        except Exception as exc:
            return self._record(
                {
                    "name": "oauth_authorization",
                    "status": "error",
                    "error_type": type(exc).__name__,
                    "message": self.redactor.text(exc),
                }
            )

    async def _invoke(self, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Call a Vidora tool handler and decode its JSON response."""
        from src.server import handle_call_tool

        response = await handle_call_tool(tool_name, arguments)
        if not response:
            raise RuntimeError("Vidora tool returned no content.")
        payload = json.loads(response[0].text)
        return payload

    def _tool_check(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        *,
        check_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Run one tool and keep only the fields useful in a demo report."""
        started = datetime.now(timezone.utc).isoformat()
        fr_mapping = {
            "get_similar_videos": "FR-1",
            "get_similar_channels": "FR-2",
            "get_recommendations": "FR-3",
            "analyse_library": "FR-4",
            "playlist_proposal_preview": "FR-5 (Proposal Preview)",
            "playlist_confirmed_creation": "FR-5 (Confirmed Creation)",
        }
        # Map each selected tool to the SRS feature it demonstrates.
        effective_name = check_name or tool_name
        try:
            payload = asyncio.run(self._invoke(tool_name, arguments))
            status = payload.get("status", "completed")
            check: Dict[str, Any] = {
                "name": effective_name,
                "tool": tool_name,
                "functional_requirement": fr_mapping.get(
                    effective_name, fr_mapping.get(tool_name, "N/A")
                ),
                "input": arguments,
                "started_at_utc": started,
                "finished_at_utc": datetime.now(timezone.utc).isoformat(),
                "status": status,
            }
            if status in {"error", "authorization_required", "quota_exceeded", "channel_required"}:
                # Preserve the returned error instead of presenting it as successful output.
                check["error_code"] = payload.get("code")
                check["error_message"] = payload.get("message")
                if payload.get("next_step"):
                    check["next_step"] = payload["next_step"]
            elif tool_name == "get_similar_channels":
                check["output"] = {
                    "source_channel_id": payload.get("source_channel_id"),
                    "source_channel_url": payload.get("source_channel_url"),
                    "source_channel_title": payload.get("source_channel_title", ""),
                    "similar_channels": [
                        {
                            key: item[key]
                            for key in (
                                "channel_id",
                                "url",
                                "title",
                                "similarity_score",
                                "rank",
                                "reason",
                            )
                            if key in item
                        }
                        for item in payload.get("similar_channels", [])[:3]
                    ],
                    "summary": payload.get("summary", {}),
                }
            elif tool_name == "analyse_library":
                analysis = payload.get("analysis") or {}
                check["output"] = {
                    "collection_availability": payload.get("collection_availability", {}),
                    "collection_errors": payload.get("collection_errors", {}),
                    "watch_history_used": analysis.get("watch_history_used", False),
                    "summary": payload.get("summary", {}),
                    "item_count": analysis.get("item_count", 0),
                    "period_comparison": analysis.get("period_comparison", {}),
                }
            elif tool_name == "create_constrained_playlist":
                # Never save the reusable confirmation ID or original proposal digest.
                proposal = payload.get("proposal") or {}
                check["output"] = {
                    "proposal_id": "[omitted]",
                    "proposal": {
                        "topic": proposal.get("topic", ""),
                        "total_duration_minutes": proposal.get("total_duration_minutes"),
                        "max_video_length_minutes": proposal.get("max_video_length_minutes"),
                        "language": proposal.get("language"),
                        "selected_duration_minutes": proposal.get("selected_duration_minutes"),
                        "selected_duration_seconds": proposal.get("selected_duration_seconds"),
                        "selected_videos": [
                            self._video_summary(item)
                            for item in proposal.get("selected_videos", [])[:5]
                        ],
                        "constraint_notes": proposal.get("constraint_notes", []),
                    },
                    "summary": payload.get("summary", {}),
                    "write_attempted": False,
                }
            return self._record(check)
        except Exception as exc:
            return self._record(
                {
                    "name": check_name or tool_name,
                    "tool": tool_name,
                    "input": arguments,
                    "started_at_utc": started,
                    "finished_at_utc": datetime.now(timezone.utc).isoformat(),
                    "status": "error",
                    "error_type": type(exc).__name__,
                    "error_message": self.redactor.text(exc),
                }
            )

    def run_links(self) -> None:
        """Run two public-video checks and one public-channel check."""
        self._ensure_live_services()
        for link in LINK_INPUTS:
            started = datetime.now(timezone.utc).isoformat()
            try:
                payload = asyncio.run(
                    self._invoke("get_similar_videos", {"video_id": link, "top_k": 3})
                )
                source = payload.get("source_video") or {}
                check = {
                    "name": "get_similar_videos",
                    "tool": "get_similar_videos",
                    "functional_requirement": "FR-1",
                    "input": {"video_id": link, "top_k": 3},
                    "started_at_utc": started,
                    "finished_at_utc": datetime.now(timezone.utc).isoformat(),
                    "status": payload.get("status", "completed"),
                    "output": {
                        "source_video_id": payload.get("source_video_id"),
                        "source_video_url": payload.get("source_video_url"),
                        "source_title": source.get("title", ""),
                        "similar_videos": [
                            self._video_summary(item)
                            for item in payload.get("similar_videos", [])[:3]
                        ],
                        "summary": payload.get("summary", {}),
                    },
                }
                self._record(check)
            except Exception as exc:
                self._record(
                    {
                        "name": "get_similar_videos",
                        "tool": "get_similar_videos",
                        "input": {"video_id": link, "top_k": 3},
                        "started_at_utc": started,
                        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
                        "status": "error",
                        "error_code": self._error_code(exc),
                        "error_type": type(exc).__name__,
                        "error_message": self.redactor.text(exc),
                    }
                )

        self._tool_check(
            "get_similar_channels",
            {"channel_id": CHANNEL_INPUT, "top_k": 3},
        )

    def run_recommendations(self) -> Dict[str, Any]:
        """Run recommendations using the current user's authorized collections."""
        self._ensure_live_services()
        started = datetime.now(timezone.utc).isoformat()
        try:
            payload = asyncio.run(self._invoke("get_recommendations", {"top_k": 3}))
            status = payload.get("status", "completed")
            check: Dict[str, Any] = {
                "name": "get_recommendations",
                "tool": "get_recommendations",
                "functional_requirement": "FR-3",
                "input": {"top_k": 3},
                "started_at_utc": started,
                "finished_at_utc": datetime.now(timezone.utc).isoformat(),
                "status": status,
            }
            if status in {"error", "authorization_required", "quota_exceeded"}:
                check["error_code"] = payload.get("code")
                check["error_message"] = payload.get("message")
                if payload.get("next_step"):
                    check["next_step"] = payload["next_step"]
            else:
                check["output"] = {
                    "collection_availability": payload.get("collection_availability", {}),
                    "collection_errors": payload.get("collection_errors", {}),
                    "watch_history_used": payload.get("watch_history_used", False),
                    "summary": payload.get("summary", {}),
                    "recommendations": [
                        self._video_summary(item) for item in payload.get("recommendations", [])[:3]
                    ],
                }
            return self._record(check)
        except Exception as exc:
            return self._record(
                {
                    "name": "get_recommendations",
                    "tool": "get_recommendations",
                    "input": {"top_k": 3},
                    "started_at_utc": started,
                    "finished_at_utc": datetime.now(timezone.utc).isoformat(),
                    "status": "error",
                    "error_code": self._error_code(exc),
                    "error_type": type(exc).__name__,
                    "error_message": self.redactor.text(exc),
                }
            )

    def run_oauth_checks(self, confirm_playlist: bool = False) -> None:
        """Analyze the library, recommend videos, and preview a constrained playlist."""
        self._ensure_live_services()
        # Start with read-only collection checks before building a preview.
        self._tool_check("analyse_library", {"compare_to_previous": True})
        self.run_recommendations()

        seed_metadata: List[Dict[str, str]] = []
        seed_titles: List[str] = []
        for video_id in SEED_VIDEO_IDS:
            try:
                # Public metadata provides stable, concrete inputs for the topic preview.
                assert self._quota is not None
                self._quota.reserve_usage("demo_seed_video_metadata", 1)
                item = self._provider.get_video_metadata(video_id)
                title = item.get("title") or ""
                seed_titles.append(title)
                seed_metadata.append(
                    {
                        "video_id": video_id,
                        "url": f"https://www.youtube.com/watch?v={video_id}",
                        "title": title,
                    }
                )
            except Exception as exc:
                seed_metadata.append(
                    {
                        "video_id": video_id,
                        "url": f"https://www.youtube.com/watch?v={video_id}",
                        "error_code": self._error_code(exc) or type(exc).__name__,
                        "error_message": self.redactor.text(exc),
                    }
                )

        topic = DEFAULT_PLAYLIST_TOPIC
        preview_args = {
            "topic": topic[:180],
            "total_duration_minutes": 90,
            "max_video_length_minutes": 60,
            "language": "en",
            "confirmed": False,
        }
        started = datetime.now(timezone.utc).isoformat()
        raw_proposal_payload: Dict[str, Any] = {}
        try:
            raw_proposal_payload = asyncio.run(
                self._invoke("create_constrained_playlist", preview_args)
            )
            proposal = raw_proposal_payload.get("proposal") or {}
            preview_check = {
                "name": "playlist_proposal_preview",
                "tool": "create_constrained_playlist",
                "functional_requirement": "FR-5 (Proposal Preview)",
                "input": preview_args,
                "started_at_utc": started,
                "finished_at_utc": datetime.now(timezone.utc).isoformat(),
                "status": raw_proposal_payload.get("status", "completed"),
                "output": {
                    "proposal_id": "[omitted]",
                    "proposal": {
                        "topic": proposal.get("topic", ""),
                        "total_duration_minutes": proposal.get("total_duration_minutes"),
                        "max_video_length_minutes": proposal.get("max_video_length_minutes"),
                        "language": proposal.get("language"),
                        "selected_duration_minutes": proposal.get("selected_duration_minutes"),
                        "selected_duration_seconds": proposal.get("selected_duration_seconds"),
                        "selected_videos": [
                            self._video_summary(item)
                            for item in proposal.get("selected_videos", [])[:5]
                        ],
                        "constraint_notes": proposal.get("constraint_notes", []),
                    },
                    "summary": raw_proposal_payload.get("summary", {}),
                    "write_attempted": False,
                },
                "candidate_video_references": seed_metadata,
                "candidate_source_note": (
                    "Seed metadata informs the topic query. The server selects from official "
                    "YouTube search results; the proposal is unconfirmed and no playlist write is attempted."
                ),
            }
            if preview_check["status"] in {
                "error",
                "authorization_required",
                "quota_exceeded",
                "channel_required",
            }:
                preview_check["error_code"] = raw_proposal_payload.get("code")
                preview_check["error_message"] = raw_proposal_payload.get("message")
            self._record(preview_check)
        except Exception as exc:
            self._record(
                {
                    "name": "playlist_proposal_preview",
                    "tool": "create_constrained_playlist",
                    "input": preview_args,
                    "started_at_utc": started,
                    "finished_at_utc": datetime.now(timezone.utc).isoformat(),
                    "status": "error",
                    "error_type": type(exc).__name__,
                    "error_message": self.redactor.text(exc),
                }
            )

        proposal_id = raw_proposal_payload.get("proposal_id")
        proposal_obj = raw_proposal_payload.get("proposal")
        if confirm_playlist:
            # Only this explicit flag submits the exact saved proposal for creation.
            conf_started = datetime.now(timezone.utc).isoformat()
            if not proposal_id or not proposal_obj:
                self._record(
                    {
                        "name": "playlist_confirmed_creation",
                        "tool": "create_constrained_playlist",
                        "input": {"confirmed": True},
                        "started_at_utc": conf_started,
                        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
                        "status": "error",
                        "error_message": "Cannot confirm playlist: proposal was not generated.",
                    }
                )
            elif not self._approve(proposal_obj):
                self._record(
                    {
                        "name": "playlist_confirmed_creation",
                        "tool": "create_constrained_playlist",
                        "functional_requirement": "FR-5 (Confirmed Creation)",
                        "input": {"confirmed": False},
                        "started_at_utc": conf_started,
                        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
                        "status": "declined",
                        "write_attempted": False,
                    }
                )
            else:
                conf_args = {
                    "topic": topic[:180],
                    "total_duration_minutes": 90,
                    "max_video_length_minutes": 60,
                    "language": "en",
                    "confirmed": True,
                    "proposal_id": proposal_id,
                    "proposal": proposal_obj,
                }
                try:
                    conf_payload = asyncio.run(
                        self._invoke("create_constrained_playlist", conf_args)
                    )
                    conf_status = conf_payload.get("status", "completed")
                    conf_check: Dict[str, Any] = {
                        "name": "playlist_confirmed_creation",
                        "tool": "create_constrained_playlist",
                        "functional_requirement": "FR-5 (Confirmed Creation)",
                        "input": {
                            "topic": topic[:180],
                            "total_duration_minutes": 90,
                            "max_video_length_minutes": 60,
                            "language": "en",
                            "confirmed": True,
                            "proposal_id": "[omitted]",
                            "proposal": "[omitted]",
                        },
                        "started_at_utc": conf_started,
                        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
                        "status": conf_status,
                    }
                    if conf_status in {
                        "error",
                        "authorization_required",
                        "quota_exceeded",
                        "channel_required",
                    }:
                        conf_check["error_code"] = conf_payload.get("code")
                        conf_check["error_message"] = conf_payload.get("message")
                    else:
                        conf_check["output"] = {
                            "playlist_id": conf_payload.get("playlist_id"),
                            "status": conf_status,
                            "added_count": conf_payload.get("added_count", 0),
                            "failed_count": conf_payload.get("failed_count", 0),
                            "added_video_ids": conf_payload.get("added_video_ids", []),
                        }
                    self._record(conf_check)
                except Exception as conf_exc:
                    self._record(
                        {
                            "name": "playlist_confirmed_creation",
                            "tool": "create_constrained_playlist",
                            "input": {"confirmed": True},
                            "started_at_utc": conf_started,
                            "finished_at_utc": datetime.now(timezone.utc).isoformat(),
                            "status": "error",
                            "error_type": type(conf_exc).__name__,
                            "error_message": self.redactor.text(conf_exc),
                        }
                    )

        self._record_cleanup()

    def _record_cleanup(self) -> None:
        """Remove temporary analysis snapshots and any unconfirmed local proposal."""
        started = datetime.now(timezone.utc).isoformat()
        try:
            result = asyncio.run(self._invoke("delete_user_data", {}))
            self._record(
                {
                    "name": "local_session_data_cleanup",
                    "tool": "delete_user_data",
                    "started_at_utc": started,
                    "finished_at_utc": datetime.now(timezone.utc).isoformat(),
                    "status": "completed",
                    "deleted_snapshots": result.get("deleted_snapshots", 0),
                    "deleted_pending_proposals": result.get("deleted_pending_proposals", 0),
                }
            )
        except Exception as exc:
            self._record(
                {
                    "name": "local_session_data_cleanup",
                    "tool": "delete_user_data",
                    "started_at_utc": started,
                    "finished_at_utc": datetime.now(timezone.utc).isoformat(),
                    "status": "error",
                    "error_message": self.redactor.text(exc),
                }
            )

    @staticmethod
    def _video_summary(item: Mapping[str, Any]) -> Dict[str, Any]:
        """Keep only display-safe fields from a video result."""
        allowed = (
            "video_id",
            "url",
            "title",
            "similarity_score",
            "rank",
            "reason",
            "duration_seconds",
            "duration_minutes",
            "duration_formatted",
        )
        return {key: item[key] for key in allowed if key in item}

    @staticmethod
    def _error_code(exc: Exception) -> Optional[str]:
        """Read a provider error code without including credential values."""
        code = getattr(exc, "code", None)
        if isinstance(code, str):
            return code
        match = re.search(r"(?:Provider error\s*\(|code[=:]\s*)([A-Z_]+)", str(exc))
        if match:
            return match.group(1)
        if "quota" in str(exc).lower():
            return "QUOTA_EXCEEDED"
        return None

    def close(self) -> None:
        """Close the demo quota database and finish the report timestamp."""
        if self._quota is not None:
            self._quota.close()
        self.report["finished_at_utc"] = datetime.now(timezone.utc).isoformat()


def needs_browser_authorization(write: bool = False) -> bool:
    """Check if saved OAuth credentials exist, are valid, and (when needed) allow playlist writes."""
    try:
        from src.oauth_auth import load_saved_credentials
        from src.provider import YouTubeDataAPIV3Provider

        creds = load_saved_credentials()
        if creds is None or not getattr(creds, "valid", True):
            return True
        return write and not YouTubeDataAPIV3Provider._has_any_scope(
            creds, YouTubeDataAPIV3Provider.WRITE_SCOPES
        )
    except Exception:
        return True


def _requested_checks(args: argparse.Namespace) -> Dict[str, bool]:
    """Expand --all and individual options into the checks to run."""
    return {
        "offline": args.offline or args.all,
        "links": args.links or args.all,
        "oauth_checks": args.oauth_checks or args.all or args.confirm_playlist,
        "recommendations": args.recommendations,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Load local configuration, run selected checks, and save a safe report."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if not any(
        (
            args.offline,
            args.links,
            args.authorize,
            args.recommendations,
            args.oauth_checks,
            args.confirm_playlist,
            args.all,
        )
    ):
        parser.error("Select at least one mode flag.")

    env_path = ROOT / ".env"
    try:
        load_env_file(env_path)
    except (OSError, ValueError):
        print("Unable to load .env. Check its format without sharing its values.")
        return 2

    redactor = SecretRedactor.from_environment(os.environ)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    try:
        output_path = resolve_output_path(args.output, ROOT, timestamp)
    except (OSError, ValueError) as exc:
        print(redactor.text(exc), file=sys.stderr)
        return 2

    runner = DemoRunner(ROOT, redactor)
    requested = _requested_checks(args)
    try:
        # Browser auth is opened only when requested or required by a missing grant.
        oauth_needed = args.authorize or (
            (requested["oauth_checks"] or requested["recommendations"])
            and needs_browser_authorization(write=args.confirm_playlist)
        )
        if oauth_needed:
            runner.run_authorization(write=args.confirm_playlist)
        if requested["offline"]:
            runner.run_offline()
        if requested["links"]:
            runner.run_links()
        if requested["oauth_checks"]:
            runner.run_oauth_checks(confirm_playlist=args.confirm_playlist)
        elif requested["recommendations"]:
            runner.run_recommendations()
    finally:
        runner.close()

    # Apply redaction again to the complete report immediately before writing it.
    safe_report = redactor.value(runner.report)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(safe_report, indent=2, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )

    print("Vidora demo run")
    for check in safe_report.get("checks", []):
        label = check.get("name", "check")
        status = check.get("status", "unknown")
        fr = check.get("functional_requirement")
        detail = check.get("summary") or check.get("error_code")
        fr_tag = f" [{fr}]" if fr else ""
        print(f"- {label}{fr_tag}: {status}" + (f" ({detail})" if detail else ""))
    print("Sanitized report saved under logs/.")

    failing_statuses = {"failed", "error", "authorization_required", "quota_exceeded"}
    # Return a failure code when a selected check did not complete successfully.
    return (
        1
        if any(check.get("status") in failing_statuses for check in safe_report.get("checks", []))
        else 0
    )


if __name__ == "__main__":
    raise SystemExit(main())
