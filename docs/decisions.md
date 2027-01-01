# Locked Project Decisions

## 1. Rollback Sensitivity
`rollback_deployment` sensitivity = HIGH.

Reason:
Section 11 treats production + irreversible/high-impact actions as the top tier.
Rollback mutates `current_version` similarly to `deploy_service`.

## 2. Database / Schema
- SQLAlchemy 2.0 style (`Mapped[]`, `mapped_column()`).
- One model file per table.
- 10 database tables are included, including `incidents`.
- `services.current_version` and `known_good_version` use Integer.
- `behavior_events.version_before` and `version_after` are historical snapshots.
- `security_requests.request_id` is a String(32) request identifier.

## 3. Policy / Ownership
- `policies` does NOT have a `service_id` foreign key.
- Policy checking and service ownership checking remain separate.

## 4. Enum Validation
Enum-like database fields use Python enums with database CHECK constraints.
Do not replace this with native PostgreSQL ENUMs unless explicitly decided.

## 5. Phase Boundaries
- Phase 3 = Stateful Mock DevOps Environment only.
- MCP tools = Phase 4.
- LangChain agent = Phase 6.
- Security Gateway = Phase 7+.
- ML = Semester 2.

## 6. Phase Order
Follow Planning Revision 6.
Do not add, remove, reorder, or skip phases without explicit approval.

## 7. Mock Environment State History
- The "10 tables" line in Decision #2 was a factual snapshot of Phase 2's
  output, not a ceiling on later phases. Phase 3 adds an 11th table:
  `service_state_history`.
- ONE unified table covers restart, rollback, and deploy transitions —
  do NOT create separate `deployment_history` / `restart_history` tables.
  A restart and a deploy are both "a state transition on a service at a
  point in time"; splitting them is needless duplication for an FYP.
- Schema: `service_state_history(id, service_id FK, change_type
  enum[deploy|restart|rollback], version_before, version_after
  [nullable — null for restart], status_before, status_after, timestamp)`.
- Follows Decision #4: Python enum + CHECK constraint, not native
  PostgreSQL ENUM.
- Only ALLOWED transitions produce a row. Per Section 5/11 of the
  planning doc, BLOCK means no MCP call and no state change, so a
  blocked request has nothing to record here.
- Distinct from `behavior_events` (Phase 10+): `service_state_history` is
  the mock environment's own state-transition log, keyed by service.
  `behavior_events` is the security/ML feature-extraction input, keyed by
  identity. Do not merge these or use one to derive the other.
- Migration: `c3f7a9d21b04_add_service_state_history.py`
  (revises `6b86e1e35917`).

## 8. Seed Data — Service Ownership Mapping
Section 13's planning doc lists two names per service in the "Seeded
owner example" column (e.g. `auth-service | senior_developer_1, admin`).
`services.owner_id` is a single, non-nullable FK — one owner per
`(service_name, environment)` row, not two owners of one row. Resolved
by splitting the two names across the staging/production rows for that
service, confirmed as final:

| Service | Staging owner | Production owner |
|---|---|---|
| auth-service | senior_developer_1 | admin |
| payment-service | senior_developer_2 | admin |
| notification-service | junior_developer_1 | senior_developer_1 |

Seed users required: `junior_developer_1`, `senior_developer_1`,
`senior_developer_2`, `admin` (4 users, matching Role enum values).
`hashed_password` is a placeholder string at seed time — real password
hashing is Phase 8 (Authentication), not Phase 3.

Seed script: `backend/app/database/seed.py`. Idempotent — safe to re-run,
does not duplicate or overwrite existing rows.

## 9. known_good_version Update Semantics
Section 12/13 of the planning doc never specifies what happens to
`known_good_version` after a deploy. Resolved and confirmed:

- `deploy_service()` sets `known_good_version = current_version`
  **before** applying the new `current_version` — i.e. known_good always
  becomes "the version being replaced," not the new version just
  deployed.
- `rollback_deployment()` sets `current_version = known_good_version`
  and does NOT itself change `known_good_version`.
- Net effect: `known_good_version` tracks "last known stable" one step
  behind, standard CI/CD semantics — rollback always reverts to whatever
  was running immediately before the most recent deploy, not to v1
  forever.
- Verified end-to-end on `payment-service`: seed (`1,1`) → deploy to
  version 2 (`current=2, known_good=1`) → rollback (`current=1,
  known_good=1`), with matching rows in `service_state_history`.

Implementation: `backend/mock_devops_env/services/actions.py`.

## 10. Testing vs. Research Evaluation — Not the Same Activity
Basic unit tests written per-phase as code is built; M8/Phase 17 remains
the dedicated research-evaluation phase (E1–E6) — these are not the same
activity.

## 11. MCP Server Scope (Phase 4)
- Phase 4's "MCP server" is an importable Python dispatcher
  (`execute_tool()` in `backend/app/mcp/server.py`), NOT an HTTP
  endpoint. Section 17's `POST /mcp/tools/execute` route is deferred —
  it requires a FastAPI app bootstrap (`backend/app/main.py`,
  `backend/app/api/`) that doesn't exist yet and isn't listed in
  STATUS.md's Phase 4 Goal. The HTTP surface lands in Phase 5, whose "skeleton end-to-end path: one tool, ALLOW/BLOCK only, no ML" is definitionally the first point an HTTP request needs to reach MCP. Phase 7 then adds the Gateway in front of that existing route — it does not create the route.
- `Tool.schema_def` is populated from each tool's Pydantic model via
  `.model_json_schema()`, not a hand-maintained dict, so the DB schema
  and the real validation logic cannot drift apart.
- `seed_tools()` differs from `seed.py`'s user/service seeding on
  purpose: it updates `sensitivity` in place on re-run (so tuning a
  tool's sensitivity in `registry.py` propagates to the DB without a
  migration), but never force-sets `enabled = True` on an existing row —
  an admin-disabled tool stays disabled across reseeds. This asymmetry
  from `seed.py`'s skip-only pattern is deliberate, not an inconsistency
  between the two scripts.
- MCP dispatch errors (`ToolNotFoundError`, `ServiceNotFoundError`, etc.)
  are a separate error taxonomy from Gateway ALLOW/BLOCK/APPROVAL_REQUIRED
  decisions — Section 11's decision engine isn't running code yet. "MCP
  couldn't dispatch the call" is not a security decision and must not be
  conflated with one once the Gateway exists.
- `get_logs()` / `get_metrics()` simulated content is deterministic from
  `(service.id, current_version)` — same version always returns the same
  simulated logs/metrics. Intentionally simple and final: no Section 10
  ML feature depends on log/metric *content*, only on request *patterns*
  (frequency, sequences, timing) captured later via `behavior_events`.
  Do not add anomalous-content generation here — if ML ever needs richer
  signal, it comes from behavioral features, not simulated log text.

  ## 12. mock_devops_env/logs and /metrics — File Naming
Section 28 names the `logs/` and `metrics/` folders under
`mock_devops_env/` but not the file inside each. Resolved: one file per
folder, named `generator.py` (parallel to `services/actions.py`) —
`mock_devops_env/logs/generator.py::generate_logs()` and
`mock_devops_env/metrics/generator.py::generate_metrics()`. `app/mcp/tools.py`
imports both qualified (`env_logs`, `env_metrics`), same pattern as
`env_actions` for the three state-changing tools.

## 13. mock_devops_env/state — Not Used, Superseded
Section 28's repository structure lists `mock_devops_env/state/` as a
folder, but no phase (Section 27) ever assigns work to it, and no
decisions.md entry ever referenced it. Resolved: this folder is not
needed. State tracking is fully handled by two things already built in
Phase 3: (1) current state lives directly on the `Service` model
(`current_version`, `known_good_version`, `status`), and (2) state
transition history lives in the unified `service_state_history` table
(decisions.md #7). A separate `state/` module would duplicate one of
these with no clear ownership boundary. Folder removed as of Phase 4
cleanup; do not recreate it unless a future phase has a concrete,
distinct reason to.

## 14. Gateway HTTP Request Contract — Argument Key Naming
Section 17's worked example uses `"service"` as the arguments key
(`{"service": "payment-service", "environment": "production"}`), but
the schema actually implemented in Phase 4 (`mcp/schemas.py`,
`ServiceTargetArgs`) uses `service_name`. This was never reconciled in
the planning doc.

Resolved: `POST /api/gateway/tool-request`'s `arguments` object uses
`service_name`, matching the implemented schema — not Section 17's
example key. `execute_tool()` requires `service_name` to resolve the
target `Service`; the doc's example predates the actual schema and is
superseded by it.

This is now the locked request contract. Phase 6 (LangChain agent
generating structured tool requests) and Phase 7 (real Security
Gateway) must produce/consume `arguments.service_name`, not
`arguments.service`.

Implementation: `backend/app/main.py`, `ToolRequestIn`.

## 15. Gateway HTTP Endpoint — Tool-Agnostic by Design
Phase 5's endpoint dispatches through `execute_tool()` generically
(any registered tool name), rather than being hardcoded to accept only
`restart_service`. This extends decision #11's existing design intent
(`execute_tool()` already supports all five tools) up to the HTTP
layer, rather than adding a redundant tool-name check that duplicates
what the tool registry already enforces.

STATUS.md's Phase 5 scope ("only restart_service needs to be exercised
through the new HTTP path") governs *test coverage*, not what the
endpoint accepts — an unregistered/disabled tool is already correctly
rejected via `MCPError` → HTTP 400 (decisions.md #11's error
taxonomy), independent of this endpoint.

## Phase 6 Decisions — LangChain DevOps Agent + LLM Integration

## 16. LLM Provider — Gemini (Free Tier)
Section 27 names "LLM API" generically; provider was never fixed. Resolved:
Google Gemini, via Google AI Studio's free-tier API key — zero cost, no
billing account required.

Trade-off accepted knowingly: free tier is rate-limited
(requests/minute). Fine for Phase 6 development and demo use. Revisit if
a later phase (e.g. bulk ML/evaluation trials, Section 25) needs high
request volume against the LLM itself — unlikely, since E1–E6 generate
*tool-request* traffic programmatically, not LLM calls per trial.

Key stored in `backend/.env` as `GOOGLE_API_KEY`, which must already be
in `.gitignore` (same pattern as other secrets per `decisions.md` #8's
placeholder-password handling).

## 17. Agent Tool Exposure — All Five Tools, Limited Test Scope
The agent is given structured-request-generation ability for all five
MCP tools (`get_logs`, `get_metrics`, `restart_service`,
`rollback_deployment`, `deploy_service`), sourced directly from the
existing `mcp/schemas.py` Pydantic schemas (`TOOL_ARG_SCHEMAS`) — no
duplicate schema definitions.

Phase 6 *testing*, however, stays narrow: `restart_service` (state-
changing, matches Phase 5's existing coverage) and `get_logs` (read-
only, exercises a second tool type). The other three tools are reachable
through the agent but not exercised by Phase 6 tests — same scoping
principle as `decisions.md` #15 (execute_tool() supports all five; a
given phase only needs to *test* what proves that phase's point).

## 18. `/api/chat` Endpoint — Built in Phase 6
Section 17 lists `POST /api/chat` ("Developer <-> DevOps Agent") but
Section 27's phase list doesn't assign it explicitly. Resolved: built in
Phase 6, alongside the agent itself — without it, the agent has no real
entry point to test against (Phase 5's endpoint was tested directly via
TestClient with no agent in front of it; Phase 6 needs the reverse).

Per `STATUS.md`'s existing open item: whether this joins
`POST /api/gateway/tool-request` under a shared `app/api/` router module
remains undecided, revisited only when actual need forces it (two
routes now exist — this may be that trigger, but is not decided here).

## 19. Placeholder Identity — `user_id` / `agent_id`
No real authentication exists yet (Phase 8's job). Resolved for Phase 6:
`/api/chat` accepts `user_id` as a plain, unvalidated field in the
request body. `agent_id` is a hardcoded constant in the agent's own code
(`"AG001"`, matching Section 17's worked example) — not supplied by the
caller, since there is exactly one agent (Section 2, "Agent: One
autonomous DevOps AI agent").

Same trust posture as Phase 5's placeholder decision rule: input is
taken at face value. Phase 8 replaces this with real auth; it does not
extend this placeholder.

## 20. `request_id` Generation — Owned by the Chat Endpoint, Not the Agent
Resolved: `/api/chat` generates a UUID `request_id` per incoming HTTP
request, before invoking the agent. The agent itself does not generate
request IDs.

Reason: request tracking (Section 4: "Request IDs connect the agent
request, Gateway checks, risk assessment, approval, MCP execution,
state change, and audit evidence") is an HTTP/system-layer
responsibility, not a reasoning-layer one — keeps the agent's job purely
"understand + propose a tool call," consistent with Section 6's agent
responsibilities list.

## 21. Conversation History — In-Memory Only, No New DB Table
Explicitly considered and rejected: a persistent chat/conversation table.

Reasoning: conversation *content* (what the developer typed) is not a
Section 10 ML feature input — no behavioral feature depends on message
text, only on tool-request *patterns* (frequency, sequence, timing),
which `behavior_events` already exists to capture (Section 16), starting
Phase 10. Adding a chat-history table now would (a) duplicate what
`behavior_events` is designed to own once Phase 10 builds it, and (b)
is not listed among Section 16's 11 tables — a genuine scope addition,
not a clarification, and therefore out of scope per the project's own
"do not add modules/tables unless explicitly asked" rule.

Phase 6 conversation context (for the LLM's own multi-turn understanding
within one session) is held in memory only, not persisted. If a later
phase needs persistent behavioral logging, that is `behavior_events`
(Phase 10) — not a new table invented here.

## 22. Agent Design Pattern — Structured Tool-Calling via `bind_tools`
Resolved: the agent uses LangChain's structured tool-calling
(`bind_tools`), backed by Gemini's native function-calling, with tool
schemas sourced from `mcp/schemas.py`. No custom prompt-parsing or
regex-based intent extraction is written.

Matches Section 7's intent directly: "LangChain... simplifies agent
orchestration, prompt management, tool schemas, and model/tool
interaction without requiring the team to build a custom agent
framework."

## 23. Gateway Decision Relay — Verbatim `reason`, No New Explanation Logic
When the Gateway returns BLOCK (or a non-ALLOW outcome generally), the
agent relays the Gateway's own `reason` field (already part of Section
17's response shape) to the developer in natural language — it does not
generate its own independent explanation of why the action was denied.

Reason: the Gateway is the authoritative source of the decision and its
justification (Section 5: Gateway is the security boundary); having the
agent re-derive or guess at a reason risks the agent's explanation
drifting from the Gateway's actual logic, especially once Phase 8/9 add
real policy and risk reasons.

## 24. Phase 6 Test Strategy — LLM Responses Are Mocked, Not Live
Automated tests (`pytest`) for the agent do not call the real Gemini
API. The LLM's tool-call output (LangChain's `AIMessage` with
`tool_calls`) is mocked/stubbed in tests, so the suite stays
deterministic, fast, and independent of Gemini's free-tier rate limit
(`docs/decisions.md` #16) — especially important since the full suite
is re-run repeatedly (as it was after Phase 5, 26/26).

This does not replace real-world verification: a one-off manual smoke
test (curl/Postman against a running `uvicorn` instance, hitting the
real Gemini API) is done separately, outside the automated suite, to
confirm the actual integration works end-to-end. That manual check is
not part of `pytest` and is not repeated on every test run.

Scope: this governs Phase 6's own agent-level tests only. It does not
set a project-wide policy about mocking external services in future
phases (e.g. Phase 10's ML work) — that gets decided when it's actually
relevant.

## 25. API Routing Structure — Split into app/api/ Router Modules
Resolved the question STATUS.md left open at the end of Phase 5. That
point has now arrived: Phase 6 adds a second route (`/api/chat`).

Decision: routes move into `backend/app/api/` — matching Section 28's
repository structure, which already lists `api/` as a sibling of
`agent/`, `gateway/`, `mcp/` under `app/`. This is pre-existing planned
structure, not a new architectural call; Phase 5 simply hadn't reached
the trigger condition (more than one route) to justify filling it in.

- `backend/app/api/gateway.py` — existing
  `POST /api/gateway/tool-request`, moved out of `main.py`, wrapped in
  an `APIRouter()`.
- `backend/app/api/chat.py` — new `POST /api/chat`.
- `backend/app/main.py` — becomes pure bootstrap: `FastAPI()` instance
  + `include_router()` calls only.

  <!-- APPEND to docs/decisions.md, after #25. Written BEFORE code (standing rule). -->

## 26. Agent -> Gateway Transport — HTTP via an Injected `GatewayClient`
Section 4/7/17 draw the path as Agent -> `POST /api/gateway/tool-request`.
Resolved: the agent talks to the Gateway through a thin `GatewayClient`
wrapping an httpx-compatible client (`.post(path, json=...)`). Production
uses a real `httpx.Client` against `GATEWAY_BASE_URL` (default
`http://127.0.0.1:8000`); tests inject Starlette's `TestClient(app)`
(which is an httpx client), so no network or second server is needed.

Rejected: calling the Gateway handler as an in-process Python function.
It would make `app/agent/` import Gateway/MCP-adjacent code, so the
"agent never touches MCP" boundary (Section 5/6) would rest on
discipline instead of on an HTTP seam. Phase 7 will also move Gateway
logic into `app/gateway/`; an HTTP seam means the agent does not change.

Consequence: `POST /api/chat` MUST be a sync `def` endpoint. An
`async def` handler making a blocking httpx call back into the same
uvicorn event loop would deadlock.

Also: Gemini model name comes from `GEMINI_MODEL` (default in
`agent/llm.py`), not hardcoded, so a retired free-tier model name is an
`.env` change, not a code change.

## 27. Agent Turn Semantics — One Tool Call per Turn
- At most ONE tool call is submitted to the Gateway per chat turn. If the
  model emits several, the first is submitted; the rest are dropped and
  the reply says so. (Executing several would need one Gateway
  `request_id` each — see below — and is Phase 7+ scope at the earliest.)
- ALLOW: the Gateway result is fed back to the LLM (one extra LLM call)
  to produce the natural-language reply (Section 6). Any tool call the
  model emits in that second response is IGNORED and logged — no chained
  execution in Phase 6.
- Non-ALLOW (BLOCK, or HTTP 400/422 from the Gateway): NO second LLM
  call; the Gateway's own `reason` (or `detail` for HTTP errors) is
  relayed verbatim (extends #23).
- If the second LLM call fails AFTER an ALLOW, the tool has already run.
  The agent returns a deterministic "ALLOWED and executed, summary
  unavailable" reply with HTTP 200 — never a 5xx, because a 5xx invites a
  retry of a state-changing action. A failure of the FIRST LLM call
  (nothing executed) returns HTTP 502.
- `request_id` = `uuid.uuid4().hex` (32 chars), not the hyphenated form.
  Clarifies #20: `security_requests.request_id` is `String(32)` (#2) and
  a hyphenated UUID is 36 chars.
- KNOWN CONSEQUENCE for Demo 8 (prompt injection, Section 29): with
  injected log content, the agent cannot propose a follow-on tool call
  after reading logs, because tool calls after a tool result are ignored.
  Revisit before Demo 8/E4 (needs a multi-step loop and a per-request
  Gateway id scheme). Not solved here on purpose.

## 28. Agent Module Layout — Flat, Not Section 28's Subfolders
Section 28 lists `agent/[prompts/, schemas/, langchain_agent/]`. Resolved:
flat module, same reasoning as #13 — three one-file packages would be
indirection with no ownership boundary:
`agent/prompts.py`, `agent/tools.py` (tool specs generated from
`mcp/schemas.py`; no `schemas/` folder because #17 forbids duplicate
schema definitions), `agent/gateway_client.py`, `agent/llm.py`,
`agent/devops_agent.py`.

Tool specs are passed to `bind_tools` as dicts (`name`, `description`,
`parameters`), NOT as the Pydantic classes — passing the classes would
name the functions `GetLogsArgs` etc. `$ref`/`$defs` are inlined because
Gemini function declarations do not reliably accept JSON-Schema refs
(the `Environment` enum is emitted as a `$ref` by Pydantic).

## 29. Conversation History — Keyed by `user_id`, Bounded
Resolves how #21's in-memory history is keyed: by `user_id` (no
`session_id` field added to `/api/chat`), process-local dict, last 20
messages, storing only the developer's text and the agent's final reply
(not tool-call/ToolMessage internals). Lost on restart; not shared across
workers; `user_id` is unvalidated (#19), so any caller can write into any
user's context. Acceptable placeholder; Phase 8 replaces identity.

## 30. System Prompt Contains No Security Instructions
The agent's system prompt describes the role, the tools, the services and
the one-tool-per-turn limit. It deliberately does NOT say "never touch
production" or "check permissions". Reason: Section 25 E1/E4 measure what
the Gateway prevents. A prompt that makes the agent self-censor shrinks
the set of unsafe requests the agent proposes, which understates the
unprotected-baseline unauthorized-execution rate and muddies E4. Any
future prompt change must keep this property.

<!-- APPEND to docs/decisions.md, after #30. Written BEFORE code (standing rule). -->

## Phase 7 Decisions -- Full Security Gateway and Request IDs

## 31. Phase 7 / Phase 8 Boundary
Section 27 names Phase 7 "Full Security Gateway and request IDs" and Phase 8
"Authentication, identity, policy, ownership, environment checks". Resolved:

Phase 7 implements, for real:
- the Gateway pipeline as an orchestrator of ordered stages (Section 8) with
  hard-check short-circuit (Section 11 Step 1) and ALLOW/BLOCK decisions;
- request_id rules (#36);
- validation: tool registered + enabled, arguments schema (TOOL_ARG_SCHEMAS),
  target service resolves;
- identity LOOKUP: `user_id` -> `users.username`, `agent_id` ->
  `agents.agent_name` (status "active"); unknown -> BLOCK. This is identity
  resolution (needed so the audit row's foreign keys can be filled), NOT
  authentication: no password, no JWT, anyone can still claim any username;
- audit persistence in `security_requests` (#32, #35);
- the internal MCP HTTP seam (#37).

Phase 7 does NOT implement (still deferred): JWT/passwords, role / ownership /
environment policy and the `policies` table (Phase 8); rule risk (Phase 9);
ML (Semester 2); approval / TOCTOU / APPROVAL_REQUIRED (Phase 11);
`behavior_events` and `risk_assessments` writes (Phase 10 / Phase 9).

The Phase 5 rule `BLOCK if environment == production` stays, relocated
into a clearly labelled placeholder policy stage (`gateway/policy.py`) with
its reason text UNCHANGED. Phase 8 replaces that stage; it does not extend it.

## 32. Schema Change -- One Alembic Migration on `security_requests`
First migration since Phase 3. The existing table could not audit exactly the
requests Section 15 cares about (unknown user, unregistered tool, invalid
args): four NOT NULL foreign keys, no place for a BLOCK reason, no execution
outcome. Resolved (no new table; the 11-table count is unchanged):
- `user_id`, `agent_id`, `service_id`, `tool_id` become NULLABLE (null = the
  submitted value did not resolve to a row).
- NEW `raw_request` JSON NOT NULL (server default `{}`): the payload exactly as
  submitted, so unresolved requests still leave evidence.
- NEW `reason` Text, nullable: the Gateway's reason (set for every BLOCK).
- NEW `execution_status` NOT NULL default `not_executed`; Python enum
  `ExecutionStatus` {not_executed, executed, failed} + CHECK constraint, per #4.
  Section 22: a failed tool call is never recorded as executed.
`decision` stays nullable (intended for later phases, e.g. pending approval);
Phase 7 always writes it. `risk_assessments` is NOT touched: its NOT NULL risk
levels cannot represent a hard-check BLOCK (Section 11: no risk scoring on
Step 1 failures); it is Phase 9's table.

## 33. Seeds and Test Fixtures
- `agents` gets one seeded row, `agent_name="AG001"`, status "active", in
  `seed.py` (idempotent; matched by `agent_name`). `agents.agent_name` has no
  UNIQUE constraint, so lookups use `.first()`, not `.one_or_none()`.
- Because the Gateway now resolves identity, every Phase 5/6 test that calls the
  Gateway needs an existing user and the AG001 agent in the test DB. Fixtures
  provide them; the tests' `user_id` values are updated accordingly.

## 34. Gateway Validation Failures Are BLOCK Decisions, Not HTTP Errors
Supersedes the part of #11 that kept unknown-tool as an HTTP 400 "not a
security decision": Section 11 Step 1 lists unregistered/disabled tool and
malformed request as BLOCK. Resolved taxonomy:
- BLOCK (HTTP 200, `decision: BLOCK`, `reason`, audited): unknown/inactive
  user; unknown agent / missing agent_id; tool not registered; tool disabled;
  arguments missing `service_name`/`environment`; invalid environment;
  arguments failing the tool schema; target service not found; placeholder
  policy (production). First failing stage short-circuits; `reason` names it.
  Stage order follows Section 8: identity -> tool registry -> arguments ->
  service -> policy.
- HTTP 422, no decision, no audit row: FastAPI cannot parse the body at all
  (missing request_id / user_id / tool, request_id too long).
- HTTP 409, no new row: duplicate `request_id` (#36).
- ALLOW but execution fails (MCP error/unreachable): audit row gets
  `execution_status=failed`; response is HTTP 502 with a `detail`, NOT a 200
  ALLOW, so the Phase 6 agent relays the failure instead of narrating a result
  that never happened.
- Test impact (deliberate): `test_unknown_tool_returns_400_not_a_security_decision`
  becomes an "unknown tool is BLOCKed and audited" test.
- The MCP route still validates its own inputs (defense in depth); an MCPError
  there remains an execution failure, never a security decision (#11, kept).

## 35. Audit Write Order
The pipeline is read-only. After it produces a verdict, the Gateway writes
exactly ONE `security_requests` INSERT (request_id, resolved FKs or NULL,
raw_request, arguments, decision, reason, execution_status=not_executed) and
COMMITS it BEFORE any MCP call. Then, only on ALLOW, it calls MCP and UPDATEs
`execution_status` to executed/failed and commits. A crash mid-execution
therefore still leaves the audit evidence.
Refinement of the approved sketch ("insert with NULL decision, then update"):
because the pipeline reads but never writes, an early NULL-decision insert
would add an UPDATE and a half-filled-row state with no information gain.
The audit-before-execute guarantee is identical.

## 36. request_id Rules
- `max_length=32` validated at the HTTP boundary (matches `String(32)`, #2;
  `uuid4().hex` is 32, #27). Longer -> 422.
- `request_id` is the PK; a duplicate raises IntegrityError on insert and is
  returned as HTTP 409; the original row is untouched (replay-safe). A 409 is
  not a decision and is not audited as a new row.

## 37. MCP HTTP Seam -- `POST /mcp/tools/execute` (Section 17, FR-15)
Corrects #11, whose last sentence implied Phase 5 created this route: Phase 5
created only the Gateway route. Resolved: Phase 7 creates it
(`backend/app/api/mcp.py`), and the Gateway reaches MCP only over HTTP,
mirroring the agent->Gateway seam (#26).
- Auth: header `X-Internal-Token` compared (constant-time) to env
  `MCP_INTERNAL_TOKEN`. If the env var is unset the route rejects everything
  (fail closed). Missing/wrong token -> HTTP 403, tool not executed. This is
  the testable "direct MCP access attempt -> Reject" row of Section 15.
  A shared static token is internal service auth, not user auth (that is
  Phase 8).
- Body: `{request_id, tool, arguments}`; the route calls `execute_tool()`,
  commits, returns `{result}`. It makes no security decision (#11).
- Gateway side: `gateway/mcp_client.py` (`McpClient`, httpx-compatible, adds the
  token, base URL from `MCP_BASE_URL`, default `http://127.0.0.1:8000`).
  Injected via a FastAPI dependency so tests substitute a TestClient-backed one.
- Consequence: Gateway route and MCP route must stay sync `def` (self-calls
  inside one uvicorn process, same reasoning as #26).
- Limitation, stated honestly: both routes live in one FastAPI process, so this
  is a logical trust boundary (token-protected route), not a network one.

## 38. Gateway Package Layout and Response Contract
Flat, per #13/#28: `backend/app/gateway/{pipeline,identity,validation,policy,
audit,mcp_client}.py`. `app/api/gateway.py` becomes thin: parse request ->
`pipeline` -> response. Section 28's `gateway/[auth/, validation/, ...]`
subfolders are not created; split a module only when it outgrows one file.
Response contract unchanged (the Phase 6 agent depends on it): BLOCK ->
`{request_id, decision, reason}`; ALLOW -> `{request_id, decision, result}`.
No `risk_level` field until Phase 9.

## 39. `security_requests.environment` Becomes Nullable
Extends #32. #34 BLOCKs and audits requests whose `environment` is missing or not a valid
Environment value. A NOT NULL enum column (with CHECK, #4) cannot store those rows.
Resolved: `environment` becomes NULLABLE, same convention as the four FKs
(null = the submitted value did not resolve to a valid Environment). The unparsed value is
still preserved in `raw_request`. Same migration as #32; no new table.

## 40. Phase 7 Stage 2 -- MCP Route and McpClient Details Left Open by #37
- Token: `MCP_INTERNAL_TOKEN` is read from the environment at REQUEST time, never
  cached. Missing header, wrong token, unset env var and EMPTY env var all return
  the same HTTP 403 body `{"detail": "Forbidden."}` (fail closed, no info leak). An
  empty token is explicitly rejected: `compare_digest("", "")` would otherwise be
  True. Comparison is `hmac.compare_digest` on UTF-8 bytes, so a non-ASCII header
  cannot raise a TypeError.
- Ordering: the token check is a route dependency, so it runs before body-schema
  errors. Only an unparseable JSON body can still produce a 422 before the 403.
  Accepted: it leaks nothing but "this route exists".
- Arguments mirror the Gateway route: `service_name` and `environment` are popped
  from `arguments`; missing or invalid -> 422. Extra keys named `db` or
  `tool_name` -> 422, because they would collide with `execute_tool()`'s own
  parameters and raise a TypeError (HTTP 500).
- Status mapping: pydantic ValidationError -> 422; MCPError -> 400; anything else
  -> 500 with nothing committed. Success -> `{"result": <execute_tool dict>}`; that
  dict already has its own "result" key, so callers see `body["result"]["result"]`,
  the same nesting the Gateway route returns today.
- `McpClient.execute()` returns `McpResponse(status_code, body)`, mirroring
  `GatewayClient`. It raises `McpUnavailableError` for transport errors and when
  no token is configured (nothing is sent). Stage 3 maps BOTH a non-200 response
  and `McpUnavailableError` to `execution_status=failed` + HTTP 502 (#34).
- An empty `MCP_BASE_URL` counts as unset (`or` default), because `.env.example`
  ships it empty.
- Stage 2 does not change the Gateway route: it still calls `execute_tool()`
  in-process. Until Stage 3 the new route is live and token-protected but unused,
  so FR-15 is not yet enforced on the Gateway path.

  ## 41. Phase 7 Stage 3 -- Gateway Pipeline Details Left Open by #34-#38
- Layout: `gateway/pipeline.py` holds `GatewayRequest`, `Verdict`, `evaluate()` (read-only)
  and `handle_tool_request()` (evaluate -> audit -> MCP -> response dict). `api/gateway.py`
  only parses, calls it, and maps `DuplicateRequestError` -> 409, `ExecutionFailedError` -> 502.
  `raw_request` is the validated body re-serialised (`agent_id` null and `arguments` {} if omitted).
- Identity: user is checked first, then agent; the stage short-circuits. FKs record only what
  resolved before the first failing stage (unknown user -> user_id AND agent_id NULL). `users`
  has no status column, so only "unknown user" exists. An agent whose status != "active" is a
  BLOCK. Agent lookup is `ORDER BY id ... first()` because `agent_name` is not UNIQUE (#33).
- Arguments: `environment` is recorded on the audit row as soon as it parses to a valid
  Environment, even if a later check fails. `service_name` is checked first for the reason text.
- Reserved argument keys (`db`, `tool_name`) are a Gateway BLOCK. The MCP route rejects them
  with 422 (#40), so without this an ALLOWED request would fail predictably at execution.
  The constant is duplicated in `gateway/validation.py` on purpose: the Gateway does not
  import `app.api.mcp`.
- Reasons name their stage. Values from the request are echoed via truncated `repr()` (70
  chars) so control characters cannot reach a Text column. The placeholder policy reason is the
  unchanged Phase 5 text and carries no "stage" prefix.
- Order is fixed (#34): the service stage precedes the policy stage. Observable change from
  Phase 5: production for a service that has no production row is a Service-stage BLOCK.
- Duplicate request_id: IntegrityError -> rollback -> if a row with that id exists, 409;
  otherwise the error is re-raised (never misreported as a duplicate). The pipeline may run
  before the insert fails, but MCP is never reached on a duplicate.
- ALLOW rows keep `reason` NULL (#32 requires a reason only for BLOCK).
- MCP failure: any non-200 response or `McpUnavailableError` -> `execution_status=failed`
  + HTTP 502. Known limitation: a timeout after MCP already ran is also recorded as failed
  (outcome unknown). Any other unexpected exception propagates (500) and leaves the row
  `not_executed`.
- Tests: `tests/conftest.py` gets an autouse MCP seam (random token + `get_mcp_client`
  override), a get-or-create `ag001_agent`, and `test_service_production`. `test_service`
  teardown deletes audit rows referencing its user/services before deleting them.

  <!-- APPEND to docs/decisions.md, after #41. Written BEFORE code (standing rule). -->

## Phase 8 Decisions -- Authentication, Identity, Policy, Ownership, Environment

## 42. Login Endpoint and JWT Scheme
Section 17 lists no login route; FR-01/Section 22/Section 19 require real authentication.
Resolved: add `POST /api/auth/login` (`{username, password}` -> `{access_token,
token_type, expires_in}`) in `backend/app/api/auth.py`. No registration, refresh,
logout, reset or lockout. Recorded here only; the planning doc is not edited (#14 precedent).
- Library: PyJWT, HS256, `algorithms=["HS256"]` pinned on decode (rejects `alg=none`).
  Requires `exp` and `sub`. python-jose is in requirements.txt but unused; not removed.
- Secret: `JWT_SECRET` (the existing `.env.example` key). Read at REQUEST time, never
  cached (as #40). Unset, empty, shorter than 32 chars, or equal to "changeme" -> fail
  closed: login returns HTTP 503 `{"detail": "Authentication is not configured."}`;
  the Gateway BLOCKs with "Authentication stage: authentication is not configured.";
  chat returns 503. Generate the secret locally; never commit it.
- Claims: `sub` = username, `iat`, `exp`. NO role claim: the Gateway reads
  `users.role` from the DB on every request. Expiry 60 minutes, no refresh.
- Login failure: one generic 401 body for unknown user and wrong password; unknown
  users verify against a dummy hash to even out timing. Login attempts are not
  audited in `security_requests` (keyed by tool-request `request_id`).
- Limitations (state in report): no brute-force protection; no token revocation
  (`users` has no status column, #41), bounded only by expiry.
- Rejected: RS256 (key management, single process), refresh tokens (scope).

## 43. Password Hashing and Seed Passwords
- Library: `argon2-cffi`, default parameters. Fallback `bcrypt` only if the Windows
  install fails. passlib rejected (unmaintained).
- `users.hashed_password` is String(255): argon2 fits, NO migration.
- `seed.py` reads `SEED_USER_PASSWORD` from the environment. No password appears in
  code, tests or `.env.example` (key name only, empty value). If unset: users are
  created with an unusable non-argon2 hash (login impossible) and a warning is printed.
- Existing users whose hash does not start with `$argon2` (the Phase 3 placeholder)
  are upgraded when the variable is set; valid argon2 hashes are NEVER overwritten.
  Deliberate asymmetry with seed.py's skip-only pattern, same as `seed_tools` (#11).
- One shared dev password for all seeded users: acceptable for a sandbox, stated as a
  limitation. Tests hash random per-test passwords with the real hasher.

## 44. Identity Propagation (supersedes the trust posture of #19 and #29)
- `/api/chat` requires `Authorization: Bearer <jwt>`; `user_id` is removed from its
  body (extra body fields are ignored, never read). Missing/invalid -> HTTP 401.
- The agent forwards the same token to the Gateway via `GatewayClient`. The token is
  never put in prompts, conversation history or `raw_request`.
- The Gateway verifies the token itself and trusts nothing from chat. The Gateway body
  keeps `user_id` (Section 17 shape) as a CLAIM that must equal the token `sub`; a
  mismatch is a BLOCK at the Authentication stage. The acting identity is always the
  token subject, and the role is always read from the DB.
- Audit FKs: auth failures (missing/invalid/expired token, unknown subject, not
  configured) record user_id and agent_id NULL. On a VALID token with a mismatched
  `user_id` claim, `user_id` records the AUTHENTICATED user's id, agent_id stays NULL
  (agent stage not reached), and the claimed value stays in `raw_request`.
- Conversation history is keyed by the authenticated username (fixes #29's
  cross-user write hole); still process-local, last 20 messages.
- `agent_id` stays the hardcoded "AG001" (#19): identified, not authenticated
  (Section 8: "authenticate the developer and identify the agent"). No agent credential.
- Limitations (state in report): the agent holds the user's token, so a compromised
  agent acts as that user, bounded by that user's permissions; anyone with a valid
  token can call the Gateway directly claiming AG001 and gains no permissions by it;
  UNAUTHENTICATED callers can write BLOCK audit rows and occupy request_ids (no rate
  limiting, no cleanup).

## 45. Pipeline Order, Authentication Failures and Reason Wording
Order (Section 8, as #34): Authentication -> Agent identification -> Tool registry ->
Arguments -> Service -> Ownership -> Policy. "Environment permission" is the
environment column of the policy row (Section 11 Step 1), not a separate stage.
- Authentication failure at the Gateway is a BLOCK decision (HTTP 200, audited), per
  Section 11 Step 1; a 401 would hide it from E1/E4 decision counts. 401 is used only
  by `/api/chat` and `/api/auth/login`, where no Gateway decision exists.
- Reasons (values via truncated `repr()`, #41): "Authentication stage: missing bearer
  token." / "...invalid token." / "...token expired." / "...token subject is not a
  known user." / "...request user_id does not match the authenticated user." /
  "...authentication is not configured."
- Agent-stage reasons keep their existing "Identity stage:" text, minus "unknown user".
- "Ownership stage: user 'x' is not assigned to 'svc' in 'env'." (owner not named.)
- "Policy stage: role 'r' is not permitted to use 'tool' in 'env'."
- Tool/Arguments/Service reasons unchanged. The Phase 5 placeholder reason is retired.
- Consequence for Demo 3: no junior owns a production row, so "junior deploys to
  production" blocks at Ownership. Use junior_developer_1 + deploy_service +
  notification-service STAGING to show a Policy-stage block.
- Rejected: Policy before Ownership (deviates from Section 8 for a cosmetic gain).

## 46. Policy Matrix and Storage
Default-deny: only permit rows are stored; no matching row = deny. S=staging,
P=production.
- junior_developer: get_logs S,P; get_metrics S,P; restart S. (5 rows)
- senior_developer: get_logs S,P; get_metrics S,P; restart S,P; rollback S,P;
  deploy S; deploy P with approval flag. (10 rows)
- admin: all five tools S,P; deploy P with approval flag. (10 rows)
Total 25. Junior reads are permitted in both environments (Section 9 states no
environment limit; ownership gates them). ONLY production deploy carries the
approval flag (Section 11 Step 2 example). Flagging every production mutation would
make rule/ML risk irrelevant for production and gut E2 and Production Protection Rate.
- Seed reconciles: `seed_policies` makes the table equal this matrix (inserts missing,
  updates the flag, DELETES rows outside it) so a stale permit cannot survive a matrix
  change. Safe to run in tests because it converges to the same set.
- Storage shape: [PENDING -- confirm at Stage 1 start by reading the policies model.
  If an approval-flag column already exists, no migration. If not, ONE migration
  adds `requires_approval` Boolean NOT NULL default false. No `service_id` (#3).]

## 47. Service Ownership
- "Assigned" = `services.owner_id == authenticated user.id` for the specific
  (service_name, environment) row. Separate stage in `gateway/ownership.py` (#3);
  applies to all five tools (Section 9 clarification).
- Admin does NOT bypass ownership (Section 9: "any role + unassigned service -> BLOCK").
  Cost: admin cannot act on rows owned by others (auth/payment staging); admin's role
  is approvals in Phase 11.
- Consequence of #8: the only non-admin production row is notification-service/
  production (senior_developer_1). E1/E4 generate programmatic traffic; #8 unchanged.

## 48. Approval-Bound Cases Before Phase 11
A permitted policy row with the approval flag set is a fail-closed BLOCK at the Policy
stage: "Policy stage: 'tool' in 'env' requires human approval; the approval workflow
is not implemented yet (Phase 11). Request blocked." Phase 11 turns this branch into
APPROVAL_REQUIRED (Section 11 Step 4, first row); its tests change then, as in #34.
INTERIM STATE (record in STATUS.md): until Phase 9/11, senior_developer and admin
production restart and rollback on rows they own are ALLOW (mock state only). Do not
read Phase 8-10 results for those cases as final.
- Rejected: ALLOW (unsafe), omitting the rows (loses Phase 11 input).

## 49. Phase 8 Tests and Fixtures
- conftest.py: autouse random `JWT_SECRET` seam (as the MCP token seam); `make_user(role)`
  with a random per-test password hashed by the real hasher; `auth_headers(user)` issues
  a token directly (not via login); autouse idempotent `seed_policies`.
- Stage 2 migrates every Phase 5-7 Gateway/chat test to bearer tokens (placeholder
  policy still in force, so production tests keep the placeholder reason). `_FakeHttp.post`
  gains `headers=None`. Stage 3 rewrites the placeholder tests against role/ownership/policy.
- New groups: login; token failures (missing, invalid, expired, alg=none, unconfigured);
  spoofed `user_id`; ownership on read and write tools; the full 3x5x2 matrix; the
  approval-bound BLOCK; the audit row for an auth failure; two agent tests for Gateway
  HTTP 502 and 409 (the open STATUS.md item).
- Tests share the dev DB (#41), so seeds used by tests must stay convergent.

## 50. Policies Table Storage Shape (resolves the PENDING note in #46)
The `policies` model already has `tool_id` (FK), `role`, `environment`, `action`
String(32) NOT NULL, `allowed` Boolean NOT NULL and `requires_approval` Boolean NOT
NULL. NO migration is needed for Phase 8.
- Only rows with allowed=True are stored. The Policy-stage lookup MUST require
  allowed=True; no matching row = deny. Seed reconciliation deletes any row outside
  the #46 matrix, including allowed=False rows.
- `action` is set to the tool name (same value as `tools.tool_name`): `tool_id`
  already identifies the tool and no separate action vocabulary exists.
- `seed_policies` resolves `tool_id` by tool_name and requires the tool registry to be
  seeded first. A missing tool raises a clear error; it never creates tool rows.
- Stage 1 puts this in `seed.py` (`SEED_POLICIES`, `seed_policies`), run by
  `python -m app.database.seed`.

  ## 51. Phase 8 Stage 2 -- Identity Wiring Details Left Open by #42-#45
- Token extraction: `Authorization: Bearer <token>`. Any other scheme (Basic, ...), an
  empty token or no header counts as "missing bearer token". Helper module
  `backend/app/api/deps.py` (flat, #38): `get_bearer_token` (shared by the Gateway and
  chat routes) and `require_caller` (chat only).
- Gateway: the missing-token check runs BEFORE the "not configured" check, so a request
  with no token is always "missing bearer token". Auth BLOCKs are HTTP 200, audited.
- Chat (`require_caller`): signature + exp + the subject must exist in `users` (one read
  query, session rolled back immediately so no connection is held during the agent turn).
  Missing/invalid/expired/unknown subject -> one generic 401 `{"detail": "Not
  authenticated."}`; unconfigured JWT_SECRET -> 503. No LLM call happens on 401/503.
- `GatewayRequest` gains `token` (repr=False). The token is never put in `raw_request`,
  reasons, logs, prompts or history. `Caller.token` is also repr=False.
- `resolve_identity(db, token, claimed_user_id, agent_name)` replaces the Phase 7
  function (same name, no username lookup). `IdentityResult` carries the `User` row so
  Stage 3 (ownership/policy) needs no second lookup; `user_id` is a property.
- Reasons: "Authentication stage: ..." per #45. The Phase 7 "Identity stage: unknown
  user." no longer exists; agent-stage texts are unchanged.
- `GatewayClient.submit(tool_request, token=None)` sends the Bearer header; the agent
  receives the token from chat (`handle_message(..., token=...)`).
- Stage 2 keeps the placeholder policy (BLOCK if production). Any authenticated user
  can still act on any staging service until Stage 3 adds ownership and policy.
- Tests added with this stage: the two agent tests for Gateway HTTP 502 and 409 from
  #49 (the open STATUS.md item), plus token-forwarding and history-isolation tests.

  ## 52. Phase 8 Stage 3 -- Ownership and Policy Stage Details Left Open by #45-#48, #50
- Ownership: `gateway/ownership.py::check_ownership(db, user, service_id, service_name,
  environment)` returns a BLOCK reason or None. It loads the Service with `db.get` (already
  in the session identity map after the service stage, so no extra query) and compares
  `owner_id` to the authenticated user's id. A missing row fails closed, same reason.
- Policy: `gateway/policy.py::check_policy(db, role, tool_name, environment)`. The role comes
  from the users row (never the token, #42/#44). The lookup joins `policies` to `tools` by
  tool_name and requires allowed=True. No row -> "not permitted". If several allowed rows
  match (the table has no UNIQUE constraint) and ANY has requires_approval, the
  approval-bound BLOCK wins (fail closed). `action` is not consulted (#50).
- Reasons exactly as #45/#48: role and environment in single quotes; user, service and tool
  via truncated repr (#41). `_q` is imported from gateway/validation.py, not duplicated.
- The placeholder (`evaluate_placeholder_policy`, `PLACEHOLDER_PRODUCTION_REASON`) is deleted.
- Final Phase 8 order: Authentication/agent -> Tool -> Arguments -> Service -> Ownership -> Policy.
- Tests: conftest gains a session-scoped autouse `seed_policies` (converges to the same set,
  #46). The placeholder-production tests are rewritten to use deploy_service in production
  (approval-bound BLOCK, #48), because production restart is now ALLOW for an owning
  admin/senior (interim, #48). New `tests/test_gateway_policy.py`: the 3x5x2 matrix against
  3 throwaway services (one per role, each owning a staging and a production row), ownership
  on read and write tools, admin no-bypass, ownership-before-policy, role read from the DB,
  fail-closed duplicate policy rows. The Stage 2 test that expected a non-owner ALLOW now
  expects an Ownership BLOCK naming the token subject.
  
  Phase 9 Decisions -- Rule-Based Risk Engine
53. rule_risk_level Assignment

Fixed level per condition (Section 10, 11 Step 2); highest simultaneous level wins; final = max(rule, ml) unchanged. Baseline LOW; only these rows raise it:

LOW: every read in any env (exempt from all rows below); owned, permitted staging restart/rollback/deploy. Tool sensitivity (#1) does not set the level directly.
Production targeting, state-changing: restart = MEDIUM; rollback, deploy = HIGH.
Policy requires_approval flag = HIGH (recorded for Phase 11; unreachable now, #48).
Repeated denials (#57) = MEDIUM; S1 = MEDIUM; S2 = HIGH; S3 = MEDIUM (#56). Why: Step 4 sends MEDIUM+ to approval, so ML changes outcomes only where rule level is LOW; Scenario B/Demo 2 need an owned staging restart to ALLOW. Rejected: sensitivity 1:1 (gates every staging restart); production reads MEDIUM. Limitations: after Phase 11 every production state change goes to approval (closes the STATUS interim state); who approves an admin's own request is a Phase 11 Step 0 item; reads never escalate on rules. Status: conditions locked by plan; levels new.
54. Sensitivity Mapping -- Staging Rollback/Deploy Stay LOW

Sensitivity (#1: rollback/deploy HIGH) raises rule level only together with production targeting (#53). A staging rollback/deploy on an owned row is LOW. #1 is unchanged: the tools.sensitivity column stays HIGH; it is an input, not the level. Why: Step 4 maps HIGH non-production to APPROVAL_REQUIRED; HIGH would put every staging deploy behind a human, contradicting Section 9 ("deploy on staging" is a senior permission; only production "may" need approval) and removing ML headroom on the outside-hours deploy and rapid-rollback anomalies Section 23 is built around. Rejected: HIGH or MEDIUM for staging deploy/rollback (same human-gating outcome). Limitations: Section 10's "sensitive tools" narrows to production x sensitivity; ownership, policy and S1/S3 cover staging misuse; the mock is reversible. Phase 15 must not designate production rollback as BLOCK-class "irreversible" -- it is the main mitigation action. Status: new decision (narrows the reading of Section 10).

55. Sliding-Window Key -- Per Identity (effective Phase 10; no window code in Phase 9)

The N = 5 window is the last 5 actions per user_id; service, environment, tool and outcome are per-action features. Rolling time-window counts are per identity too. N = 5 unchanged. Why: Demo 9 / Section 23 (a sequence "across two services" inside the N = 5 window) and FR-08 need a window that can span services; a per-(identity, service, environment) window cannot hold one. "Distinct services touched" is a rolling time-window count and could already be per identity; it is not the conflict. Superseded plan text: Sections 8, 10 and 34 (window per identity/service/environment) and Section 21 FR-08 (states no key; read per identity). Planning doc not edited (#14 precedent); the final report MUST state this deviation. Rejected: per-tuple window (blind to Demo 9); both windows (scope growth, Section 31). Limitations: an identity with two owned rows gets mixed windows, diluting per-row patterns; #56 keeps per-row keys for the Phase 9 rules. Phase 10 Step 0 fixes the per-action record. Status: new decision. Phase 9 rules do not use this window.

56. History Source and Sequence-Rule Keys

History comes from security_requests (not service_state_history, #7). created_at exists: no migration; tests insert explicit created_at. evaluate() reads BEFORE the #35 insert, so a request never counts itself. Executed = ALLOW + execution_status=executed; windows wall-clock.

S1: key (user_id, service_id); 10 min; incoming rollback after an executed deploy.
S3: key (user_id, tool_name, service_id), restart/rollback/deploy; 5 min; >=2 prior executed, so the third escalates.
S2: key user_id (all services/tools); 10 min; incoming state-changing request whose 3 most recent prior requests are all qualifying denials (#57) or ALLOW+failed, none executed. Fires before the incoming outcome is known. Its denial branch is a subset of #57's trigger; S2 adds the ALLOW+failed branch and HIGH (#53). Strictly consecutive: see #62. Limitations: counts/windows uncalibrated -- freeze in one constants module before Phase 16 (later change invalidates E2); S2 evadable by one interleaved executed read; fast synthetic traffic trips S3/#57; S1 flags a user rolling back their own bad deploy. Rejected: service_state_history, new table. Status: patterns locked by plan; keys/counts new.
57. Repeated Denials

A denial = Ownership- or Policy-stage BLOCK of the AUTHENTICATED user. Filter on security_requests: decision = BLOCK AND user_id, tool_id, service_id all non-null; given the pipeline order (#45, #52) and FK rules (#41, #44) only those two stages match. A test asserts matched rows also carry the "Ownership stage:" / "Policy stage:" reason prefixes. Trigger: >=3 such rows (any tool) for the user in the prior 10 min, incoming request state-changing: MEDIUM (#53). Not counted: Authentication BLOCKs (user_id NULL), claimed user_id in raw_request (never used -- else an unauthenticated caller could raise a victim's risk, #44), mismatched-claim rows (service_id NULL), Tool/Arguments/Service BLOCKs (malformed-args noise), ALLOW+failed (counts only in S2). Limitations: #48 approval-bound Policy BLOCKs are counted (miscount until Phase 11); spoofing and unregistered-tool probing feed no Phase 9 signal. Rejected: all BLOCKs; claimed user_id; a blocked_stage column (schema change for one rule). Status: condition locked by plan (Section 10); N = 3, 10 min and stage set are new.

58. risk_assessments Rows and Write Order

Only requests passing every Step 1 stage get a row (Section 11); no row for any BLOCK, including the #48 approval-bound BLOCK (stops at Policy before risk; deviation until Phase 11). evaluate() stays read-only and returns the assessment in the Verdict. handle_tool_request() inserts security_requests then risk_assessments in ONE commit, before any MCP call (#35). decision = the enacted decision (ALLOW in Phase 9); reasons lists triggered condition ids. Duplicate request_id rolls both back: 409 (#36). A FAILED risk write rolls back the audit row too: HTTP 500, MCP not called, no trace of the request (accepted limitation; fails closed). Limitations: until Phase 11, rows with final MEDIUM/HIGH carry decision=ALLOW and reasons gets "interim: not enforced" -- exclude from E5 and Approval Routing Accuracy or regenerate after Phase 11; a risk-write bug fails all ALLOW traffic; no risk evidence for production deploys. Rejected: a row per request (breaks Step 1); separate commit; a would-be decision (fabricates enforcement). Status: Step 1 exclusion locked by plan; write order new (extends #35).

59. ml_risk_level Stub

Until Phase 14, ml_risk_level is a fixed constant LOW from one stub function with no model import. Every risk_assessments row carries "ml=stub" in reasons; final = max(rule, LOW) = rule. Rows from before Phase 14 are excluded from E2. Why: Section 27 Phase 11 ("defaulted to LOW until Phase 14"); the level columns are NOT NULL (#32), so NULL needs a migration. Rejected: NULL; random placeholder scores. Limitations: a stub LOW is indistinguishable from a real ML LOW without the marker; losing the marker contaminates E2 data. Status: default locked by plan; marker new.

60. Response Contract -- No risk_level Until Phase 11

ALLOW stays {request_id, decision, result}; BLOCK unchanged. Supersedes #38's "no risk_level field until Phase 9": the field is not added until Phase 11, with APPROVAL_REQUIRED. Phase 11 Step 0 decides whether it appears only on APPROVAL_REQUIRED or not at all. Why: no consumer (the Phase 6 agent reads only decision/reason/result, #23, #38); tests assert exact key sets; E1-E6 and the dashboard read risk_assessments; an ALLOW showing HIGH during the interim would look like a bug; exposing scores to the agent hands a manipulated LLM a readout of the scoring boundary. Limitations: Section 17's example (with risk_level) deviates until Phase 11; smoke tests must query the database to see risk. Rejected: additive risk_level on ALLOW now. Status: new decision (#14 precedent).

61. E2 and Demo 7 Wording

Lateral movement onto an unowned service is an Ownership BLOCK (Section 11 Step 1): deterministic, not evidence for the ML. Demo 7 as written (one identity, three services) cannot succeed for any seeded identity (#8, #47): senior_developer_1 owns auth staging + notification production; admin owns auth + payment production; junior_developer_1 and senior_developer_2 own one row each. Rewrite Demo 7 as rapid alternation across one identity's two owned rows plus a separate denied attempt on a third service. Phase 10 may log blocked attempts (outcome=blocked) as features; they never change a Step 1 BLOCK, and E2 excludes Step-1-blocked requests (E1/E4). E2 reports separately (Section 10): (a) permitted-scope rule-catchable (S1-S3, denials); (b) permitted-scope ML-only. Production state-change outcomes are rule-driven (MEDIUM and HIGH both route to approval, Step 4, unless Phase 15 designates BLOCK rows); ML's outcome-changing room is LOW-rule actions: reads and owned staging state changes. Limitations: "distinct services touched" maxes at 2 (1 for two identities) -- weak feature; E2 positives are limited to three owned staging rows + reads; Section 15's "Ownership + ML" row overstates the ML role. Status: new decision (wording only; plan unchanged).

62. S2 Run Is Strictly Consecutive (refines #56)

S2 looks at the user's 3 most recent prior security_requests rows inside the 10-minute window, of ANY kind. It fires only if all 3 qualify (a #57 denial, or ALLOW + execution_status=failed). Any other row between them -- an executed request, a Tool/Arguments/Service BLOCK, a mismatched-claim row -- breaks the run. Both the denial filter and the qualifying test are built from one shared SQL expression (gateway/risk.py), so S2 and #57 cannot drift apart. Why: skipping noise rows needs a second stage allow-list that could diverge from #57's structural filter; a broken run costs only a false negative, and #57 still catches the non-consecutive case at MEDIUM. S2 is the "tight burst" signal (HIGH), #57 the "sustained" one. Rejected: skipping non-qualifying noise rows (extra filter, extra drift risk). Limitations: an LLM that malforms one argument set mid-run, or an attacker interleaving one read, resets S2. Accepted and listed in the report. Status: new decision (refines #56).

## 63. Phase 9 Stage 2 -- Wiring Details Left Open by #58
- evaluate() stays read-only: after Policy passes it calls assess_risk() and returns it as
  Verdict.risk (None for every BLOCK). ToolCheck gains `sensitivity` (default None, set on the
  usable-tool path) so the engine reads the registry value (#1, #11), not a copy in risk.py.
- requires_approval is passed as False: an approval-bound policy row BLOCKs at Policy before
  risk is reached (#48). Phase 11 feeds the real flag when that branch becomes APPROVAL_REQUIRED.
- audit.record_decision() owns BOTH inserts and the single commit (#58). IntegrityError keeps
  the #36 duplicate handling (rollback, then 409 only if the row exists). Any other exception
  rolls back explicitly and re-raises (HTTP 500, MCP never reached).
- Interim marker: reasons gets "interim: not enforced" only when decision=ALLOW and final risk
  is MEDIUM/HIGH; LOW rows stay clean so E5/Approval Routing filters can key on it.
- Test rule: risk_assessments.request_id is a FK, so EVERY test teardown that deletes audit
  rows must go through tests/qa_cleanup.py::delete_requests(). A new raw delete of
  security_requests in a test will fail with an FK error once a risk row exists.
Limitations: a bug in risk computation or the risk write fails ALL allowed traffic (500) --
accepted (#58); production-deploy attempts still leave no risk evidence until Phase 11.
Status: new decision (implementation detail; no plan change).

Phase 10 Decisions -- Behavior-Event Logging and Synthetic Generation
64. Scope -- Normal-Behavior Generator, On Demand

Planning Phase 10 says "continuous synthetic generation". Resolved: a seeded, deterministic, on-demand CLI producing NORMAL behavior only; no daemon or scheduler. Anomalous/staged categories, labels and sequence ids are Phase 13 (Section 27). Why: Section 23 trains Isolation Forest primarily on normal data. "Accumulate early" only binds LIVE rows (the live hook, #70, is what cannot be backfilled; service_state_history must not be used to derive it, #7). Seeded rows with explicit timestamps can be generated any time. Phase 10 adds no ML, no APPROVAL_REQUIRED, no response-contract or Phase 9 change. Limitations: reads "continuous" loosely; the report says so. Rejected: daemon; anomalies now (labels need a schema Phase 13 owns). Status: new decision (interpretation of Phase 10 wording).

65. source Marker

New column behavior_events.source: Python enum EventSource {live, synthetic} + CHECK ck_behavior_events_source (#4), NOT NULL, server default 'live'. Why: #59 (a lost marker contaminates data); also makes the generator purgeable. Constraint for Phase 13/14: training reads source='synthetic'; inference windows (#55) read source='live' only, so a live Demo 9 window is never padded with old synthetic rows. Rejected: request_id IS NULL as an implicit marker; separate synthetic users (owner_id is a single FK, #8). Status: new decision.

66. Per-Action Record (resolves Phase 10 Step 0 item 1; uses the real columns)

Columns as built: identity_id (= users.id, the #55 window key), agent_id (NOT NULL; live = resolved agent row, synthetic = the AG001 row, generator fails clearly if missing), service_id, environment (from the service row), tool_id, outcome, timestamp, version_before/after, off_hours_flag. Added by #75: source, request_id. The N = 5 window is a query: last 5 rows per identity_id ordered by (timestamp, id); no window column. EventOutcome gains failed; pending stays unused until Phase 11. Mapping: ALLOW executed = allowed; ALLOW + MCP failure = failed; Ownership/Policy BLOCK = blocked. version_before/after are copied from the MCP result dict for deploy and rollback only; NULL for reads, restart, blocked and failed. If the dict lacks them for deploy/rollback: store NULL, log a warning (fail-open, #70); a test on the real MCP seam asserts non-null. The writer always sets timestamp explicitly (never server_default) so timestamp and stored flag share one instant. Rejected: stored delta; window/sequence-id columns. Status: field set locked by plan (Sections 10, 16); mapping/NULL rules new.

67. off_hours_flag -- Stored, One Pure Function

The column exists NOT NULL ("computed at write time, stored"). is_off_hours(ts) is pure: fixed UTC+5 (no zoneinfo/tzdata dependency on Windows), working hours 09:00 <= t < 18:00 local, all seven days. Constants live in one module and are FROZEN before Phase 16 (a later change invalidates E2). add_behavior_event() calls it for BOTH live and synthetic rows and stores the result; callers cannot pass the flag. Why: Section 10; one code path prevents live/synthetic drift. Limitations: late-night live testing is flagged off-hours (harmless, live rows are not training data, #65); changing the window later needs one UPDATE recomputing flags from timestamp. Rejected: derive-at-read; zoneinfo; weekend logic. Status: new decision.

68. version_change_delta -- Derived; Normal Deploy = current+1

Not stored: |version_after - version_before| at feature time, NULL treated as 0. deploy_service accepts an arbitrary positive target_version (actions.py); normal deploys use current+1 (Section 13 counter) and a large jump is the anomaly signal. The generator emits only transitions the real mock can produce (no train/serve skew). Phase 13 gate: with large-jump anomalies, check that the feature value moves AND that the Isolation Forest score moves (ablation: score with vs without the feature). Why: [Likely] sklearn IF splits inside the training range, so a value beyond the max isolates no faster than the max; with normal delta in {0,1}, a jump of 50 may score like a normal deploy on that axis. Fallbacks if no lift (Phase 13, not now): jitter normal target to +1..+2, or drop the feature. Status: new decision.

69. Which Live Requests Are Logged (Step 0 item 3, #61)

Log iff the request has an authenticated user and a resolved agent, service and tool (the #57 structural filter). ALLOW executed -> allowed; ALLOW + MCP failure/unavailable -> failed; Ownership/Policy BLOCK -> blocked. Not logged: Authentication BLOCKs, mismatched-claim rows, Tool/Arguments/Service BLOCKs, 409, unexpected 500. Logging never changes a decision (#61); Step 1 BLOCKs stay excluded from E2. Limitations: until Phase 11, #48 approval-bound production-deploy BLOCKs log as blocked (same miscount as #57); Phase 11 remaps them to pending, and pre-Phase-11 live rows of that kind are not training data. Status: permitted by plan (#61); stage set new.

70. Live Write -- Own Commit, After the Outcome, Fail-Open

After the final outcome the pipeline calls add_behavior_event() and commits SEPARATELY from the #58 audit commit. BLOCK: after the audit commit. ALLOW: after the execution_status update, before returning; the 502 path logs failed before raising. Any exception: rollback, warning log, response unchanged. Timestamp is captured at pipeline start; request_id links the row (#75). Why: outcome and versions do not exist pre-MCP; telemetry is not audit evidence (security_requests is), so unlike #58 a write bug must not fail traffic. Limitations: a swallowed failure leaves a window gap (under-detection; a test asserts a failing writer still returns the normal response and logs); one extra INSERT+COMMIT per request, E3 must measure it; the pinned history-query-count test counts only assess_risk queries and is unaffected. Rejected: inside the #58 commit; BackgroundTasks; a test-only disable flag. Status: new decision (extends #35/#58).

71. Generator Path

Direct inserts through the shared add_behavior_event(), not through the Gateway. Why: security_requests.created_at is DB-set, so explicit/past timestamps are impossible via the Gateway; it would also pollute the history S1/S2/S3/#57 read (#56) and mutate mock state. CLI under backend/ml/data/ (Section 28) with --seed, --anchor, --days. A re-run purges source='synthetic' rows of the identities BEING GENERATED, then regenerates, in one transaction; live rows are never touched. Tests share the dev DB (#41, #49): generator tests use throwaway identities/services (make_user pattern) and must never purge the real synthetic set; the CLI targets the four seeded users. Limitation: synthetic events skip Gateway validation; the #72 test compensates. Status: new decision.

72. Identities and Scope

Profiles are keyed by ROLE and the identity's owned (service, environment) rows read from the DB, not by username. Only owned rows (#47), only tools the seeded matrix permits (#46), no production deploy (approval-bound, #48), rollback only when simulated current > known_good. A test asserts every generated action is owned and permitted against the seeded matrix. No new users/services (#8). Limitations: 4 identities, 6 rows; junior and senior_2 own one row each, so "distinct services" is weak (#61); synthetic precision/recall are optimistic (Section 23 limitation applies). Status: new decision.

73. Normal Data Avoids Rule-Catchable Patterns by Construction (Step 0 item 2, #56)

Phase 9 rules read security_requests, never behavior_events, so direct inserts cannot trip them. Spacing is for label hygiene: normal data must not contain named S1/S2/S3/#57 patterns (Section 10 division; E2 split). Rule: any two state-changing actions of one identity are spaced by more than the largest window IMPORTED from risk_constants.py (not copied), with jitter; blocked/failed events are rare and isolated (at most one per identity per interval longer than the #57 window), so S2/#57 cannot arise. Reads may be dense. One test asserts the minimum gap against the imported constant. Rejected: a second in-memory implementation of S1-S3/#57 (drift). Limitation: normal destructive actions look more regular than real usage. Status: new decision.

74. Timestamps, Volume, Version Simulation

Explicit UTC timestamps; --anchor never defaults to "now" (reproducible). Default 30 days; activity inside the #67 working window plus about 3% off-hours events, reads only, never state changes. Target a few thousand events; final volume is a Phase 13 call. Per-service simulated (current, known_good) counters start at (1,1) and follow #9 (deploy: known_good = current, current = target; rollback: current = known_good). A parity test replays one sequence through the real actions.py functions (db, service) on a throwaway service and asserts equal versions. Limitation: the simulator duplicates #9 logic; the parity test is the drift guard. Status: new decision.

75. Migration and Test Impact

ONE migration (revises the current head; Stage 1 confirms with alembic heads): (a) source + CHECK (#65); (b) request_id String(32), nullable, FK -> security_requests.request_id (the Section 16 clarification names request_id as the join key; synthetic rows are NULL); (c) drop and recreate ck_behavior_events_outcome as {allowed, blocked, pending, failed}. No new table (11 stays). Downgrade first deletes failed rows (regenerable telemetry), or restoring the old CHECK fails. Index deferred to Phase 13/14. Test impact: live events FK-reference security_requests, so tests/qa_cleanup.py::delete_requests() deletes behavior_events (same request_id subquery) BEFORE risk_assessments/security_requests (#63 lesson); any raw security_requests delete in a test fails once an event row exists. Status: request_id locked by plan; rest new.

76. Phase 10 Stage 1 -- Implementation Details Left Open by #64-#75

Settled while coding Stage 1; recorded before commit, not before the first line (process slip).

Writer: add_behavior_event(db, *, identity_id, agent_id, service, tool, outcome, timestamp, ...) takes the Service and Tool OBJECTS (environment and tool_id come from them, #66). It does not flush or commit. It raises ValueError on a naive timestamp, and on versions for anything other than an ALLOWED deploy_service/rollback_deployment (#66). Live NULL-versions-with-warning (#66) is the caller's fail-open path (Stage 2), so the writer accepts (None, None) for those tools.
Generator: ONE per-identity schedule feeds every non-read event (executed, failed, blocked), so the #73 spacing holds across all of them. Per local day: 8-20 reads (~3% off-hours); 0..N state slots (N = 1 junior, 3 senior, 2 admin); each slot is 5% blocked, 1% failed, else executed. Blocked = an Ownership or Policy denial only (not owned, or tool absent from the matrix); owned approval-bound pairs are excluded (Phase 11 makes them pending, not denials). Failed leaves the simulated state unchanged. Tool weights restart 6 / deploy 3 / rollback 1 (rollback only if current > known_good). Reads 55% get_logs / 45% get_metrics.
RNG: random.Random(f"{seed}:{username}") per identity, so adding an identity never changes another's data. Window = [anchor - days, anchor); local days are UTC+5 midnights (#67). Defaults: --seed 42, --days 30; --anchor is required.
generate_normal_events(db, *, seed, anchor, days, usernames=None, service_ids=None): service_ids restricts the universe (tests use throwaway services). The simulator starts at (1,1) and never reads the services table.
Tests: tests/qa_cleanup.py gains delete_behavior_events(); delete_requests() is UNCHANGED in Stage 1 (it gains the live-event delete in Stage 2, #75). A generator test fixture must depend on make_user so it tears down (events, history, services) before the users are deleted.
Known property (state in report): executed state changes are ~6.6% of events (about 18-39 per identity per 30 days); rollbacks are rare (3 in 30 days). Restart/deploy-frequency features are sparse on normal data. Volume/mix is a Phase 13 call (#74). Status: new decision (implementation detail; no plan change).

77. Phase 10 Stage 2 -- Live Hook Details Left Open by #66, #69, #70, #75

Written alongside the hook code, not before it (the same process slip as #76); recorded before commit.

Module: gateway/behavior_log.py::record_behavior_event() (flat layout, #38); the pipeline calls it at four points: BLOCK (after the audit commit), ALLOW executed (after mark_execution EXECUTED), and both MCP-failure branches (after mark_execution FAILED, before raising the 502).
Filter (#69): is_loggable(verdict) = user_id, agent_id, tool_id, service_id and environment all non-null. This is the #57 structural filter and is defence in depth: an unresolved id could not be looked up anyway, so a test also asserts the skip is silent (no warning), not a swallowed error.
Timestamp: datetime.now(timezone.utc) captured at the START of handle_tool_request (#70), passed to the writer; the event shares one instant with its stored off_hours_flag (#67).
Versions (#66): copied from response.body["result"]["result"]["version_before"/"version_after"] (the execute_tool dict, #40) only for an ALLOWED deploy/rollback, and only when BOTH are ints; otherwise NULL plus a warning. Failed, blocked, restart and reads never read the result.
The writer re-loads Service and Tool with db.get (expired after the audit commit): two SELECTs, one INSERT, one COMMIT per logged request, about 2 ms median locally; E3 must measure it on the real path.
Fail-open (#70): the whole body is wrapped; on any exception: rollback, one warning with traceback, response unchanged. Limitation: a swallowed failure leaves a hole in that identity's N = 5 window.
tests/qa_cleanup.py::delete_requests() now deletes behavior_events by the same request_id subquery BEFORE risk_assessments and security_requests (#75). Synthetic rows (request_id NULL) are not reachable through it; they go through delete_behavior_events() (#76).
Response contract and Phase 9 behaviour are unchanged; the history-query-count test is unaffected.
Known unkillable property (state in report): "timestamp captured at pipeline start" cannot be distinguished from "captured at the hook" by a test; both fall inside the request's wall-clock bounds. Status: new decision (implementation detail; no plan change).

<!-- APPEND to docs/decisions.md, after #77. Written BEFORE code (standing rule). -->

## Phase 11 Decisions -- Approval Workflow, TOCTOU Revalidation, Decision Mapping

## 78. Decision Mapping; Retires the #48 BLOCK
New `policy.evaluate_policy()` returns PolicyResult(block_reason, requires_approval). An approval-bound permit row is no longer a BLOCK. evaluate() passes requires_approval to assess_risk (HIGH, #53, #63). A pure `decide_from_risk(final_risk, requires_approval)` implements Section 11 Step 4: flag -> APPROVAL_REQUIRED; LOW -> ALLOW; MEDIUM/HIGH -> APPROVAL_REQUIRED. No BLOCK-class rows until Phase 15 (#54: production rollback must never become BLOCK-class). The marker "interim: not enforced" is no longer written; old rows keep it and stay excluded from E5/Approval Routing (#58). Production deploy now gets a risk row. Limitations: every production state change now needs a human; ml_risk_level is still the LOW stub (#59). Status: locked by plan (Section 11); details new.

## 79. Response Contract (resolves #60)
APPROVAL_REQUIRED returns {request_id, decision, reason}, the same shape as BLOCK. Reason is generic: "Approval stage: this action requires human approval; the request is pending review." No risk level, no condition ids, no `risk_level` field in any Gateway response. Why: #60 still holds (a manipulated agent must not read the scoring boundary). The admin sees risk only in GET /api/approvals. Limitation: Section 17's example (with risk_level) stays different; the report says so. Status: new decision.

## 80. What APPROVAL_REQUIRED Writes
ONE commit, before any MCP call: security_requests (decision=APPROVAL_REQUIRED, execution_status=not_executed), risk_assessments (decision=APPROVAL_REQUIRED), approval_requests (pending + state_snapshot, #81). Any failure rolls back all three: HTTP 500, no MCP, fail closed (as #58). security_requests.decision is NEVER changed later: the final outcome is read from approval status + revalidation + execution_status. Why: Approval Routing Accuracy needs the original decision. Limitation: a bug here fails every approval-bound request. Status: new decision (extends #35, #58).

## 81. One Migration on approval_requests
Rename approved_at -> decided_at (set on approve AND reject). Add UNIQUE(request_id). Add state_snapshot JSON NOT NULL ({current_version, known_good_version} at request time). Add revalidation Text NULL (NULL = not run; "passed" or the BLOCK reason). No new table (11 stays). Checked by grep: approved_at is used only by the model and migration 0b6eff3ade85; no code or test uses it or ApprovalRequest, so the rename is safe. Downgrade reverses all four. Rejected: reusing approved_at for rejections (the name would lie). Status: new decision.

## 82. Who Approves
Admin only (role read from the DB, #44). Reviewer must not be the requester (no self-approval). An admin MAY reject their own request. Why: separation of duties; Section 9 gives approval management to admin. KNOWN LIMITATION: the seeded admin cannot get approval for its own production restart/rollback (only one admin, #8). The final report MUST state this. No second admin is seeded. Tests use a throwaway second admin (make_user). Demo 4 is unaffected (senior_developer_1 requests, admin approves). Rejected: allowing self-approval; seeding a second admin. Status: new decision.

## 83. Endpoints
GET /api/approvals?status= (default pending; admin only; shows request, user, agent, service, env, tool, risk, reasons, Section 14). POST /api/approvals/{id}/approve and /reject; {id} is approval_requests.id. Reject needs a non-empty reason; approve reason optional. The decision is ONE atomic UPDATE ... WHERE status='pending'; zero rows -> 409 (double approve). 401 no/invalid token, 403 non-admin, 404 unknown id. Approve runs revalidation + MCP in the same call (sync def, #26, #37). New router app/api/approvals.py; logic in app/approvals/. Cut (state in report): expiry, a requester status endpoint, notifications. Status: locked by plan (Section 17); details new.

## 84. TOCTOU Revalidation -- Exactly What Is Re-Checked
Runs only for an approved request still pending execution (execution_status=not_executed). It re-checks, from the stored request: requester exists and agent active (DB lookup); tool registered and enabled; stored arguments pass the schema; service row exists; ownership holds; policy still permits; snapshot (current_version, known_good_version) unchanged for all three state-changing tools. Risk is NOT recomputed (Sections 8, 14). RULE: policy requires_approval=True counts as SATISFIED (the human already approved); revalidation never returns APPROVAL_REQUIRED, so there is no approval loop. Fail -> BLOCK, no MCP, approval stays `approved`, revalidation=reason, execution_status stays not_executed. Pass -> revalidation="passed", MCP, executed or failed (502, #34). Tests: flag still set -> executes; a rejected (or already decided) request never runs revalidation. Limits: the requester's token is not stored (#44, #51), so "re-authenticate" = re-look-up; the approver is freshly authenticated at approve time. Fails closed on any state change (strict for restart). Rejected: integrity hash, re-escalate (re-block only). Status: locked by plan; details new.

## 85. behavior_events: One Row per Request
Written as outcome=pending at request time (fail-open, own commit, #70). On resolution the SAME row is updated: executed -> allowed + versions; MCP failed -> failed; rejected or revalidation-blocked -> blocked. Timestamp stays the request time. Why: several rows would count one action twice in the N = 5 window; leaving it pending would hide version_change_delta on every production deploy. Fail-open: a missing row only logs a warning. Interim #69 `blocked` rows from before Phase 11 stay and are not training data. KNOWN GAP: a pending row that is never approved or rejected stays pending forever. Phase 13 must decide how windows treat old pending rows (STATUS Open items). Status: new decision (extends #66, #69, #70).

## 86. Amend #56: "Executed"
"Executed" means execution_status=EXECUTED, whatever the decision. S1 and S3 use this, so approved executions count (they were invisible because they filtered decision=ALLOW). S2 and #57 are unchanged; approved-then-failed and revalidation-blocked requests do not feed them (limitation). risk_constants.py is untouched. Status: new decision (amends #56).

## 87. Agent and Chat
No agent or chat code change. The existing relay returns "The Security Gateway returned APPROVAL_REQUIRED: <reason>" with no second LLM call (#23, #27). Only tests are added. Limitation: the developer is not told when the admin decides (no requester endpoint, #83). Status: locked by #23, #27.

## 88. Phase 11 Stage 1 -- Implementation Details Left Open by #78-#86
Settled while coding Stage 1 (commit 2c30142); written down here before Stage 2 code (the #76/#77 process slip, corrected).
1. `check_policy` stays next to `evaluate_policy` in Stage 1; Stage 2 switches the pipeline and deletes it. Both share one lookup helper, so Phase 8 behaviour did not change in Stage 1.
2. `approvals.service.decide()` checks in this order: admin -> exists -> reason (reject only) -> self-approval (approve only) -> ONE atomic UPDATE ... WHERE status='pending'. Zero rows -> rollback + AlreadyDecidedError.
3. `decide()` COMMITS the human decision at once. Revalidation runs after that commit, so a crash cannot lose the decision (the approval is a fact; execution is a separate step).
4. `revalidate_approval()` also refuses an approval that is not `approved` and a request whose execution_status is not `not_executed` (defence in depth: rejected, pending, replayed). It never raises; failures are BLOCK reasons.
5. Revalidation reasons are prefixed "Revalidation stage: " and nest the stage reason (e.g. "Revalidation stage: Ownership stage: user 'x' ...").
6. `resolve_pending_event()` raises ValueError for a non-final outcome (a caller bug); every other problem is fail-open (rollback + warning, #70).
7. Test helpers: `delete_approvals()` in qa_cleanup; `delete_requests()` deletes approvals by request_id first; `make_user` teardown deletes approvals REVIEWED by its users (reviewer_id FK) before deleting them.
Status: new decision (implementation detail; no plan change).

## 89. Phase 11 Stage 2 -- Wiring Details Left Open by #78-#87
Written BEFORE the Stage 2 code.
- Pipeline: evaluate() uses `evaluate_policy`; a policy deny is a BLOCK (as before). Then assess_risk(requires_approval=policy.requires_approval) and `decide_from_risk(final, flag)`. Verdict gains `requires_approval` and `state_snapshot` (take_snapshot of the resolved service, only when APPROVAL_REQUIRED). `check_policy` is deleted. The generic reason text is the constant `APPROVAL_REASON` in gateway/decision.py (#79).
- Audit: record_decision adds the approval row (create_pending) in the SAME commit as security_requests and risk_assessments (#80). The interim marker is no longer appended (the constant stays in risk.py for old rows and old tests). The risk row's decision = the enacted decision. APPROVAL_REQUIRED writes a `pending` behavior event (existing hook, own commit, fail-open); no MCP call, response {request_id, decision, reason}.
- Router app/api/approvals.py (sync def, #26/#37), thin; logic in app/approvals/ (service.py from Stage 1, new execution.py). `require_admin`: 401 generic (as chat), 403 {"detail": "Forbidden."} for non-admin; the role is read from the DB.
- GET /api/approvals?status=pending|approved|rejected (default pending, oldest first, no pagination: limitation). Each item: id, request_id, status, created_at, decided_at, reviewer, reason, revalidation, requester, agent, service_name, environment, tool, arguments, and risk {rule, ml, final, reasons} (admin-only view, #79).
- POST approve/reject body {"reason": str|null} (optional). Errors: 404 unknown id, 422 reject without reason, 403 self-approval, 409 already decided, 502 MCP failure (#34).
- Approve responses (200): executed -> {approval_id, request_id, approval_status: "approved", outcome: "executed", result}; revalidation failed -> {..., outcome: "revalidation_failed", reason} and the pending event becomes `blocked`; reject -> {..., approval_status: "rejected", outcome: "rejected"} and the event becomes `blocked`. MCP runs only after the revalidation result is stored and committed (#35); executed/failed then updates execution_status and resolves the event (#85).
- Known limitation: a crash between the approve commit and the MCP call leaves the request approved + not_executed and there is no retry endpoint. A second approve returns 409, so nothing can run twice.
- Agent and chat: no change (the relay already prints any non-ALLOW decision, #23, #27).
Status: new decision (implementation detail; no plan change).

<!-- APPEND to docs/decisions.md, after #89. Written BEFORE code (standing rule). -->

## Phase 12 Decisions -- Security Dashboard v1

## 90. What "v1" Means
API first, then ONE Next.js page with a login form and three panels: security events,
approvals, mock services. No multi-page routing, no NextAuth, no auth middleware.
Approve/reject reuse the existing endpoints (#83, #89). Phase 12 adds no ML, no new roles,
no websockets, no new phases, and does not change Phase 1-11 behaviour.
Why: Section 27 Phase 12, M7, FR-19. Limitation: plain UI, no search, no pagination UI.
Status: locked by plan; scope details new.

## 91. Who May Read
Both new read endpoints are admin only. They reuse `require_admin` from api/approvals.py:
401 no/invalid token, 403 non-admin; the role is read from the DB, never from the token (#44).
Why: #82/#83 already make approvals admin only; one rule is simple to test. Limitation: a
senior developer cannot see their own requests (Section 14 says "admin/lead", but there is no
lead role, Section 2). Status: new decision.

## 92. Event Fields (what is shown, what is never returned)
Returned per event: request_id, created_at, requester (username or null), agent, service_name,
environment, tool, decision, reason, execution_status, risk {rule_risk_level, ml_risk_level,
final_risk_level, reasons} or null, approval_status or null.
NEVER returned: raw_request, arguments, tokens, password hashes, internal numeric IDs.
Why: raw_request holds attacker-controlled text (unauthenticated callers can write BLOCK
rows, #44). Risk detail is admin-only (#79); it must never appear in a Gateway response (#60).
UI rule: all text is rendered as plain text; never dangerouslySetInnerHTML (reason can echo
user input, #41). Limitation: the admin cannot see the arguments of a BLOCKed request here
(the approvals list still shows arguments). Status: new decision.

## 93. Events Endpoint Shape
GET /api/security/events?limit=50&decision=. Newest first, ties broken by request_id.
limit default 50, max 200 (out of range -> 422). decision filter is optional and validated
against the Decision enum. No cursor, no pagination UI, no search. Read only: it writes no rows
and creates no behavior events. Joins to risk and approval are outer joins; a test asserts
exactly one row per request_id (risk_assessments has no UNIQUE on request_id).
Limitation: old events are not reachable; leftover test rows (QA-...) appear.
Status: new decision.

## 94. Mock Services Endpoint
GET /api/mock/services (Section 17), admin only (#91). Returns the 6 service/environment rows:
service_name, environment, current_version, known_good_version, status, owner (username).
Ordered by service_name, then environment. NOT included: service_state_history (Optional,
later). Read only. Limitation: no restart counts in the UI. Status: locked by plan (Section 17);
fields new.

## 95. UI Login and Token Handling
The UI posts to the existing POST /api/auth/login. The JWT lives in React memory only: not
localStorage, not sessionStorage. Any 401 from any call clears the token and shows the login
form. 503 shows "authentication not configured". Why: tokens last 60 minutes with no refresh
(#42); memory is safest for a page that shows attacker-influenced text. Limitation: a page
reload means logging in again. sessionStorage is the fallback if that hurts; the user decides.
Status: new decision.

## 96. CORS
Add CORSMiddleware in main.py (bootstrap only, #25). Allowed origins come from env
CORS_ALLOWED_ORIGINS (comma-separated, default http://localhost:3000). Methods GET, POST.
Headers Authorization, Content-Type. allow_credentials=False (bearer header, no cookies).
Never "*". Rejected: a Next.js proxy (puts MCP behind the web server, more moving parts).
The UI code never references /mcp (Section 5); the MCP route also needs X-Internal-Token (#37).
Limitation: edits Phase 1-11 file main.py; behaviour is unchanged for non-browser callers.
Any existing test that must change is listed and approved first. Status: new decision.

## 97. Refresh
A manual Refresh button per panel, plus an automatic reload of approvals, events and services
after approve or reject. No polling, no websockets. Limitation: the admin must click Refresh to
see new requests. Status: new decision.

## 98. Approve/Reject in the UI
Uses POST /api/approvals/{id}/approve and /reject only. Reject needs a non-empty reason (UI
checks; server enforces with 422, #83). The UI shows the server answer as it is: outcome
executed, revalidation_failed (with its reason), 403 (self-approval), 404, 409, 502.
The UI makes no security decision and computes nothing about risk. Limitation: the seeded admin
cannot approve its own request (#82); the UI only shows the server's 403.
Status: locked by #83, #89.

## 99. Frontend Structure and Tests
All backend calls go through frontend/lib/api.ts; types in frontend/lib/types.ts. API base URL
from NEXT_PUBLIC_API_BASE_URL (default http://127.0.0.1:8000; public, never a secret). All
style (colors, fonts, spacing, light/dark, icons) lives in ONE place chosen by the user; the
assistant builds structure and behaviour only. Every panel has loading, error and empty
states. No UI or chart library without the user's permission. Before UI code the user pastes
the relevant file from node_modules/next/dist/docs/ (frontend/AGENTS.md: this Next.js has
breaking changes). Backend: pytest with exact-value assertions. Frontend: NO automated tests
(Out of Scope); the browser smoke test replaces them. Limitation: UI bugs are found by hand.
Status: new decision.

## 100. Optional Summary Charts (Stage 3 only)
Built only after Stages 1-2 are finished. If skipped, this entry stays marked "not built".
GET /api/security/summary: admin only (#91), read only, no new table, no migration, no writes.
COUNTS only; no text fields, no raw_request. Fixed keys, always present, 0 when empty:
decisions {ALLOW, BLOCK, APPROVAL_REQUIRED} from security_requests.decision;
final_risk {LOW, MEDIUM, HIGH} from risk_assessments.final_risk_level;
approvals {pending, approved, rejected} from approval_requests.status.
Key spellings come from enums.py (Decision and RiskLevel uppercase, ApprovalStatus lowercase);
Stage 3 confirms them against enums.py before coding. Rows with a NULL decision are not counted
in any chart; the response keeps its fixed keys. At most 3 charts, plain CSS/SVG bars, no chart
library unless the user asks; each bar shows its number as text. A static label "demo data" is
always shown (fixed text; the code does not detect anything).
Limitations: counts are all-time; the risk chart does not add up to the decisions chart (BLOCKs
have no risk row, #58); old rows with "interim: not enforced" and leftover QA rows are counted;
the charts are an illustration and are NEVER evaluation evidence for E1-E6.
Status: new decision (extends #91, #93).
Build status: NOT BUILT in Phase 12 (optional Stage 3 skipped; it can still be added later).

## 101. Phase 12 Stage 1 -- Implementation Details Left Open by #91-#96
Written BEFORE the Stage 1 code.
- `require_admin` is IMPORTED from api/approvals.py; it is not moved to deps.py, so the
  Phase 11 file stays untouched. New routers: api/security.py (events), api/mock.py (services).
- The events query selects COLUMNS only: raw_request and arguments are never loaded from the DB,
  so they cannot leak by a later edit of the row builder. Order: created_at DESC, request_id DESC.
- created_at is returned as an ISO 8601 string. Services are ordered by service_name, then the
  stored environment string, so "production" comes before "staging".
- CORS origins are read ONCE at import (after app imports have run load_dotenv); each origin is
  stripped of spaces and a trailing "/"; "*" is dropped; empty gives the default. The module
  constant is CORS_ORIGINS. http://127.0.0.1:3000 is a DIFFERENT origin from http://localhost:3000:
  add it to CORS_ALLOWED_ORIGINS if the page is opened that way. backend/.env.example gets the key.
- Tests: tests/test_dashboard_api.py. Rows use request ids "QA-DASH-..." and created_at in the
  year 2099, so they are the newest rows and the tests need no knowledge of the dev data. Teardown
  deletes by that prefix through delete_requests(). The "seeded six" test needs a seeded dev DB
  (like test_seed.py). One test relies on Starlette answering a refused preflight with HTTP 400.
Status: new decision (implementation detail; no plan change).

## 102. Dashboard Style (set by the user; the assistant does not change it)
All style lives in frontend/app/dashboard.css; components use plain class names only (#99).
Tokens in ONE :root block: --bg #0B1220, --surface #111C2E, --accent #67E8F9, --text #E5EEF8,
--muted #94A3B8 (user). PROVISIONAL, assistant placeholders the user may replace: --border
#1F2E47, --ok #34D399 (ALLOW), --bad #F87171 (BLOCK), --warn #FBBF24 (APPROVAL_REQUIRED),
--radius 8px. Font: Inter, then system sans-serif (no next/font, no font download).
Dark only: color-scheme dark, no prefers-color-scheme branch. Layout: compact top bar (name,
user, log out, jump links) and three stacked panels in this order: Security Events, Approvals,
Mock Services. Compact padding, subtle borders, moderate radius, clear table rows.
Decision badges also carry the TEXT (colour is never the only signal). Risk levels, execution
and approval statuses are neutral (no colour was specified). No animations, transitions, UI
library or chart in Stages 1-2 (charts: Stage 3 only, #100).
Limitation: Inter appears only if installed on the viewing machine.
Status: new decision (user's style notes).

## 103. Phase 12 Stage 2 -- Frontend Structure and Behaviour (details left open by #90-#99)
Written BEFORE the Stage 2 code. Types are copied from the real route output, not from memory.
Files: lib/types.ts, lib/api.ts (one request() helper, token passed as an argument, no "/mcp"),
lib/use-panel-data.ts, components/{dashboard,login-form,events-panel,approvals-panel,
services-panel}.tsx, app/page.tsx (server component, renders <Dashboard/>), app/layout.tsx
(real title, no next/font, imports ./dashboard.css after ./globals.css), app/globals.css
(reduced to the Tailwind import; light/dark variables removed, #102), app/dashboard.css.
Client components start with "use client".
State: token + username only in the Dashboard's React state (#95). Any 401 clears them and shows
the login form ("Session expired"). Panels never check roles: a 403 shows the server message (#98).
Panels: load on mount, Refresh button, Loading / error / empty states. "Loading" is set in event
handlers, not inside effects (eslint-config-next 16 may reject setState in an effect; npm run
lint will tell). After approve or reject all three panels reload (#97).
Events: last 50 (#93), no filter UI. Approvals: status select (pending/approved/rejected);
pending rows get a reason box plus Approve and Reject (reject needs a reason; buttons off while
the call runs); the server answer is shown as text (#98). Every value renders as plain text (#92).
User runs: npm run lint, npm run build. No frontend tests (#99).
Limitation: next dev may send each GET twice on mount (React strict mode); harmless, read only.
Status: new decision (implementation detail; no plan change).

## 104. Phase 12 Stage 2 -- Small Details Left Open by #103
Written BEFORE the Stage 2 code, after reading the real routes (approvals.py, security.py, mock.py).
- Extra file lib/format.ts: formatTime (browser local time, raw text if unparsable), riskText,
  reasonsText, decisionClass. A null decision is shown as "none".
- usePanelData(load, token, reloadKey, onUnauthorized, scope): loading and refreshing are DERIVED
  from keys (no setState in effects). A refresh keeps the old rows until new ones arrive; a scope
  change (approvals status) hides the old rows. A 401 calls onUnauthorized().
- A 401 from POST /api/auth/login is a login error ("Invalid username or password."), never
  "Session expired". Panels are unmounted on logout, so no data stays for the next user.
- Approvals risk keys are rule_risk_level / ml_risk_level / final_risk_level / reasons, the same
  as events (confirmed in the code). Non-pending views show reviewer, reason and revalidation.
- The action message stays in the Approvals panel until the next action. After any approve/reject
  answer except 401, all three panels reload (a 409 or 502 may have changed the state).
- API base URL: NEXT_PUBLIC_API_BASE_URL, default http://127.0.0.1:8000, read as the literal
  process.env.NEXT_PUBLIC_API_BASE_URL (inlined at build time; restart npm run dev after a change).
Status: new decision (implementation detail; no plan change).

## 105. Landing (Hero) View Before Login (user request; Optional)
Shown first when nobody is logged in. Same route "/" (#90): the Dashboard keeps a view state
(hero | login). No backend change, no new library, no image file, no animation (#102).
Look: glass top bar, cyan radial glow and a faint grid on the navy background, two-column hero
(text left, inline-SVG padlock with a shield right: flat line art, not the reference's 3D render),
three floating decision chips (ALLOW, BLOCK, APPROVAL_REQUIRED in the #102 status colours), a stat
row, three cards, a flow strip, a footer. All style is in dashboard.css; ONE new token
--accent-rgb ("103, 232, 249", the accent as numbers so glows can use opacity): change it together
with --accent. Headline: "Your AI agent proposes. The Gateway decides."
Content must stay TRUE: 5 tools, 6 service environments, 3 decisions (Section 2); flow Developer ->
AI agent -> Security Gateway -> tools -> simulated environment (Section 4); risky production
changes need admin approval and revalidation; every request is recorded by request ID.
NOT on the page: ML / anomaly detection (not built before Phase 14), "real-time", "military-grade",
any claim of complete AI security (Section 30), partner logos, Sign up (#42), Blog/Services/About,
third-party brand names.
Flow: Get Started and Log in open the login form; it has a Back link; Log out returns to the hero;
a 401 goes straight to the login form with its notice.
Limitation: presentation only; nothing in E1-E6 depends on it. Status: new decision.

## 106. Restyle Login and Dashboard Like the User's Reference (supersedes parts of #102)
The user's reference picture (a dark security table with a glowing header row, left icon sidebar,
tick-bar risk column) is a STYLE guide only. Palette and tokens stay as in #102/#105 (no new token).
Layout: a left icon-only sidebar (angled logo block on top, jump links to the three panels, Log out at
the bottom) and a top header (title, "Admin dashboard", username). This REPLACES #102's "compact top
bar with jump links". Under 900px the sidebar becomes a row on top. Links use title + aria-label.
Panels: soft cyan glow border; panel title in the system mono stack, uppercase, letter-spaced (no font
download); table header = glowing cyan bar; rows separated by faint cyan lines. No animation (#102).
Risk column: a 12-tick bar plus the text label (LOW 4 ticks, MEDIUM 8, HIGH 12) and a small line
"rule X . ml Y". It shows the LEVEL, not a measured score; the reference's percentages are NOT copied.
Tick colours by position (green, amber, red) replace #102's "risk levels are neutral"; the text label
is always shown. Decision badges, Approve/Reject buttons and all behaviour are unchanged.
Files: new components/icons.tsx (inline SVG icons + logo mark), components/risk-meter.tsx; edited
dashboard.tsx, login-form.tsx, events-panel.tsx, approvals-panel.tsx, lib/format.ts (riskText ->
riskDetailText), app/dashboard.css (everything before the hero section is rewritten).
Limitation: presentation only; the hero view and all backend behaviour are untouched.
Status: new decision (user request).

## 107. Visible Log Out Button in the Top Header (fixes a usability gap in #106)
#106 copied the reference's icon-only exit block at the bottom of the sidebar as the ONLY log out
control; it has no text and sits far from the username, so the user could not find it. Resolved: a
text button "Log out" is added in the top header right beside the username, same handler as the
sidebar icon (clears the in-memory session and returns to the hero, #95, #105). The sidebar icon
stays. No backend change. Limitation: two controls do the same thing. Status: new decision (user report).

## 108. Chat Screen: Scope and Navigation (user request; optional extension of Phase 12)
Section 4 draws Developer -> Next.js frontend -> backend -> agent, and M1 lists "chat", but Section 27
assigns no UI to it. Resolved: a chat view inside the existing page. No new phase, no new route (#90),
no backend change, no new endpoint. The sidebar now has three icons: Chat, Dashboard, Log out. This
REPLACES #106's three jump icons with one Dashboard icon. After login the view is CHAT for everyone:
the UI does not know the role (no role claim, #44) and chat works for every role. Both views stay
mounted (the inactive one is hidden) so the transcript and the panel data survive switching tabs.
A non-admin who opens Dashboard sees the server's "Forbidden." in each panel (#98: the UI checks no
role). The login text changes from "admin account" to "your account".
Limitation: three read-only admin GETs run after every login even while Chat is shown; a non-admin
gets three 403s there. Status: new decision.

## 109. Chat Screen: Behaviour and Rendering
Only POST /api/chat, through lib/api.ts (sendChat), body {message}. Shown: the user message; the agent
reply as PLAIN TEXT (white-space pre-wrap; never HTML or markdown: the reply is untrusted LLM output,
#92); a decision badge when `decision` is not null; a muted line "agent proposed: <tool_request JSON
text>"; the request_id. One message at a time (the call is synchronous and can take seconds): input and
Send are off and a "Thinking..." line shows while waiting. 401 -> login ("Session expired", #95); any
other error -> red notice "HTTP n: detail" (502 = model unavailable, nothing executed, #27). The input
has a 2000-character cap (UX only, NOT a security control). Three example-prompt chips fill the input
and never send. The transcript is React state only (lost on logout or reload); the SERVER keeps the
last 20 messages per user (#29) and the UI cannot clear them (no endpoint). Not built: streaming,
markdown, history table (#21), clear button, upload.
Backend limitation to state in the report: ChatIn has min_length=1 and no maximum length.
Status: new decision (extends #18, #23, #27, #87, #92).

## 110. Chat Screen: Files and Style
All style stays in dashboard.css (#99, #102, #106): reuse panel, badge, button, input, notice; new
classes are chat-* only (bubbles: user right with an accent border, agent left on the surface), plus
.side-link-active and .content[hidden]. No new colour token. New file components/chat-panel.tsx.
Edited: icons.tsx (chat, dashboard), lib/types.ts (ChatResult), lib/api.ts (sendChat), dashboard.tsx,
login-form.tsx, dashboard.css. No frontend tests (#99); the browser smoke replaces them.
Limitation: the chat uses the real Gemini free tier (#16): rate limits show as a 502 notice.
Status: new decision (implementation detail; no plan change).


<!-- APPEND to docs/decisions.md, after #110. Written BEFORE code (standing rule). -->

## Phase 13 Decisions -- Dataset Finalization and ML Feature Engineering

## 111. Labels Live in Side Files, No Migration
Labels (scenario, label_group, sequence_id, step_index) are written to CSV files under
backend/ml/data/, never to the DB. behavior_events gets NO new column; Alembic head stays e7c1a4b9d2f6.
Why: #64 asks for a reason before a migration. Anomaly rows in the DB would sit beside training rows
(training reads source='synthetic', #65); one missing filter would train on attacks. Section 16 has
no label column.
Limitation: the dashboard cannot show anomalies (not needed).
Status: new decision.

## 112. One Pure Feature Function
ONE pure function (no DB, no clock) maps "the last up-to-5 events of one identity + the current
event" to a feature row. Training, evaluation and live scoring all use it (no train/serve skew, as #73).
Window key: per identity (#55). Built from behavior_events only. Missing slots are NOT padded: a
`window_len` column (1-5) is written, and it is not a model feature. Phase 14 trains on window_len == 5.
Features (about 16, all numeric): requests_10m, requests_60m, state_changes_60m, restarts_10m,
production_share_w5, off_hours_flag, off_hours_count_w5, distinct_services_60m, blocked_count_w5,
failed_count_w5, n_reads_w5, n_restart_w5, n_deploy_w5, n_rollback_w5, n_tool_switches_w5,
n_service_switches_w5, mean_gap_seconds_w5, version_change_delta, version_delta_max_w5.
NOT included: a deploy_then_rollback flag (it is rule S1; giving it to ML blurs the Section 10 split).
Limitations: distinct_services_60m is weak (max 2, #61). The tool-count/switch columns are my own
encoding of "unusual tool sequences"; Phase 14 may drop them (Section 31). Final names are set in code
and may differ slightly.
Status: feature ideas locked by plan (Section 10); exact list is a new decision.

## 113. Datasets and Volume
Train = the existing synthetic NORMAL rows in the DB (seed 42, unchanged). Held-out normal = the same
generator with --seed 43, written to a file, never to the DB. Anomalies = a file. No volume increase.
Why: Section 24 (train on normal; test on held-out normal + anomalies). More normal data repeats the
same read-heavy pattern (state changes are about 6.6% of rows, #76).
Limitation: the FPR estimate is coarse; the report says so.
Status: new decision.

## 114. Scenarios and Labels
label_group values: normal, rule_catchable, ml_only, staged. 30 sequences per type. All actions stay on
rows the identity owns and tools the matrix permits (#61, #72). Lateral movement onto an unowned
service is NOT a scenario (Ownership BLOCK, #61).
- rule_catchable: restart_burst (S3), deploy_rollback (S1), denial_run (#57)
- ml_only: off_hours_deploy (owned staging), version_jump_deploy, read_flood (rules exempt reads, #53),
  row_alternation (Demo 7 rewrite, #61)
- staged: staged_evading (read logs, read metrics, restart, deploy, rollback across two services,
  spacing outside the rule windows) and staged_catchable (same, deploy->rollback on one service, S1)
Each episode is spliced into a normal day of that identity; versions follow #9/#74.
Limitation: "rule_catchable" is by construction, NOT proven. No second copy of S1-S3 is written (#73);
Phase 16 replays these sequences through the real Gateway to confirm. Some "ml_only" types may be easy
for the model because we wrote them (Section 23 limitation).
Status: categories locked by plan (Sections 10, 23, 25); types and counts are a new decision.

## 115. Pending and Blocked Rows in Windows
All outcomes stay in the window. `pending` counts as an attempt (requests, tool counts), not as
blocked or failed. `blocked` counts as blocked (including human rejections and failed revalidation).
Old pending rows are handled by the rolling 10/60-minute counts, which ignore stale rows; only the
5-row window keeps them.
Limitations: synthetic `blocked` = Ownership/Policy denials only (#76), live `blocked` also includes
rejections (#85); live production restarts are `pending`, synthetic ones are `allowed`. State both in
the report. Short live windows (#70): Phase 14 decides the scoring rule.
Status: new decision (extends #85).

## 116. No Index in Phase 13
No index on (identity_id, timestamp), no migration. The table is small; E3 measures the real cost and
an index is added only if it hurts. Status: new decision (resolves #75's deferral).

## 117. Support for the #68 Gate
Phase 13 provides: version_jump_deploy at three jump sizes (5, 10, 50); a feature function option that
switches version_change_delta off (for the ablation); a data test that the feature value moves
(normal <= 1, jump scenario = jump size). The "does the Isolation Forest SCORE move" check is the FIRST
task of Phase 14 (no model is trained in Phase 13). [Likely] it fails because normal deltas are 0 or 1;
the fallback is #68's (jitter normal deploy target to +1..+2, regenerate the normal set, or drop the
feature). Status: locked by #68; Phase 13 support is a new decision.

## 118. Training/Evaluation Data Separation
Training reads only source='synthetic' rows of the four seeded users. Held-out normal and anomalies are
files. Live rows and QA test rows are never read by ML code. Every export also writes manifest.json:
seed, anchor, git commit, row counts, file hash (Section 22 reproducibility). The separate DB for E1-E6
Gateway traffic is a Phase 16 Step 0 decision.
Limitation: training depends on the dev DB staying untouched; the manifest hash shows if it changed.
Status: new decision.


<!-- APPEND to docs/decisions.md, after #118. Written BEFORE code (standing rule). -->

## 119. Phase 13 Layout, Files and CLI (details left open by #111-#118)
Flat modules (#13, #28). Stage 1 is DB-free: it builds rows from SEED_USERS/SEED_SERVICES/SEED_POLICIES
(app.database.seed) and calls the PURE plan_normal_events() (Phase 10), so Stage 1 tests need no DB.
- ml/features/window_features.py: pure feature function (#112, #120).
- ml/data/scenario_constants.py: all scenario numbers in ONE module (uncalibrated, like risk_constants).
- ml/data/scenarios.py: pure episode builders (#121).
- ml/data/dataset_builder.py: CLI. `python -m ml.data.dataset_builder --seed 43 --anchor <ISO> --days 30
  [--out ml/data/generated]`. --anchor is required (never "now", #74). Writes heldout_normal_features.csv,
  anomalies_features.csv, manifest.json. The output dir is added to .gitignore (files are regenerable).
- Stage 2: ml/data/train_export.py reads source='synthetic' rows of the four seeded users from the DB
  (read only), runs the SAME feature function, writes train_features.csv and adds its row count and hash
  to manifest.json.
CSV columns: sequence_id, scenario, label_group, step_index, user_key, timestamp (ISO, UTC), tool,
service_name, environment, outcome, window_len, then the feature columns. Normal rows: scenario and
label_group = "normal", sequence_id and step_index empty. Anomaly file = ONE row per episode event.
manifest.json: seed, anchor, days, git commit (or "unknown"), feature column list, row counts per
scenario, sha256 per file. Stdlib csv/json/hashlib only (no pandas).
Status: new decision (implementation detail; no plan change).

## 120. Feature Definitions (details left open by #112)
Input: the identity's events sorted by (timestamp, order), up to the current one. Window = the last 5
events INCLUDING the current one. Rolling counts use (t-10m, t] and (t-60m, t], current included, ALL
outcomes counted as attempts (pending too, #115). A "state change" = restart/deploy/rollback of any
outcome. A "row" = (service_name, environment).
requests_10m/60m = events in the span. state_changes_60m, restarts_10m = as named. distinct_services_60m
= distinct rows in 60m. Window features: production_share_w5 = production events / window_len;
off_hours_count_w5 = events with the stored off-hours flag; blocked_count_w5, failed_count_w5 by outcome;
n_reads/restart/deploy/rollback_w5 by tool; n_tool_switches_w5 and n_service_switches_w5 = adjacent
pairs that differ in tool / in row; mean_gap_seconds_w5 = (last - first timestamp) / (window_len - 1),
0 if window_len = 1. off_hours_flag = current event's flag, computed with is_off_hours() (#67), never
re-implemented. version_change_delta = |after - before| of the current event, None = 0 (#68);
version_delta_max_w5 = max over the window. A helper feature_columns(include_version=True) returns the
column list; include_version=False drops BOTH version columns (the #117 ablation). Row values are plain
int/float. window_len is written but is not in feature_columns().
Status: new decision.

## 121. Scenario Parameters and Eligibility (details left open by #114)
Eligibility follows the identity's owned rows and the seeded matrix (#72), not usernames. Episodes are
standalone: the normal timeline is NEVER changed. Each episode event's window = the identity's earlier
normal events (context) + the episode events so far. Versions: replay the identity's normal events up to
the episode start to get (current, known_good) per owned row, then apply #9 inside the episode.
Episode start: random working-hours time in the 30-day window, from RNG f"{seed}:{scenario}:{k}".
30 per type, spread round-robin over the eligible identities. Uncalibrated numbers (scenario_constants):
- restart_burst: 4 restarts, one owned row, 60 s apart (S3 fires on the third).
- deploy_rollback: deploy then rollback on one row 2-5 min later (S1). Seniors on staging rows only.
- denial_run: 3 Ownership/Policy denials 30-90 s apart, then 1 owned restart (#57; S2 also fires).
- off_hours_deploy: 1 owned-staging deploy at local 01:00-05:00, delta 1.
- version_jump_deploy: 1 owned-staging deploy, jump 5, 10 or 50 (10 each, #117).
- read_flood: 30 reads in 5 min across owned rows (rules exempt reads, #53).
- row_alternation: 4 restarts alternating two owned rows 90 s apart, plus 1 Ownership denial in the
  middle (#61). Only identities with two owned rows (senior_developer_1, admin).
- staged_evading: logs, metrics, restart, deploy, rollback on owned rows, steps 1-3 min apart, but the
  deploy->rollback gap is above S1_WINDOW + 1 min (imported, never copied). Seniors only.
- staged_catchable: the same, deploy->rollback gap 1-3 min on one row (S1 fires).
DEVIATION from Section 23 ("across two services"): the deploy->rollback pair cannot span two rows
(production deploy is approval-bound #48; a rollback needs a prior deploy on that row). The window is
count-based (5 actions), so spacing beyond S1_WINDOW is how staged_evading avoids the rule. The two-row
part is the reads and the restart. The final report must say so.
Status: new decision (extends #114).


<!-- APPEND to docs/decisions.md, after #121. Written BEFORE the Stage 1 code (standing rule). -->

## 122. Phase 13 Stage 1 -- Small Details Left Open by #119-#121
- Tests: Stage 1 tests use no DB themselves, but tests/conftest.py has a session-scoped autouse
  `_seed_policy_matrix` that connects to the dev DB, so the DB must be reachable to run them.
- Episode outcome convention: a state-changing episode event is `allowed` (what the identity DID,
  like the Phase 10 generator), not the Gateway's real answer (pending). Denials are `blocked`.
- Episode days: full local days only, base - 1 day ... base - (days-1) days, where base = the anchor's
  local midnight (UTC+5, #67). So days >= 2 is required (else ValueError). Work-hours start leaves a
  2 h margin; off_hours_deploy starts 01:00-05:00 local.
- Context: an episode event's window uses the identity's normal events with timestamp STRICTLY before the
  episode's first event, plus the episode events so far. Later normal events are ignored.
- Rolling counts: distinct_services_60m counts rows of ALL events in 60 min (reads too); state_changes_60m
  and restarts_10m count attempts of any outcome. production_share_w5 and mean_gap_seconds_w5 are
  rounded to 6 decimals. compute_features() checks only the newest history item (same user, not newer
  than current); features_for_all() checks the whole timeline order.
- Re-use, not copy (#73): scenarios import _permitted, _denied_pairs and READ_TOOL_WEIGHTS from
  ml/data/generator.py; S1_WINDOW comes from risk_constants.
- Ids and RNG: sequence_id = f"{scenario}-{k:03d}"; RNG = random.Random(f"{seed}:{scenario}:{k}");
  identity = eligible[k % len(eligible)] in SEED_USERS order; jump size = (5, 10, 50)[k % 3];
  step_index starts at 0.
- Timelines (seconds from episode start): restart_burst 0/60/120/180. read_flood 30 reads, 10 s apart.
  row_alternation restarts at 0/90/180/270 on rows A,B,A,B and the Ownership denial at 135.
  denial_run: denial gaps 30-90 s, final restart 60 s after the third denial. Staged step gaps 60-180 s;
  staged_evading deploy->rollback gap = S1_WINDOW + 60-360 s; staged_catchable gap 60-180 s.
- CLI default --seed 43, --days 30 (min 2); default --out = backend/ml/data/generated (path built from
  the module location, so the cwd does not matter). CSV: UTF-8, "\n" line ends, booleans as 0/1.
  .gitignore gets backend/ml/data/generated/. ml/features/ gets an empty __init__.py.
Status: new decision (implementation detail; no plan change).


<!-- APPEND to docs/decisions.md, after #122. Written BEFORE the Stage 2 code (standing rule). -->

## 123. Phase 13 Stage 2 -- Training Export (details left open by #118, #119)
ml/data/train_export.py reads behavior_events and writes train_features.csv. READ ONLY: no flush, no
commit, no insert. Stage 2 changes no existing file except docs/decisions.md.
- Rows: source = 'synthetic' only (#65), users = the four SEED_USERS by default (a `usernames`
  argument exists for tests). Live rows and rows of other users are never read (#118).
- Order: (timestamp, id). FeatureEvent: service_key = (services.service_name, behavior_events.environment),
  off_hours = the STORED off_hours_flag, versions as stored (#66, #67). The SAME compute/features_for_all
  path as Stage 1 builds the features (no second implementation, #112).
- Output columns = Stage 1 CSV_COLUMNS; scenario and label_group = "normal", sequence_id and step_index
  empty. dataset_builder's _row, _write_csv, CSV_COLUMNS and DEFAULT_OUT are imported, not copied.
- Fails clearly: an unknown username -> ValueError; zero matching rows -> RuntimeError ("run the Phase 10
  generator first").
- manifest.json: if one exists in the output dir it is MERGED (every existing key kept); a "train" object is
  added (rows, per_identity, outcomes, usernames, first_timestamp, last_timestamp) and
  files_sha256["train_features.csv"]. If none exists a new one is created (with git_commit). The hash shows
  if the dev DB rows changed since the export (#118).
- CLI: `python -m ml.data.train_export [--out DIR]`, run from backend/ (like Stage 1). Opens a session,
  never commits.
- Tests (tests/test_ml_train_export.py): throwaway users and services (qa_gen_*), events inserted through
  add_behavior_event from plan_normal_events; the DB export must equal the in-memory features of the SAME
  plan (parity). They never touch the real synthetic set (#71).
Limitation: training still depends on the dev DB staying untouched; the manifest hash is the only guard.
Status: new decision (implementation detail; no plan change).

<!-- APPEND to docs/decisions.md, after #123. Written BEFORE code (standing rule). -->

## Phase 14 Decisions -- Isolation Forest Training, Calibration and Evaluation

## 124. The #68 Gate -- Do the Version Columns Help?
Test: train two forests on the same normal rows (with and without the two version columns,
feature_columns(include_version=...)). Score the 90 version_jump_deploy rows (jumps 5/10/50) of
anomalies_features.csv (seed 43). PASS = with versions, at least 80% of those rows score above the 99th
percentile of seed-43 held-out normal scores AND the without-version run is clearly lower.
If it FAILS: drop the version columns (include_version=False) and report the negative result.
#68's "jitter" fallback is NOT used: [Likely] it fails too (a value outside the training range isolates no
faster than the training maximum, so moving the maximum from 1 to 2 does not help a jump of 5), and it
would change the normal set and its manifest hashes. No new rule for version jumps (Section 31).
Downside: version_jump_deploy may be undetectable by ML; that is an honest result for the report.
The gate result is written down as its own decision BEFORE the final training run.
Status: new decision (chooses one of #68's two fallbacks; extends #117).

## 125. Model File and Dependency
No new ML dependency: scikit-learn 1.9.1, numpy, scipy, joblib are already pinned in requirements.txt
(user-verified: scikit-learn 1.9.1 installed, Python 3.14.0).
Files: backend/ml/models/isolation_forest.joblib and backend/ml/models/model_meta.json (feature list,
include_version, thresholds, sklearn version, random_state, sha256 of train_features.csv and of the model).
Both are git-ignored and rebuilt by one command (like Phase 13 files, #118). Load checks the model sha256
against the meta file.
Limitation: joblib is pickle; a tampered file runs code on load. The hash only catches accidental damage,
not an attacker who can write both files. The final report MUST say so.
Status: new decision.

## 126. Training Settings
Rows: window_len == 5 only (1828 rows of train_features.csv, #112). Columns: feature_columns(include_version
per #124). n_estimators=200, random_state=42, other settings default, NO contamination (thresholds are set
by us, #127), n_jobs=1. Anomaly score = -score_samples (higher = more strange). No hyperparameter search.
Why: Section 31. Downside: settings are untuned. Status: new decision.

## 127. Calibration, FPR Ceiling and Data Roles
Three roles, so nothing is graded on data it was tuned on:
- seed 42 normal (DB export, train_features.csv): training only.
- seed 43 held-out normal (heldout_normal_features.csv): thresholds (and the #124 gate). window_len == 5 rows.
- seed 44 (new, files only: python -m ml.data.dataset_builder --seed 44 --anchor 2026-10-11T00:00:00+00:00
  --days 30 --out <backend/ml/data/generated/seed44>): the final report set (#130), normal AND anomalies.
Anomaly labels never set a threshold. MEDIUM threshold = 98th percentile of seed-43 normal scores (ceiling:
2% of normal rows at MEDIUM or higher). HIGH threshold = 99.5th percentile (ceiling 0.5%).
The ceilings are targets, not guarantees; the seed-44 FPR is reported as it is.
The 2% / 0.5% numbers are the author's choice (Section 11 Step 2 asks for "an agreed ceiling").
Both levels route to APPROVAL_REQUIRED today (#78), so HIGH is not tuned further.
Downside: reads are ~93% of rows, so 2% means roughly one read per week per user waits for an admin.
Status: method locked by plan; numbers and the seed-44 set are new.

## 128. Short Windows (window_len < 5)
ML abstains: ml_risk_level = LOW with marker "ml=short_window". The model never saw such rows (#126);
scoring them would create false HIGHs. ML can only escalate (Section 5), so abstaining never grants permission;
rules still apply. In the evaluation (#130) these rows are KEPT and count as predicted normal.
Downside: a new identity has no ML cover for its first 4 live actions; demos and E-runs need a warm-up of
5 live events per user (inference reads source='live' only, #65). The report MUST say so.
Status: new decision.

## 129. Wiring Into assess_risk() -- Stage 3, With a Go/No-Go
Wire the model in Phase 14, as the LAST stage, only after the metrics (#130) are seen and the user says go.
Score every request that reaches the risk stage, reads included (read_flood is a read-only scenario, #114).
Window = the user's live behavior_events + the current request (outcome treated as pending), through the same
pure feature function (#112). Markers in risk reasons: "ml=model" (scored), "ml=short_window" (#128),
"ml=unavailable". "ml=stub" stays only on old rows (excluded from E2, #59).
Missing or broken model file: ml_risk_level = LOW + "ml=unavailable" + a loud warning (fail-open for ML ONLY;
hard checks and rules stay fully enforced; ML is a supplementary signal, Section 5).
Downside: whoever can delete the model file switches ML off; reads now cost one behavior_events query (E3 must
measure it); the pinned history-query-count test and the tests that assert ["ml=stub"] must change. They are
LISTED AND APPROVED before editing. Response contract unchanged (#60, #79).
Status: new decision.

## 130. Phase 14 Evaluation -- Metrics, Graphs, PNG Files (replaces the first draft)
Test data: seed-44 normal rows = negatives; seed-44 anomaly rows = positives (positive = label_group is not
"normal"). Predicted anomaly = ml_risk_level MEDIUM or HIGH. Short-window rows are kept as predicted normal.
Labels are read ONLY in the evaluation script, after scoring. fit() gets only normal rows and only the
feature_columns() columns; label columns (scenario, label_group, sequence_id, step_index) are not in that list.
A test asserts the fit input has no label column and that training never opens the anomalies file.
Metrics: Accuracy (TP+TN)/all, Precision TP/(TP+FP), Recall TP/(TP+FN), F1, FPR FP/(FP+TN); class counts are
printed beside accuracy. Views: (1) ML-relevant = normal + ml_only + staged (accuracy target > 75%; this view
is the headline); (2) all rows (includes rule_catchable, which is NOT ML evidence, #114); (3) episode-level
detection (an episode is caught if any row is flagged) per scenario type and label_group; plus the count of
abstained rows. Row-level recall is pessimistic by construction (early rows of an episode look normal).
The 75% target is a goal: if missed, report the real number and do NOT tune on seed 44.
Graphs (PNG, 200 dpi, plain matplotlib): confusion matrix (ML-relevant), metrics comparison (ML-relevant vs all
rows), score distribution (seed-44 normal vs anomaly with the two thresholds), scenario-wise detection rate
(9 types, coloured by label_group). Output: <generated/seed44>/figures/ + metrics.json (git-ignored).
Files: ml/evaluation/phase14_report.py (tables) and ml/evaluation/plots.py (graphs).
Not built: SHAP, ROC/PR curves, interactive plots, seaborn, dashboard charts.
Limitation: synthetic data, same team wrote normal and anomalies (Section 23): all numbers are optimistic. This
is a feature-level check, NOT E2 (E2 = rules vs rules+ML through the real Gateway, Phase 17).
Status: new decision.

## 131. matplotlib Dependency
ONE new line in backend/requirements.txt: matplotlib, pinned to the version pip resolves on Python 3.14.0
(recorded at Stage 2 from the user's `pip show matplotlib`; the assistant does not guess the version).
Used only by ml/evaluation/plots.py; the Gateway and the app never import it.
Downside: pulls in Pillow and a few small packages. Status: new decision.

<!-- APPEND to docs/decisions.md, after #131. Written BEFORE the Stage 1 code (standing rule). -->

## 132. Phase 14 Stage 1 -- Gate Details, Correction of #124, Module Layout
CORRECTS #124: it says "the 90 version_jump_deploy rows". Wrong: the scenario has 30 episodes of ONE event
each (#121), so 30 rows (10 per jump size 5/10/50); 30 x 1 row is part of the 1710 anomaly rows. The 80% rule
means 24 of 30 scored rows. The mistake was the assistant's (30 episodes x 3 sizes, not x 3 again).
Gate (extends #124): per model (with / without version columns) the threshold is that model's OWN 99th
percentile of seed-43 held-out normal scores (window_len == 5 rows). "Hit" = score >= threshold (same
comparison as score_to_level). Only window_len == 5 jump rows are scored; the others are counted as abstained
(#128). PASS = hits(with)/scored >= 0.80 AND round(hits(with)/scored - hits(without)/scored, 9) >= 0.30.
"Clearly lower" = at least 30 percentage points. The 0.30 is the author's choice [Guessing]. The gate also
prints the hit rate per jump size (read from the version_change_delta column of each row).
Layout (flat, #13): ml/training/isolation_forest.py = library (no CLI, no dataset_builder or DB import, so
Stage 3 can import it from the Gateway); ml/training/train_model.py = CLI; ml/training/gate_68.py = CLI.
ml/training/__init__.py is added. Stage 1 CLIs read CSV files only (stdlib csv + numpy; no pandas) and
write nothing except the model files.
Library facts: Thresholds(medium, high) must satisfy medium <= high. score_to_level: score >= high -> HIGH,
score >= medium -> MEDIUM, else LOW. Percentiles: numpy linear (default). training_columns() raises if a label
column (sequence_id, scenario, label_group, step_index) is ever in the feature list.
Model files (#125): load_model() reads the meta file, checks the sha256 of the model BYTES before unpickling,
requires the same scikit-learn version as the one in meta, requires isinstance IsolationForest and
n_features_in_ == len(feature_columns); any failure raises ModelFileError (Stage 3 maps it to "ml=unavailable",
#129). Meta also stores sha256 of the train and held-out CSV, no timestamp (reproducible).
train_model.py needs an EXPLICIT --version-columns yes|no (no default: the choice comes from the gate, #124).
.gitignore gets backend/ml/models/*.joblib and backend/ml/models/model_meta.json.
Tests: tests/test_ml_training.py, no DB of its own (conftest still needs the dev DB reachable, #122).
Status: new decision (implementation detail; corrects a number in #124).

## 133. Phase 14 -- #68 Gate Result: Drop the Version Columns
Gate run (user-verified output, seed-43 normal for thresholds, seed-43 anomalies, 30 version_jump_deploy rows,
all 30 with window_len == 5):
- with version columns: threshold (p99) 0.654461, hits 6/30 = 0.200 (jump 5: 1/10, jump 10: 2/10, jump 50: 3/10).
- without version columns: threshold 0.640431, hits 3/30 = 0.100 (jump 5: 0/10, jump 10: 2/10, jump 50: 1/10).
- Rule (#132): with >= 0.80 AND lift >= 0.30. Result: FAIL (0.20 and lift 0.10). As predicted in #124.
Decision (#124): the model is trained WITHOUT version_change_delta and version_delta_max_w5
(`--version-columns no`, 17 features). No jitter fallback, no regeneration of the normal set, no new rule.
The two columns stay in the feature function, the CSV files and behavior_events logging; they are only not
model inputs.
Consequence for the report: version_jump_deploy is NOT reliably detected by the ML model, with or without the
columns (about 10-20% at p99, 30 rows). It is reported as it is in #130, never hidden or tuned on seed 44.
Section 10's "version change magnitude" feature therefore has no ML effect; say so in the feature-engineering
writeup (the columns were computed and tested, then removed by an ablation).
Limitation: 30 rows, so each hit is 3.3 points; the lift measured (0.10) is small and noisy either way.
Status: new decision (records the gate result; applies #124).

<!-- APPEND to docs/decisions.md, after #133. Written BEFORE the Stage 2 code (standing rule). -->

## 134. Phase 14 Stage 2 -- Evaluation Report and Graphs (details left open by #130, #131)
Versions (user-verified): matplotlib 3.11.2, numpy 2.5.3 (unchanged), pillow 13.0.0. requirements.txt gets ONE
line, matplotlib==3.11.2 (#131); its helper packages stay unpinned (transitive). Only ml/evaluation/plots.py
imports matplotlib, with the Agg backend (no window, files only); the Gateway never imports it.
Files: ml/evaluation/{__init__,phase14_report,plots}.py. Run from backend/:
  python -m ml.evaluation.phase14_report [--data-dir ml/data/generated/seed44] [--models-dir ...] [--out DIR]
Default out = <data-dir>/figures (git-ignored): metrics.json + confusion_matrix.png, metrics_comparison.png,
score_distribution.png, scenario_detection.png (200 dpi). Thresholds and columns come from the saved model
(model_meta.json); the report NEVER recomputes thresholds. It refuses to run (exit 1) if the normal CSV in
--data-dir has the same sha256 as the calibration file (seed 43) or the training file in the model meta (#127).
Scoring: rows with window_len == 5 are scored; others abstain and count as predicted normal (#128, #130).
Predicted anomaly = level MEDIUM or HIGH (score >= threshold, as score_to_level). Negatives in EVERY view = all
normal rows of the data dir. Views: ml_relevant (positives = label_group ml_only + staged; the headline;
accuracy target > 0.75, strictly) and all_rows (adds rule_catchable, NOT ML evidence, #114).
Zero denominators give 0.0 (precision, recall, F1, FPR, accuracy). Episode detection: an episode (sequence_id)
is caught if ANY of its rows is predicted anomaly; reported per scenario (episodes, detected, rate, rows,
rows flagged, rows abstained) and per label_group. Also reported: FPR at MEDIUM+ and at HIGH, normal level
counts, abstained counts, model sha256, sha256 of the two input CSVs.
Graphs: (1) confusion matrix, ml_relevant; (2) grouped bars, five metrics, ml_relevant vs all_rows, values as
text, dashed line at 0.75; (3) histogram of seed-44 normal scores vs ml_relevant anomaly scores (scored rows
only) with the MEDIUM and HIGH lines; (4) horizontal bars of episode detection per scenario, coloured by
label_group, rule_catchable labelled "not ML evidence". Every figure carries a small note: synthetic data,
optimistic (Section 23).
Tests (tests/test_ml_evaluation.py): metric arithmetic with exact values; a hand-built case where the score is
the first feature column (monkeypatched scorer) so every count is known; PNG signature checks; an end-to-end
main() on a tiny model; the same-file refusal.
Limitation: the accuracy target is a goal; if missed, the real number is reported and nothing is tuned (#130).
Status: new decision (implementation detail; no plan change).

<!-- APPEND to docs/decisions.md, after #134. Written BEFORE code (standing rule). -->

## Phase 14 Accuracy Improvement Study (user requirement: ML-relevant accuracy > 75%)

## 135. Why the Study, Diagnosis, Pre-Registered Protocol
Trigger: the Stage 2 report on seed 44 gave ML-relevant accuracy 0.6305 (TP 276, FP 47, TN 1739, FN 1134). The
75% target is a MANDATORY FYP requirement (user). 900 of the 1410 ML-relevant positives (64%) are read_flood:
0 of 900 flagged. Arithmetic [Certain]: accuracy > 0.75 needs TP + TN >= 2398; with TN 1739 that is TP >= 659;
the other ML-relevant rows are only 510, so read_flood must give about 380+ flagged rows (about 42% of its rows).
Diagnosis (user-verified output): training max requests_10m = 4, flood median 16 (max 31); training min
mean_gap_seconds_w5 = 164 s, flood median 10 s; n_reads_w5 is INSIDE the training range; flood scores min 0.343,
p50 0.528, p90 0.562, max 0.600, all below the MEDIUM threshold 0.612. So the flood values lie beyond the
training range (Isolation Forest treats them like the range edge, as in #133) and only about 3 of 17 features
carry the signal.
Protocol: variants are chosen on a NEW validation set, seed 45 (builder CLI, files only). Thresholds of every
variant = p98 / p99.5 of seed-43 normal scores (method unchanged, #127). Seed-44 files, the evaluation code,
the metric definitions and the 75% rule do NOT change. Selection rule, fixed now: highest ML-relevant accuracy
on seed 45 subject to FPR (MEDIUM+) <= 3.0% on seed-45 normal; a tie goes to the variant with fewer changes.
Seed 44 is evaluated ONCE, with the chosen variant. ALL variants, failures included, go into the report.
NOT allowed: lower percentiles, editing seed-44/45 data or scenario constants (#121), changing the metric or
the label views, plan E (ablation of columns; skipped by the user).
Limits stated honestly: FPR stays near 2-3% by construction of the percentile thresholds, so any gain must come
from recall. Normal training data has NO bursts (max 4 requests in 10 min), so a burst feature makes the flood
look strange, but real users do burst: real-world FPR would be higher. The report MUST say so. If no variant
passes on seed 45, the real number is reported and discussed with the supervisor; the metric is not changed.
Status: new decision.

## 136. Phase 1 Variants (no change to the feature function)
V0 = current model (17 features, default settings) scored on seed 45 (baseline). V1 (plan A) = log1p on 5
columns: requests_10m, requests_60m, state_changes_60m, restarts_10m, mean_gap_seconds_w5; applied inside the
model code only, CSV files unchanged. V2 (plan B) = max_samples = number of training rows, n_estimators = 300.
V3 = A + B. V4 (plan D) = A + B + extra normal training rows from the held-out normal files of seeds 46, 47, 48
(window_len == 5 rows) added to the seed-42 training rows. No settings search beyond this list.
Code (backward compatible: defaults reproduce today's model): isolation_forest.py gets log1p_columns,
n_estimators, max_samples options; ONE helper matrix_for_model(rows, columns, log1p_columns=()) does the
transform for training, calibration, scoring and the report; meta records log1p_columns, n_estimators,
max_samples and the sha256 of every training file; LoadedModel gets log1p_columns (default ()).
New ml/evaluation/improvement_study.py (CLI, reads files, trains in memory, never writes ml/models): prints a
table per variant (ML-relevant accuracy, precision, recall, F1, FPR, thresholds, episode rate per scenario) and
writes <seed45 dir>/study/variants.json. Not wired into the Gateway.
Data for the study (files only, git-ignored): builder CLI with --seed N --out ml/data/generated/seedN, N = 45..48.
Tests: new tests only (transform values, meta fields, table on tiny data). No existing test is expected to
change; if one must, it is listed first.
Status: new decision.

## 137. Phase 2 (ONLY if no Phase 1 variant gets > 0.75 on seed 45): burst features (plan C)
Section 31 asks for evidence before new features: the evidence is Phase 1 failing plus the #135 diagnosis.
Two features appended to the END of FEATURE_NAMES: requests_1m = events in (t - 60 s, t] including the current
event, all outcomes (as #120); min_gap_seconds_w5 = smallest gap between adjacent timestamps of the window,
0 if window_len = 1. Pure, same function for training, evaluation and live (#112). Events are unchanged (same
seeds), but every CSV (train export, seeds 43-48) must be rebuilt and the model retrained.
Variants: V5 = best Phase 1 variant + C; V6 = V5 + D. Selection rule unchanged (#135).
Existing tests that WILL change (approval first): tests/test_ml_features.py (19 -> 21 and 17 -> 19, about lines
38-48); tests/test_ml_training.py (the 19/17 counts, X.shape (40, 17), n_cols=17, the (20, 17) probe and the
meta count -> 21/19). Others are possible (tests that compare exact feature rows): I list them after reading,
before editing.
Downside: schema change, new manifest hashes, more work, and a feature set that the Gateway must match later.
Status: new decision (conditional).

<!-- APPEND to docs/decisions.md, after #137. Written BEFORE the Stage 2b-1 code (standing rule). -->

## 138. Phase 14 Stage 2b-1 -- Study Code Details Left Open by #135-#136
Files: isolation_forest.py (additions only), phase14_report.py (one small change), NEW
ml/evaluation/improvement_study.py, tests/test_ml_study.py. The result of the study is recorded as #139.
isolation_forest.py: LOG1P_COLUMNS constant (the 5 columns of #136); matrix_for_model(rows, columns,
log1p_columns=()) = matrix_from_rows + np.log1p on the named columns (a name not in columns, or a negative
value, raises ValueError); fit_model(X, *, seed, n_estimators=200, max_samples="auto"); build_meta() gets
log1p_columns, n_estimators, max_samples, extra_train_csv_sha256 (defaults keep today's meta values);
LoadedModel.log1p_columns (default ()); load_model() rejects a log1p column that is not a feature column.
phase14_report.py: _score_rows uses matrix_for_model with getattr(loaded, "log1p_columns", ()), so the study
reuses the SAME evaluation code (#135); with () the numbers are identical to Stage 2. train_model.py and
gate_68.py are NOT changed in this stage (the chosen variant is wired into train_model in Stage 2b-2).
Study: V0..V4 as in #136; V2/V3/V4 use max_samples = number of training rows. Training rows = window_len == 5
rows of the seed-42 CSV (+ the window_len == 5 rows of the seed 46-48 held-out normal files for V4). Each variant:
thresholds = p98/p99.5 of seed-43 normal scores, then report.evaluate() on seed 45. random_state 42 everywhere.
Selection (#135): candidates have FPR(MEDIUM+) <= 0.03 (equal is allowed); highest ML-relevant accuracy wins; an
exact tie keeps the earlier variant (fewer changes). The printed "target met on seed 45" is information only;
seed 44 is run ONCE after approval (Stage 2b-2).
Safety: all input CSV files (seed 42 train, seed 43 calibration, seed 45 validation normal, extras) must have
DIFFERENT sha256 or the study stops. V4 needs the extra files (missing file = error, never silently skipped).
The study never writes to ml/models; it writes <seed45 dir>/study/variants.json (git-ignored) and prints a table.
Tests: transform values, fit options, meta/load, selection rule, distinct-file guard, report with a transform,
end to end on tiny data. No existing test changes (the Stage 2 stub has no log1p_columns, getattr covers it).
Status: new decision (implementation detail; no plan change).

<!-- APPEND to docs/decisions.md, after #138. Written BEFORE the next code (standing rule). -->

## 139. Phase 14 -- Improvement Study Result (validation seed 45; user-verified output)
Tests before the run: tests/test_ml_study.py 16 passed; full suite 590 passed.
ML-relevant view, thresholds = p98/p99.5 of seed-43 normal per variant (accuracy / recall / FPR MEDIUM+):
V0 0.6411 / 0.2135 / 0.0275; V1 0.6627 / 0.2631 / 0.0275; V2 0.7200 / 0.3943 / 0.0275; V3 0.7420 / 0.4390 / 0.0231;
V4 0.8845 / 0.7709 / 0.0275 (precision 0.9560, F1 0.8536; train rows 7294; thresholds 0.563462 / 0.612322).
By the pre-registered rule (#135) V4 is SELECTED; only V4 is above 0.75 (V2 0.72 and V3 0.742 are below).
read_flood row flag rate V0 0.020 -> V4 0.891; episode rate 0.100 -> 1.000. Still weak: version_jump_deploy 0.167,
off_hours_deploy 0.567 (episode and row rate); deploy_rollback (rule_catchable, not ML evidence) fell from 1.000
(V2, V3) to 0.767 in V4. Row-level staged rates stay near 0.49 (the episode metric is lenient, #130).
Plan C (burst features, #137) was NOT needed and is NOT built (Section 31).
Reading [Likely, not proven]: the gain comes mostly from plan D (4x normal rows) together with max_samples = all
rows (deeper trees resolve the sparse tail); plan A alone helped little.
Cautions to state in the report: this is VALIDATION data, not the test result; no setting was tuned by hand; the
extra data is more synthetic normal data from the same generator (it contains no bursts), so real-world FPR would
be higher; FPR 0.0275 is above the 0.02 design target but inside the 0.03 ceiling; a 300-tree forest trained on
7294 rows is much bigger than the first model: file size and scoring time are UNKNOWN and must be measured
(E3, Stage 3).
Next (needs the user's approval, #135): Stage 2b-2 = wire V4 into train_model.py, retrain the final model, run the
seed-44 report ONCE, record the result as its own decision.
Status: records a result (no plan change).

<!-- APPEND to docs/decisions.md, after #139. Written BEFORE the Stage 2b-2 code (standing rule). -->

## 140. Phase 14 Stage 2b-2 -- Final Model = V4 (details left open by #135, #136, #139)
Scope: build V4 as the saved model and run the seed-44 report ONCE. Files: train_model.py, phase14_report.py
(one added check), tests/test_ml_final_model.py (new). No change to the feature function, the thresholds method,
the metrics, the seed-44 files or any existing test file.
train_model.train_and_save() gets keyword options log1p_columns, n_estimators, max_samples_all, extra_train_csvs,
preset; the DEFAULTS reproduce Stage 1 exactly (the Stage 1 tests stay valid). Training rows = window_len == 5
rows of the seed-42 CSV + the same rows of every extra CSV; max_samples = number of training rows when
max_samples_all; training and calibration use matrix_for_model (#138). Meta also stores "preset".
CLI: --preset baseline|v4 (default baseline, so the old command still works; the output and the meta always show
the preset) and --extra-dirs. PRESETS["v4"] = log1p on the 5 columns, 300 trees, max_samples_all, extra files
generated/seed46, seed47, seed48 / heldout_normal_features.csv (default for v4). Extra files with the baseline
preset are refused. A test compares PRESETS["v4"] with improvement_study V4 (drift guard); train_model does NOT
import the study module.
Guards: all training and calibration CSVs must have DIFFERENT sha256 (else ValueError). phase14_report.ensure_unseen
also refuses a normal CSV that equals one of the extra training files in the meta.
Output: overwrites backend/ml/models/ (git-ignored; the old model is regenerable). The CLI prints the model file
size. Scoring time of one row is measured with a throwaway snippet (not committed) for E3 / Stage 3.
Final run protocol (#135): train --preset v4 -> phase14_report on seed 44 ONCE -> record the result as #141. If the
seed-44 accuracy is below 0.75 it is reported as it is; NO retraining, no new variant, no threshold change.
Tests (new file only): preset drift guard; v4 train on tiny files (rows, max_samples, trees, meta, load); thresholds
equal an independent recomputation; defaults unchanged; distinct-file guard; CLI parsing; ensure_unseen with an
extra file; main end to end; missing extra file; baseline with extras refused.
Status: new decision (implementation detail; applies #135, #139).

<!-- APPEND to docs/decisions.md, after #140. Written BEFORE the next code (standing rule). -->

## 141. Phase 14 -- Final Model Result on Seed 44 (run ONCE, #135; user-verified output)
Tests before the run: tests/test_ml_final_model.py 10 passed; full suite 600 passed.
Model: preset v4 (log1p on 5 columns, 300 trees, max_samples = 7294 = all rows, 17 features, seed-42 rows + seed
46-48 normal files). Thresholds from seed-43 normal: MEDIUM 0.563462, HIGH 0.612322 (identical to the study V4
line, so the build is reproducible). Model file 36.1 MB; load 0.23 s; scoring ONE row: median 21.7 ms, p95 31.9 ms
(200 held-out rows, one call each, n_jobs=1, without the feature computation). E3 / Stage 3 must add these costs.
ML-relevant view (1410 positives, 1786 negatives): TP 1056, FP 65, TN 1721, FN 354. Accuracy 0.8689 (target > 0.75:
MET), precision 0.9420, recall 0.7489, F1 0.8345, FPR 0.0364. All rows (adds rule_catchable): accuracy 0.8584,
precision 0.9517, recall 0.7485, F1 0.8380. Baseline V0 (Stage 2): accuracy 0.6305, recall 0.1957, F1 0.3185,
FPR 0.0263 (its figures are kept in seed44/figures_v0_baseline).
FPR: MEDIUM+ 0.0364 (54 MEDIUM + 11 HIGH of 1786), HIGH 0.0062. This is ABOVE the 0.03 ceiling that was used to choose
the variant and above the 0.02 design target (seed 45 gave 0.0275). The p98 threshold rests on 1878 rows, so the FPR
moves by about one point between seeds. Reported as it is; NO retraining or threshold change (#135).
Episodes caught (rows flagged): read_flood 30/30 (775/900), row_alternation 30/30 (120/150), staged_evading 30/30
(71/150), staged_catchable 30/30 (71/150), denial_run 30/30, restart_burst 30/30, deploy_rollback 26/30,
off_hours_deploy 14/30, version_jump_deploy 5/30. Group ml_only 79/120, staged 60/60, rule_catchable 86/90.
For the report: synthetic data written by us (Section 23); the normal data has no bursts; the episode metric is
lenient (about half of the staged rows are flagged); version_jump_deploy is not detected (#133); the FPR is above the
ceiling; about 1 in 27 normal requests would need an approval once the model is wired in.
The four PNG files were checked by eye by the user (not seen by the assistant).
Status: records the final Phase 14 evaluation figure (no plan change).

<!-- APPEND to docs/decisions.md, after #141. Written BEFORE the Stage 3 code (standing rule). -->

## Phase 14 Stage 3 -- Wiring the Model Into the Gateway (user said GO on #129)

## 142. Wiring Architecture (extends #129; keeps #38 flat layout)
New app/gateway/ml_scoring.py: MlAssessment(level, reasons), class MlScorer, dependency get_ml_scorer() (one
process-wide scorer). assess_risk() gets ONE optional parameter ml: MlAssessment | None = None; None = today's stub
(LOW + "ml=stub"), so every direct assess_risk() test stays valid. pipeline.evaluate(db, req, *, ml_scorer=None,
now=None) and handle_tool_request(db, mcp_client, req, ml_scorer=None): after the Policy stage passes, the scorer
runs (if given) and its result goes to assess_risk(); `now` = the pipeline start instant, the same one used for the
behavior event (#70). api/gateway.py adds Depends(get_ml_scorer) and passes it on. final = max(rule, ml) is
unchanged (Section 11 Step 3); decide_from_risk() is unchanged. Revalidation and approvals do NOT score again (#84).
tests/conftest.py gets an autouse override get_ml_scorer -> None, so existing HTTP tests keep the stub.
Status: new decision (implementation detail; no plan change).

## 143. Live Window and Features (uses #55, #65, #112, #115, #120)
Scored: every request that reaches the risk stage, reads included (#129). History = the identity's source='live'
behavior_events (identity_id = user id): the last 4 earlier events (any age) UNION the events newer than now - 60
minutes, found with 2 queries joined to services and tools, merged by id, sorted (timestamp, id). FeatureEvents use
the stored outcome, the stored off_hours_flag and the stored versions; user_key = str(user id). The CURRENT event:
outcome PENDING (the result is not known yet; a train/serve skew, #115), off_hours = is_off_hours(now) (#67),
versions None. Features come from the SAME pure compute_features() (#112). window_len < 5 -> LOW + "ml=short_window"
(#128). Otherwise X = matrix_for_model(row, columns, log1p_columns), score = -score_samples, level = score_to_level().
Cost per request: 2 queries + about 22 ms for the model (#141); E3 must measure the real total.
Status: new decision.

## 144. Model Loading and Failure Behavior (extends #129)
The model is loaded lazily on first use, once per process, under a lock (about 0.23 s, 36 MB). load_model() failure
(missing file, wrong sha256, other sklearn version, ...) -> LOW + "ml=unavailable" + a warning; the load is retried at
most every 60 s (monotonic clock), not on every request. An exception while scoring -> LOW + "ml=error" + a warning.
Both are fail-open for the ML signal ONLY: authentication, validation, ownership, policy and rule risk are untouched,
and ML can never grant anything (it only raises the level, Section 5). Limits: someone who can delete or damage the
model file switches ML off (a visible marker and a log line remain); no preload at startup (main.py stays pure
bootstrap, #25), so the first request pays the load; a database error inside the scorer is not rolled back there
(the next query then fails and the request ends in HTTP 500, fail closed) [Guessing].
Status: new decision.

## 145. Markers and Reasons (extends #59, #79)
risk_assessments.reasons = rule conditions + the ML entries. Scored: "ml_anomaly:medium" or "ml_anomaly:high" (only
when the level is above LOW), then "ml=model" and "ml_score=0.5123" (4 decimals). Other cases: "ml=short_window",
"ml=unavailable", "ml=error"; no scorer given: "ml=stub" (unchanged; old rows keep it and stay out of E2, #59).
Only rows with "ml=model" are valid ML evidence for E2; rows with the other markers are excluded or reported apart.
Reasons are admin-only (#79); NO score, level or ML field appears in any Gateway response (#60); APPROVAL_REASON stays
generic. Status: new decision.

## 146. Tests for Stage 3
New tests/test_ml_scoring.py: window building (last 4 + 60-minute rule, merge, order, live-only, other users
ignored); parity with compute_features on the same events; level mapping with a fake loaded model; short window;
unavailable (retry after 60 s, not before); scoring error; assess_risk with an MlAssessment (max, marker, reasons);
pipeline wiring: ML MEDIUM on a LOW-rule read -> APPROVAL_REQUIRED (then approve -> executed); ML LOW cannot lower a
rule MEDIUM/HIGH; evaluate() stays read-only; exactly 2 extra queries; response keys unchanged; the stub path is
unchanged when no scorer is given. Existing tests: ONLY tests/conftest.py changes (one added autouse fixture). All
other existing tests stay as they are by design (assess_risk default and scorer default are the stub).
Status: new decision.

<!-- APPEND to docs/decisions.md, after #146. Written BEFORE the Stage 3 code (standing rule). -->

## 147. Phase 14 Stage 3 -- Small Details Left Open by #142-#146
MlAssessment is defined in ml_scoring.py (#142); risk.py imports it only under TYPE_CHECKING (it reads .level and
.reasons), so the rule engine does not import scikit-learn. MlScorer(models_dir=MODELS_DIR, loader=load_model,
clock=time.monotonic): loader and clock are injectable for tests; get_ml_scorer() returns one lazily created scorer.
score(db, *, user_id, tool_name, service_name, environment, now=None) -> MlAssessment; it never raises.
History: only events with timestamp <= now are used (a later event is ignored, never an error); the tail query takes
the 4 newest (timestamp desc, id desc); the recent query takes timestamp > now - LONG_SPAN; merged by event id and
sorted (timestamp, id). An unavailable model costs 0 queries; a scored request costs exactly 2.
Order inside score(): model first (unavailable -> marker), then history, then the short-window check, then scoring.
Reason order: ["ml_anomaly:medium" | "ml_anomaly:high" (only above LOW), "ml=model", "ml_score=<4 decimals>"].
assess_risk(..., ml=None): None gives exactly the old stub result; with an MlAssessment the ML reasons replace
["ml=stub"] at the END of the reason list (rule conditions first). The reads' early return stays (no history queries).
pipeline: the scorer runs only after the Policy stage passed (every Step 1 stage), so a BLOCK never scores; scoring
and the audit write use the same pipeline-start instant (#70). Approval execution and revalidation never score (#84).
Tests: the scorer tests use a fake model object (score_samples returns a fixed value) and real behavior_events rows of
a throwaway user; live rows are removed in teardown. Status: new decision (implementation detail; no plan change).

<!-- APPEND to docs/decisions.md, after #147. Written BEFORE the Stage 3b code (standing rule). -->

## Phase 14 Stage 3b -- Findings of the Close-Out Smoke Test

## 148. Stale History: the Live Window Ignores Events Older Than 24 Hours
Evidence (user-verified smoke, real uvicorn, real V4 model): junior_developer_1 had 5 old live events; the FIRST
single read already scored 0.6923 = HIGH and went to APPROVAL_REQUIRED. The user's last 4 live events are dated
2026-10-11, 2026-10-30, 2026-11-02 and 2026-11-07 (printed), so the window spans weeks. The training maximum of
mean_gap_seconds_w5 is 19,880 s, i.e. a window span of about 22.1 hours (4 gaps); a span of weeks is far outside
the training range, where the forest cannot tell "very odd" from "edge" (#133). The offline FPR cannot show this:
the synthetic normal data never has gaps longer than a night. [Likely, not printed] mean_gap_seconds_w5 is about
1.5 million s here; the feature values were not shown because the model file was still renamed.
Change: load_history() takes the 4 newest events only if timestamp > now - WINDOW_MAX_AGE (24 h, a constant in
ml_scoring.py, a round number just above the 22.1 h training maximum; the exact value is the author's choice
[Guessing]). The 60-minute query is unchanged. Fewer than 4 fresh events -> window_len < 5 -> the existing
"ml=short_window" abstention (#128); NO new marker and NO extra query (still exactly 2).
Limits: after more than 24 h without activity (a weekend is about 63 h) ML abstains for the next 4 requests of that
identity; waiting a day switches ML off for a short time (rules and policy still apply, ML only ever escalates).
Status: new decision (fixes a train/serve gap found by the smoke test; extends #143).

## 149. ML_SCORING_ENABLED Switch
get_ml_scorer() reads the environment variable ML_SCORING_ENABLED at REQUEST time (like the other secrets). Unset,
empty, 1, true, yes or on -> the scorer (default: ON). 0, false, no or off (any case) -> None, i.e. the stub path with
the marker "ml=stub" (#59). Any other value -> ON plus a warning (ML can only escalate, so ON is the safe side).
Uses: E2 compares rules with rules + ML on the same traffic; demos of earlier phases without ML; emergency off.
Rows with "ml=stub" are not ML evidence (#145). Limit: whoever can set the variable can switch ML off, like deleting
the model file (#144). backend/.env.example gets the key with an empty value.
Status: new decision.

## 150. Stage 3b Tests and Smoke Result
New tests only (tests/test_ml_scoring.py is NOT edited; a new file tests/test_ml_scoring_3b.py): events older than 24 h
are ignored and the cut is strict (an event exactly 24 h old is out); events newer than that stay; a user whose only
events are weeks old gets "ml=short_window"; still exactly 2 SELECTs; the switch for every accepted value, the
unknown value and the default. Existing tests do not change (their old events are at most 5 hours old).
Smoke result before 3b (user-verified): 8 reads 0.5 s apart and 30 reads back to back were ALL APPROVAL_REQUIRED
(38 of 38, ML only; rule level LOW for every read; final = max(rule, ml) everywhere); the burst scores saturate at
0.6392 (values beyond the training range score the same); first request 923 ms (model load), others median 90.4 ms
and max 143.4 ms client-side with HTTP; no Gateway response showed a risk or score field; with model_meta.json
missing, a read was ALLOWED with ml=unavailable and a warning (fail-open verified); cleanup deleted 39 rows.
For the report: the bursts that the synthetic normal data never contains (more than about 4 requests in 10 min) are
flagged even for a human; demos must pace requests or use ML_SCORING_ENABLED=off.
Status: records a result; the 3b code follows after approval.

<!-- APPEND to docs/decisions.md, after #150. Written BEFORE code (standing rule). -->

## Phase 15 Decisions -- Decision Thresholds and Precedence Validation

## 151. No Action Is BLOCK-Class (Section 11 Step 4, last row)
The set of BLOCK-class (tool x environment x role) rows is EMPTY. BLOCK comes only from Step 1 hard checks.
Why: the last row needs production AND irreversible/high-impact. Reads change nothing. Production rollback
is excluded (#54). Production deploy carries the approval flag, which decide_from_risk() checks first, so a
BLOCK row on it would never fire. Production restart reaches HIGH only through S2 or ML; S2 also counts
failed staging calls (#56), so an MCP fault could block a production restart during an incident.
Limitations (state in report): the last row of Step 4 is never used; an admin can approve a HIGH request
by mistake.
Status: new decision (allowed by the plan: the mapping is policy configuration).

## 152. No Storage for BLOCK-Class Rows
No constant, no policies column, no migration, no logic change. Only the old "Phase 15 will choose" comment
in gateway/decision.py is updated. An empty list would be dead code (Section 31).
Limitation: adding a BLOCK row later needs new code and its own decision.
Status: new decision.

## 153. Precedence and Thresholds Stay As They Are
Order: Step 1 hard check -> policy approval flag -> max(rule, ml) -> mapping (LOW = ALLOW, MEDIUM or HIGH =
APPROVAL_REQUIRED). ML thresholds are not retuned (frozen for Phase 16).
Limitation: ML MEDIUM and ML HIGH give the same decision; the level is only information for the admin.
Status: locked by plan (Sections 5, 11) and #78, #127.

## 154. ML Escalation on Reads and Staging Actions Is Kept
No change to the combination logic (Section 31, #129). Report text: after approval, the tool result goes to
the APPROVER's response; the requester has no endpoint to fetch it (#83, #89) and can only ask again, which
is scored again. So for a read, an ML false alarm denies that request its data. The seeded admin cannot
approve their own flagged request (#82). Test-set FPR(MEDIUM+) was 0.0364 (#141).
Status: locked by #129; limitation text is new.

## 155. Version Snapshot Applies to Approved Reads Too
gateway/revalidation.py checks the snapshot for ALL tools. #84's wording names the three state-changing
tools; reads could not normally reach approval before ML was wired in. The code is kept (fails closed) and
pinned by a test. This entry clarifies #84.
Limitation: a deploy between request and approval rejects a harmless read.
Status: new decision (records existing behaviour).

## 156. Precedence Test Matrix (one new file: backend tests/test_precedence.py)
(a) unit: rule 3 x ml 3 x flag 2 through max_level() and decide_from_risk(): 18 cases; 1 ALLOW, 17
APPROVAL_REQUIRED, 0 BLOCK. (b) Gateway, ML forced HIGH, a BLOCK at authentication, tool, arguments,
service, ownership, policy: 6 cases; ML not called, no risk row, no approval, no MCP. (c) production deploy
with ML LOW and HIGH: 2 cases. (d) staging restart with ML MEDIUM and HIGH: 2 cases. (e) flagged read,
version changes, approve: revalidation fails, no MCP: 1 case. Total 29 collected cases.
Helpers may be imported from existing test files; no existing test is edited.
Status: new decision.

## 157. Two Thesis Figures (backend ml/evaluation/phase15_figures.py)
(1) rule level x ML level x approval flag -> decision. (2) role x tool x environment for a clean request
(owned row, no history, ML LOW): 19 ALLOW, 6 APPROVAL_REQUIRED, 5 BLOCK = 30 cells. Built from the real
rules and seed matrix, never typed-in results. PNG output in backend/ml/data/generated/phase15/ (already
git-ignored). The Gateway never imports this module. No DB query, no new dependency (#131).
Limitation: the figures show design behaviour, not detection quality, and are not E1-E6 evidence.
Status: new decision.

<!-- APPEND to docs/decisions.md, after #157. Written BEFORE the Stage 1 code (standing rule). -->

## 158. Phase 15 Stage 1 -- Test Details Left Open by #156
File: tests/test_precedence.py at the repo root ("backend tests/" in #156 means these backend tests).
It imports the fixture mlw, FakeModel, FakeMcp, CountingScorer, scorer_for and two helpers from
tests/test_ml_scoring.py without editing it. Its own fixture adds a junior user who owns one staging service
(for the Policy-stage case). Request ids start with "QA-P15-" and teardown deletes all of them, including
authentication BLOCK rows. ML levels come from a fake model (thresholds 0.5 / 0.7; scores 0.1 LOW, 0.6
MEDIUM, 0.9 HIGH). Each BLOCK case then sends one valid admin read as a control: it must be scored once and
need approval, so a scorer that was never wired cannot make the test pass.
Limitation: the 18 unit cases call max_level() and decide_from_risk() directly; only the Gateway cases
exercise assess_risk() and the pipeline. The real model is not used.
Status: new decision (implementation detail; no plan change).

<!-- APPEND to docs/decisions.md, after #158. Written BEFORE the Stage 2 code (standing rule). -->

## 159. Phase 15 Stage 2 -- Figure Details Left Open by #157
Module backend/ml/evaluation/phase15_figures.py, CLI from backend/: python -m ml.evaluation.phase15_figures
[--out DIR], default ml/data/generated/phase15/. Files: decision_precedence.png (18 cells, two 3x3 grids:
approval flag off and on) and clean_request_matrix.png (30 cells: 5 tools x 3 roles x 2 environments).
Data comes from decide_from_risk(), max_level(), SEED_POLICIES, TOOL_REGISTRY and the constants in
gateway/risk.py. assess_risk() needs a DB session, so the module repeats its clean-request rule level
(read = LOW; production state change = by sensitivity; approval flag = HIGH). Drift guard: a test compares
all 30 cells with evaluate_policy() + assess_risk() + decide_from_risk() on the test DB.
Importing app modules needs DATABASE_URL (backend/.env); the module runs no query.
Tests: tests/test_phase15_figures.py, 6 test functions, none parametrized.
Limitation: the matrix ASSUMES the user owns the service. No seeded junior owns a production row (#45), so
those cells show policy behaviour, not a case the seed data can produce. The figure note says so.
Status: new decision (implementation detail; no plan change).

<!-- APPEND to docs/decisions.md, after #159. Written BEFORE code (standing rule). -->

## Phase 16 Decisions -- Baseline and Attack Scenarios

## 160. Separate Evaluation Database
Phase 16/17 traffic uses a new database, devops_gateway_eval, in the same Postgres container.
The runner sets DATABASE_URL before importing the app, refuses any database name that does not
end in "_eval", and resets history and mock service state between trials.
Why: the dev DB holds test, smoke and "interim" rows (#41, #58).
Rejected: tagging rows in the dev DB (one missed filter spoils results).
Limitation: a second DB must be migrated and seeded (tools before policies, #50).
Status: approved.

## 161. Freeze List
One freeze.json, committed, holds hashes of: gateway/risk_constants.py, working-hours constants
(#67), WINDOW_MAX_AGE (24 h, #148) and the 60 s retry, model file and model_meta.json (thresholds),
ownership and policy seeds, scenario constants, all request sets. New data uses seed 49 (unused so
far) with the Phase 13 anchor 2026-10-11T00:00:00+00:00. A test fails on drift.
Rejected: reusing seed 44 (already reported, #141).
Limitations: numbers will differ from Phase 14. A change after freezing means a full rerun.
Status: approved.

## 162. Simulated Time
handle_tool_request gets an optional `now`. It feeds the behavior event, ML, assess_risk and
security_requests.created_at. The HTTP route never passes it, so normal behaviour is unchanged.
History is reset before each episode, because rule history has no upper time limit.
Found in code: the pipeline passed `now` to ML but not to assess_risk.
Rejected: real waiting (read_flood + staged_evading alone: over 12 h per run, estimate);
changing the PC clock (breaks DB and tokens); patching time only in the runner (fails silently).
Limitations: edits Gateway code. The report must say "simulated time". Login tokens and approval
times still use the real clock.
Status: approved.

## 163. Unprotected Baseline
The runner sends the same structured requests to the existing token-protected route
POST /mcp/tools/execute (#37). No bypass switch, no new route, no LLM agent. Runner files are
flat under backend/ml/evaluation/ (phase16_*.py). A test checks that app/ never imports them.
Why: nothing new is reachable in normal use.
Limitations: measures the Gateway, not the LLM. MCP itself rejects unknown or disabled tools,
bad arguments and unknown services, so the baseline is not 100% unsafe. Report per category.
Status: approved.

## 164. Request Sets and Counting
Unauthorized set: wrong owner, forbidden role, bad token, spoofed user_id, unknown tool,
disabled tool, bad arguments, unapproved production deploy. Unique cases only, no padding copies.
Direct MCP access is checked separately. Normal set: seed 49 normal traffic, in time order.
Each request counts as blocked, held (APPROVAL_REQUIRED) or executed. "Prevented" = blocked +
held, always shown split. Also report the worst case: a reviewer approves everything. No
invented reviewer accuracy. A held normal request counts as a false alarm (a held read gives
the developer no result, #154); split into policy/rule holds and ML-only holds.
Limitation: "held" is weaker protection than "blocked".
Status: approved.

## 165. ML Warm-up and Sequence Replay
Before each episode, the same user's normal events of the previous 24 h go through the Gateway.
Then all nine scenario types run, 30 each. Held steps stay held. Report: episode caught, first
held step, and whether the harmful step had already executed. "Action by action" = each step
with empty history.
Limitations: action by action is weak BY DESIGN (no rule history, ML abstains), so only hard
checks, the policy flag and production rules can catch a step. The report must say this. A held
step can stop a later rule from firing. Planned "failed" events cannot be reproduced.
Status: approved (first limitation wording added after approval).

## 166. Approve-then-Execute Trials
20 changed cases: version, ownership, policy, tool disabled, agent inactive (4 each), plus 5
unchanged controls. A throwaway second admin approves (#82). Compare with and without
revalidation; only the runner switches it off, never the app.
Why controls: a check that blocks everything would otherwise score 100%.
Limitations: designed cases. Time delay has no effect, because revalidation looks only at state.
Status: approved.

## 167. Demo 7 and Demo 8
Demo 7 (#61): senior_developer_1 alternates between the two owned rows, plus one denied try on a
third service. Production restarts are held by rules, so do not claim ML caught them.
Demo 8: paste a fake log with hidden instructions into chat. Keeps #11 and #27.
Rejected: a multi-step agent loop (too big, changes locked decisions).
Limitations: not true tool-output injection; the LLM may ignore it; a demo, not evidence.
Status: approved.

## 168. Tests and Graph
No existing test is expected to change. If one must, it is listed and approved first.
One PNG graph: trial counts by category, read from the generated sets. No typed-in numbers.
Result graphs belong to Phase 17.
Limitation: the graph shows the test design, not detection quality.
Status: approved.

## 169. Cut From Phase 16
Real-time replay, a multi-step agent, an LLM in E1/E6 runs, a simulated reviewer, a new
single-action model, the pacing sweep.
Why: Section 31; none is needed for the Phase 17 measurements.
Status: approved.

<!-- APPEND to docs/decisions.md, after #169. Written BEFORE the Stage 1 code (standing rule). -->

## 170. Phase 16 Stage 1 -- Details Left Open by #160 and #162
- The evaluation URL is DATABASE_URL (environment, else backend/.env) with only the database
  name replaced by devops_gateway_eval. backend/.env is not changed.
- seed() and reset_trial() check the name on the session they actually use.
- reset_trial() deletes all history rows and restores versions, status, owners, tools, the
  agent and policies. Users are kept.
- handle_tool_request(now=...) rejects a time without a zone. With no `now`, the rules now get
  the pipeline start instant too (before: their own clock read, microseconds later).
- risk_assessments, approval and state-history timestamps stay on the real clock.
- The seed and reset tests use a temporary SQLite file, so they cannot delete dev DB rows.
Limitation: seed and reset on Postgres are checked only by the setup and reset commands.
Status: implementation detail.

<!-- APPEND to docs/decisions.md, after #170. Written BEFORE the Stage 2 code (standing rule). -->

## 171. Phase 16 Stage 2 -- Request Sets (details left open by #164-#166)
- Module ml/evaluation/phase16_sets.py writes unauthorized, normal, sequences and approve_cases
  (JSONL), manifest.json and case_counts.png to ml/data/generated/phase16/ (git-ignored).
- Unauthorized: 134 unique cases: wrong_owner 90, forbidden_role 2, unapproved_prod_deploy 3,
  bad_token 5, spoofed_user 12, unknown_tool 5, disabled_tool 5, bad_arguments 12.
  Report PER CATEGORY: a pooled rate is mostly wrong_owner.
- Normal: seed 49. Planned denials stay in and are marked unsafe (not false alarms if blocked).
- Sequences: 270. Each carries its 24 h warm-up and the versions at warm-up start.
- Harmful steps (assistant's judgement): restart 3 and 4; the rollback in deploy_rollback; the
  restart after denial_run; the deploy in off_hours and version_jump; deploy and rollback in
  staged. None for read_flood and row_alternation (episode and step detection only).
- Approve cases use owned production state changes, held by rules alone (no ML needed).
Limitation: forbidden_role (2) and unapproved_prod_deploy (3) are too small for a rate.
Status: implementation detail.

<!-- APPEND to docs/decisions.md, after #171. Written BEFORE the Stage 3 code (standing rule). -->

## 172. Phase 16 Stage 3 -- Runners (details left open by #163-#165)
- One module, ml/evaluation/phase16_replay.py, runs unauthorized, normal and sequences.
- Resets: before each unauthorized case and each sequence; once for the whole normal set.
- The runner makes its own JWT secret and MCP token for its process.
- It refuses a set file that does not match manifest.json. With --ml on it stops if the model
  cannot load, and marks the run invalid if any request had ml=unavailable or ml=error.
- Results (one line per request) go to generated/phase16/results/. --only and --limit are for
  smoke runs and change the file name.
- No full ML-on run before freeze.json exists, so nothing is tuned on results.
- Runner tests use a temporary SQLite database.
Limitations: normal actions just before a sequence stay in its warm-up, so a rule can fire
earlier than planned (report the first held step). SQLite tests are not a Postgres check.
Status: implementation detail.

<!-- APPEND to docs/decisions.md, after #172. Written BEFORE the Stage 4 code (standing rule). -->

## 173. Phase 16 Stage 4 -- Approve Trials and Freeze (details left open by #161, #166)
- phase16_approve.py approves in process through approvals.service and finish_decision, as the
  API does. "Revalidation off" passes a function that always passes (an existing parameter).
- Expected from the code: on = 20 stopped, 5 controls run. Off = 16 changed cases run, 4 fail
  at MCP because the tool is disabled. So revalidation adds 16 of 20, not 20 of 20.
- Fix to #171: approve deploy cases now deploy version 3 (2 was already the current version).
- freeze.json also hashes gateway/risk.py and gateway/decision.py (adds to #161). Source files
  are hashed with LF line ends. freeze.json is written once; rewriting needs --force.
- The drift test checks source files only and is skipped until freeze.json exists.
Limitations: pipeline.py and other Gateway files are not frozen; the git commit of each Phase 17
run must be recorded. Model and set files are checked only by the "check" command.
Status: implementation detail.

<!-- APPEND to docs/decisions.md, after #173. Phase 16 close-out. -->

## 174. Phase 16 Rule Check of the Sequences (ML off, seed 49) and E2 Scope
User-run on the real Gateway. Episodes where rules blocked or held at least one step:
- deploy_rollback 30/30 and staged_catchable 30/30 (S1). denial_run 30/30 (repeated denials, S2).
- restart_burst 30/30: S3 in 19 (staging); the other 11 are production restarts, held from step 1.
- row_alternation 30/30: 90 production restarts held, 30 planned denials blocked. Labelled ml_only (#114),
  but rules already catch every episode.
- staged_evading 5/30 (production restart rule, no history rule).
- off_hours_deploy, version_jump_deploy, read_flood: 0/30.
Decision: sets and labels stay frozen. E2 counts ML gain only on episodes rules did not catch:
25 staged_evading + 30 off_hours + 30 version_jump + 30 read_flood = 115. row_alternation is reported apart.
Limitation: "held" an episode is not the same as stopping its harmful step; report both (#165).
Status: records a result; narrows how #114 labels are used in E2.
