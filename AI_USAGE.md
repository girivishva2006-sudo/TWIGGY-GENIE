# AI Usage and Development Disclosure

## Project

TWIGGY-GENIE - India AI Open 2026
AI Engineer (Build)

## AI tools used

| Tool | Purpose |
|---|---|
| ChatGPT | Architecture planning, implementation guidance, debugging, test design and documentation |
| OpenAI Codex | Assisted code implementation, repository changes and regression testing |
| Google Antigravity | Assisted implementation, debugging and evaluation harness improvements |
| Google Gemini API | Runtime language model for Genie and live M6 evaluation |

## Development workflow

AI assistance was used throughout development to accelerate
implementation, investigate errors and improve code quality.

Development was iterative, with local execution, inspection
of command outputs, regression testing and Git checkpoints.

When coding-agent quotas were exhausted, development continued
through manually executed PowerShell and Python commands.

## Developer involvement

- Project requirements and implementation decisions.
- Local development environment and database configuration.
- Execution of migrations, tests and evaluation commands.
- Review of application behavior and reported errors.
- Git repository management and deployment configuration.
- Manual production web application testing.
- External MCP client integration testing.
- Review of evaluation outcomes and known limitations.

## Verification

AI-generated suggestions were not assumed to be correct.
Implementation was checked through automated regression tests,
isolated database integration tests and production smoke tests.

An earlier regression checkpoint recorded 238 backend tests
passed, one skipped, and seven frontend tests passed.

Live evaluation limitations, incomplete outcomes and mixed
prompt revisions are disclosed in README.md.

### December 25, 2026 - Recommendations, tracking and voice

ChatGPT helped implement preference-based recommendations from
completed orders (G2), live order tracking through Server-Sent
Events (G3), and browser voice input and response playback.
The developer ran PowerShell commands and manually checked order
notifications without refreshing, browser dictation and playback.
Playback used an isolated SQLite backend and a mock provider.
Spoken confirmation remained an unsent draft.

Backend: 271 passed, 1 skipped. Frontend: 17 passed.
The production frontend build succeeded.

### December 26, 2026 - PostgreSQL concurrency

The developer set the verification scope, reviewed Codex's findings
and approved local provisioning and two new integration tests.
Codex reviewed the locking paths, downloaded the official EDB
PostgreSQL 16.16 portable Windows binaries, verified the published
SHA-256 checksum before extraction and started a disposable,
loopback-only database at READ COMMITTED isolation.

Codex wrote and ran the two tests. Concurrent conversation completions
preserved strict timestamp ordering. Concurrent checkout previews in
new conversations reproduced a foreign-key lock-upgrade deadlock
(SQLSTATE 40P01). After separate developer approval, Codex changed
the shared owner lock from FOR UPDATE to FOR NO KEY UPDATE and
verified the SQL emitted by SQLAlchemy. The timestamp allocator
was unchanged.

Codex ran all three PostgreSQL tests, including the existing competing
approvals test, in six targeted rounds and once more in the full
backend suite. All 21/21 post-fix executions passed. The full backend
suite recorded 274 passed in 53.77 seconds, with no failures or skips.
There were no new deadlocks after the fix, no Gemini requests and
no production database connections during this verification.
Codex stopped the temporary server. The developer reviewed the
reported results and approved completion.

## Runtime AI boundaries

Gemini assists with natural-language interpretation and
permitted tool selection.

Authentication, ownership checks, dietary constraints,
budget enforcement, checkout approval and order transactions
are implemented through application-level controls.

The model cannot independently authorize order placement.

## Transparency

This project was developed with substantial AI assistance.
This disclosure does not claim that every line was written
without AI or independently audited.

The developer is responsible for reviewing the implementation,
understanding its behavior and explaining its design decisions
during evaluation.

### December 26, 2026 - Discovery reliability and authorization

Developer production testing exposed incomplete Chennai discovery responses and an unresolved cheapest-dish follow-up. ChatGPT assisted with diagnosis, implementation planning and source review. Codex reproduced failure patterns with mocked providers and implemented targeted authorization, catalog filtering and partial-result recovery changes.

Nine of fourteen initial discovery regression cases failed before the fix, including an unsolicited cart mutation. The final targeted suite passed 157 tests. The complete backend suite passed 293 tests in 43.22 seconds, including all three PostgreSQL concurrency tests, with no failures or skips.

No Gemini requests, external API calls or production database connections were made during implementation verification. Historical evaluation evidence was preserved. Exact production failure codes and live behaviour of this revision remain unverified.

### December 26 - Discovery reliability refinement

ChatGPT assisted with production failure diagnosis and source review.
Codex assisted with deterministic discovery implementation and
regression testing. Both reported Chennai scenarios passed locally
over REST and SSE without Gemini requests. The complete backend
suite reported 304 passing tests, including three disposable
PostgreSQL concurrency tests. Both reported Chennai discovery scenarios subsequently passed in production.

### December 26 - Conversation recovery

ChatGPT assisted with diagnosis and source review.
Codex assisted with implementation and regression testing.
All 310 backend tests passed, including three PostgreSQL
concurrency tests. No external provider calls were made.
The developer subsequently executed 146 targeted regression tests and four consolidated offline profile tests successfully. Manual production verification passed the tested scenarios across all four profiles.

Evaluator login and external MCP connectivity were verified. ChatGPT assisted with test planning, result interpretation and documentation updates. Historical Gemini evaluation evidence remains unchanged.
