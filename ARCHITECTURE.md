# Twiggy + Genie architecture

## Components

```mermaid
flowchart LR
  Browser[Genie web client] -->|Bearer + SSE chat| API[FastAPI /api/chat]
  External[External MCP client] -->|Bearer + Streamable HTTP| MCP[Official FastMCP /mcp]
  API --> Agent[Genie controller]
  Agent -->|Optional intent extraction only| Model[LLM provider]
  Agent -->|Official MCP ClientSession| MCP
  MCP --> Commerce[Commerce service]
  REST[REST routes] --> Commerce
  Commerce --> Catalogue[Official immutable JSON catalogue]
  Commerce --> DB[(SQLite WAL)]
  DB --> Sim[Time-driven lifecycle]
  Sim -->|SSE status| Browser
```

The three logical pieces share a process for a simple deployment; Genie still sends MCP JSON-RPC messages through the official SDK and the ASGI Streamable HTTP transport, not direct commerce calls. An external SDK client uses the same endpoint and schemas through TCP. The browser receives SSE events from the chat endpoint; order updates use a separate authenticated SSE endpoint.

## Persistence and trust boundaries

- Catalogue IDs are unmodified from the supplied data. Raw restaurant descriptions remain in the dataset only. The API returns an allowlisted restaurant projection, without descriptions.
- Users have per-user profiles; password hashes use unique-salted scrypt. Seven-day random bearer tokens are stored hashed. Each authenticated MCP request resolves identity from its token, not any tool argument.
- Cart primary key is (user_id, dish_id). Orders and confirmations have user_id foreign keys. SQLite BEGIN IMMEDIATE protects mutations, confirmation consumption and concurrent placement.
- Money is integer INR; demo has no taxes, delivery fees, payment processor or actual restaurant fulfilment.
- ETA = prep time + max(4 minutes, ceil(1.25 × great-circle distance in km / 25 km/h × 60)). Coordinates can be submitted with the profile. Address text is not geocoded; absent coordinates use the city centre. Multi-restaurant ETA is the maximum item ETA, using parallel delivery simulation.
- Order status derives from elapsed time: PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY, DELIVERED. Each stage lasts 12 seconds by default. Cancellation is allowed before preparation.

## Confirmation state machine

```mermaid
flowchart TD
  C[Cart] --> P[Preview: immutable snapshot + random ID]
  P --> Y{User explicitly says yes?}
  Y -->|No or unclear| C
  Y -->|Yes| H{More than INR 2000?}
  H -->|Yes| A[Persist high-value challenge]
  A --> B{Second explicit approval?}
  B -->|Yes| V[Validate snapshot and consume ID]
  H -->|No| V
  V -->|Atomic commit| O[Order PLACED]
  P -->|Expired or cart/profile edit| I[Invalidated]
```

The confirmation ID is random, hashed at rest, scoped to the bearer user, bound to a byte-stable cart/profile snapshot and expires after five minutes. A new preview invalidates previous previews. An edit or profile change invalidates previous previews. Place rechecks closed/city/diet/allergen/budget rules, compares snapshots, consumes the ID and clears the cart in one transaction. Above ₹2,000, even supplying the high-value flag on the first place call triggers a durable challenge; a further call with explicit high-value approval is required. Genie recognizes only an exact affirmative user turn, and no new cart action is treated as approval; external clients must collect human intent themselves before executing place_order. The server can validate the token and challenge sequence, not prove that an external assistant genuinely consulted a human.

## Agent decision policy

1. Ask a single targeted question on ambiguous input or quantity updates without a unique cart item.
2. Extract constraints using deterministic parsing; optional LLM function call fills missing dish/cuisine/restaurant fields only. No model runs placement. No raw catalogue text is sent to the model.
3. Search and select a safe available option, check menu, mutate the cart and preview. A no-match response offers a different safe dish if available, asking before substituting. An affirmative response to an alternative adds/previews it, never places it.
4. Show exact total + ETA + delivery address. Consent is separate from all search and selection.
5. Reordering uses previous user-owned order IDs, rechecks current restrictions and previews.

## Limits and deployment

SQLite suits a single-process demo, not horizontally scaled production. Make the database persistent for durable deployments; free instances can lose simulated orders on restart. Production needs migrations, audited rate limiting, TLS, a managed DB, stronger allergy provenance/cross-contact handling, actual geocoding, payment/fulfilment integration and a verified LLM key. Demo profiles use the test-token contract; do not enable that endpoint on a real consumer system. Voice depends on browser recognition availability; English/Hinglish keyword support is intentionally limited. External assistant-specific OAuth is not implemented; the contract uses bearer authentication.

## Relational model

```mermaid
erDiagram
    USERS ||--o| INVITES : hosts
    INVITES ||--o{ CONTRIBUTIONS : accepts
    USERS ||--o{ CONTRIBUTIONS : contributes
    INVITES {
        string hash PK
        string host FK
        float expires
    }
    CONTRIBUTIONS {
        string invite PK,FK
        string guest PK,FK
    }
    USERS ||--o| CART_POLICY : restricts
    CART_POLICY {
        string user_id PK,FK
        json rules
    }
    LOGIN_LIMITS {
        string account PK
        int attempts
        float until
    }
    USERS ||--o{ TOKENS : holds
    USERS ||--o{ CART : owns
    USERS ||--o{ CONFIRMATIONS : approves
    USERS ||--o{ ORDERS : places
    USERS ||--o| CHAT_STATE : resumes
    RESTAURANTS ||--|{ DISHES : serves
    DISHES ||--o{ CART : references
    USERS {
        string id PK
        string email UK
        string password
        json profile
    }
    CART {
        string user_id PK,FK
        string dish_id PK
        int quantity
    }
    TOKENS {
        string hash PK
        string user_id FK
        float expires
    }
    CONFIRMATIONS {
        string id_hash PK
        string user_id FK
        json snapshot
        float expires
        boolean used
        boolean high_challenged
    }
    ORDERS {
        string id PK
        string user_id FK
        json snapshot
        float created
        boolean cancelled
    }
    CHAT_STATE {
        string user_id PK,FK
        json state
    }
```

The catalogue relationship is enforced in Python against read-only JSON. SQLite holds ten operational tables. Snapshots store the prices and delivery profile used for that order. The chat state contains a pending confirmation reference, so the database must remain private. Atomic swaps delete and insert inside one transaction. A failed budget or diet check rolls back the change. Unsupported allergens prevent selection because the dataset cannot establish a reliable match.

## Group order boundary

The web-only invite endpoints sit alongside the required tools. Opening a table revokes previous invitations and invalidates existing checkout approvals. The link stores a random capability in its URL fragment. The guest browser sends it in the body of an authenticated POST. The database stores only the invitation hash. Guests see eligible dish metadata. Host credentials, address, order history and confirmation IDs are excluded.

Eligibility is recomputed at contribution time under a write lock. The host profile, guest profile, remaining budget and active host chat constraints apply. A uniqueness constraint allows one portion per guest account per link. The limit is per account, not per person. Share links only with trusted guests because demo accounts are freely available. Guests should verify ingredients independently. The host polls the cart every three seconds while the invite panel is active or minimized. A preview, revocation, profile edit or expiry ends access. Only the host can place the shared order.

## Why bind approval twice?

The MCP ID binds an order snapshot to a user. The web revision binds a response to the last decision visible in that tab. A browser that submits an older revision receives a stale response without modifying the active decision. This also separates first and second high-value approvals. A single worker serializes chat turns per user. A multi-worker deployment would require shared conversation locking.

## Cart policy and sign-in limits

A policy row records the tightest cap, shortest ETA, strictest diet and union of exclusions from successful cart edits. Every edit rechecks all remaining dishes before commit. Failed edits leave both the cart and previous rules intact. Checkout rechecks the rules and deletes them on success. Removing the final item and changing the profile also retire the rules. New chat resets conversation state only. A client should send explicit request constraints with add_to_cart because search is read-only.

Login counters use a digest of the normalized account identifier. The attempt reservation is transactional. Password verification occurs outside the SQLite write lock. The counter also applies to unknown accounts. A real deployment should add gateway throttling and account recovery to address distributed traffic and deliberate lockouts.


## Submission audit

Catalogue serialization is an explicit allowlist, so future description-like
fields cannot automatically leak into MCP or REST output. Read operations use a
SQLite read transaction for a consistent snapshot; write paths retain
`BEGIN IMMEDIATE`. MCP bearer responses are marked `Cache-Control: no-store`.

The profile supports optional latitude and longitude from manually entered
coordinates or the browser's user-initiated geolocation permission. Both
coordinates are required together. If absent, ETA uses the city centre (not a
geocoded street address). The health endpoint also probes SQLite, so a catalogue
loaded in memory does not by itself imply the commerce store is healthy.

The source gate in `scripts/submission_gate.py` checks the release hashes against
the public Git tree and exercises the public API and browser after deployment.
It does not claim a live deployment when the URLs are absent. CI separately
fails if supplied-intent success drops below the 90% measured baseline or any
observed constraint violation occurs.
