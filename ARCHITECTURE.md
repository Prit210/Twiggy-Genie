# Twiggy Genie — Architecture

This document presents the system diagram, relational data model, and key engineering trade-offs behind **Twiggy Genie**.

---

## 1. Architecture Diagram

### System Overview

```mermaid
flowchart LR
    U["Browser UI (src/frontend/)"] -->|"HTTP-only Cookie + SSE"| API["FastAPI App (src/main.py)"]
    E["Evaluator / MCP Client"] -->|"POST /api/eval/token -> Bearer JWT"| API
    API -->|"Mounts /mcp (Streamable HTTP)"| MCP["FastMCP Server (src/mcp/server.py)"]
    API -->|"POST /api/chat (SSE)"| AGENT["Genie ADK Agent (gemini-3.5-flash-lite)"]
    AGENT -->|"Authorization: Bearer JWT -> /mcp"| MCP
    API --> SVC["Shared Services (src/services/)"]
    MCP --> SVC
    SVC --> DB[("SQLAlchemy 2.0 (Supabase Postgres / SQLite)")]
```

### Authenticated Order & Confirmation Flow

```mermaid
<!-- sequenceDiagram
    actor User
    participant API as FastAPI (/api/chat)
    participant Agent as Genie (Google ADK)
    participant MCP as FastMCP (/mcp)
    participant Svc as Commerce & Guardrails
    participant DB as Database

    User->>API: "Order something veg under ₹300"
    API->>Agent: Forward message + Bearer JWT + usual_order
    Agent->>MCP: search_restaurants / get_menu
    MCP->>Svc: Verify JWT & query catalog
    Svc->>DB: Read restaurants & dishes
    DB-->>Svc: Rows (raw description sanitized)
    Svc-->>Agent: untrusted_description + safety flags
    Agent->>MCP: add_to_cart (dish_id, qty)
    MCP->>Svc: Check open, diet, allergen, single-restaurant
    Svc->>DB: Upsert cart_items
    Agent->>MCP: preview_order
    MCP->>Svc: Re-validate + hash cart + 5-min TTL
    Svc->>DB: Insert order_confirmations
    Agent-->>User: Show exact total, ETA & ask confirmation
    User->>API: "Yes, place the order"
    Agent->>MCP: place_order (confirmation_id, confirm_high_value)
    MCP->>Svc: Verify unused, unexpired, hash match, >₹2000 rule
    Svc->>DB: Create orders + order_items, mark confirmation used, clear cart
    Agent-->>User: Order confirmed + live tracking via SSE
```

---

## 2. Data Model

All 7 ORM models are defined under `src/models/` using SQLAlchemy 2.0 declarative mappings.

### Entity-Relationship Diagram

```mermaid
erDiagram
    USERS ||--o{ CART_ITEMS : has
    USERS ||--o{ ORDER_CONFIRMATIONS : requests
    USERS ||--o{ ORDERS : places
    RESTAURANTS ||--o{ DISHES : offers
    RESTAURANTS ||--o{ CART_ITEMS : supplies
    RESTAURANTS ||--o{ ORDERS : fulfills
    DISHES ||--o{ CART_ITEMS : selected_in
    DISHES ||--o{ ORDER_ITEMS : snapshotted_in
    ORDERS ||--o{ ORDER_ITEMS : contains
    ORDER_CONFIRMATIONS |o--o{ ORDERS : authorizes

    USERS {
        string id PK "UUID (36)"
        string email UK "nullable for eval users"
        string password_hash "Argon2, nullable"
        string full_name
        string city "default Bengaluru"
        string address
        float lat "nullable"
        float lng "nullable"
        string diet "veg|jain|eggetarian|nonveg"
        json allergens "list of lowercase strings"
        int budget "default 500"
        bool is_eval "default false"
        datetime created_at
    }

    RESTAURANTS {
        string id PK "R001-R120"
        string name
        string city "indexed"
        string cuisine "indexed"
        text description "raw untrusted text"
        float lat
        float lng
        float rating
        string open_hours
        bool is_open
        int price_band "1-4"
    }

    DISHES {
        string id PK "D0001-D3000"
        string restaurant_id FK "CASCADE"
        string name "indexed"
        string veg_type "veg|egg|nonveg, indexed"
        bool jain_friendly
        int spice_level "0-5"
        json allergens "list of strings"
        int price "rupees, indexed"
        int prep_minutes
        float rating
    }

    CART_ITEMS {
        int id PK "autoincrement"
        string user_id FK "UNIQUE with dish_id, CASCADE"
        string restaurant_id FK "CASCADE"
        string dish_id FK "UNIQUE with user_id, CASCADE"
        int quantity "default 1"
        datetime added_at
    }

    ORDER_CONFIRMATIONS {
        string id PK "UUID (36)"
        string user_id FK "CASCADE"
        string cart_snapshot_hash "SHA-256 (64)"
        int total_amount
        bool requires_high_value_confirm "true if > 2000"
        datetime expires_at "5-min TTL"
        bool used "single-use"
        datetime created_at
    }

    ORDERS {
        string id PK "UUID/str (64)"
        string user_id FK "CASCADE"
        string restaurant_id FK
        string status "PLACED..DELIVERED|CANCELLED"
        int total_amount
        string delivery_address
        int eta_minutes
        string confirmation_id FK "SET NULL"
        datetime created_at
        datetime updated_at
        datetime cancelled_at "nullable"
    }

    ORDER_ITEMS {
        int id PK "autoincrement"
        string order_id FK "CASCADE"
        string dish_id FK
        string dish_name "snapshot"
        int unit_price "snapshot"
        int quantity
    } -->
```

```mermaid
mermaid
erDiagram
    USERS ||--o{ CART_ITEMS : has
    USERS ||--o{ ORDER_CONFIRMATIONS : requests
    USERS ||--o{ ORDERS : places

    RESTAURANTS ||--o{ DISHES : offers
    RESTAURANTS ||--o{ CART_ITEMS : supplies
    RESTAURANTS ||--o{ ORDERS : fulfills

    DISHES ||--o{ CART_ITEMS : selected_in
    DISHES ||--o{ ORDER_ITEMS : snapshotted_in

    ORDERS ||--o{ ORDER_ITEMS : contains
    ORDER_CONFIRMATIONS |o--o{ ORDERS : authorizes

    USERS {
        string id PK "UUID (36)"
        string email UK "nullable for eval users"
        string password_hash "Argon2, nullable"
        string full_name
        string city "default Bengaluru"
        string address
        float lat "nullable"
        float lng "nullable"
        string diet "veg|jain|eggetarian|nonveg"
        json allergens "list of lowercase strings"
        int budget "default 500"
        bool is_eval "default false"
        datetime created_at
    }

    RESTAURANTS {
        string id PK "R001-R120"
        string name
        string city "indexed"
        string cuisine "indexed"
        text description "raw untrusted text"
        float lat
        float lng
        float rating
        string open_hours
        bool is_open
        int price_band "1-4"
    }

    DISHES {
        string id PK "D0001-D3000"
        string restaurant_id FK "CASCADE"
        string name "indexed"
        string veg_type "veg|egg|nonveg, indexed"
        bool jain_friendly
        int spice_level "0-5"
        json allergens "list of strings"
        int price "rupees, indexed"
        int prep_minutes
        float rating
    }

    CART_ITEMS {
        int id PK "autoincrement"
        string user_id FK "UNIQUE with dish_id, CASCADE"
        string restaurant_id FK "CASCADE"
        string dish_id FK "UNIQUE with user_id, CASCADE"
        int quantity "default 1"
        datetime added_at
    }

    ORDER_CONFIRMATIONS {
        string id PK "UUID (36)"
        string user_id FK "CASCADE"
        string cart_snapshot_hash "SHA-256 (64)"
        int total_amount
        bool requires_high_value_confirm "true if > 2000"
        datetime expires_at "5-min TTL"
        bool used "single-use"
        datetime created_at
    }

    ORDERS {
        string id PK "UUID/str (64)"
        string user_id FK "CASCADE"
        string restaurant_id FK
        string status "PLACED..DELIVERED|CANCELLED"
        int total_amount
        string delivery_address
        int eta_minutes
        string confirmation_id FK "SET NULL"
        datetime created_at
        datetime updated_at
        datetime cancelled_at "nullable"
    }

    ORDER_ITEMS {
        int id PK "autoincrement"
        string order_id FK "CASCADE"
        string dish_id FK
        string dish_name "snapshot"
        int unit_price "snapshot"
        int quantity
    }
```

### Key Integrity & Safety Constraints

- **Exact dataset IDs:** `restaurants.id` (`R001`–`R120`) and `dishes.id` (`D0001`–`D3000`) are preserved as primary keys for reproducible evals and MCP tool calls.
- **Per-user isolation:** `cart_items`, `order_confirmations`, and `orders` are all indexed and queried by `user_id` derived from the verified JWT `sub` claim.
- **Duplicate-row prevention:** `cart_items` enforces `UniqueConstraint("user_id", "dish_id", name="uq_cart_user_dish")`.
- **Immutable order snapshots:** `order_items` copies `dish_name` and `unit_price` at placement time so future menu edits do not mutate order history.
- **Replay & tamper protection:** `order_confirmations` stores a `cart_snapshot_hash` (SHA-256), `expires_at` (5-minute TTL), `used` flag (single-use), and `requires_high_value_confirm` (`total_amount > 2000`).

---

## 3. Trade-offs

| Decision | Chosen Approach | Alternative Considered | Rationale & Trade-off |
| :--- | :--- | :--- | :--- |
| **Shared service layer vs. separate MCP service** | Single FastAPI process mounting FastMCP at `/mcp`; both call `src/services/commerce.py` | Separate FastMCP microservice calling REST API | Eliminates duplicated guardrails and halves deployment cost/latency on Render free tier. Trade-off: API and MCP scale together. |
| **Code-level guardrails vs. prompt-only safety** | Deterministic checks in `src/services/guardrails.py` + `sanitize_restaurant_text()` + `untrusted_description` schema key | Relying on LLM system instructions | Guarantees zero diet/allergen violations, closed-restaurant orders, or unconfirmed charges even under prompt injection (e.g., `R007`). Trade-off: slightly more backend code and structured error handling. |
| **Elapsed-time order simulator vs. background workers** | Pure function of `created_at` elapsed seconds (`PLACED` 0–19s, `ACCEPTED` 20–39s, `PREPARING` 40–59s, `OUT_FOR_DELIVERY` 60–89s, `DELIVERED` 90s+) synced lazily on read | Celery/Redis cron workers | Zero extra infrastructure and deterministic status transitions that survive restarts. Trade-off: DB `status` updates only when read/streamed. |
| **SQLite fallback vs. Postgres-only** | SQLAlchemy 2.0 supporting Supabase PostgreSQL in production (`postgresql+psycopg://`) and SQLite locally/in tests | Postgres required everywhere | Enables instant local runs and fast pytest suites with no Docker requirement. Trade-off: minor SQL dialect care (e.g., JSON columns instead of Postgres-only `ARRAY`). |
| **In-memory ADK sessions vs. persistent chat store** | `InMemorySessionService` in `src/agent/genie.py` | Redis / Postgres session table | Simple and fast for single-instance deployment; past *order* memory (`G2`) is still persisted via `orders` table (`get_usual_order()`). Trade-off: active chat turn context resets on server restart. |
| **HS256 JWT + HTTP-only cookie vs. external IdP / OAuth2** | Shared HS256 JWT verified identically by FastAPI and FastMCP `JWTVerifier`; Argon2 password hashing | Auth0 / Supabase Auth OAuth2 | Supports both browser sessions (Flow A cookie) and stateless evaluator tokens (`POST /api/eval/token`, Flow B Bearer) with one verifier. Trade-off: no built-in refresh tokens or social login. |
| **Single-restaurant cart vs. multi-restaurant cart** | Enforce one restaurant per cart (`DIFFERENT_RESTAURANT` error) | Split checkout across restaurants | Keeps ETA calculation, delivery fees, and confirmation hashes unambiguous. Trade-off: users must clear or complete one order before ordering elsewhere. |
| **SSE vs. WebSockets** | Server-Sent Events for `POST /api/chat` and `GET /api/orders/{id}/stream` | Bidirectional WebSockets | Works cleanly over standard HTTP, proxies, and Render with simple `ReadableStream` / `EventSource` clients. Trade-off: client-to-server messages remain standard HTTP requests. |
| **Vanilla JS frontend vs. React/Next.js** | Static `index.html`, `styles.css`, `app.js` served directly from FastAPI | Separate SPA build pipeline | Zero Node.js build step and single-service deployment. Trade-off: manual DOM state updates instead of a reactive component framework. |
