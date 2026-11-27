# Vidora Repository Agent Guidelines

## Project Overview
Vidora is a Model Context Protocol (MCP) server built around the official YouTube Data API v3, local TF-IDF metadata similarity, quota/cache accounting, and a PARA-structured Obsidian Second Brain (`brain/`).

## Non-Negotiable Rules
- Use only the official YouTube Data API v3; never scrape or use unofficial APIs.
- Keep standard CI test runs offline using mocks/fixtures; never commit secrets, API keys, OAuth tokens, or real user data.
- Enforce explicit user confirmation tied to the exact proposal before creating playlists or modifying user YouTube account state.
- Maintain `[[wikilinks]]` and `brain/log.md` updates for Second Brain changes.
