# Vidora
### YouTube Video Intelligence MCP Server for Distraction-Free Educational Playlist Curation

<p align="center">

**Team Wizards**

*AI-Assisted Software Development Life Cycle (SDLC)*

</p>

---

## 1. Project Overview

Vidora is a **Model Context Protocol (MCP) server** that enables conversational AI clients to discover, analyse, and curate YouTube educational content.

Traditional YouTube recommendations are largely driven by engagement algorithms, which may introduce unrelated or distracting content when users are trying to learn a specific subject. Finding suitable educational videos and manually building structured playlists can be time-consuming.

Vidora addresses this problem by connecting an MCP-compatible AI client to the official **YouTube Data API v3**. It uses metadata-based similarity techniques, collection-based recommendations, library analytics, and user-controlled playlist creation to provide a more focused learning experience.

The system uses:

- **Model Context Protocol (MCP):** Standardised communication between AI clients and the Vidora server.
- **YouTube Data API v3:** Official API for retrieving video, channel, and authorised user collection data.
- **TF-IDF and Cosine Similarity:** Local metadata-based similarity and ranking.
- **Quota Management and Caching:** Tracks API usage and reduces unnecessary requests.
- **Google OAuth 2.0:** Provides authorised access to user collections and playlist operations.
- **SQLite:** Optional persistence for quota accounting and public metadata caching.

Vidora does not use YouTube scraping, unofficial APIs, or claim access to user watch history.

## 2. System Architecture

Vidora follows a modular architecture in which the MCP server acts as the central orchestration layer.

### System Component Overview

```mermaid
flowchart TB
    U["User"]
    C["MCP Client<br/>(AI Assistant)"]
    S["Vidora MCP Server"]

    P["YouTube Provider Adapter"]
    Q["Quota & Cache Service"]
    A["Metadata Analysis Engine"]
    O["OAuth & Authentication"]

    Y["YouTube Data API v3"]
    DB[("SQLite Database<br/>Optional")]

    U --> C
    C <-->|MCP / stdio| S

    S --> P
    S --> Q
    S --> A
    S --> O

    P <-->|HTTPS| Y
    O --> Y

    Q <--> DB
    P --> Q
```

### Main Components

| Component | Responsibility |
|---|---|
| MCP Client | Receives user requests and displays results |
| Vidora MCP Server | Exposes MCP schemas and dispatches requests to focused handlers |
| Shared Server State | Owns services, session-scoped state, common errors, and result formatting |
| Discovery Handlers | Implements similar-video and similar-channel workflows |
| Library Handlers | Implements recommendations, library analysis, and snapshot cleanup |
| Playlist Handler | Builds constrained proposals and enforces explicit confirmation |
| YouTube Provider Adapter | Communicates with the official YouTube Data API |
| Similarity Engine | Performs TF-IDF-based metadata similarity and ranking |
| Quota & Cache Service | Tracks API usage and manages caching |
| OAuth Module | Handles Google authorisation and user credentials |
| SQLite | Optionally persists quota records and public metadata cache |

### Request Lifecycle

1. The user submits a request through an MCP-compatible AI client.
2. The client invokes the appropriate Vidora MCP tool.
3. The server validates the arguments and applies security and quota checks.
4. The provider retrieves the required YouTube metadata.
5. The analysis engine processes and ranks the retrieved information when needed.
6. The server returns structured results to the MCP client.

Playlist creation follows an additional server-side confirmation workflow before any write operation is performed.

## 3. MCP Capabilities

Vidora exposes six MCP tools and two read-only resources.

### 3.1 MCP Tools

| Tool | Functional Requirement | Description |
|---|---|---|
| `get_similar_videos` | FR-1 | Ranks videos based on metadata similarity (title, description, tags, category name) to a source video; optional `top_k` (1–25) and `max_candidates` (1–50, default `max(2 * top_k, 10)`) |
| `get_similar_channels` | FR-2 | Resolves a channel ID, URL, or handle and ranks similar channels |
| `get_recommendations` | FR-3 | Recommends videos using authorised liked videos, subscriptions, and playlists |
| `analyse_library` | FR-4 | Analyses authorised collections and optionally compares saved Vidora snapshots |
| `create_constrained_playlist` | FR-5 | Generates a playlist proposal and creates it only after explicit confirmation |
| `delete_user_data` | Supporting operation | Removes the current MCP session's in-memory snapshots and pending proposals |

**Important:** The YouTube Data API does not provide a related-videos or related-channels endpoint. Vidora retrieves candidate content and calculates similarity locally using metadata.

Vidora does not access or claim access to YouTube watch history.

The `video-to-playlist` skill also gives a short, pre-confirmation analysis of the proposed selection using available titles, descriptions, durations, language metadata, and constraint notes. It does not infer video contents beyond that metadata or change the proposal. The exact proposal still requires explicit user confirmation before any playlist write.

### 3.2 Read-only Resources

| Resource URI | Description |
|---|---|
| `vidora://quota/status` | Provides current API quota accounting: units used and remaining, safety reserve, and `search.list` calls used and remaining in YouTube's separate 100-calls-per-day bucket |
| `vidora://playlist/proposal` | Provides the current session's pending playlist proposal and status |

Resources expose information, whereas tools perform requested operations.

## 4. Technology Stack

| Category | Technology |
|---|---|
| Programming Language | Python 3.10+ |
| AI Integration | Model Context Protocol (MCP) |
| MCP Framework | Official Python MCP SDK |
| External API | YouTube Data API v3 |
| Communication | HTTPS and MCP stdio transport |
| Authentication | Google OAuth 2.0 |
| Machine Learning | scikit-learn |
| Similarity Algorithm | TF-IDF and Cosine Similarity |
| Database | SQLite (optional) |
| Testing | pytest |
| Documentation | Markdown, Mermaid, Obsidian |
| Version Control | Git and GitHub |
| CI/CD | GitHub Actions |

## 5. Project Structure

The repository is organised into backend modules, documentation, Agent Skills, automated tests, and the Second Brain knowledge base.

```text
Vidora/
│
├── src/
│   ├── server.py
│   ├── server_state.py
│   ├── server_discovery.py
│   ├── server_library.py
│   ├── server_playlist.py
│   ├── demo_runner.py
│   ├── env_file.py
│   ├── provider.py
│   ├── oauth_auth.py
│   ├── analytics.py
│   ├── quota.py
│   └── similarity.py
│
├── docs/
│   ├── architecture.md
│   ├── srs.md
│   ├── testing.md
│   ├── defects.md
│   ├── traceability.md
│   ├── api.md
│   │
│   └── adr/
│       ├── 001-mcp-transport-and-server-framework.md
│       ├── 002-youtube-api-provider-interface.md
│       ├── 003-sqlite-persistence-and-quota-ledger.md
│       └── 004-local-tfidf-similarity-and-confirmation-gate.md
│
├── skills/
│   ├── brain/
│   │   ├── brain-ingest/
│   │   │   └── SKILL.md
│   │   ├── brain-query/
│   │   │   └── SKILL.md
│   │   └── brain-refine/
│   │       └── SKILL.md
│   ├── local-check/
│   │   └── SKILL.md
│   └── video-to-playlist/
│       └── SKILL.md
│
├── brain/
│   ├── index.md
│   ├── log.md
│   ├── inbox/
│   │   └── inbox.md
│   ├── areas/
│   │   └── areas.md
│   ├── archive/
│   │   └── archive.md
│   ├── projects/
│   │   ├── stage-2-review.md
│   │   ├── stage-3-review.md
│   │   ├── stage-4-review-demo-plan.md
│   │   └── stage-4-review.md
│   └── resources/
│       ├── adr-governance-workflow.md
│       ├── cosine-similarity-tfidf.md
│       ├── github-actions-ci-setup.md
│       ├── mcp-protocol-architecture.md
│       ├── metadata-tfidf-similarity-and-constraints.md
│       ├── oauth2-token-lifecycle.md
│       ├── para-knowledge-management.md
│       ├── playlist-confirmation-and-idempotency.md
│       ├── playlist-constraint-algorithm.md
│       ├── prompt-injection-defense.md
│       ├── quota-concurrency-and-budgeting.md
│       ├── sqlite-cache-freshness-and-privacy.md
│       ├── sqlite-fixture-caching.md
│       ├── youtube-api-timeouts.md
│       ├── youtube-api-quotas.md
│
├── tests/
│   ├── _e2e_fake_youtube.py
│   ├── _e2e_server.py
│   ├── test_analytics.py
│   ├── test_demo_runner.py
│   ├── test_duration_parsing.py
│   ├── test_e2e_mcp.py
│   ├── test_live_api.py
│   ├── test_oauth_auth.py
│   ├── test_placeholder.py
│   ├── test_provider.py
│   ├── test_provider_extended.py
│   ├── test_quota.py
│   ├── test_security.py
│   ├── test_similarity.py
│   ├── test_server.py
│
├── logs/
│   └── Generated JSON demo reports (git-ignored)
│
├── .github/
│   └── workflows/
│       └── ci.yml
│
├── .env.example
├── .gitignore
├── AGENTS.md
├── LICENSE
├── pytest.ini
├── requirements.txt
├── README.md
└── run_vidora_demo.cmd
```

*Note: Local configuration, OAuth credentials, generated reports, and Obsidian workspace metadata are not intended to be shared as project source files.*

## 6. Team Workload Distribution

The project follows a modular team structure in which every member contributes to backend implementation, architecture documentation, Agent Skills, and engineering artefacts.

### Member 1 — Amballa Pardhiv (BT2024071)

**Lead: Core MCP Server, Tool Architecture & Documentation**

| Category | Responsibilities |
|---|---|
| Backend & Runner | `src/server.py`, `src/demo_runner.py` |
| Architecture & ADR | System Component Diagram in `docs/architecture.md`; ADR-001 |
| Agent Skills | `skills/brain/brain-query/SKILL.md` |
| Testing | `tests/test_server.py`, `tests/test_demo_runner.py` |
| Repository & Documentation | `README.md`, `AGENTS.md`, `run_vidora_demo.cmd` |

**Primary responsibility:** MCP server construction, tool registration, request routing, service orchestration, validation, confirmation workflows, evaluator demonstration, and project documentation.

### Member 2 — Chevuru V R Dinesh Karthik (BT2024199)

**Lead: YouTube Provider Adapter, Authentication & API Integration**

| Category | Responsibilities |
|---|---|
| Backend | `src/provider.py`, `src/oauth_auth.py`, `src/analytics.py` |
| Architecture & ADR | API Sequence Diagram in `docs/architecture.md`; ADR-002 |
| Agent Skills | `skills/brain/brain-refine/SKILL.md`, `skills/video-to-playlist/SKILL.md` |
| Testing | `tests/test_provider.py`, `tests/test_provider_extended.py`, `tests/test_oauth_auth.py`, `tests/test_analytics.py` |

**Primary responsibility:** Official YouTube API integration, provider abstraction, OAuth authentication, and collection analytics.

### Member 3 — Thummala Hemanth Reddy (BT2024105)

**Lead: Quota Accounting, Caching, Persistence & Second Brain Resources**

| Category | Responsibilities |
|---|---|
| Backend | `src/quota.py` |
| Architecture & ADR | SQLite ER Diagram in `docs/architecture.md`; ADR-003 |
| Second Brain | `brain/index.md`, `brain/inbox/`, `brain/log.md`, project tracking and research resources |
| Testing | `tests/test_quota.py` |

**Primary responsibility:** API quota estimation, quota ledger, caching, SQLite persistence, and research documentation covering database and quota management.

### Member 4 — Parimi Venkata Krishna (BT2024161)

**Lead: Similarity Engine, Validation, Security & Local-Check Skill**

| Category | Responsibilities |
|---|---|
| Backend | `src/similarity.py` |
| Architecture & ADR | Playlist Creation and Confirmation State Diagram in `docs/architecture.md`; ADR-004 |
| Agent Skills | `skills/local-check/SKILL.md`, `skills/brain/brain-ingest/SKILL.md` |
| Second Brain | Similarity, playlist constraints, security, and engineering research notes |
| Testing | `tests/test_similarity.py`, `tests/test_security.py`, `tests/test_placeholder.py` |

**Primary responsibility:** TF-IDF similarity computation, cosine similarity ranking, playlist constraints, security validation, and local project verification.

### Shared Project-Level Deliverables

All members contribute to the following shared artefacts:

- `docs/srs.md` — Software Requirements Specification.
- `docs/traceability.md` — Requirement-to-test and documentation traceability.
- `docs/testing.md` — Testing plan, test cases, execution results, and skill evaluation.
- `docs/defects.md` — Defect log with the regression test for each fix.
- `docs/architecture.md` — Complete system architecture and design diagrams.
- `docs/api.md` — MCP tool reference (inputs, outputs, errors) and troubleshooting guide.
- `docs/adr/` — Architecture Decision Records.
- `.github/workflows/ci.yml` — Continuous Integration workflow.
- `requirements.txt` — Python dependencies.
- `AGENTS.md` — Repository-specific AI coding instructions.
- `brain/` — Shared Second Brain knowledge base.

## 7. Setup and Installation

### Prerequisites

- Python 3.10 or newer.
- Git.
- A Google Cloud project with YouTube Data API v3 enabled.
- Google OAuth Desktop-app credentials for authorised operations.
- An MCP-compatible AI client for server integration.

### Step 1: Clone the repository

```powershell
git clone <YOUR_GITHUB_REPOSITORY_URL>
cd Vidora
```

### Step 2: Create a virtual environment (recommended)

```powershell
python -m venv .venv
```

Activate it using PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

### Step 3: Install dependencies

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### Step 4: Configure environment variables

Create a local `.env` file:

```powershell
Copy-Item .env.example .env
```

Configure the following values:

```dotenv
YOUTUBE_API_KEY=your_youtube_data_api_v3_key
YOUTUBE_API_TIMEOUT_SECONDS=30
GOOGLE_OAUTH_CLIENT_SECRETS_FILE=C:\path\to\your\desktop-oauth-client.json
GOOGLE_OAUTH_TOKEN_FILE=C:\Users\you\AppData\Local\Vidora\oauth-token.json
VIDORA_SQLITE_PATH=C:\Users\you\AppData\Local\Vidora\vidora.sqlite
```

**Important configuration notes:**

- `YOUTUBE_API_KEY` is used for public YouTube Data API discovery.
- `YOUTUBE_API_TIMEOUT_SECONDS` sets the positive finite per-request timeout in seconds; it defaults to `30`.
- `GOOGLE_OAUTH_CLIENT_SECRETS_FILE` points to the downloaded Google OAuth Desktop-app client credentials.
- `GOOGLE_OAUTH_TOKEN_FILE` specifies where OAuth tokens are stored.
- `VIDORA_SQLITE_PATH` optionally specifies the SQLite database location.

`.env` is a private local configuration file. `python -m src.server`, the OAuth CLI, and the demo runner load the repository-root `.env` when present; non-empty values already set in the process environment take precedence.

Never commit `.env`, OAuth credentials, tokens, or real user data.

## 8. Google OAuth Authorisation

Public YouTube discovery uses the API key. Access to authorised user collections and playlist creation requires Google OAuth 2.0.

### Authorise the Google account

Configure `GOOGLE_OAUTH_CLIENT_SECRETS_FILE`, then execute:

```powershell
python -m src.oauth_auth --authorize
```

Complete the browser authorisation flow using the Google account whose YouTube collections Vidora should access.

The credentials are saved to `GOOGLE_OAUTH_TOKEN_FILE` or, if unset, to Vidora's per-user application data directory.

Re-authorisation may be required if Google expires or revokes the grant.

## 9. Running the MCP Server

From the repository root, with the required environment variables configured:

```powershell
python -m src.server
```

Vidora starts using the MCP stdio transport.

Configure your MCP-compatible client to launch this command from the repository root with the same required environment variables.

The server communicates through standard input and output streams. Logs are written to standard error so they do not interfere with MCP protocol messages.

## 10. Testing

Vidora uses pytest for automated testing.

The standard test suite uses mocks and fixtures and does not require live YouTube API credentials or OAuth tokens.

### Compile the source and test modules

```powershell
python -m compileall src tests
```

### Run all tests

```powershell
pytest -v
```

### Run individual test modules

```powershell
pytest tests/test_server.py -v
pytest tests/test_demo_runner.py -v
pytest tests/test_provider.py -v
pytest tests/test_quota.py -v
pytest tests/test_similarity.py -v
pytest tests/test_security.py -v
```

### Testing strategy

| Testing Category | Purpose |
|---|---|
| Unit Testing | Verifies individual functions, tools, and modules |
| Integration Testing | Checks interactions between server, provider, quota, and analysis components |
| Negative Testing | Verifies invalid inputs, API failures, expired proposals, and security conditions |
| Offline Testing | Uses mocks and fixtures without live API calls |
| Live Verification | Separately exercises selected operations using real YouTube API access |

## 11. Evaluator Demo & Verification

Vidora provides two ways to execute its demonstration workflows:

1. Interactive Windows launcher: `run_vidora_demo.cmd`.
2. Direct Python CLI: `python -m src.demo_runner`.

Both use the same underlying demo runner and generate sanitised JSON reports.

### 11.1 Interactive Windows Menu

From the repository root:

```cmd
cd /d path\to\Vidora
run_vidora_demo.cmd
```

The interactive launcher provides the following options:

| Option | Operation |
|---|---|
| 1 | Offline pytest suite |
| 2 | Live video and channel discovery |
| 3 | Live OAuth, library, recommendation and playlist-preview checks |
| 4 | Full demo |
| 5 | Full demo with browser OAuth authorisation |
| 6 | Two-step playlist creation (asks you to type `yes`) |

**Important:** Option 6 performs a real write operation when the account is authorised. Use it only when you intend to create a playlist in the selected YouTube account.

### 11.2 Direct CLI Commands

Direct CLI execution is useful for repeatable verification and generating specifically named JSON reports.

Run these commands from the repository root.

**A. Offline test verification**

```cmd
python -m src.demo_runner --offline
```

Runs the automated test suite and records the results.

**B. Public video and channel discovery (FR-1 and FR-2)**

```cmd
set PYTHONPATH=.
python -m src.demo_runner --links
```

Uses the configured demonstration seed videos and channel to exercise public discovery.

**C. Live OAuth, library, recommendations and safe playlist preview**

```cmd
set PYTHONPATH=.
python -m src.demo_runner --links --oauth-checks --output logs\live_check.json
```

Exercises the live discovery, authorised collection analysis, recommendations, and playlist proposal workflow.

The playlist proposal remains unconfirmed (`confirmed=False`).

No YouTube playlist is created by this preview.

**D. Full live verification with confirmed playlist creation**

```cmd
set PYTHONPATH=.
python -m src.demo_runner --links --oauth-checks --confirm-playlist --output logs\fr_verification_report.json
```

This executes the proposal-and-confirmation workflow and enables actual playlist creation.

It also exercises the session cleanup operation.

The runner prints the proposed videos and creates the playlist only if you type `yes`.

**Warning:** This operation can create a real playlist and modify the authorised YouTube account. Execute it only after reviewing the proposed playlist and explicitly intending to create it.

**E. Run the full demo**

```cmd
python -m src.demo_runner --all
```

Runs the configured offline, discovery, and OAuth demonstration checks.

**F. Open browser OAuth authorisation**

```cmd
python -m src.demo_runner --oauth-checks --authorize
```

Use `--authorize` when the saved OAuth token is missing, revoked, or cannot be refreshed automatically.

A browser authorisation is normally required only once, unless Google expires or revokes the refresh token.

### 11.3 Quick Verification After Running

Check the generated reports:

```cmd
dir logs
```

Check Git status:

```cmd
git status --short
```

Confirm that:

- The expected JSON report was generated.
- Credentials and tokens were not exposed in the report.
- Generated logs remain ignored by Git.
- No unintended local configuration or credential files are staged.

The runner sanitises reports before writing them. Nevertheless, reports should still be reviewed before sharing.

## 12. Playlist Confirmation and Safety

Playlist creation is deliberately divided into two phases.

### Phase 1: Proposal Generation

The server:

1. Validates the requested topic and constraints.
2. Checks available quota.
3. Searches for candidate videos.
4. Filters unsuitable videos.
5. Checks duration and language constraints.
6. Generates a playlist proposal.
7. Stores the proposal with a unique identifier and SHA-256 digest.
8. Returns the proposal for user review.

### Phase 2: Explicit Confirmation

The server validates:

- Proposal ID.
- Requester/session identity.
- Proposal expiration.
- Proposal integrity using SHA-256.
- Confirmation state.
- Original constraints (`topic`, durations and `language`, if resent, must match the stored proposal).

Confirmation is a second call with `proposal_id` and `confirmed=true`. Resending the proposal object is optional; if sent, it must match the stored digest exactly. The playlist is created from the server's stored copy of the reviewed proposal, and `language` accepts a BCP-47 code (for example `en-US`) or a supported name (for example `English`).

Only after these checks does it invoke the playlist-writing workflow.

The current proposal expiration period is 15 minutes.

This design prevents modified, expired, or replayed proposals from being used to bypass the confirmation workflow.

## 13. Local Storage and Privacy

Vidora supports optional SQLite persistence.

When `VIDORA_SQLITE_PATH` is set to a non-empty path:

- The quota ledger is persisted.
- Eligible public metadata responses can be cached.
- The database parent directory is created when necessary.

When it is unset:

- Quota accounting remains in process memory.
- Persistent metadata caching is disabled.

User library collections are not written to the shared public metadata cache.

Analytics snapshots and pending playlist proposals are stored in memory and scoped to the MCP session. They do not survive a server restart.

### Security Practices

- Use only the official YouTube Data API v3.
- Do not scrape YouTube or use unofficial APIs.
- Keep OAuth credentials and tokens private.
- Request only the OAuth permissions required.
- Never commit API keys, OAuth tokens, or personal data.
- Enforce explicit confirmation before playlist creation.
- Use mocks and fixtures for standard automated tests.
- Keep MCP protocol output separate from diagnostic logs.

## 14. Architecture Decision Records (ADRs)

Significant architectural and implementation decisions are documented in `docs/adr/`.

| ADR | Decision |
|---|---|
| ADR-001 | MCP Transport and Server Framework Selection |
| ADR-002 | YouTube API Provider Interface and Mocking Strategy |
| ADR-003 | SQLite Persistence and Quota Pre-flight Ledger |
| ADR-004 | Local TF-IDF Similarity and Confirmation Gate |

Each ADR records the decision context, selected approach, alternatives, consequences, and relevant Second Brain references.

## 15. Agent Skills and Second Brain

Vidora follows an AI-assisted software development workflow using Agent Skills and an Obsidian Second Brain.

### Agent Skills

| Skill | Purpose |
|---|---|
| `brain-query` | Searches the Second Brain and retrieves relevant technical knowledge |
| `brain-refine` | Organises notes into PARA, merges duplicates, and repairs links |
| `brain-ingest` | Adds new research and technical knowledge to the vault |
| `local-check` | Checks the local project setup, tests, server and read-only functionality |
| `video-to-playlist` | Discovers videos, proposes constraints, briefly analyzes the proposed playlist, then requires explicit confirmation before creation |

Each skill contains instructions for the AI agent to follow when performing its assigned workflow.

### Second Brain Structure

The `brain/` directory maintains project knowledge using the PARA organisation method.

| Directory / File | Purpose |
|---|---|
| `brain/index.md` | Entry point to the knowledge base |
| `brain/inbox/` | Incoming and unorganised information |
| `brain/log.md` | Records important activities and updates |
| `brain/projects/` | Active project information |
| `brain/areas/` | Ongoing responsibilities |
| `brain/resources/` | Research and technical reference notes |
| `brain/archive/` | Inactive or completed material |

The Second Brain uses Obsidian wikilinks to connect research, design decisions, implementation details and documentation.

## 16. Engineering Practices and CI

The repository follows collaborative software engineering practices.

- Incremental Git commits from every team member.
- Defects are logged with a regression test in `docs/defects.md`; new work should open a GitHub Issue first and reference it in its pull request.
- Pull requests and code reviews.
- Requirement-to-test traceability.

### Branching strategy

- `main` always passes CI and is what gets released.
- Work happens on short-lived branches named `feature/<topic>`, `fix/<defect-id>` or `docs/<topic>`, merged into `main` by a pull request with at least one review; Second Brain and skill changes follow the same route (SB-5).
- Releases are annotated tags `vMAJOR.MINOR.PATCH` on `main`, each with an entry in `CHANGELOG.md`.
- In practice, changes were committed directly to `main`; the only pull request, [PR #1](https://github.com/PardhivAmballa/Vidora/pull/1), was merged without a recorded review, and no GitHub Issues were filed. `docs/traceability.md` records this; the strategy above applies to new work.

### CI checks

Every push and pull request runs: build (`compileall`), lint (`ruff`, critical rules), the offline test suite, SKILL.md frontmatter validation, brain note schema and wikilink validation, and a secret scan. Live API tests run separately on a weekly schedule with a fixed 500-unit budget.
- Automated testing using pytest.
- GitHub Actions for Continuous Integration.
- Secret and configuration protection.
- Documented architectural decisions.
- Maintenance of Agent Skills and Second Brain notes.

The CI workflow is defined in:

```text
.github/workflows/ci.yml
```

The repository also maintains:

```text
docs/traceability.md
```

This connects project requirements with implementation, tests, skills, and research references.

## 17. Known Limitations

- Public discovery requires a valid YouTube Data API v3 key.
- Personalised recommendations and library analysis require Google OAuth authorisation.
- Results depend on metadata available through the official YouTube API.
- The language filter trusts the uploader's language metadata, so a mislabelled video can pass it.
- Recommendations search the top five interest keywords, then the top two if nothing new is found.
- Similarity is calculated from metadata rather than YouTube's internal recommendation algorithm.
- YouTube API quota limits apply.
- The API does not expose watch history.
- Pending proposals and analytics snapshots are stored in process memory.
- Live verification requires internet access and valid credentials.
- Playlist creation requires an authorised Google account associated with a YouTube channel.

## 18. Future Improvements

Potential improvements include:

- More advanced metadata-based ranking and recommendation strategies.
- Better persistence and management of analytics snapshots.
- Improved evaluator-facing MCP client demonstrations.
- More extensive automated end-to-end testing.
- Additional playlist constraint and validation strategies.
- Expanded Agent Skill workflows and Second Brain integration.

## 19. Conclusion

Vidora demonstrates how the Model Context Protocol can connect conversational AI clients with external services through a modular and controlled server architecture.

By combining official YouTube API integration, metadata-based similarity, quota management, OAuth authentication, library analysis, and explicit playlist confirmation, Vidora provides a focused approach to educational video discovery and playlist curation.

The project also demonstrates collaborative AI-assisted software development through modular implementation, architecture documentation, automated testing, Agent Skills, Architecture Decision Records, and a shared Second Brain.
