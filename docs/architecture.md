# System Architecture and Design Documentation

## 1. System Overview
Vidora acts as a controlled integration layer between an MCP-capable conversational AI client and YouTube's official Data API v3. The architecture isolates external API dependencies behind a provider interface, enforces strict server-side validation and quota pre-flight checks, and maintains an Obsidian Second Brain for knowledge traceability.

---

## 2. System Component Diagram & Responsibilities

The architecture is divided into clear functional boundaries:

[ User ]
│ (Natural Language Intent)
▼
[ MCP Client ] (Claude / Gemini / ChatGPT)
│ (MCP Tool Request / JSON-RPC over stdio)
▼
[ Vidora MCP Server ] (src/server.py)
├── Input Validation Middleware (NFR-SEC-5)
├── Quota & Pre-flight Accounting (NFR-PERF-2)
└── Confirmation Gate Controller (FR-5)
│
├──────────────────────────────┐
▼                              ▼
[ YouTube Provider Adapter ]    [ Local Analysis Engine ]
(src/provider.py)             (src/similarity.py)
│                              │
▼                              ▼
[ YouTube Data API v3 ]         [ scikit-learn TF-IDF ]
(External HTTPS API)            (Cosine Similarity Scoring)

### Component Responsibilities:
* **MCP Client:** Conversational interface that collects user intent, renders structured results, and presents playlist proposals for explicit confirmation.
* **Vidora MCP Server (`src/server.py`):** Exposes tools, registers handlers, validates incoming arguments, enforces security policies, and coordinates workflow execution.
* **YouTube Provider Adapter (`src/provider.py`):** Encapsulates calls to the official YouTube Data API v3, isolating external API mechanics and error handling.
* **Metadata Analysis Engine (`src/similarity.py`):** Computes TF-IDF feature matrices and cosine similarity locally over retrieved metadata.
* **Quota & Cache Service:** Pre-flights API cost estimations against remaining daily budgets and optionally caches responses using SQLite.

---

## 3. API Sequence Diagram (Read and Discovery Flow)

```mermaid
sequenceDiagram
    participant C as MCP Client
    participant S as Vidora MCP Server
    participant P as YouTube Provider
    participant Y as YouTube Data API v3

    C->>S: call_tool()
    S->>S: validate args
    S->>S: check quota budget
    S->>P: get/search metadata
    P->>Y: HTTPS GET (v3)
    Y-->>P: JSON response
    P-->>S: normalized metadata
    S->>S: local scoring/rank
    S-->>C: TextContent result
```

### Sequence Steps:
1. **Tool Invocation:** The MCP client sends a validated tool request (`call_tool`) with arguments to the Vidora MCP server.
2. **Policy & Quota Gate:** The server validates arguments (`NFR-SEC-5`) and checks quota availability (`NFR-PERF-2`) before issuing external requests.
3. **Provider Execution:** The YouTube provider adapter (`src/provider.py`) executes the official YouTube Data API v3 call over HTTPS and normalizes fields into a consistent dictionary schema.
4. **Local Processing & Response:** The server runs local analysis/ranking or formats the structured result and returns it to the MCP client without leaking credentials or raw API tokens.

---

## 4. Entity-Relationship Diagram (SQLite Quota Ledger & Cache)

```text
+----------------------+    +----------------------+
| quota ledger         |    | metadata cache       |
+----------------------+    +----------------------+
| PK id (INTEGER)      |    | PK cache_key (TEXT)  |
| operation (TEXT)     |    | payload_json (TEXT)  |
| estimated_cost (INT) |    | fetched_at (REAL)    |
| actual_cost (INT)    |    | ttl_seconds (INT)    |
| recorded_at (REAL)   |    +----------------------+
+----------------------+
```

### Schema Notes:
* **Optional Persistence:** SQLite is optional; core server functionality continues operating even when no SQLite database file is configured.
* **Quota Auditability:** Every recorded API operation stores both estimated and actual quota costs alongside a Unix timestamp.
* **Cache Freshness:** Cached entries store retrieval time (`fetched_at`) and TTL (`ttl_seconds`) without storing OAuth secrets or tokens.

---

## 5. State Transition Diagram (Playlist Creation Workflow)

```text
[ Draft ]
│ (valid constraints & pre-flight budget)
▼
[ Validated ] ──(invalid input or quota exceeded)──► [ Rejected ]
│ (candidates selected & proposal built)
▼
[ Proposed / Awaiting Confirmation ]
├──(user cancels or challenge expires)──► [ Cancelled / Expired ] (no write)
├──(proposal modified / invalid replay)──► [ Rejected ] (requires new proposal)
└──(explicit user confirmation + valid server gate)
│
▼
[ Creating Playlist ] ──(API failure / uncertain outcome)──► [ Failed / Uncertain ]
│ (playlist created)
▼
[ Inserting Items ] ──(all inserted)──► [ Completed ]
──(partial / uncertain)──► [ Partially Completed / Uncertain ]
```

### State & Guard Highlights:
* **Mandatory Confirmation Gate:** Playlist creation requires explicit user confirmation bound to the exact proposal and verified server-side.
* **No Silent Mutation:** Any change to the proposed items or constraints invalidates prior confirmation.
* **Safe Reconciliation:** Partial item insertions and uncertain API outcomes are reported explicitly without falsely claiming complete success.