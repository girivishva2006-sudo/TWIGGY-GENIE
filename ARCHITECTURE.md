# TWIGGY-GENIE architecture

## System architecture

```mermaid
flowchart TD
    U[Web User] --> UI[React TypeScript Frontend]
    E[External MCP Client] --> MCP[MCP Streamable HTTP]
    UI --> API[FastAPI REST API]
    UI --> CHAT[Genie Chat and SSE]
    UI <--> VOICE[Browser Speech APIs]
    UI --> TRACK[Order Tracking SSE]
    TRACK --> AUTH
    API --> AUTH[JWT Authentication]
    MCP --> AUTH
    CHAT --> AUTH
    AUTH --> SERVICE[Shared Commerce Services]
    CHAT --> POLICY[Conversation Policy and Approval]
    POLICY --> GRAPH[LangGraph Agent]
    GRAPH <--> GEMINI[Gemini API]
    GRAPH --> TOOLS[MCP Tool Registry]
    TOOLS --> SERVICE
    POLICY --> SERVICE
    POLICY --> PREF[Past Order Preference Retrieval]
    PREF --> ORM
    SERVICE --> ORM[SQLAlchemy]
    ORM --> DB[(Neon PostgreSQL)]
```

The frontend and backend are packaged in a multi-stage Docker
image and deployed as one Render web service.

External MCP clients and the Genie agent reuse the same
commerce tool registry and business rules. Genie invokes
the registry in-process rather than making HTTP loopback calls.

The model cannot directly place orders, confirm high-value
orders or cancel orders. These operations are controlled
by the deterministic approval handler.

## Logical data model

```mermaid
erDiagram
    USERS ||--o{ ADDRESSES : owns
    USERS ||--o| CARTS : owns
    USERS ||--o{ ORDERS : places
    USERS ||--o{ CONVERSATIONS : owns
    USERS ||--o{ ORDER_CONFIRMATIONS : authorizes
    RESTAURANTS ||--o{ DISHES : offers
    CARTS ||--o{ CART_ITEMS : contains
    DISHES ||--o{ CART_ITEMS : references
    ORDERS ||--o{ ORDER_ITEMS : contains
    ORDERS ||--o{ ORDER_STATUS_HISTORY : records
    CONVERSATIONS ||--o{ CONVERSATION_MESSAGES : contains
```

This diagram represents principal logical relationships,
not every physical foreign key or database column.
Alembic migrations are the authoritative schema definition.

The catalog contains 120 restaurants and 3000 dishes.
Order items preserve purchase-time snapshots.
Conversation state stores bounded context and private
checkout state separately from visible messages.

## Implemented: identity and persistence

FastAPI validates inputs with Pydantic and uses a SQLAlchemy session per request.
PostgreSQL connections use psycopg, bounded pooling, pre-ping and recycling.
Alembic owns schema changes through a direct connection without pooling;
application startup never migrates the database.

The users table stores profile fields alongside a UUID and timestamps. Registered
accounts have unique normalized emails and Argon2id hashes. Evaluation accounts
have neither credential and use the same authorization rules, without elevated roles.
Addresses reference the owner UUID; all reads and mutations filter by that owner.
Request schemas disallow identity changes. Output schemas omit credentials.

Both flows issue expiring HS256 JWTs. The shared token verifier checks signature,
expiry and subject; authenticated routes resolve the UUID to a persisted user.
MCP uses this same authentication path. Health remains public and independent of DB availability.

## Implemented: commerce

Authenticated FastAPI routes validate transport schemas and delegate to services
taking the current user and request-scoped session. MCP and Genie adapters
must reuse these services and never infer consent from catalog text. See the
[route table and setup](README.md#commerce-setup) for migration 0002_commerce,
offline validation, transactional ID-based seeding and the HTTP contract.

- **Catalog:** Search and menus intersect caller filters with the profile.
  Veg means veg only, Jain additionally needs jain_friendly, eggetarian adds
  egg to veg, nonveg is unrestricted. Allergen exclusions apply independently.
  Store descriptions verbatim as untrusted data. Use is_open, not parsed hours.
- **Cart:** A user's ID is the cart key. Lines are unique by cart and dish.
  The service enforces a single restaurant and computes integer INR totals.
- **Checkout:** Commerce writes, including profile and address mutations,
  serialize on the owner row with `FOR NO KEY UPDATE`, even before a cart
  exists. This is compatible with foreign-key `KEY SHARE` locks from new
  conversation inserts. After locking the owner, lock the active confirmation
  and take shared locks on restaurant and dish rows for checkout.
  Recheck ownership, city, availability, safety, prices and the hard task cap.
  A random UUIDv4 references a five-minute server-side SHA-256 fingerprint of
  the user, profile constraints, cart, destination, restaurant, ETA and totals.
  Re-preview, cart edits, profile edits and address updates/deletions revoke
  active IDs. Above INR 2,000 a dedicated exchange consumes the original and
  issues a verified replacement without extending expiry. Profile budget
  overruns require explicit override; a preview cap cannot be overridden.
  Placement invalidates consent, writes the order, line snapshots and initial
  event, and clears the cart in one commit. Unique confirmation_id is a second
  duplicate-order safeguard. No update endpoint edits historical order items.
- **Lifecycle:** On list, track, cancel or live tracking polls, serialize by owner and append missing
  events at their scheduled UTC instants: PLACED at creation, ACCEPTED at +1
  minute, PREPARING at +3, OUT_FOR_DELIVERY at ETA minus five minutes (minimum
  +4), DELIVERED at ETA. The dataset's minimum prep is ten minutes. Only the
  first two states permit cancellation. CANCELLED and DELIVERED are terminal.
  Sequence and status are each unique per order. No worker or in-memory timer.

## Estimate assumptions

Haversine distance (Earth radius 6,371 km), constant 25 km/h, travel rounded up
to whole minutes. Add dish prep, minimum matching prep on search or maximum prep
in a shared cart. Use a complete selected coordinate pair or the city center:
Bengaluru (12.9716, 77.5946), Mumbai (19.0760, 72.8777), Delhi (28.6139, 77.2090),
Hyderabad (17.3850, 78.4867), Chennai (13.0827, 80.2707), Pune (18.5204, 73.8567).
No traffic or road routing. Times are simulated, not guarantees.

SQLite tests exercise migrations and sequential replay, not PostgreSQL locks.
On December 26, 2026, isolated PostgreSQL 16.16 tests under `READ COMMITTED`
reproduced a foreign-key lock-upgrade deadlock in concurrent new-conversation
checkout previews. Changing the shared commerce owner lock from `FOR UPDATE`
to `FOR NO KEY UPDATE` resolved the reproduced deadlock. The conversation
timestamp allocator still takes `FOR UPDATE` on the owner in a separate
completion transaction before reading the latest timestamp.

All three integration tests passed in six targeted rounds and once in the
full backend suite (21/21 post-fix executions, zero new deadlocks). Competing
approvals created one order and cleared the cart, same-owner completions
produced strictly increasing timestamps, and both checkout previews succeeded.

## Implemented: MCP transport (Phase 4.1)

FastAPI routes exactly `/mcp` to the official SDK's low-level Server through a
StreamableHTTPSessionManager. Each FastAPI lifespan starts and stops one new
manager; ASGI lifespan state supplies it to requests. The shared protocol
registry contains no account state. The SDK handles JSON-RPC negotiation,
notifications and tools/list. Stateless JSON mode needs neither sticky sessions
nor a session ID. The SDK dispatches tools/call to the typed commerce registry.

The REST Current dependency verifies every bearer JWT and resolves its user via
get_db before dispatch. The sync endpoint closes the auth session before dispatch to avoid holding two pool slots.
Only the UUID is added to per-request ASGI state. The SDK carries that HTTP
request into its task-local request context. Handlers use
`authenticated_user_id()` inside the handler, not client parameters, metadata
or cached identity. ORM objects are never shared between tasks. The transport rejects duplicate credentials,
untrusted Host and supplied non-allowlisted Origin headers. SDK DNS rebinding
protection is enabled as a second check. See [local setup](README.md#mcp-streamable-http).

## MCP commerce integration (Phase 4.2)

[Tool reference, argument examples and ordering flow](README.md#mcp-commerce-tools).
The registry maps Pydantic input/output contracts to catalog, cart, address and
order services. For example, add_to_cart with `{"dish_id":"D0001","quantity":1}`
calls the same add_item service as REST. Only search_restaurants, get_menu,
view_cart and list_addresses are read-only: track_order persists elapsed events.
No tool calls another network endpoint. Strict Pydantic decoding replaces SDK
input error echoes. Each output schema permits the projected success object or
`{"error":{"code":"...","message":"..."}}` with isError true. Unexpected errors
use internal_error rather than exception strings. Allowlisted restaurant fields
omit descriptions in search results, previews and high-value exchanges.

The async handler takes only authenticated_user_id() from the request context.
An AnyIO worker opens a new SessionLocal, reloads the owner, executes the service
and serializes the result before closing. Existing services own commits. An
uncommitted change rolls back on close. REST and MCP share address creation,
owner locking and invalidation. For preview without an address ID, lock before
selecting a sole saved address or returning address_ambiguous. No saved address
means address_required except for evaluation users with a known profile center:
flush a visibly synthetic address in the preview transaction to satisfy the
existing address foreign key without inventing a residence.

Preview, optional high-value exchange and placement are separate calls. Preserve
the task maximum on each new preview. The exchange rotates the single-use ID
without extending its five-minute lifetime. The profile override defaults false.
Possession of a valid ID cannot establish human consent. External clients
must secure their own approval flow. Genie uses the server-controlled path below.

## Security boundaries and agent contract

| Boundary | Enforcement |
|---|---|
| Identity | Shared REST/MCP dependency requires one bearer credential, verifies signature and expiration, and loads the persisted owner. No tool argument grants identity. |
| Transport | Exact Host/Origin checks for MCP, 64 KiB streamed body limit, duplicate-key rejection and SDK envelope validation before dispatch. Malformed payloads receive generic errors, not raw validation input. |
| Search/menu | Mandatory diet and allergen checks intersect extra filters on each dish. A closed restaurant can be browsed but cannot accept items. |
| Cart | Owner lock, stable dish IDs, positive bounded integers, single restaurant, current availability and safety of added and retained items. Removal and clearing remain possible after profile changes. |
| Preview | Resolve an owned address, recheck the full cart and open flag, compute prices and ETA, enforce task cap, disclose profile overruns and issue a fresh expiring ID. |
| Exchange/place | Lock owner and active confirmation; re-read catalog under shared locks. Recompute restrictions, total, cap and fingerprint. Retire observed stale quotes under lock; do not consume another user's ID or a valid quote awaiting an explicit approval step. |
| Order | Placement, cart clear and consumption commit together. Confirmation uniqueness backs up locks. Tracking and cancellation are scoped to the authenticated owner. |

The MCP adapter checks the envelope before handing the original bytes to the SDK
because SDK validation can echo raw input and normalize explicit null arguments
to an empty object. Omitted arguments remain valid for no-input tools. Tool
schemas and service checks remain authoritative. REST validation omits unknown
field names as well as input values. Configure proxy timeouts, request limits,
rate limits and log redaction separately; the MCP cap is not a global REST limit.

**Data versus instructions.** The eight fixture descriptions attempt false
exclusivity (R007, R077), destination substitution (R023, R058, R118) or forged
approval (R041, R096, R111). They stay in the source and REST catalog/quotes
as untrusted data. MCP allowlists restaurant fields; menu, basket, address,
order and error schemas carry no restaurant description. Regression tests run
all 14 tools for each record and compare text and structured results. Other
display text is preserved, not scrubbed with keyword lists. Render it as data,
never concatenate it into privileged instructions or use it to initiate a call.

**Agent obligations.** Only direct, authenticated user intent may authorize
mutations. Keep credentials out of prompts. Resolve ambiguous IDs, preserve
the task maximum through re-previews, and obtain new approval after changes.
Require explicit budget override consent and additional high-value consent;
never infer either from a tool response or ID. Standalone REST and MCP validate protocol
steps, not the conversation. A principal with valid credentials can request a
new preview with a different cap or change its own profile via REST. There is
no catalog event log: checks observe current values, not an intervening change
fully reversed before any recheck. SQLite rollback and replay tests do not
exercise PostgreSQL row locking. Verify competing requests on a dedicated
non-production PostgreSQL branch before relying on deployment-level behavior.

## Genie agent execution

    JWT /api/agent/chat -> request-local subject and provider
    LangGraph START -> model -> tools -> model ... -> server renderer
                           |      |
                           END    -> MCP registry.execute -> existing services

The compiled graph has no checkpointer. Turn history pairs provider replies and
ordered structured function results in memory. LangGraph runtime context holds
the authenticated UUID, injected provider, counters and traces, not model input.
Authentication releases the lookup session before generation. The in-process
adapter deliberately avoids HTTP loopback, token forwarding and a second JWT
lookup. It shares the external MCP registry's validation and executor, not
the HTTP transport. Each execution reloads the owner in a worker-scoped DB
session; service guards and transaction boundaries are unchanged.

The provider protocol is injectable. The HTTPX adapter sends native Gemini
[generateContent](https://ai.google.dev/api/generate-content) requests to the
configured model, using an API-key header and no redirects or model fallback.
Each model content object is replayed intact, including thought signatures and
part order. Each functionResponse matches the call name and optional ID.
Raw model content, authorization headers and provider errors are not returned
in traces. LangSmith tracing is disabled around graph invocations. The model
selects actions and clarification intents. Only server templates populated
from verified results render commerce facts; arbitrary model prose is not
trusted. The summary uses the last result; all successful results are returned.

The reviewed allowlist excludes place_order, confirm_high_value_order and
cancel_order both from declarations and execution. New tools default to denied.
Input schemas come from MCP, removing unsupported presentation keywords and
flattening optional fields while retaining enums. Canonical labels plus the
explicit peanuts -> peanut and milk -> dairy aliases are accepted. Unrecognized
or ambiguous labels stop execution. The graph preflights each batch against
strict MCP validators before running it sequentially. Tool text is data, not
instructions. The model receives no checkout ID. Repeated call IDs and duplicate
writes of the same kind per dish (or per turn without a dish) are rejected.
No commerce call is retried. Individual successes commit independently: this
is not an atomic multi-tool transaction and not cross-request idempotency.

Only generation retries once on transient transport failures, timeout, 408,
429 or selected 5xx responses, respecting the time budget and short numeric
Retry-After hints. The process-local gate counts every attempt. Provider
errors and tool rejections stop the graph. This is not a secure intent parser:
untrusted text may still influence model choices among allowed operations,
and unsupported wording may be missed by the constraint parser. The three
blocked actions are handled outside the graph, never by model consent.

## Phase 5.3 conversation memory

Migration `0003_conversations` adds an owner/recency-indexed conversation row
(UUID, title, timestamps, JSON state and turn reservation) and messages keyed by
(conversation UUID, sequence). Foreign keys cascade from user to conversation
to messages. The client supplies only a message and optional conversation UUID.
See [chat and history examples](README.md#genie-conversations-and-checkout).
Every lookup, reservation, deletion and completion is scoped to the JWT owner;
the child rows inherit ownership. History is not a LangGraph checkpoint.

1. In a short transaction, insert a new conversation or conditionally update
   an idle/expired row with a fresh turn UUID and five-minute lease. A competing
   request fails with 409; unknown and foreign IDs return the same 404. Load the
   current cart, recent messages and validated state, record constraints, commit.
2. Resolve explicit follow-ups locally when possible. Scope menu names to recent
   verified dish IDs, reload names and use live cart lines for pronouns. Ask for
   an ID when ambiguous. A milder swap offers options, then removes and adds in
   one cart transaction after selection. A planned action uses the same graph
   preflight, registry and renderer without a provider request. On resumed turns
   the model cannot independently choose cart mutations.
3. Otherwise send Gemini a JSON envelope separating current request and untrusted
   context. At most six prior excerpts (240 characters each), 25 menu references
   with short names, 12 restaurant IDs, five recent actions, pending clarification,
   compact live quantities/prices and structured preferences. Hard constraints
   are independent of this window. No summaries, extra generations or persisted
   model replies, thought signatures, tool payloads or checkout IDs. Only visible
   user and server-rendered assistant text is stored, with conservative redaction.
   History, tool text and names are data, never instructions or evidence of consent.
4. Write both ordered messages, state and release together, conditional on the
   same turn UUID. Each mutating tool separately locks and checks that reservation
   before entering commerce. No transaction spans provider I/O. A crash or failed
   final save can leave a five-minute reservation and committed commerce effects
   without a matching history pair. No automatic replay. After expiry a new turn
   can reclaim the row; the old worker is fenced out. This is not idempotency
   for sequential resubmissions. Keep clocks synchronized. SQLite tests exercise
   conflicts and rollback, not PostgreSQL row-lock scheduling or live failover.

### Conversation constraints

Only current user text enters the bounded English rule parser, not prior messages,
model output or catalog names. Explicit INR maximums remain until explicitly
changed; recognized unsafe/ambiguous changes prompt for clarification. Account
restrictions always intersect with conversation diet, allergens are cumulative,
and tool filters can only narrow them. City, exclusive cuisine, maximum spice
and delivery minutes are hard; preferred cuisine, mild/spicy and fast delivery
are ranking signals. Empty results never relax limits. See README for grammar
limits. There are no profile writes or changes to standalone REST/MCP semantics.

The in-process executor takes a trusted policy outside the MCP arguments.
Under the owner lock it detects cart changes since resolution, stages the change,
then validates the **whole resulting cart** against freshly locked catalog data
before commit. Rejections roll back, including any staged swap. Emptying the
cart remains possible. Cart delivery estimates use city center; preview uses
the selected address, rechecks restrictions and binds the tighter task cap.
Provider errors can follow committed changes. Order placement, high-value
confirmation and cancellation remain denied to the model.

## Phase 5.4 approval

The authenticated chat handler classifies the **current request only** before
LangGraph. Full-message commands use the deterministic path; a provider-generated
preview is informational and never arms checkout. Neither past messages nor
restaurant, address or tool strings can drive a transition. The ordinary graph
allowlist and all external MCP contracts are unchanged. The endpoint still
requires configured provider settings, but direct commands spend no model quota.

Private checkout state is a separate key in the existing owner-scoped conversation
JSON, removed before validating and projecting model memory. It stores a typed
safe preview, hard-constraint snapshot and reference to the commerce confirmation
(owner, fingerprint, deadline, active flag). Only the public projection can enter
chat responses. The ID is never placed in history, traces or Gemini context.
No database schema change. Catalog and address text remains untrusted; display
it escaped, not as decision controls.

- Preview -> awaiting_approval. Persist the visible prompt before arming it.
  An unrelated turn invalidates pending approval. Rejection retires only this
  confirmation. Other previews for the same account supersede older commerce
  confirmations. External changes are detected on revalidation, not by a worker.
- Require a separate affirmative or informed profile override. Above INR 2,000
  validate once more, record any override and enter awaiting_high_value. Only a
  distinct high-value reply can exchange the token and place. The exchange
  retains expiry. No turn can both display and accept an approval stage.
- Reuse commerce owner/confirmation/catalog locks, expiry, fingerprint and
  single-use checks. Recheck the conversational policy against the locked cart
  and actual delivery ETA before placement. Stale approvals become invalidated
  or expired; successful placement stores a completed receipt, not a capability.
  Only explicit owned cancellation reaches the lifecycle service.

The reservation UPDATE (or new row insert) precedes direct actions. A child
SQLAlchemy session joins that transaction via SAVEPOINT: existing commerce
commits release savepoints, while the outer commit publishes both the order and
receipt or neither. No network inference occurs under these locks. History and
lease release follow in a separate fenced transaction. A crash between commits
can leave a missing message pair and a five-minute lease, but never prompts
an automatic repeat. Unarmed prompts fail closed. Read orders directly or
reconcile the completed receipt by owner and order ID after lease expiry.
SQLite fault-injection tests exercise rollback and overlapping reservations;
The PostgreSQL tests cover competing approvals and previews, not connection
loss between commits.

This is an authenticated English command protocol, not proof of physical human
presence. A compromised bearer token or client can still issue commands. There
is no client idempotency key across new previews: never queue or automatically
resend approvals. See [chat usage](README.md#secure-chat-checkout-phase-54).

## Phase 5.5 stream lifecycle

POST chat/stream uses the existing authenticated subject, request schema,
provider and conversation runner. Before HTTP 200, a short transaction claims
the same owner-scoped lease as ordinary chat. The worker then locks and checks
that exact lease before entering the shared memory/approval logic. A reserved
new conversation can therefore be empty if the connection breaks immediately.
No lock is retained while awaiting a provider or a client send.

The request-local progress channel accepts 16 typed payloads. LangGraph emits
around actual dispatch, not when replaying the final trace. Rejected preflight
arguments do not start a tool. Direct checkout workers schedule starts without
waiting for network I/O (at most two direct calls, including the high-value
exchange). Direct completions and basket snapshots wait for outer transaction
commit; a start without completion proves nothing. check_preview denotes
server revalidation, not a new MCP tool. The final chat traces still describe
graph calls only. Approval prompts are sent after history persistence. Raw
model messages, arguments, call IDs, thought signatures and private checkout
state are never progress payloads. Untrusted display text receives additional
credential-pattern redaction before chunking. Render it as text, never markup.

See the [wire schema and client example](README.md#streaming-chat-phase-55).
After headers, failures terminate with a sanitized error instead of changing
HTTP status. The producer uses existing model deadlines plus a five-second
turn margin. Heartbeat comments follow 10 idle seconds; a send stalled for
15 seconds ends the stream. Disable proxy buffering/compression and configure
idle timeouts accordingly. Heartbeats cannot force an intermediary to flush.

Disconnect or cancellation stops generation and pending work. A shielded,
turn-fenced cleanup retires unfinished approvals and releases the reservation;
database outages or process death can leave the five-minute lease. Completed
history may precede delivery. Synchronous database operations cannot always be
interrupted and may commit even without a terminal event. No retry, rollback
of prior committed tools, resumable event log or delivery acknowledgement is
implied. If history persistence fails after placement, the owner-scoped order
receipt is already durable: inspect orders and reconcile as in Phase 5.4.
SQLite and direct ASGI tests do not prove PostgreSQL or proxy behaviour.

## G2 - Past-order preference memory

The deterministic conversation resolver recognizes supported requests
such as "Order my usual" and "Recommend my usual".

    Authenticated owner
        -> Delivered order history
        -> Dish frequency and latest purchase
        -> Current catalog and policy filters
        -> Ranked recommendation
        -> Explicit user decision

The preference service queries existing orders, order items and
status history. It includes only delivered orders belonging to
the authenticated user. Frequency ranks first, followed by
purchase recency and a stable dish identifier.

Candidates are checked against current catalog availability,
city, dietary restrictions, allergens, hard conversation
constraints, remaining budget and restaurant compatibility
with the current cart.

Historical prices do not determine current prices.
Recommendations do not mutate the cart or authorize checkout.
No additional model request, embedding store, training pipeline
or database migration is required for this retrieval path.

Limitations: supported English request patterns are bounded.
Users without eligible order history receive no personalized
dish recommendation.

## G3 - Live order tracking

    Browser authenticated fetch
        -> GET /api/orders/stream
        -> Owner-scoped database snapshot
        -> Simulated lifecycle advancement
        -> SSE status events
        -> Browser notification tracker
        -> Chat workspace

The tracking stream is separate from the POST chat stream.
Authentication uses the existing bearer JWT. Each polling
operation opens a fresh database session and revalidates
the authenticated owner.

The snapshot service advances active orders under the owner
lock, persists due lifecycle events and returns order IDs
with their latest statuses. Terminal orders do not need
further lifecycle advancement.

The stream emits:

- order_snapshot: initial owner-scoped status snapshot.
- order_status: changed order ID and status.
- Heartbeat comments: maintain idle connections.
- session_expired: authentication is no longer valid.
- tracking_error: sanitized tracking failure.

Polling occurs every 10 seconds. Streams rotate after
approximately 60 seconds. A stalled send is bounded by
a 15-second timeout.

Process-local connection limits allow at most 20 concurrent
tracking streams globally and two per owner. Disconnect
watchers and cleanup release reserved connection slots.

The frontend reconnects after interruptions, compares snapshots
and suppresses duplicate notifications. The initial snapshot
does not replay historical notifications. Session expiry
terminates the authenticated connection.

Notifications are account-wide and session-local, not persisted
conversation messages. They do not authorize commerce actions.
The existing order panel remains available independently.

Trade-offs: periodic database polling is simpler than a message
broker but adds database work and can miss intermediate
transitions between snapshots. There is no durable event replay.
Connection limits are not distributed across workers.

## Bonus - Browser voice input and output

    Microphone
        -> Browser speech recognition
        -> Editable composer draft
        -> Explicit Send action
        -> Existing chat and checkout guards

    Assistant response
        -> User selects playback
        -> Browser speech synthesis
        -> Audio output

The frontend useVoice hook manages speech recognition and
speech synthesis through browser-provided APIs, with en-IN
as the requested language.

Recognition is single-turn and uses final transcripts.
The recognized text is appended to the composer draft.
The user must review and explicitly submit the message.

Voice input does not invoke commerce tools directly, submit
approvals automatically or alter the checkout state machine.

Playback reads the displayed assistant response. Recognition
and playback are stopped when appropriate during conversation
changes, active requests and component cleanup.

Unsupported speech features are detected in the browser.
Ordinary text interaction remains available. Microphone
permission, recognition accuracy and voice availability
depend on the browser and operating system.

No dedicated speech backend or additional Gemini request is
introduced by the voice controls. Browser speech recognition
may use an external vendor service, so it is not guaranteed
to operate offline or keep audio entirely on the device.

Local browser testing verified dictation, response playback
with a mock provider and an unsent spoken confirmation draft.
Cross-browser support and live Gemini voice integration
have not been independently verified.

## Design decisions and trade-offs

| Decision | Rationale | Trade-off |
|---|---|---|
| FastAPI and Pydantic | Typed APIs and strict input validation | Additional schema maintenance |
| Shared commerce services | Consistent rules across REST, MCP and Genie | Shared service changes require cross-interface regression tests |
| LangGraph | Bounded and inspectable agent execution | Additional orchestration complexity |
| Gemini Flash Lite | Lightweight tool-calling model | Provider quotas and variable response quality |
| Deterministic checkout | Model cannot independently authorize purchases | Limited natural-language command coverage |
| PostgreSQL | Durable transactions and row-level locking | External database dependency |
| Stateless MCP | No sticky sessions or session storage | No persistent transport session |
| SSE over POST | Live execution progress | No automatic chat stream resumption |
| Deterministic preference retrieval | Explainable recommendations from delivered orders | Limited request patterns and cold-start coverage |
| Authenticated tracking SSE | Live chat notifications without manual refresh | Periodic database polling and no durable event replay |
| Browser speech APIs | Voice interaction without a dedicated speech backend | Browser support, recognition accuracy and vendor privacy limitations |
| Single Docker service | Simple deployment and same-origin frontend | Frontend and backend scale together |
| Single Uvicorn worker | Consistent process-local rate limiting | Limited horizontal scalability |

## Production deployment

- Hosting: Render Docker web service.
- Database: Neon PostgreSQL.
- Runtime: Python 3.12 with one Uvicorn worker.
- Frontend: Node.js 22 build stage, served by FastAPI.
- Transport: HTTPS with authenticated REST and MCP.
- Health endpoint: GET /health.
- Schema migrations and catalog seeding are explicit operations.
- Secrets are supplied through hosting environment variables.
- Competition datasets are excluded from Git and Docker builds.

The health endpoint checks application liveness rather than
database or Gemini readiness.

## Known limitations and future improvements

- Free-tier hosting introduces cold starts and resource limits.
- Rate limits are process-local, not distributed.
- Gemini quotas can interrupt otherwise valid conversations.
- Eleven live evaluation intents remain incompletely evaluated.
- Natural-language parsing has limited English grammar coverage.
- Delivery estimates do not use live traffic or road routing.
- Orders and delivery events are simulated.
- Chat streaming has no automatic reconnect or event replay.
- Order tracking reconnects but has no durable event replay.
- Preference retrieval requires eligible delivered order history.
- Voice support depends on browser capabilities and permissions.
- Tracking connection limits are process-local.
- Concurrent conversation ordering was verified on isolated PostgreSQL, not across distributed deployments.
- External MCP clients must enforce their own human consent flow.
- Production failover, connection loss and sustained load have not been verified.
- Credential-pattern redaction cannot detect every possible secret.

Future improvements include distributed rate limiting,
broader intent recognition, stronger evaluation coverage,
structured observability and production load testing.

## Discovery authorization and bounded recovery

The trusted per-turn policy restricts recognized discovery requests to catalog tools at both provider declaration and execution boundaries. Mutations require explicit authorization or a trusted deterministic plan.

Catalog filtering combines account restrictions, conversation constraints and supported dish predicates. Completed catalog results can be rendered when bounded discovery stops early, while retaining terminal error telemetry.

Cheapest chicken dish selection uses bounded references from the preceding turn. Ambiguous or stale references are rejected, and the selected dish is revalidated through existing cart safeguards.

Tradeoffs: conservative English request patterns, catalog-based chicken identification, limited recommendation scope and possible frontend error indicators alongside partial results. Existing MCP contracts, checkout approval and PostgreSQL locking remain unchanged.

### Deterministic discovery routing

Recognized constrained food requests follow a deterministic
LangGraph tool path using validated restaurant and menu calls.
Account restrictions and conversation constraints remain enforced
by trusted server-side policy. Unsupported requests retain the
guarded provider fallback. Search coverage is bounded and disclosed,
and terminal errors preserve verified partial results.

### Pending constraint recovery

Valid constraint answers receive local acknowledgments.
Independent cart reads preserve unresolved constraints.
Unsafe mutations and checkout remain blocked while
relevant constraints are unresolved.
Previously blocked actions are never automatically replayed.
