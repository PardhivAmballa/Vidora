"""
Core Model Context Protocol (MCP) Server implementation for Vidora.
Handles server lifecycle, tool routing, input validation, quota checks, and confirmation gates.
"""

import asyncio
import hashlib
import inspect
import json
import logging
import re
import sys
import threading
import time
import uuid
from typing import Any, Dict, List, Optional
from mcp.server.stdio import stdio_server
import mcp.types as types

# Prefer the newer low-level Server location; fall back for older MCP SDK versions.
try:
    from mcp.server.lowlevel import Server  # type: ignore
except ImportError:
    from mcp.server import Server  # type: ignore

# Several imports below look unused here. They are kept on purpose: existing tests and callers
# patch these names on `src.server`, and `_ServerModule` forwards the patch to the real modules.
from src.env_file import PROJECT_ENV_FILE, load_env_file
from src.provider import BaseYouTubeProvider, YouTubeDataAPIV3Provider, YouTubeProviderError
from src.quota import (
    YOUTUBE_API_METHOD_COSTS,
    QuotaAndCacheService,
    QuotaExceededError,
)
from src.similarity import rank_by_metadata_similarity
from src.analytics import analyze_user_engagement, build_user_interest_profile

from src import server_state as _server_state
from src.server_discovery import handle_tool as _handle_discovery_tool
from src.server_library import handle_tool as _handle_library_tool
from src.server_playlist import _proposal_digest, handle_tool as _handle_playlist_tool
from src.server_state import _requester_from_context, configure_services

logger = _server_state.logger


# Names whose real home is `src.server_state`. Reading or writing them on `src.server`
# is forwarded there, so the split modules always see one shared copy of the state.
_STATE_EXPORTS = {
    "logger",
    "_provider",
    "_quota_service",
    "_pending_proposals",
    "_proposal_lock",
    "_library_snapshots",
    "_LOCAL_REQUESTER",
    "PROPOSAL_TTL_SECONDS",
    "LIBRARY_READ_ESTIMATE",
    "SEARCH_COST_ESTIMATE",
    "PLAYLIST_WRITE_COST_ESTIMATE",
    "_parse_iso_duration_minutes",
    "_parse_iso_duration_seconds",
    "_video_duration_minutes",
    "_format_duration",
    "_video_result",
    "_hydrate_video_results",
    "_text_result",
    "_authorization_error_result",
    "_provider_error_result",
    "_check_user_authorization",
    "_playlist_video_items",
    "_requester_from_context",
    "configure_services",
}

# Maps a name patched on `src.server` to the handler modules that also use it, so a test
# patch (for example a fake provider) reaches every module that imported the name.
_PATCH_TARGETS = {
    "BaseYouTubeProvider": ("src.server_state",),
    "YouTubeDataAPIV3Provider": ("src.server_state",),
    "YouTubeProviderError": (
        "src.server_state",
        "src.server_discovery",
        "src.server_library",
        "src.server_playlist",
    ),
    "QuotaAndCacheService": ("src.server_state",),
    "QuotaExceededError": (
        "src.server_discovery",
        "src.server_library",
        "src.server_playlist",
    ),
    "YOUTUBE_API_METHOD_COSTS": (
        "src.server_state",
        "src.server_discovery",
        "src.server_library",
        "src.server_playlist",
    ),
    "rank_by_metadata_similarity": ("src.server_discovery",),
    "analyze_user_engagement": ("src.server_library",),
    "build_user_interest_profile": ("src.server_library",),
}


class _ServerModule(type(sys)):
    """Keep legacy server attributes connected to the shared state module."""

    def __getattribute__(self, name: str) -> Any:
        # Reads of shared state always return the live value from `server_state`.
        if name in _STATE_EXPORTS:
            return getattr(_server_state, name)
        if name == "_proposal_digest":
            from src import server_playlist

            return server_playlist._proposal_digest
        return super().__getattribute__(name)

    def __setattr__(self, name: str, value: Any) -> None:
        # Writes go to server_state first, then to every handler module that holds a copy.
        if name in _STATE_EXPORTS:
            setattr(_server_state, name, value)
        if name == "_proposal_digest":
            from src import server_playlist

            server_playlist._proposal_digest = value
        for module_name in _PATCH_TARGETS.get(name, ()):
            module = sys.modules.get(module_name)
            if module is not None:
                setattr(module, name, value)
        super().__setattr__(name, value)

    def __dir__(self) -> list[str]:
        return sorted(set(super().__dir__()) | _STATE_EXPORTS)


# Swap in the forwarding module class, then copy the current shared state onto this module.
sys.modules[__name__].__class__ = _ServerModule
globals().update({name: getattr(_server_state, name) for name in _STATE_EXPORTS})


async def handle_list_tools(*_args: Any, **_kwargs: Any) -> list[types.Tool]:
    """Expose available Vidora tools to the connected MCP client."""
    return [
        types.Tool(
            name="get_similar_videos",
            description="Compute and return a ranked list of similar videos using metadata feature vectors.",
            input_schema={
                "type": "object",
                "properties": {
                    "video_id": {"type": "string", "description": "YouTube video ID or URL"},
                    "top_k": {
                        "type": "integer",
                        "description": "Maximum number of ranked similar videos",
                    },
                    "max_candidates": {
                        "type": "integer",
                        "description": "Maximum number of search candidates to rank (1-50); "
                        "defaults to max(2 * top_k, 10)",
                    },
                },
                "required": ["video_id"],
            },
        ),
        types.Tool(
            name="get_similar_channels",
            description="Find channels similar by title and description metadata.",
            input_schema={
                "type": "object",
                "properties": {
                    "channel_id": {
                        "type": "string",
                        "description": "YouTube channel URL, @handle, or ID",
                    },
                    "top_k": {
                        "type": "integer",
                        "description": "Maximum number of similar channels",
                    },
                },
                "required": ["channel_id"],
            },
        ),
        types.Tool(
            name="get_recommendations",
            description="Recommend videos using authorized liked videos, subscriptions, and playlists; never watch history.",
            input_schema={
                "type": "object",
                "properties": {
                    "top_k": {
                        "type": "integer",
                        "description": "Maximum number of recommendations",
                    },
                },
            },
        ),
        types.Tool(
            name="analyse_library",
            description="Summarize authorized YouTube collections and optionally compare saved Vidora snapshots.",
            input_schema={
                "type": "object",
                "properties": {
                    "include_liked": {"type": "boolean", "default": True},
                    "include_subscriptions": {"type": "boolean", "default": True},
                    "include_playlists": {"type": "boolean", "default": True},
                    "compare_to_previous": {"type": "boolean", "default": False},
                    "compare_periods": {"type": "boolean"},
                    "compare_snapshots": {"type": "boolean"},
                    "period_days": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 365,
                        "default": 30,
                        "description": "Length in days of each period compared by playlist-added and subscription dates",
                    },
                },
            },
        ),
        types.Tool(
            name="create_constrained_playlist",
            description=(
                "Two stages. 1) Propose: send topic and total_duration_minutes (optionally "
                "max_video_length_minutes and language); nothing is written and a proposal_id is returned "
                "with the selected videos for the user to review. 2) Confirm: only after the user explicitly "
                "approves that proposal, send proposal_id with confirmed=true. The playlist is created from "
                "Vidora's stored copy of the reviewed proposal; it expires after 15 minutes and can be "
                "confirmed once, only from the same MCP connection."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "topic": {
                        "type": "string",
                        "description": (
                            "Subject or topic for the playlist. Required to propose; optional when "
                            "confirming, and then it must match the proposal."
                        ),
                    },
                    "total_duration_minutes": {
                        "type": "integer",
                        "description": (
                            "Maximum total duration budget. Required to propose; optional when "
                            "confirming, and then it must match the proposal."
                        ),
                    },
                    "max_video_length_minutes": {
                        "type": "integer",
                        "description": "Maximum length per video",
                    },
                    "language": {
                        "type": "string",
                        "description": (
                            "Required confirmed video language: a code such as 'en', 'en-US' or 'pt-BR', "
                            "or one of English, French, Spanish, German, Hindi, Telugu, Tamil, Japanese. "
                            "'en' also matches regional codes such as en-US; videos without language "
                            "metadata are excluded."
                        ),
                    },
                    "confirmed": {
                        "type": "boolean",
                        "description": (
                            "Set to true only after the user explicitly confirms the reviewed proposal; "
                            "requires proposal_id. Omit or false to create a proposal."
                        ),
                    },
                    "proposal_id": {
                        "type": "string",
                        "description": "Identifier of the reviewed proposal; required when confirmed is true",
                    },
                    "proposal": {
                        "type": "object",
                        "description": (
                            "Optional when confirming. If sent, it must exactly match the reviewed proposal."
                        ),
                    },
                },
                "required": [],
            },
        ),
        types.Tool(
            name="delete_user_data",
            description="Delete this MCP session's Vidora snapshots and pending playlist proposals.",
            input_schema={"type": "object", "properties": {}},
        ),
    ]


async def handle_list_resources(*_args: Any, **_kwargs: Any) -> list[types.Resource]:
    """Expose read-only quota and pending-playlist-proposal resources."""
    return [
        types.Resource(
            uri="vidora://quota/status",
            name="Quota status",
            description="Current daily YouTube API quota accounting status.",
            mime_type="application/json",
        ),
        types.Resource(
            uri="vidora://playlist/proposal",
            name="Current playlist proposal",
            description="Current pending playlist proposal and confirmation status.",
            mime_type="application/json",
        ),
    ]


async def handle_read_resource(
    uri: Any,
    *_args: Any,
    **_kwargs: Any,
) -> list[types.TextResourceContents]:
    """Read quota status or the current proposal without changing server state."""
    _LOCAL_REQUESTER = _server_state._LOCAL_REQUESTER
    resource_uri = getattr(uri, "uri", uri)
    requester = _kwargs.get("_requester", _LOCAL_REQUESTER)
    if not isinstance(resource_uri, str):
        raise ValueError("Resource URI must be a string.")
    configure_services()
    _quota_service = _server_state._quota_service
    _pending_proposals = _server_state._pending_proposals
    _proposal_lock = _server_state._proposal_lock
    assert _quota_service is not None

    if resource_uri == "vidora://quota/status":
        # Quota status is public accounting data; it is not tied to a user session.
        payload = _quota_service.get_status()
    elif resource_uri == "vidora://playlist/proposal":
        # Only expose the newest pending proposal owned by this requester.
        now = time.time()
        with _proposal_lock:
            pending = max(
                (
                    (proposal_id, entry)
                    for proposal_id, entry in _pending_proposals.items()
                    if entry.get("requester") is requester
                ),
                key=lambda pair: pair[1]["created_at"],
                default=None,
            )
            if pending is None:
                payload = {"status": "none", "proposal_id": None, "proposal": None}
            else:
                proposal_id, entry = pending
                expired = now >= entry["expires_at"]
                payload = {
                    "status": "expired" if expired else "awaiting_confirmation",
                    "proposal_id": proposal_id,
                    "created_at": entry["created_at"],
                    "expires_at": entry["expires_at"],
                    "proposal": entry["proposal"],
                }
    else:
        raise ValueError(f"Unknown resource URI: {resource_uri}")
    return [
        types.TextResourceContents(
            uri=resource_uri,
            mime_type="application/json",
            text=json.dumps(payload, indent=2),
        )
    ]


async def handle_call_tool(
    name: str,
    arguments: Optional[Dict[str, Any]] = None,
    *_args: Any,
    **_kwargs: Any,
) -> list[types.TextContent]:
    """Handle tool execution requests with input validation, quota checks, and confirmation gates."""
    logger.info("Received tool execution request: %s", name)
    configure_services()

    if not isinstance(arguments, dict):
        raise ValueError("Invalid arguments: Tool arguments must be an object.")

    _provider = _server_state._provider
    _quota_service = _server_state._quota_service
    _LOCAL_REQUESTER = _server_state._LOCAL_REQUESTER
    assert _provider is not None
    assert _quota_service is not None
    provider = _provider
    # The MCP session identity scopes snapshots and proposals; default to the local requester.
    requester = _kwargs.get("_requester", _LOCAL_REQUESTER)

    # Route each tool to the module that owns it: discovery, library analysis, or playlists.
    if name == "get_similar_videos":
        return _handle_discovery_tool(name, arguments)
    if name == "get_similar_channels":
        return _handle_discovery_tool(name, arguments)
    if name == "get_recommendations":
        return _handle_library_tool(name, arguments, requester)
    if name == "analyse_library":
        return _handle_library_tool(name, arguments, requester)
    if name == "create_constrained_playlist":
        return _handle_playlist_tool(name, arguments, requester)
    if name == "delete_user_data":
        return _handle_library_tool(name, arguments, requester)

    raise ValueError(f"Unknown tool requested: {name}")


async def _sdk_list_tools(*args: Any, **kwargs: Any) -> Any:
    """Adapt the direct tool listing to the MCP SDK result model."""
    tools = await handle_list_tools(*args, **kwargs)
    return types.ListToolsResult(tools=tools)


async def _sdk_call_tool(*args: Any, **kwargs: Any) -> Any:
    """Adapt SDK callback arguments and preserve the caller's session identity."""
    # The SDK may pass arguments positionally or by keyword depending on its version.
    context = args[0] if args else kwargs.get("context")
    if len(args) >= 2:
        params = args[1]
    else:
        params = kwargs.get("params")
    tool_name = getattr(params, "name", None)
    tool_arguments = getattr(params, "arguments", None)
    if tool_name is None and isinstance(params, dict):
        tool_name = params.get("name")
        tool_arguments = params.get("arguments")
    if not isinstance(tool_name, str):
        raise ValueError("MCP call_tool request is missing a tool name.")
    content = await handle_call_tool(
        tool_name,
        tool_arguments or {},
        _requester=_requester_from_context(context),
    )
    content_blocks: list[types.ContentBlock] = []
    content_blocks.extend(content)
    return types.CallToolResult(content=content_blocks)


async def _sdk_list_resources(*args: Any, **kwargs: Any) -> Any:
    """Adapt the direct resource listing to the MCP SDK result model."""
    resources = await handle_list_resources(*args, **kwargs)
    return types.ListResourcesResult(resources=resources)


async def _sdk_read_resource(*args: Any, **kwargs: Any) -> Any:
    """Adapt SDK resource requests and pass through the caller's session."""
    context = args[0] if args else kwargs.get("context")
    params = args[1] if len(args) >= 2 else kwargs.get("params")
    uri = getattr(params, "uri", params)
    if isinstance(params, dict):
        uri = params.get("uri", uri)
    contents = await handle_read_resource(
        uri,
        _requester=_requester_from_context(context),
    )
    resource_contents: list[types.TextResourceContents | types.BlobResourceContents] = []
    resource_contents.extend(contents)
    return types.ReadResourceResult(contents=resource_contents)


def build_server() -> Server:
    """Create and configure the MCP Server instance across SDK v1/v2 APIs."""
    # SDK v2 accepts handlers in the constructor; v1 registers them with decorators afterwards.
    try:
        constructor_parameters = inspect.signature(Server).parameters
    except (TypeError, ValueError):
        constructor_parameters = {}
    if "on_list_tools" in constructor_parameters:
        try:
            return Server(
                "vidora-youtube-intelligence",
                on_list_tools=_sdk_list_tools,
                on_call_tool=_sdk_call_tool,
                on_list_resources=_sdk_list_resources,
                on_read_resource=_sdk_read_resource,
            )
        except TypeError:
            pass

    # Older SDK versions register callbacks through decorators after construction.
    server_instance = Server("vidora-youtube-intelligence")
    registrations = (
        ("list_tools", handle_list_tools),
        ("call_tool", handle_call_tool),
        ("list_resources", handle_list_resources),
        ("read_resource", handle_read_resource),
    )
    for method_name, handler in registrations:
        register = getattr(server_instance, method_name, None)
        if callable(register):
            decorator = register()
            if callable(decorator):
                decorator(handler)
    return server_instance


app = build_server()


async def main() -> None:
    """Run the MCP server using standard input/output transport."""
    configure_services()
    logger.info("Starting Vidora MCP Server via stdio transport...")
    server_instance = build_server()
    async with stdio_server() as (read_stream, write_stream):
        await server_instance.run(
            read_stream,
            write_stream,
            server_instance.create_initialization_options(),
        )


def run_from_command_line() -> None:
    """Load the project's local .env (without overriding set variables), then serve over stdio."""
    load_env_file(PROJECT_ENV_FILE)
    asyncio.run(main())


if __name__ == "__main__":
    run_from_command_line()
