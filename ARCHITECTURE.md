# TWIGGY-GENIE architecture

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
taking the current user and request-scoped session. Future MCP and Genie adapters
must reuse these services and never infer consent from catalog text. See the
[route table and setup](README.md#commerce-setup) for migration 0002_commerce,
offline validation, transactional ID-based seeding and the HTTP contract.

- **Catalog:** Search and menus intersect caller filters with the profile.
  Veg means veg only, Jain additionally needs jain_friendly, eggetarian adds
  egg to veg, nonveg is unrestricted. Allergen exclusions apply independently.
  Store descriptions verbatim as untrusted data. Use is_open, not parsed hours.
- **Cart:** A user's ID is the cart key. Lines are unique by cart and dish.
  The service enforces a single restaurant and computes integer INR totals.
- **Checkout:** Lock the owner row first, including on profile/address mutations.
  This serializes competing requests even before a cart exists. Lock the active
  confirmation and take shared locks on restaurant and dish rows for checkout.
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
- **Lifecycle:** On list, track or cancel, serialize by owner and append missing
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
Before production, race two independent PostgreSQL sessions with one approval
on an isolated branch and verify one order, one rejection and one cart clear.

## Implemented: MCP transport (Phase 4.1)

FastAPI routes exactly `/mcp` to the official SDK's low-level Server through a
StreamableHTTPSessionManager. Each FastAPI lifespan starts and stops one new
manager; ASGI lifespan state supplies it to requests. The shared protocol
registry contains no account state. The SDK handles JSON-RPC negotiation,
notifications and tools/list. Stateless JSON mode needs neither sticky sessions
nor a session ID. No commerce tools are registered.

The REST Current dependency verifies every bearer JWT and resolves its user via
get_db before dispatch. The session closes through FastAPI dependency teardown.
Only the UUID is added to per-request ASGI state. The SDK carries that HTTP
request into its task-local request context. Future handlers must use
`authenticated_user_id()` inside the handler, not client parameters, metadata
or cached identity. Open a fresh scoped session for future service work; do not
share ORM objects between tasks. The transport rejects duplicate credentials,
untrusted Host and supplied non-allowlisted Origin headers. SDK DNS rebinding
protection is enabled as a second check. See [local setup](README.md#mcp-streamable-http).
