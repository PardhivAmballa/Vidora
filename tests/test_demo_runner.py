from pathlib import Path

import pytest

from src.demo_runner import (
    SecretRedactor,
    _pytest_summary,
    build_parser,
    load_env_file,
    resolve_output_path,
)


def test_load_env_file_preserves_existing_values_and_strips_quotes(tmp_path: Path):
    """Loads quoted values but preserves settings already supplied by the process."""
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\n"
        "KEEP=from-file\n"
        "OVERRIDE=\"quoted value\"\n"
        "UNQUOTED=value # inline comment\n"
        "export EXPORTED='one two'\n",
        encoding="utf-8",
    )
    environ = {"KEEP": "from-process", "OVERRIDE": ""}

    load_env_file(env_file, environ)

    assert environ == {
        "KEEP": "from-process",
        "OVERRIDE": "quoted value",
        "UNQUOTED": "value",
        "EXPORTED": "one two",
    }


def test_secret_redactor_removes_configured_values_and_credential_patterns():
    """Removes configured secrets, credential patterns, and personal email addresses."""
    redactor = SecretRedactor(["placeholder-secret-value"])

    result = redactor.text(
        "placeholder-secret-value api_key=abc123 Bearer oauth-value person@example.com"
    )

    assert "placeholder-secret-value" not in result
    assert "abc123" not in result
    assert "oauth-value" not in result
    assert "person@example.com" not in result
    assert "[REDACTED]" in result


def test_report_path_stays_inside_logs(tmp_path: Path):
    """Accepts report files under logs and rejects paths outside that directory."""
    resolved = resolve_output_path(
        "logs/report.json",
        tmp_path,
        "20261127_120000",
    )
    assert resolved == (tmp_path / "logs" / "report.json").resolve()

    with pytest.raises(ValueError, match="inside the repository logs"):
        resolve_output_path("../report.json", tmp_path, "20261127_120000")


def test_parser_and_pytest_summary_support_evaluator_modes():
    """Parses evaluator mode flags and extracts a readable pytest summary."""
    args = build_parser().parse_args(["--all", "--authorize", "--confirm-playlist"])
    assert args.all is True
    assert args.authorize is True
    assert args.confirm_playlist is True
    assert _pytest_summary(
        "================ 64 passed in 3.2s ================\n"
    ) == "64 passed in 3.2s"


def test_needs_browser_authorization_detection(monkeypatch: pytest.MonkeyPatch):
    """Requests browser authorization only when saved credentials are unusable."""
    from src.demo_runner import needs_browser_authorization
    import src.oauth_auth as oauth_mod

    # A usable saved grant lets the demo continue without opening a browser.
    class _ValidCreds:
        valid = True
        expired = False

    monkeypatch.setattr(oauth_mod, "load_saved_credentials", lambda *a, **kw: _ValidCreds())
    assert needs_browser_authorization() is False

    # Missing, expired, or unreadable credentials require re-authorization.
    monkeypatch.setattr(
        oauth_mod,
        "load_saved_credentials",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("missing token")),
    )
    assert needs_browser_authorization() is True


def test_demo_runner_uses_mit_lecture_seeds_and_offline_fixtures(monkeypatch: pytest.MonkeyPatch):
    """Uses the fixed public lecture inputs and avoids network calls in tests."""
    from src.demo_runner import (
        DEFAULT_PLAYLIST_TOPIC,
        DemoRunner,
        LINK_INPUTS,
        SEED_VIDEO_IDS,
    )
    from src.quota import QuotaAndCacheService
    import src.server as server_mod

    assert SEED_VIDEO_IDS == ("cQP8WApzIQQ", "gA4YXUJX7t8")
    assert LINK_INPUTS == (
        "https://www.youtube.com/watch?v=cQP8WApzIQQ",
        "https://www.youtube.com/watch?v=gA4YXUJX7t8",
    )
    assert DEFAULT_PLAYLIST_TOPIC == "Distributed Systems and Operating Systems Lectures"

    class _LectureStubProvider:
        def extract_video_id(self, value: str) -> str:
            for vid in ("cQP8WApzIQQ", "gA4YXUJX7t8"):
                if vid in value:
                    return vid
            return value

        def get_video_metadata(self, video_id: str):
            catalog = {
                "cQP8WApzIQQ": {
                    "video_id": "cQP8WApzIQQ",
                    "title": "MIT 6.824 Lecture 1: Introduction",
                    "description": "Distributed Systems introduction and MapReduce.",
                    "channel_id": "UC_MIT_6824",
                    "channel_title": "MIT 6.824",
                    "duration": "PT55M00S",
                    "default_language": "en",
                    "tags": ["distributed systems", "mit"],
                },
                "gA4YXUJX7t8": {
                    "video_id": "gA4YXUJX7t8",
                    "title": "MIT 6.824 Lecture 2: RPC and Threads",
                    "description": "Go threads, RPC, and distributed systems.",
                    "channel_id": "UC_MIT_6824",
                    "channel_title": "MIT 6.824",
                    "duration": "PT58M00S",
                    "default_language": "en",
                    "tags": ["rpc", "threads", "distributed systems"],
                },
            }
            return catalog.get(video_id, catalog["cQP8WApzIQQ"])

        def search_candidate_videos(self, query: str, max_results: int = 10):
            return [
                {
                    "video_id": "short123456",
                    "title": "Quick RPC #shorts",
                    "description": "Short clip #shorts",
                    "channel_title": "ShortsChannel",
                    "duration": "PT25S",
                    "default_language": "en",
                },
                {
                    "video_id": "cQP8WApzIQQ",
                    "title": "MIT 6.824 Lecture 1: Introduction",
                    "description": "Distributed Systems introduction and MapReduce.",
                    "channel_title": "MIT 6.824",
                    "duration": "PT55M00S",
                    "default_language": "en",
                },
            ]

        def get_channel_metadata(self, channel_identifier: str):
            return {
                "channel_id": "UC_x5XG1OV2P6uZZ5FSM9Ttw",
                "title": "Google for Developers",
                "description": "Developer lectures and tutorials.",
            }

        def search_candidate_channels(self, query: str, max_results: int = 10):
            return [
                {
                    "channel_id": "UC_MIT_6824",
                    "title": "MIT 6.824: Distributed Systems",
                    "description": "Engineering lectures on distributed systems.",
                }
            ]

        def check_authorization(self, write: bool = False):
            return None

        def get_user_liked_videos(self):
            return [self.get_video_metadata("cQP8WApzIQQ")]

        def get_user_subscriptions(self):
            return [{"channel_id": "UC_MIT_6824", "title": "MIT 6.824", "description": "Lectures"}]

        def get_user_playlists(self, include_videos: bool = True):
            return []

    runner = DemoRunner(Path("."), SecretRedactor())
    runner._provider = _LectureStubProvider()
    runner._quota = QuotaAndCacheService(db_path=":memory:")
    server_mod.configure_services(provider=runner._provider, quota_service=runner._quota)

    runner.run_links()
    runner.run_oauth_checks(confirm_playlist=False)
    runner.close()

    # Both link checks and the playlist preview should reflect the fake provider.
    checks = runner.report["checks"]
    sim_video_checks = [c for c in checks if c["name"] == "get_similar_videos"]
    assert len(sim_video_checks) == 2
    assert sim_video_checks[0]["output"]["source_video_id"] == "cQP8WApzIQQ"
    assert sim_video_checks[1]["output"]["source_video_id"] == "gA4YXUJX7t8"

    preview_check = next(c for c in checks if c["name"] == "playlist_proposal_preview")
    assert preview_check["status"] == "awaiting_confirmation"
    assert preview_check["input"]["topic"] == DEFAULT_PLAYLIST_TOPIC
    assert preview_check["input"]["total_duration_minutes"] == 90
    assert preview_check["input"]["max_video_length_minutes"] == 60
    assert preview_check["input"]["language"] == "en"
    selected_ids = [v["video_id"] for v in preview_check["output"]["proposal"]["selected_videos"]]
    assert selected_ids == ["cQP8WApzIQQ"]
    assert "short123456" not in selected_ids
