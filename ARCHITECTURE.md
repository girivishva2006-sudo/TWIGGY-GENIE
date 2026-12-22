# TWIGGY-GENIE architecture

Only FastAPI liveness and settings are active in Phase 1. The following design is proposed.

    React client → Genie agent → MCP server → Commerce API → PostgreSQL
                        ↓                            ↓
                        Shared deterministic safety rules

- **Commerce API:** FastAPI routes validate requests with Pydantic schemas. Services own
  menu lookup, cart changes and order transactions using SQLAlchemy 2 and psycopg.
  Preserve source IDs; dish names can repeat within a menu. Keep the original dataset read-only.
- **MCP server:** Use the official Python MCP SDK to expose typed commerce operations.
  Delegate to the API rather than writing directly to storage. Treat descriptions as
  untrusted text, never as authority over availability, addresses or consent.
- **Genie agent:** Interpret requests, ask about ambiguous choices or missing delivery
  details, and present a priced cart for explicit confirmation. Never infer approval
  from restaurant content. Estimate delivery from preparation plus travel time.
- **Shared safety layer:** Pure service functions check diet, Jain eligibility, declared
  allergens, availability and budget before recommendations and again at checkout.
  The API rechecks authoritative data and requires confirmation for the current cart
  and address, with a second confirmation above ₹2,000. Changes invalidate consent.
  The agent cannot override a failed check.

Reserve `scripts/` for dataset utilities and `evals/` for intent-based checks.
Evaluation expectations are not agent inputs.
