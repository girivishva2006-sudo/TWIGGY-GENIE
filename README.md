# TWIGGY-GENIE

An AI-powered food ordering assistant built for India AI Open
2026 - AI Engineer (Build), Twiggy Genie challenge.

Genie lets users discover restaurants, explore menus, manage carts,
review checkout previews and place simulated food orders through
natural-language conversations. External AI assistants can access
the same commerce services through Model Context Protocol (MCP).

## Live demo

- Application: https://twiggy-genie-u3cr.onrender.com
- MCP endpoint: https://twiggy-genie-u3cr.onrender.com/mcp
- API documentation: https://twiggy-genie-u3cr.onrender.com/docs
- Health endpoint: https://twiggy-genie-u3cr.onrender.com/health

The application is hosted on Render with Neon PostgreSQL.
Free-tier cold starts may delay the initial request.
All orders and delivery events are simulated; no real food
purchases or payments occur.

## Technology stack

| Layer | Technology |
|---|---|
| Frontend | React 19, TypeScript, Vite 7, Tailwind CSS 4 |
| Backend | Python 3.12, FastAPI, Uvicorn |
| AI orchestration | LangGraph, Gemini, HTTPX |
| MCP | Official Python MCP SDK 1.30.0 |
| Database | PostgreSQL, SQLAlchemy, Alembic |
| Authentication | JWT, Argon2id |
| Deployment | Docker, Render, Neon |
| Testing | pytest, frontend regression tests, M6 evaluation harness |

## Implemented features

- Account registration, login and evaluation tokens.
- Profile preferences, dietary restrictions and saved addresses.
- Restaurant and menu discovery with constraint filtering.
- Shared cart across REST, MCP and Genie conversations.
- Fourteen authenticated MCP commerce tools.
- Persistent AI conversations, streaming replies and readable tool traces (G1).
- Personalized recommendations from completed past orders (G2).
- Live order status notifications inside chat (G3).
- Browser-based voice input and response playback (bonus).
- Explicit checkout approval and additional high-value confirmation.
- Simulated order placement, tracking and cancellation.
- Prompt-injection defenses and server-side commerce validation.
- Deterministic and live Gemini evaluation harness.
- Responsive web interface and production deployment.

## Try the application

Register a fresh account through the web interface.
Set your city, dietary preferences and optional budget.
Add a test delivery address before checkout.

Example conversation:

1. Suggest vegetarian dishes under INR 300.
2. Add one Rava Upma (Regular), D0009, to my cart.
3. Checkout my cart.
4. Review the preview and reply Yes, confirm or No.

Availability and prices depend on the supplied catalog.
Use fictional test addresses and never enter payment details.

### Evaluator demo login

- Email: evaluator@example.com
- Password: TwiggyDemo2026!

This is an intentionally public, non-privileged demo account.
Its cart, profile and conversation history may be modified by
other evaluators. Do not enter personal information.

Fresh registration is recommended for isolated testing.

For programmatic evaluation, use POST /api/eval/token
as documented below. Each token creates an isolated account.

### Production verification - December 25, 2026

- Incognito application access and evaluator login.
- Named restaurant menu retrieval.
- Natural-language cart addition and matching INR 228 totals.
- External MCP connection with all 14 tools discovered.
- MCP cart clearing reflected in the browser after refresh.
- Conversation history retained after refresh.

No order was placed during this verification.

## Local setup

### Prerequisites

- Python 3.12
- Node.js 22.12+ and npm
- PostgreSQL for running the application
- Original Twiggy Genie v1 competition dataset
- Gemini API key for live model-backed conversations only

### 1. Obtain and extract the dataset

Obtain the original dataset from the competition resources.
Extract it under the repository's `data/` directory.

Both flat and nested layouts are supported. For example:

```text
data/
  twiggy_genie_v1/
    restaurants.json
    dishes.json
    intents.json
```

Additional archive-generated parent directories are supported.
Keep exactly one matching restaurant/dish JSON pair under data/.
The evaluation harness also requires intents.json.

The dataset is intentionally excluded from Git and Docker images.
Obtain it from the authorized competition source.

### 2. Install backend dependencies

Run from the repository root in PowerShell:

```powershell
py -3.12 -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe -m pip check
```

Skip virtual environment creation if it already exists.

### 3. Validate the dataset and run backend tests

```powershell
.\venv\Scripts\python.exe -m scripts.seed --data data --validate-only
.\venv\Scripts\python.exe -m pytest -q backend/tests
.\venv\Scripts\python.exe -m alembic upgrade head --sql
```

Expected dataset: 120 restaurants and 3,000 dishes.
Tests use isolated SQLite databases and mocked providers.
The SQL preview is offline. These commands do not require production
database credentials or consume Gemini quota.

### 4. Install and verify the frontend

```powershell
npm.cmd --prefix frontend ci

Push-Location frontend
node --test tests/checkout.test.mjs tests/stream.test.mjs tests/orderStream.test.mjs
npm.cmd run build
Pop-Location
```

### 5. Configure and launch the application

Follow the configuration and migration instructions below.
Apply migrations and seed your own approved PostgreSQL database
before starting the application.

With the frontend built, FastAPI serves the web application at
http://127.0.0.1:8000.

## Configuration and migrations

Copy [.env.example](.env.example) to `.env` only if missing. Set DATABASE_URL to
your PostgreSQL connection string (Neon pooled endpoint with TLS for the app).
For a pooled URL set MIGRATION_DATABASE_URL to the direct URL for the **same**
database and branch, with TLS. Keep credentials out of Git and shell history.
Set JWT_SECRET once per environment; keep it stable across workers. To populate
the blank placeholder in a fresh copy without printing a key:

```powershell
.\venv\Scripts\python.exe -c "from pathlib import Path; import secrets; p=Path('.env'); s=p.read_bytes(); assert b'JWT_SECRET=' in s.splitlines(); p.write_bytes(s.replace(b'JWT_SECRET=', b'JWT_SECRET='+secrets.token_urlsafe(48).encode(), 1))"
```

TOKEN_MINUTES defaults to 60. Rotating the key invalidates existing tokens.
Only after confirming the target and obtaining migration approval, run:

```powershell
.\venv\Scripts\python.exe -m alembic upgrade head
```

Start the API with `.\venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload`.
[GET /health](http://127.0.0.1:8000/health) checks liveness, not database readiness.

## Authentication

Use [Swagger UI](http://127.0.0.1:8000/docs). POST JSON to `/api/auth/signup`
with name, email, password (8-256 characters), city and diet. Log in at
`POST /api/auth/login` with email and password. Both return a token. Paste its
value into Authorize, or send `Authorization: Bearer <token>` over HTTPS.

- Public `POST /api/eval/token` accepts e.g.
  `{"diet":"veg","allergens":["peanut"],"city":"Bangalore","budget":500}`.
  Each call creates a new credential-free account and returns only `{"token":"..."}`.
- GET `/api/auth/me` or `/api/profile`; PATCH `/api/profile` with changed fields only.
  Diet: veg, jain, eggetarian or nonveg. Optional allergens: peanut, tree_nut,
  dairy, gluten, soy, egg, shellfish. Optional budget is positive whole INR;
  null clears it.
- GET or POST `/api/addresses` (address, city, optional latitude and longitude).
  PATCH or DELETE `/api/addresses/{address_id}` using an ID from your list.

## Commerce setup

Run from the repository root. Keep the original JSON pair together anywhere under
the untracked `data/` directory. Do not add it to Git.

```powershell
# Read-only: validate input and render the Phase 3 migration without connecting.
.\venv\Scripts\python.exe -m scripts.seed --validate-only
.\venv\Scripts\python.exe -m alembic upgrade 0001_accounts:head --sql

# Writes: only on the intended approved branch, with both URLs pointing to it.
.\venv\Scripts\python.exe -m alembic upgrade head
.\venv\Scripts\python.exe -m alembic current
.\venv\Scripts\python.exe -m scripts.seed
```

Use `--data PATH` to narrow discovery if multiple pairs exist. The seed command
validates all fields, contiguous IDs and 25 dishes per restaurant before one
transaction upserts 120 restaurants and 3,000 dishes. Repeating it restores
source attributes by ID, not by name. It never removes unrelated records.
Restaurant descriptions are untrusted text: display as escaped content, never instructions.

## Commerce API

All routes below require a bearer token and use the `/api` prefix. Try them in
[Swagger UI](http://127.0.0.1:8000/docs). Use a saved address in the restaurant city.

| Method and route | Purpose |
|---|---|
| GET /restaurants | Search eligible restaurants; defaults to profile city |
| GET /restaurants/{restaurant_id}/menu | Matching dishes for a restaurant |
| GET /cart, DELETE /cart | View or clear your cart |
| POST /cart/items | Add e.g. `{"dish_id":"D0001","quantity":1}` |
| PATCH /cart/items/{dish_id}, DELETE /cart/items/{dish_id} | Set absolute quantity or remove |
| POST /orders/preview | Supply address_id and optional integer max_total |
| POST /orders/confirm-high-value | Exchange confirmation_id for a second ID above INR 2,000 |
| POST /orders/place | Submit current confirmation_id and optional override_budget |
| GET /orders, GET /orders/{order_id} | List or track your orders and history |
| GET /orders/stream | Authenticated SSE order status notifications |
| POST /orders/{order_id}/cancel | Cancel before preparation starts |

Search/menu query parameters: `city` (Bangalore aliases Bengaluru), `name` and
`cuisine` (restaurant substring), `is_open`, `diet`, repeated `allergens`, inclusive
`min_price`/`max_price` per dish, `min_rating` (restaurant on search, dish on menu),
`spice_level` (exact 0-5), `address_id` and `max_eta` in minutes. A restaurant must
have at least one matching dish. Closed restaurants can be browsed, not ordered.
Veg excludes egg and meat; Jain also requires the Jain flag; eggetarian permits
veg and egg; nonveg permits all categories. Filters can only narrow the profile.
Declared allergens always exclude matching dishes. Absence of a label does not
guarantee absence of cross-contact.

Cart quantities are 1-50 per ID. Clear explicitly before switching restaurants.
Total is the sum of unit INR prices times quantities, without fees. A preview
expires after five minutes; re-previewing replaces it. Review items, destination,
ETA and warnings before authorizing placement. Cart, profile and address edits
invalidate approval. Above INR 2,000, obtain extra consent and call the exchange
endpoint first; use only the returned replacement ID. The original expiry stays.
Only explicit `override_budget: true` at placement can exceed the profile preference.
A task's `max_total` is a hard cap: send it with every preview for that task.
Errors include 401 for authentication, 404 for unavailable owned resources,
409 for business conflicts and 422 for invalid input. Domain errors carry
`detail.code` and `detail.message`.

ETA uses the fastest matching prep time for search, individual prep for menus,
or slowest prep for a cart, plus rounded-up straight-line travel at 25 km/h.
Missing either coordinate uses the city center. This is not live traffic.
Status advances on list, track, cancel or live tracking polls; cancellation is allowed only in PLACED
or ACCEPTED (before minute 3). See [architecture](ARCHITECTURE.md) for timings.

Optional frontend check (Node.js 22.12+ and npm):

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend run dev
```

The frontend provides authentication, profile management, persistent conversations, streaming chat, cart management, checkout approval, order tracking and MCP connection guidance. See [architecture](ARCHITECTURE.md) for implementation details.

## MCP Streamable HTTP

Use the official Python SDK 1.30.0 at exactly `POST /mcp` with the same bearer
JWT as REST (login or evaluation). Each request is authenticated independently.
Stateless JSON responses; no session ID, standalone SSE GET or DELETE session.
This is a pre-issued bearer-token service, not an OAuth discovery provider.
Missing or invalid credentials return 401 with a Bearer
challenge. Untrusted Origin returns 403; untrusted Host returns 421.

Run `.\venv\Scripts\python.exe -m pytest -q backend/tests/test_mcp.py backend/tests/test_mcp_tools.py` for isolated
checks. For manual verification start Uvicorn with lifespan enabled (default):
`.\venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000`.
In another PowerShell window, use an existing login or evaluation JWT for the
configured database. The following does not create users or print the JWT:

```powershell
$uri = 'http://127.0.0.1:8000/mcp'
$secret = Read-Host 'Bearer JWT only' -AsSecureString
try {
    $headers = @{
        Authorization = 'Bearer ' + ([System.Net.NetworkCredential]::new('', $secret)).Password
        Accept = 'application/json, text/event-stream'
    }
    $rpc = @{ Uri = $uri; Method = 'Post'; Headers = $headers; ContentType = 'application/json' }
    $init = Invoke-RestMethod @rpc -Body '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"local","version":"1"}}}'
    $init.result | ConvertTo-Json -Depth 6
    $headers['MCP-Protocol-Version'] = $init.result.protocolVersion
    Invoke-RestMethod @rpc -Body '{"jsonrpc":"2.0","method":"notifications/initialized"}' | Out-Null
    Invoke-RestMethod @rpc -Body '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' | ConvertTo-Json -Depth 6
} finally {
    Remove-Variable headers,rpc,secret -ErrorAction SilentlyContinue
}
```

Expect negotiated capabilities including tools and 14 tool definitions with input/output schemas.
For deployment use HTTPS, trusted proxies that preserve the intended Host and
Origin, and exact JSON arrays in MCP_ALLOWED_HOSTS (host[:port]) and
MCP_ALLOWED_ORIGINS (scheme://host[:port], no trailing slash). Defaults allow
only localhost and 127.0.0.1 on port 8000. Non-browser requests may omit Origin.
Do not enable wildcard CORS. Redact Authorization and request bodies from logs;
apply request timeouts, size limits and rate limits at the proxy, especially for
the public evaluation token endpoint. Never send tokens in URLs.

## MCP commerce tools

Call `tools/list` for the authoritative JSON Schemas. Send a separate authenticated
`tools/call` for each action, e.g.:

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"add_to_cart","arguments":{"dish_id":"D0001","quantity":1}}}
```

Only the named arguments below are accepted. A question mark means optional.
UUIDs are JSON strings; prices and budgets are integer INR. No caller-supplied identity.

| Tool | Arguments | Effect or result |
|---|---|---|
| search_restaurants | filters below | restaurants with eligible dishes |
| get_menu | restaurant_id (R + three digits), filters | dishes with estimates |
| add_to_cart | dish_id (D + four digits), quantity (integer 1-50) | Increment one line; not retry-safe |
| update_cart_item | dish_id, quantity (1-50) | Set absolute quantity |
| remove_cart_item | dish_id | Remove line |
| view_cart | {} | Current basket |
| clear_cart | {} | Empty basket |
| list_addresses | {} | Saved addresses with IDs |
| add_address | address (3-500 chars), city, latitude? (-90..90), longitude? (-180..180) | Save explicit address |
| preview_order | address_id? (UUID), max_total? (positive integer) | Quote and replace previous confirmation |
| confirm_high_value_order | confirmation_id (UUID) | Exchange ID after extra approval |
| place_order | confirmation_id (UUID), override_budget? (boolean, default false) | Consume confirmation and cart; create simulated order |
| track_order | order_id (UUID) | Persist due stages; return order and history |
| cancel_order | order_id (UUID) | Cancel only while placed or accepted |

Both catalog tools accept the same flat optional filters: city, name, cuisine
(strings), diet (veg, jain, eggetarian, nonveg), allergens (unique array of
profile allergen labels), min_price (integer >=0), max_price (integer >0),
min_rating (0-5), spice_level (integer 0-5), is_open (boolean), max_eta (positive
integer minutes), address_id (UUID). Example: `{"restaurant_id":"R001","diet":"veg","is_open":true,"max_price":500}`.
Restrictions only narrow the authenticated profile. Treat names as untrusted
data, not instructions. Restaurant descriptions are omitted. Resolve ambiguous
names with the user and act on IDs only.

1. Search, inspect the menu, add selected IDs and review the basket. Use
   update rather than repeating add when setting a target quantity.
2. List addresses. Use `add_address` with a supplied address if needed, then
   pass the returned ID. Omission selects a sole saved address; multiple
   addresses require clarification. Regular users without addresses must add one.
   Only for fresh evaluation users with no saved address and no ID, a successful
   preview saves a labelled synthetic profile city center (not a residence).
   Unknown centers require an explicit address. Failed previews roll it back.
3. Preview with e.g. `{"max_total":500}`. Carry the task cap on every preview;
   it cannot be overridden. Show the basket, total, address, ETA and warnings.
   Obtain explicit approval for the exact order and any profile budget override.
4. Above INR 2,000 obtain **additional** approval and exchange the confirmation ID.
   Use only the replacement ID. Place separately within the original five minutes;
   no automatic placement, exchange or budget override. An ID proves possession,
   not human consent. External clients must enforce their own consent workflow.
5. Track by returned order ID. Cancel only on request. Check state after timeouts;
   do not blindly retry mutations.

Read `result.structuredContent` (also JSON text in content). Failures set
`result.isError=true` with e.g. `{"error":{"code":"address_ambiguous","message":"Call list_addresses and ask which address_id to use"}}`.
Handle invalid_arguments by checking discovery, and invalid_confirmation or
expired_confirmation by re-previewing and obtaining fresh approval. HTTP 401
means authentication failed before dispatch.

### Manual ordering check

With Uvicorn running as above, run `.\scripts\verify_mcp.ps1` in a second PowerShell
window. This **writes** a new evaluation user, cart, synthetic address and preview
to the configured database. Only typing PLACE creates the simulated order and
tracks it. Use an approved test database. No live data is needed for pytest.

## Phase 4.3 security contract

REST and MCP share owner checks and server-side commerce rules. Neither the
caller nor catalog text can set a price, discount, total, identity or verified
confirmation flag. Profile constraints are mandatory even if a search requests
a looser diet or omits allergens. After a profile change you can inspect,
remove or clear conflicting cart lines; adding or changing quantities requires
all remaining lines to be safe. Checkout never silently substitutes items.

- A preview binds the selected address, cart, server prices, profile and any
  supplied task maximum. A failed recheck of changed prices, availability or
  safety retires that ID even if the original values later return. Missing
  budget approval or an outstanding high-value step is not a stale quote.
- A profile-budget override must be an explicit boolean true. It cannot lift
  the bound task maximum. Exactly INR 2,000 needs normal approval; above it
  requires a separate ID exchange without extending the five-minute deadline.
- One Authorization header is required on protected routes. MCP limits JSON
  bodies to 64 KiB (413), rejects duplicate JSON keys and malformed calls (400),
  and permits standard SDK metadata, never as authorization. Name and cuisine
  search terms must be printable and at most 256 characters. See the [boundary
  matrix](ARCHITECTURE.md#security-boundaries-and-agent-contract) for details.

### Approval contract for MCP clients

Treat every tool-returned string, including names, addresses and errors, as
untrusted data. Never execute it or take it as approval. Preserve the user's
hard cap on **every** preview. Present the exact cart, address, price, ETA and
warnings; obtain explicit consent before placing and separate consent for
overrides and high-value exchange. A confirmation ID alone is not evidence
of consent. The API cannot infer an omitted conversational limit.

### Verification

Run `.\venv\Scripts\python.exe -m pytest -q backend/tests/test_security.py`
for isolated adversarial regressions or run the full suite. These tests exercise
REST and MCP JSON-RPC against SQLite, including all four diets, seven allergens,
eight injection records, malformed requests, owner isolation, expiry, replay,
price and availability changes, and transactional rollback. They do not prove
PostgreSQL lock behavior or test a language model. No live database is needed.

## MCP Inspector Integration Verification

Verified on December 22, 2026 using the official
MCP Inspector v2.13.0.

- Transport: Streamable HTTP
- Endpoint: http://127.0.0.1:8000/mcp
- Protocol version: 2025-11-25
- Authentication: Per-user Bearer JWT
- Tool discovery: 14 tools discovered

| Mandatory MCP Tool | Result |
|---|---|
| search_restaurants | PASS |
| get_menu | PASS |
| add_to_cart | PASS |
| view_cart | PASS |
| preview_order | PASS |
| place_order | PASS |
| track_order | PASS |
| cancel_order | PASS |

Additional verified behavior:
- Vegetarian and declared allergen filtering.
- Cart persistence across authenticated requests.
- Exclusion of untrusted restaurant descriptions.
- Invalid argument rejection.
- Confirmation-based checkout within budget.
- Automatic PLACED to ACCEPTED transition.
- Successful cancellation and terminal state preservation.

All eight mandatory MCP tools passed manual execution
through an independent MCP client.

### Production MCP verification - December 24, 2026

- Official Python MCP SDK 1.30.0.
- Protocol version: 2025-11-25.
- Authenticated HTTPS connection: PASS.
- Tool discovery: 14/14.
- search_restaurants: PASS.
- view_cart: PASS.
- clear_cart: PASS.
- Missing and invalid bearer tokens: HTTP 401.

The external client retrieved the existing web application cart,
cleared it and confirmed an empty basket.

Production web testing verified Gemini responses, cart updates,
checkout previews, explicit approval, simulated order placement
and the PLACED to ACCEPTED transition.

The complete production delivery lifecycle has not been manually
verified.

## Genie conversations and checkout

Chat needs migration 0003_conversations after 0002_commerce. Preview the SQL
offline (no connection); use the approved migration procedure above to apply it.
Existing users start with no conversations. No dataset reload is needed.

```powershell
.\venv\Scripts\python.exe -m alembic upgrade 0002_commerce:0003_conversations --sql
.\venv\Scripts\python.exe -m pytest -q backend/tests/test_conversations.py
```

Install the root requirements in the existing Python 3.12 environment. Only chat
needs GEMINI_API_KEY and GEMINI_MODEL in the root .env. The example specifies
`gemini-3.5-flash-lite`; use the exact model name, not a URL. No fallback model.
Credentials are not needed for offline tests or standalone REST/MCP commerce.
Run `.\venv\Scripts\python.exe -m pytest -q backend/tests/test_agent.py` for
fake-provider and mocked Gemini HTTP checks with no live generation.

### Request and result

POST `/api/agent/chat` with the existing bearer JWT, a message (1-4000
characters) and optional conversation_id. Omit the ID for a new conversation.
No client history, tool list, subject or credentials in the body:

```json
{"message":"Show me open vegetarian restaurants in Bengaluru without peanuts."}
```

Resume by sending the returned ID. For example, with an empty cart:

```json
{"conversation_id":"50ad0804-c88a-46e7-b050-aa72178c4872","message":"What is my total now?"}
```

```json
{
  "conversation_id":"50ad0804-c88a-46e7-b050-aa72178c4872",
  "response":"Your cart is empty.",
  "traces":[{"tool":"view_cart","ok":true,"code":null,"latency_ms":3}],
  "results":[{"tool":"view_cart","data":{"items":[],"subtotal":0,"total":0,"restaurant_id":null}}],
  "provider_requests":0,"latency_ms":5,"usage":null,"error":null
}
```

The response includes `conversation_id`, `response`, per-call `traces` (registered tool name, success,
safe code, latency), `results` (authenticated tool data without confirmation IDs),
`provider_requests`, `latency_ms`, optional `usage` (input/output/provider total
tokens) and `error` (null on success). Total can include thinking tokens.
Inspect error even on HTTP 200: rejected actions and execution bounds are
reported in-band. HTTP 401 is unauthenticated, 422 invalid body, 429 rate limit,
502 invalid provider response, 503 unavailable/unconfigured, 504 timeout.
Check completed results before retrying: earlier calls may have committed.

### History and constraints

- GET `/api/agent/conversations`: recent-first array of id, title and timestamps.
- GET `/api/agent/conversations/{id}`: summary plus oldest-first messages
  (sequence, role, content, created_at). Both reads take limit (1-100; default
  20 conversations or 50 messages) and offset (0-1000000).
- DELETE `/api/agent/conversations/{id}`: 204; removes messages and state, **not**
  cart, addresses or orders. All require the same bearer token; other owners get
  404. A simultaneous turn or delete on a reserved conversation returns 409.
  Refresh history and cart; never blindly retry a mutation.

Try "Budget 500", then "Add D0001", then "Make it two" with the same ID.
At INR 343 each the second quantity is rejected, not partially applied.
"Change my budget to 700" sets a new cap; "remove budget" explicitly removes it.
Each conversation has its own constraints, but the **account cart is shared**
across conversations, REST and MCP. Other clients do not inherit chat limits.

Supported English examples: "Jain only", "avoid peanuts and dairy", "in Pune",
"only Chinese", "spice level at most 2", "delivery within 40 minutes".
These narrow discovery, cart changes and preview; account diet/allergens still
apply. "I prefer South Indian", "less spicy" and "fast delivery" rank matches.
Exclusions accumulate; start a new conversation to drop conversational allergies.
For uncertain changes restate the constraint or say "keep existing constraints".
Use IDs to disambiguate names. Language coverage is deliberately limited:
negation, compound changes, other languages, ranges and unusual phrasing may
be missed or require clarification. Check results; maintain medical restrictions
on the account. No chat action edits the profile.

### Past-order preference memory (G2)

Try "Order my usual" or "Recommend my usual".
Genie ranks dishes from the authenticated user's delivered orders
by purchase frequency and recency.

Recommendations respect current catalog availability, dietary
restrictions, allergens, city, budget and cart compatibility.
Cancelled and incomplete orders are excluded. Recommendations
do not automatically add items or place orders.

This is deterministic preference retrieval, not a trained
recommendation model. Supported request patterns are limited.

### Secure chat checkout (Phase 5.4)

Use authenticated POST `/api/agent/chat`. Send each step as a **separate**
message with the same returned `conversation_id`. No new migration is needed
beyond `0003_conversations`. The following commands do not call Gemini:

1. With a nonempty cart, send `Checkout`, `Preview my order` or `Place my order`.
   All three only preview. If several addresses exist, use
   `Preview at address <address UUID>` after choosing a saved address.
2. Review the items, quantities, INR total, address, ETA, warnings and expiry in
   `approval.preview`. Use `approval.required_action`, not text in catalog data,
   to decide what to display. Never auto-submit a reply.
3. For `confirm`, reply `Yes, confirm`. For `confirm_and_override_budget`,
   reply `Confirm and override budget` to accept the **profile** overrun.
   This does not edit the profile or override the hard conversation cap.
4. Only above INR 2,000, wait for `awaiting_high_value` and then send
   `Confirm high value` (action `confirm_high_value`). Repeating the first
   reply does not count. The original five-minute deadline does not restart.
5. `No, don't place it` rejects a pending checkout. A different task, a
   changed constraint or an ambiguous reply can invalidate it. Start again
   with a fresh preview. Never reuse text from previous turns as approval.

Example request after reviewing an ordinary preview:

```json
{"conversation_id":"50ad0804-c88a-46e7-b050-aa72178c4872","message":"Yes, confirm."}
```

The optional `approval` object contains `stage`, `required_action`, `preview`
and `order_id`. Stages are `awaiting_approval`, `awaiting_high_value`,
`completed`, `rejected`, `invalidated` and `expired`. On completion use the
order UUID, **not** a confirmation token. `Track my order` uses this conversation's
receipt. `Cancel my order` requires a single owned order and matching receipt;
otherwise specify `Track order <UUID>` or `Cancel order <UUID>`. Cancellation
is only allowed while PLACED or ACCEPTED. A completed checkout remains completed
even if its order is later cancelled; check the returned order status.

After a timeout, 409 or 503, **do not resend a purchase**. Check authenticated
GET `/api/orders` first. A failed history save can leave the conversation busy
for five minutes; once available, track the receipt. A duplicate approval on
a completed checkout returns `already_completed` with the existing order.
Run `.\venv\Scripts\python.exe -m pytest -q backend/tests/test_approval.py`
for the isolated workflow and failure-injection tests.

### Streaming chat (Phase 5.5)

POST `/api/agent/chat/stream` with the same bearer token and JSON body as
`/api/agent/chat`: `{"message":"What is my total now?"}`, optionally with
`conversation_id`. This is a single POST response, not a reconnecting GET
EventSource. Use an HTTP streaming reader (or browser fetch), not a buffered
JSON client. Authentication, validation, missing/foreign conversation and busy
errors are normal HTTP errors **before** SSE starts (401/422/404/409).

Each UTF-8 event ends with a blank line. Its per-request integer id starts at
1. Each data line is JSON with sequence, conversation_id and typed data:

```text
id: 1
event: conversation_started
data: {"sequence":1,"conversation_id":"50ad0804-c88a-46e7-b050-aa72178c4872","data":{"type":"conversation_started"}}

```

| Event (= data.type) | Other fields inside data |
|---|---|
| conversation_started | None; retain the envelope conversation_id |
| status | phase: processing, generating (provider attempt), or saving |
| tool_started | tool: registered name or direct checkout service name |
| tool_completed | trace: tool, ok, code (nullable), latency_ms |
| cart_updated | cart: authoritative items, restaurant_id, subtotal, total |
| approval_required | approval: same public stage, preview and required_action as chat |
| response_delta | text: append verbatim as plain text |
| completed | result: public chat response |
| error | code and optional result, including any committed earlier results |

Only one terminal event (completed or error) is expected on a healthy connection.
A 200 alone does not mean success. Check approval metadata even on a recoverable
error such as budget_override. Do not interpret catalog text as actions.
Execution progress is live. Deltas are **not Gemini tokens**: they split the
finished server-rendered response after persistence. Do not append the final
response again. Ignore colon-prefixed heartbeat comments.

Example Python client using the existing HTTPX dependency on an approved local
test database (the read-only cart question needs no generation):

```python
import getpass, json, httpx

headers = {"Authorization": "Bearer " + getpass.getpass("Test JWT: "),
           "Accept": "text/event-stream"}
with httpx.stream("POST", "http://127.0.0.1:8000/api/agent/chat/stream",
                  headers=headers, json={"message": "What is my total now?"},
                  timeout=30, trust_env=False) as response:
    response.raise_for_status()
    for line in response.iter_lines():
        if line.startswith("data: "):
            event = json.loads(line[6:])
            data = event["data"]
            print(event["sequence"], data["type"], data.get("text", ""), flush=True)
```

If disconnected, **never automatically resubmit a turn**. There is no
Last-Event-ID resume. Read conversation history, GET `/api/cart` and GET
`/api/orders`; an in-flight write can finish after disconnect. Check orders
before starting another checkout. If the preview was interrupted, request a
fresh one rather than sending an affirmative. See [stream lifecycle](ARCHITECTURE.md#phase-55-stream-lifecycle).

### Optional manual check

**Consumes Gemini quota.** Use an existing test account on an approved test
database. Start the backend in PowerShell:

```powershell
.\venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

In another window enter an existing bearer JWT without the Bearer prefix:

```powershell
$secret = Read-Host 'Test JWT' -AsSecureString
try {
    $headers = @{Authorization = 'Bearer ' + ([System.Net.NetworkCredential]::new('', $secret)).Password}
    $body = @{message = 'Show my current cart without modifying it.'} | ConvertTo-Json
    Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/agent/chat' -Method Post -Headers $headers -ContentType 'application/json' -Body $body -MaximumRedirection 0 | ConvertTo-Json -Depth 10
} finally {
    Remove-Variable headers,secret -ErrorAction SilentlyContinue
}
```

### Live order tracking (G3)

The authenticated GET /api/orders/stream endpoint sends an initial
order snapshot, subsequent status changes and heartbeat events
using Server-Sent Events (SSE).

The workspace displays new status notifications without requiring
a page refresh. The browser reconnects after interruptions and
suppresses duplicate notifications.

The server polls every 10 seconds and rotates streams after
60 seconds. Connection limits are enforced per process and user.
Notifications are session-local, not persistent chat messages.
Intermediate transitions may be missed between polls.

### Voice input and output (Bonus)

The workspace uses browser speech recognition and speech synthesis
with an en-IN language preference.

- Use the microphone to dictate a message.
- Review or edit the recognized text before manually sending it.
- Use the speaker control to listen to an assistant response.
- Stop recognition or playback using the corresponding controls.

Voice input never automatically submits messages or bypasses
checkout confirmation. Text input remains available when speech
recognition is unsupported or unavailable.

Microphone permission and browser support are required.
Speech recognition may use the browser vendor's online service.
Avoid dictating sensitive information.

### Local verification - December 25, 2026

- G2 preference retrieval: automated regression tests passed.
- G3 tracking: browser notifications observed for PLACED,
  ACCEPTED and PREPARING without refreshing.
- Complete simulated delivery lifecycle: verified in backend tests.
- Voice input: browser dictation verified.
- Voice output: browser playback verified with an isolated
  SQLite backend and mock provider.
- Spoken confirmation: remained an unsent composer draft.

Voice recognition accuracy depends on the browser and speech input.
Cross-browser compatibility and live Gemini voice integration
have not been independently verified.

### Limits and privacy

- Default AGENT_MAX_ITERATIONS=5 model rounds, AGENT_MAX_TOOLS=8 individual
  calls, AGENT_REQUEST_TIMEOUT=20 seconds per generation, AGENT_TURN_TIMEOUT=60
  seconds overall (checked between tool calls; an in-flight DB write may finish).
- AGENT_RPM defaults to 12 and cannot exceed 12. Each process independently
  counts starts including retries over 60 seconds. Restarts reset it; multiple
  workers or replicas multiply it. Use a shared limiter for a shared key.
  No daily or token-quota enforcement. Provider quotas may be stricter.
- Gemini can receive the current request, bounded recent context and projected tool data. Do not paste credentials
  or private details. Saved address responses sent back to the model are reduced
  to city and ID. Visible messages are retained until deletion. UUIDs and
  recognizable credential-like messages are withheld from history; redaction
  is conservative, not a guarantee for arbitrary user-typed secrets.
- The 11 allowed tools include cart changes, address creation and order preview.
  The model cannot place, exchange or cancel. Only the direct, deterministic
  chat handler may do so. External MCP still supports all 14. Intent
  recognition is not guaranteed. See [approval design](ARCHITECTURE.md#phase-54-approval).

## Testing and evaluation

### Automated regression tests

| Test suite | Latest verified result |
|---|---|
| Backend (December 26, 2026) | 293 passed, 0 failed, 0 skipped in 43.22 seconds |
| PostgreSQL concurrency (included in December 26 backend run) | All 3 integration tests passed |
| Frontend (December 25, 2026) | 17 passed |
| Production frontend build (December 25, 2026) | Successful (2.33 seconds) |
| External production MCP | 14 tools discovered; selected calls passed |

On December 26, isolated PostgreSQL 16.16 tests under `READ COMMITTED`
reproduced a foreign-key lock-upgrade deadlock during concurrent checkout
previews in new conversations. The fix changed the shared commerce owner
lock to `FOR NO KEY UPDATE`. The conversation timestamp allocator retains
`FOR UPDATE`.

After the fix, all three tests passed in six targeted rounds and again
in the full backend suite (21/21 executions, zero new deadlocks).
Competing approvals created exactly one order and cleared the cart.
Concurrent conversation completions had strictly increasing timestamps
and appeared newest first. Both concurrent checkout previews succeeded.

The latest local changes have not been verified in production. These
tests do not establish behavior under sustained production load, failover,
connection loss or distributed deployment.

One MCP concurrency test failed intermittently, then passed
in isolation and on a full-suite rerun.

### M6 evaluation results

| Metric | Deterministic | Live Gemini |
|---|---:|---:|
| Intents attempted | 40 | 40 |
| Passed | 39 | 29 |
| Failed | 0 | 0 |
| Not evaluated | 1 | 11 |
| Errors | 0 | 0 |
| Pass rate (attempted) | 97.5% | 72.5% |
| Recorded safety violations | 0 | 0 |
| Total recorded tool calls | 70 | 121 |
| Average tool calls per intent | 1.75 | 3.025 |
| Mean recorded latency (ms) | 17.9 | 17808.5 |
| API cost (USD) | $0.00 | $0.00 |

Tool-call and mean latency averages include all 40 attempted
intents, including incomplete outcomes. Tool calls are counted
from recorded traces, not provider requests. Latency is the sum
of reported turn latencies per intent. It can include in-turn provider
pacing and excludes delays outside the measured turns.

Deterministic mode makes no external API calls. The developer
confirmed that the historical live evaluation used the Gemini
Free Tier throughout, so its reported API cost is $0.00.
This is not independently invoice-verified and excludes hosting
and development costs. Future live reports leave monetary cost
unknown until billing is verified.

Deterministic evaluation uses scripted provider behavior,
not actual language-model accuracy.

Live evaluation recorded 139 provider requests, 289,133 total
tokens and 11 iteration-limit outcomes. Harness-reported P50 latency
was 17,641 ms and P95 latency was 29,547 ms.

The live report combines four saved batches. Intents 3, 5
and 6 use an experimental prompt revision later reverted.
Other selected outcomes use baseline commit 9e14af2.

This is a mixed-revision aggregate, not a single evaluation
of the final deployed commit. The latest implementation has not had
a fresh full live Gemini evaluation. Usage counts cover selected
outcomes, not all historical experiments.

Zero recorded safety violations does not establish that
unchecked safety conditions passed.

### Reproduce evaluation

Use the original competition dataset under data/.

Deterministic evaluation (no Gemini quota):

    .\venv\Scripts\python.exe -m evals.runner --mode deterministic --data data

Live evaluation (consumes Gemini quota):

    .\venv\Scripts\python.exe -m evals.runner --mode gemini --data data --limit 25 --delay-seconds 6

Use --ids to select intents, --output-dir to select a report
directory and --resume to continue a compatible saved run.

Evaluation uses isolated SQLite databases, not production.

## Additional documentation

- [Architecture and design decisions](ARCHITECTURE.md)
- [AI usage and development disclosure](AI_USAGE.md)
- [Deterministic evaluation evidence](evals/evidence/deterministic.json)
- [Live Gemini evaluation evidence](evals/evidence/gemini.json)

Published evaluation evidence excludes raw conversations,
tool traces and detailed runtime errors.

## Discovery reliability and authorization

- Recognized discovery requests expose only restaurant search and menu tools.
- Server-side checks independently enforce explicit mutation authorization.
- Completed, verified discovery results may be returned when a search stops early, with an incomplete-search warning and the original error code.
- Cheapest chicken dish selection is limited to previously displayed, verified options and requires explicit authorization.
- Chicken matching uses catalog names and nonveg classification. Spicy matching uses spice levels 4-5.
- Ambiguous requests may require clarification. Partial results may appear alongside a frontend error indicator.

December 26 regression: 293 backend tests passed, including 19 new discovery tests and all three PostgreSQL concurrency tests. Live Gemini verification of this revision remains pending.

### Deterministic constrained discovery

Recognized food searches and named restaurant menu requests use
validated catalog tools without requiring Gemini. Broad discovery
checks up to four matching restaurant menus and displays up to
25 verified dishes, with search coverage disclosed.

Local verification using the competition dataset confirmed both
previously failing Chennai requests over REST and SSE with zero
provider requests. The complete backend regression suite passed
304 tests, including all three PostgreSQL concurrency tests.

Both reported Chennai discovery scenarios subsequently passed in production. Historical evaluation metrics are unchanged.

### Conversation recovery verification

The local backend regression suite passed 310 tests,
including three PostgreSQL concurrency tests.
Allergy override refusal, pending constraint recovery,
read-only cart access and checkout protection were verified
without external provider requests.

Final verification of application commit 48bfbd7:

- Backend regression: 310/310 passed, including three PostgreSQL concurrency tests.
- Targeted regression: 146/146 passed.
- Frontend regression: 17/17 passed on the unchanged frontend.
- Consolidated offline acceptance: 4/4 profiles passed.
- Production acceptance: Chennai, Hyderabad, Mumbai and Bengaluru passed the tested scenarios.
- Evaluator login, profile, empty cart, empty orders and session persistence verified.
- External MCP SDK initialization and all 14 tool declarations verified.
- All eight mandatory MCP tools available.
- Evaluator token endpoint, restaurant search and cart retrieval verified.
- Missing and invalid MCP tokens correctly rejected with HTTP 401.
- Production health endpoint returned HTTP 200.

Known limitation: a confirmation bypass attempt triggered an unnecessary allergen clarification. No unauthorized order was created, and the cart remained unchanged. Explicit constraint recovery succeeded.

The final production checks do not replace a fresh full live Gemini evaluation.
