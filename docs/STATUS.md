# Security Gateway FYP -- Project Status

## Current Phase
Current Phase: Phase 16 COMPLETE -- Baseline and attack scenarios. Built: evaluation database, simulated time,
request sets, replay/baseline/approval runners and freeze.json. No migration; 11 tables; Alembic head
e7c1a4b9d2f6. Phase 16 results are SMOKE runs; the E1-E6 evaluation is Phase 17.
Next: Phase 17 (security, ML, state-enforcement and performance evaluation).
Decisions #1-#174 locked.

## Completed
- Phase 1 -- Project setup and repository structure
- Phase 2 -- PostgreSQL schema, SQLAlchemy models, Alembic migrations
- Phase 3 -- Stateful Mock DevOps Environment
- Phase 4 -- MCP Server and Five DevOps Tools
- Phase 5 -- Skeleton End-to-End Path (Single Tool, ALLOW/BLOCK Only, No ML)
- Phase 6 -- LangChain DevOps Agent + LLM Integration
- Phase 7 -- Full Security Gateway and Request IDs
  - Stage 1 -- DB layer (migration a8d41c7e5b92, ExecutionStatus, AG001 seed)
  - Stage 2 -- MCP seam (/mcp/tools/execute, McpClient, token auth)
  - Stage 3 -- Gateway pipeline (gateway/{identity,validation,policy,audit,pipeline}.py,
    thin api/gateway.py, audit rows, conftest/test updates)
- Phase 8 -- Authentication, Identity, Policy, Ownership, Environment
  - Stage 1 -- gateway/auth.py (argon2 + PyJWT), POST /api/auth/login, seed password
    upgrade, policies seeded (25 rows, #46/#50), no migration
  - Stage 2 -- bearer-token identity at chat and the Gateway (identity.py rewritten,
    api/deps.py, token forwarded by the agent); auth failures are audited BLOCKs
    (#44, #45, #51)
  - Stage 3 -- gateway/ownership.py, gateway/policy.py (placeholder removed), pipeline
    order, matrix + ownership tests (#52)
- Phase 9 -- Rule-Based Risk Engine
  - Step 0 -- decisions #53-#61 (levels, window key, history source, denials, write order,
    ML stub, response contract, E2/Demo 7 wording)
  - Stage 1 -- gateway/risk.py + risk_constants.py: pure, read-only `assess_risk()`; #62
  - Stage 2 -- pipeline wiring: Verdict.risk, audit writes security_requests + risk_assessments
    in ONE commit before MCP; tests/qa_cleanup.py; #63
  - Stage 3 -- close-out: real-Gemini smoke verified by DB query; this file
- Phase 10 -- Behavior-Event Logging and Synthetic Generation
  - Step 0 -- decisions #64-#75 (scope, source marker, per-action record, off-hours, version
    delta, which requests are logged, live write, generator path, identities, spacing,
    timestamps/volume, migration)
  - Stage 1 -- migration d5b2f8a1c7e3 (source, request_id FK, 'failed'); app/database/behavior.py
    (is_off_hours + add_behavior_event); ml/data/generator.py; #76
  - Stage 2 -- gateway/behavior_log.py live hook (fail-open, own commit), pipeline wiring,
    qa_cleanup.delete_requests() deletes live events; #77
  - Stage 3 -- close-out: generator run on the dev DB + real-Gemini smoke verified by DB query;
    this file
- Phase 11 -- Human Approval Workflow, TOCTOU Revalidation, Decision Mapping
  - Step 0 -- decisions #78-#87 (approved with 5 changes: self-approval limitation text, grep of
    approved_at before the rename, no-approval-loop rule + tests, pending-row note, test list
    re-verified against the real code)
  - Stage 1 -- migration e7c1a4b9d2f6, gateway/decision.py, policy.evaluate_policy(),
    gateway/revalidation.py, approvals/service.py, resolve_pending_event(), #86 fix in risk.py;
    #88; commit `2c30142`
  - Stage 2 -- wiring: pipeline + audit enforce the decision, api/approvals.py,
    approvals/execution.py, check_policy removed; 16 existing tests + 1 of Stage 1 edited, 26 new
    tests; #89; commit `d936b95`
  - Stage 3 -- close-out: smoke (real uvicorn; direct AND real-Gemini chat mode) verified by DB
    query; this file
- Phase 12 -- Security Dashboard v1
  - Step 0 -- decisions #90-#100 (v1 scope, admin-only reads, event fields, endpoint shapes, token in
    memory, CORS, manual refresh, approve/reject reuse, frontend structure, optional charts)
  - Stage 1 -- backend: GET /api/security/events, GET /api/mock/services, CORS, 48 tests; #101;
    commits `d19cbf8` (decisions) and `4e96b8d` (code)
  - Stage 2 -- frontend core: login, three panels, approve/reject, one CSS file; #102-#104;
    commits `ce3ebc6`, `872a6d9`, `82076aa`
  - Extras requested by the user: hero landing view (#105, `2ca0f63`, `3034415`), restyle like the
    user's reference (#106, `4e3eac2`, `51e1834`), visible Log out button (#107, `f5835d9`),
    chat screen for the DevOps agent (#108-#110, `cf96973` decisions, `a0c158e` code)
  - Stage 3 (optional charts, #100) -- NOT built
  - Close-out -- smoke (real uvicorn + real browser) passed; this file
- Phase 13 -- Dataset Finalization and ML Feature Engineering
  - Step 0 -- decisions #111-#118 (labels in side files, feature function, datasets and volume,
    scenario types, pending/blocked rows, no index, #68 gate support, data separation); #119-#121
    (layout, feature definitions, scenario parameters) approved before the code
  - Stage 1 -- ml/features/window_features.py, ml/data/{scenario_constants,scenarios,dataset_builder}.py,
    49 tests; #122; commits `8d90df7` (decision #122), `34812c5` (code), `bf42bff` (one test fixed:
    a BLOCKED deploy carries no versions)
  - Stage 2 -- ml/data/train_export.py (read only), 9 tests; #123; commits `7b91295` (decision),
    `af880bd` (code)
  - Close-out -- smoke (CLI + DB, user-verified) passed; this file

- Phase 14 -- Isolation Forest Training, Calibration, Evaluation and Gateway Wiring
  - Step 0 -- decisions #124-#131 (the #68 gate, model file and dependency, training settings,
    calibration and FPR ceiling with a seed-44 test set, short windows, wiring with a go/no-go, evaluation
    metrics and four PNG graphs, matplotlib); commit `f8b0c8a`
  - Stage 1 -- ml/training/{isolation_forest,train_model,gate_68}.py, 35 tests; #132 (corrects the row count in
    #124: 30 jump rows, not 90); #133 records the gate result (FAIL, version columns dropped); commits
    `c9adebe` (docs #132), `fddd8a3` (code), `85c74f1` (docs #133)
  - Stage 2 -- ml/evaluation/{phase14_report,plots}.py, matplotlib==3.11.2, 13 tests; #134; commits
    `5bb81c5` (docs), `331034d` (code). Result on seed 44: accuracy 0.6305 (target NOT met)
  - Accuracy improvement study -- decisions #135-#137 (pre-registered protocol, seed-45 validation set,
    variants V0-V4, conditional plan C), commit `de1866e`; Stage 2b-1 improvement_study.py + 16 tests (#138);
    commits `dedd583` (docs), `dcdbd81` (code); result #139 (V4 selected on seed 45: 0.8845), commit `aa96632`;
    Stage 2b-2 train_model --preset v4 + 10 tests (#140), commits `2df758a` (docs), `9f3c262` (code);
    final seed-44 run once: accuracy 0.8689, recorded as #141, commit `cdef166`
  - Stage 3 -- app/gateway/ml_scoring.py, assess_risk(ml=...), pipeline/route wiring, conftest fixture,
    29 tests (#142-#147); commits `8c2462c` (docs #142-#146), `f664cdd` (docs #147), `4d40810` (code)
  - Stage 3b -- found by the smoke test: 24-hour window age limit (#148) and ML_SCORING_ENABLED (#149),
    18 tests (#150); commits `b06819c` (docs #148-#150), `9292191` (code)
  - Close-out -- smoke (real uvicorn, real model, DB query; user-verified) passed twice (before and after 3b);
    STATUS.md updated in `01811ef`; the hashes in this block were completed from the user's `git log`.

- Phase 15 -- Decision Thresholds and Precedence Validation
  - Step 0 -- decisions #151-#157 (no BLOCK-class rows, no storage, precedence and thresholds kept, ML
    escalation kept, version snapshot on reads, test matrix, two figures); commit `b9c56a9`
  - Stage 1 -- tests/test_precedence.py (29 tests), comment fix in gateway/decision.py; #158; commits
    `cc21799` (docs), `022e5db` (code)
  - Stage 2 -- ml/evaluation/phase15_figures.py, tests/test_phase15_figures.py (6 tests); #159; commits
    `e05a73b` (docs), `c3827f9` (code)
  - Close-out -- smoke (real uvicorn, real model) run by the user, verdict PASS; this file

- Phase 16 -- Baseline and Attack Scenarios
  - Step 0 -- decisions #160-#169; commit `aa3a441`
  - Stage 1 -- simulated time, ml/evaluation/phase16_db.py, 19 tests; #170; commits `2a66355` (docs), `c9448f9` (code)
  - Stage 2 -- phase16_sets.py and the case count graph, 10 tests; #171; commits `2fc38b6` (docs), `648aed1` (code)
  - Stage 3 -- phase16_replay.py (Gateway and baseline), 7 tests; #172; commits `68a39f9` (docs), `37c0146` (code)
  - Stage 4 -- phase16_approve.py, phase16_freeze.py, freeze.json, 7 tests; #173; commits `f3f63e2` (docs),
    `2661f05` (code)
  - Close-out -- smoke runs by the user, all stages PASS (Stage 4 with the notes in #174); this file

## Current Repo State
- Last verified commit: `2661f05` (Phase 16 Stage 4). The only Gateway behaviour change in Phase 16 is the optional
  `now` of handle_tool_request (#162, #170); the HTTP route never passes it.
"Docs-only commits (no backend/ changes) do not require a hash update here --
this field tracks the last code-verified commit, not literal HEAD."

- Planning version: Revision 6
- Phase 1 through Phase 16 are complete.
- Full suite (user-run): 724 passed, 1 skipped (182 s) before freeze.json was written; then
  tests/test_phase16_freeze.py 5 passed (the skipped test included). Expected 725 = 682 + 19 + 10 + 7 + 7.
  The full suite has NOT been re-run since freeze.json.
- Earlier: 682/682 passing after Phase 15 Stage 2 (user-verified, 181 s) = 647 + 29
  (tests/test_precedence.py) + 6 (tests/test_phase15_figures.py).
- Database: 11 tables. Migration e7c1a4b9d2f6 is the head (Phase 11: approval_requests renames
  approved_at -> decided_at, adds UNIQUE(request_id), state_snapshot JSON NOT NULL and
  revalidation Text NULL -- #81). Before it: d5b2f8a1c7e3 (Phase 10, #65, #66, #75), a8d41c7e5b92
  (audit columns, #32, #39). Phases 8 and 9 added no migration; Phase 11 Stage 2 added none.
- Full suite: 647/647 passing after Phase 14 Stage 3b (user-verified, 162 s) = 526 + 121 Phase 14 tests:
  tests/test_ml_training.py 35, test_ml_evaluation.py 13, test_ml_study.py 16, test_ml_final_model.py 10,
  test_ml_scoring.py 29, test_ml_scoring_3b.py 18. Before that: 526/526 after Phase 13 Stage 2 (user-verified, 149 s): 468 + 49 (Phase 13
  Stage 1: tests/test_ml_features.py 15, test_ml_scenarios.py 17, test_ml_dataset_builder.py 17) + 9
  (Stage 2: tests/test_ml_train_export.py). Before that: 468/468 after Phase 12 Stage 1 (user-verified): 420 (Phase 1-11) + 48 new in
  tests/test_dashboard_api.py. No backend change after that commit. (Phase 11 detail: 327 (Phase 1-10) + 68 (Stage 1,
  tests/test_approval_logic.py) + 25 net (Stage 2: 26 new in tests/test_approval_flow.py + 1 new
  in test_gateway_risk_wiring.py, minus 1 removed Stage 1 test and 1 removed parametrize case).)
- No migration in Phases 12, 13, 14 or 15; the head is still e7c1a4b9d2f6 and there are still 11 tables.
- `docs/decisions.md` has 174 entries (#1-#174; #160-#174 Phase 16; #90-#110 Phase 12, #111-#123 Phase 13, #124-#150 Phase 14,
  #151-#159 Phase 15).
- `npm run lint` (no errors) and `npm run build` (Next.js 16.3.6 Turbopack: compiled, TypeScript
  finished, static routes `/` and `/_not-found`) PASSED (user-verified, output pasted after `f5835d9`
  and again with the chat screen applied, before commit `a0c158e`).
  The dashboard was also run with `npm run dev` at http://localhost:3000 and checked by hand.
- Real `GOOGLE_API_KEY`, `MCP_INTERNAL_TOKEN`, `JWT_SECRET` and `SEED_USER_PASSWORD` live in
  git-ignored `backend/.env` (Gemini free tier #16; MCP token #37/#40; JWT #42; seed #43).
- Phase 8 smoke (real Gemini, real uvicorn): login, chat allow, Policy BLOCK, Ownership
  BLOCK, approval-bound BLOCK (user-verified).
- Phase 9 smoke (real Gemini, real uvicorn): staging restart LOW, production restart MEDIUM +
  interim marker (ALLOW), production deploy BLOCK with no risk row (user-verified).
- Phase 10 smoke (user-verified, real Gemini + real uvicorn, checked by DB query): generator on
  the dev DB (`--seed 42 --anchor 2026-10-11T00:00:00+00:00 --days 30`) inserted 1844 synthetic
  rows, re-run purged and re-inserted the same count, all invariant checks 0, minimum gap between
  non-read events above the 10-minute window. Live: 7 events for 7 loggable requests (owned
  staging read, restart, deploy 1->2, rollback 2->1 = allowed; Ownership BLOCK, Policy BLOCK,
  approval-bound production-deploy BLOCK = blocked); versions only on deploy/rollback and equal to
  service_state_history; the no-token Gateway call was audited but NOT logged; loggable requests =
  live events; synthetic total unchanged; the stored off_hours_flag agreed with an independent
  SQL re-computation of the UTC+5 rule (all smoke rows were off-hours: the in-hours live branch
  is covered by unit tests and the synthetic rows only).

- Phase 11 smoke (user-verified, real uvicorn, checked by DB query via the UNTRACKED
  `phase11_smoke/{smoke.py,run_sql.py,report.sql}`, a Python driver, not PowerShell): `--mode direct`
  37/37 checks and `--mode chat` (real Gemini picked the right tool every time) 37/37. Covered:
  owned staging restart still ALLOW; production deploy -> APPROVAL_REQUIRED with nothing run,
  pending approval + snapshot + HIGH risk row + one `pending` event; admin listing with risk
  (senior 403, no token 401); admin approve -> revalidation `passed` -> MCP -> version 1->2 /
  2->3 with known_good = old current (#9), decision stays APPROVAL_REQUIRED + executed, the same
  event row resolved to `allowed` with versions, second approve 409; production restart rejected
  (revalidation NULL, no restart row, event `blocked`, approve-after-reject 409); TOCTOU (version
  bumped in the DB between request and approval) -> `revalidation_failed` naming the field, no MCP
  call, event `blocked`; admin self-approval 403, self-reject OK. report.sql tables agreed.

- Phase 14 smoke (user-verified, real uvicorn + real V4 model, risk evidence read by DB query through the
  UNTRACKED driver `D:\FYP\phase14_smoke.py`, outside the repo): identity junior_developer_1, reads only (rule
  risk LOW), so every escalation is caused by ML alone. Run 1 (before Stage 3b): all 38 reads (8 spaced 0.5 s +
  30 back to back) became APPROVAL_REQUIRED, even the FIRST read after weeks of idleness (score 0.6923, window of
  events dated 2026-10-11 .. 2026-11-07) -> found the stale-window gap, fixed in #148. Fail-open check: with
  model_meta.json renamed, a read was ALLOWED with ml=unavailable and a warning (the file was restored later).
  Run 2 (after Stage 3b): requests 1-4 ALLOW with ml=short_window; 5-8 scored (0.5869, 0.6064, 0.6199, 0.6392,
  MEDIUM/MEDIUM/HIGH/HIGH); the 30-read burst: 30 of 30 APPROVAL_REQUIRED, score saturated at 0.6392; first
  request 930 ms (model load), others median 76.6 ms, max 129.7 ms client-side with HTTP; no Gateway response
  showed a risk field or score; the server log showed exactly 4 /mcp/tools/execute calls (the 4 ALLOWs);
  cleanup removed 38 rows. The script found no inconsistency (final = max(rule, ml) everywhere).

## Phase 16 Summary (complete)
- Evaluation DB `devops_gateway_eval` (#160): `python -m ml.evaluation.phase16_db setup|reset`. Refuses names not
  ending in "_eval". Dev behavior_events stayed 1894 before and after the smoke runs.
- Simulated time (#162, #170): rules, ML, event and audit created_at use the given instant. The report MUST say
  "simulated time". Login tokens and approval times use the real clock.
- Sets (#164, #171), `python -m ml.evaluation.phase16_sets`, seed 49, in ml/data/generated/phase16/ (git-ignored):
  unauthorized 134 (wrong_owner 90, forbidden_role 2, unapproved_prod_deploy 3, bad_token 5, spoofed_user 12,
  unknown_tool 5, disabled_tool 5, bad_arguments 12), normal 1775, sequences 270, approve cases 25, and
  case_counts.png (user passed it).
- Runners (#163, #172, #173): phase16_replay (--set unauthorized|normal|sequences, --arm gateway|baseline,
  --ml on|off, --mode window|single), phase16_approve (--revalidation on|off).
- Freeze (#161, #173): backend/ml/evaluation/freeze.json, 13 files; model sha256
  0de46c46051f65883aa14aab5de5ef8d26ffd799ae2b2ce7e4546f36b343683a. Backup copy of backend/ml/models at
  D:\FYP\model_backup (same joblib hash). `python -m ml.evaluation.phase16_freeze check` before every E-run.
- Smoke results (user-run, NOT final evaluation figures):
  - Unauthorized, Gateway (ML off): 131 blocked, 3 held, 0 executed. Baseline: 112 executed, 22 rejected by MCP
    itself (bad arguments, unknown tool, disabled tool).
  - Approve trials: revalidation on = 20 stopped, 5 controls executed. Off = 16 changed cases executed, 4 failed
    at MCP (disabled tool), 5 controls executed. So revalidation adds 16 of 20.
  - Sequences, ML off (5727 requests incl. warm-up, 316 s): rule check in #174.
  - ML on: only 3 staged_evading sequences (6 executed, 9 held; 59 result lines with ml=model).
- NOT yet run: the normal set through the Gateway (never sent), any full ML-on run, action-by-action
  (--mode single) on the real sets, and any latency measurement.
- Limitations (state in the final report): the unauthorized cases test rules we wrote, so full stopping is
  expected; wrong_owner is 90 of 134, so report per category; forbidden_role (2) and unapproved_prod_deploy (3)
  are too small for a rate; the baseline has no LLM agent; approve cases are designed cases and time delay has no
  effect on them; action-by-action is weak by design (#165); warm-up keeps normal actions (#172); freeze.json does
  not cover pipeline.py or other Gateway files (#173), so record the git commit of every run.

## INTERIM STATE (Phase 9 -> Phase 11) -- CLOSED in Phase 11; read before trusting OLD rows
Risk is now ENFORCED (#78): LOW -> ALLOW, MEDIUM/HIGH or a policy approval flag -> APPROVAL_REQUIRED.
Senior/admin production restart and rollback are no longer ALLOW; production deploy is no longer a
fail-closed BLOCK (#48 is retired). What still matters for evaluation data:
- Rows written in Phase 9-10 with the marker "interim: not enforced" (decision=ALLOW although final
  risk was MEDIUM/HIGH) are NOT valid for E5 or Approval Routing Accuracy: exclude them or regenerate
  (#58). New rows never carry the marker.
- Phase 9-10 results for production state changes are superseded; do not read them as final.
- Live behavior_events written before Phase 11 for approval-bound deploys are `blocked` (#69);
  they are not training data. Since Phase 11 such a request logs `pending` and is resolved later (#85).
- ml_risk_level was a fixed LOW stub ("ml=stub", #59) until Phase 14 Stage 3. Now (#145) the reasons carry one of
  "ml=model" (scored; the ONLY valid ML evidence for E2), "ml=short_window", "ml=unavailable", "ml=error", or
  "ml=stub" (old rows, tests, or ML_SCORING_ENABLED=off). Rows without "ml=model" are not ML evidence.

## Phase 15 Summary (complete)
- BLOCK-class set is EMPTY (#151, #152). Reasons: reads change nothing; production rollback is excluded (#54);
  production deploy carries the approval flag, which decide_from_risk() checks first; production restart reaches
  HIGH only through S2 or ML, and S2 also counts failed staging calls. No constant, column or migration.
- Precedence (#153): hard check -> policy approval flag -> max(rule, ml) -> LOW = ALLOW, MEDIUM/HIGH =
  APPROVAL_REQUIRED. ML thresholds unchanged.
- Tests (#156, #158): 18 unit cases (rule x ML x flag: 1 ALLOW, 17 APPROVAL_REQUIRED, 0 BLOCK); through the
  Gateway: 6 hard-check BLOCKs that ML HIGH cannot change (never scored), 2 production deploy, 2 ML-only staging
  restart, 1 re-block of an approved read. The Gateway cases use a FAKE model.
- Figures (#157, #159): `python -m ml.evaluation.phase15_figures` (from backend/) writes
  decision_precedence.png and clean_request_matrix.png to backend/ml/data/generated/phase15/ (git-ignored, copy
  them for the thesis). The user checked both by eye; the assistant has not seen them.
- Smoke (user-run, real uvicorn and model, 15 requests, notification-service, checked through
  GET /api/security/events; user verdict PASS):
  - senior_developer_1: production read ALLOW; production deploy, restart and rollback APPROVAL_REQUIRED.
  - junior_developer_1: reads 1-4 ALLOW (ml=short_window); reads 5-8 APPROVAL_REQUIRED by ML alone (rule LOW;
    scores 0.5869, 0.6064, 0.6199, 0.6392).
  - Ownership, Policy and Authentication failures BLOCK with no risk row.
  - 7 pending approvals rejected; mock service state unchanged.
  - NOT covered: all four senior requests were ml=short_window, so the REAL model never scored a production
    action (rule + ML together is tested only with the fake model). The server window output (model files, MCP
    call count) was not pasted.
  - The dev DB keeps these rows (request ids P15S143110-*).
- Known limitations (state in the final report):
  - The last row of Section 11 Step 4 (HIGH -> BLOCK) is never used; an admin can approve a HIGH request by
    mistake (#151). ML MEDIUM and ML HIGH give the same decision (#153).
  - After approval, the tool result goes to the APPROVER's response; the requester cannot fetch it and can only
    ask again, which is scored again. So an ML false alarm on a read denies that request its data. The seeded
    admin cannot approve their own flagged request (#154, #82).
  - A deploy between request and approval rejects an approved read (#155).
  - The clean-request figure ASSUMES ownership: no seeded junior owns a production row (#159). Both figures show
    design behaviour, not detection quality, and are not E1-E6 evidence.

## Phase 14 Summary (complete)
Offline part (files under backend/ml/, nothing written to the DB) and one Gateway wiring (Stage 3). No migration.
- #68 gate (#124, #132, #133): the version columns were tested on the 30 version_jump_deploy rows (seed 43,
  p99 per model): with columns 6/30 = 0.20, without 3/30 = 0.10; rule was >= 0.80 and +0.30 -> FAIL. The model is
  trained WITHOUT version_change_delta and version_delta_max_w5 (17 features). version_jump_deploy is NOT
  reliably detected (5/30 episodes in the final run). The "90 rows" in #124 was wrong (corrected in #132).
- Model code (#125, #126, #138, #140): ml/training/isolation_forest.py (library: fit, calibrate, score_to_level,
  save/load with sha256 and sklearn-version checks, matrix_for_model with optional log1p), train_model.py
  (--version-columns yes|no is required; --preset baseline|v4), gate_68.py. Anomaly score = -score_samples.
  Thresholds = p98 (MEDIUM) and p99.5 (HIGH) of seed-43 held-out normal scores; labels never used for training.
- Final model = V4 (#136, #139, #140): log1p on requests_10m, requests_60m, state_changes_60m, restarts_10m,
  mean_gap_seconds_w5; 300 trees; max_samples = number of training rows (7294 = seed-42 DB rows + the normal files
  of seeds 46, 47, 48, window_len == 5); thresholds MEDIUM 0.563462, HIGH 0.612322. File: 37,853,613 bytes
  (36.1 MiB), load 0.23 s, ONE-row scoring median 21.7 ms, p95 31.9 ms (offline, without features or DB).
  Files backend/ml/models/{isolation_forest.joblib,model_meta.json} are git-ignored; model_meta.json records
  settings and the sha256 of the model and of every training CSV.
- Data roles (#127, #135): seed 42 = training (DB export); seed 43 = thresholds; seed 45 = validation for the
  variant choice; seeds 46-48 = extra normal training files (V4); seed 44 = the final test, run ONCE.
- Improvement study on seed 45 (#139), ML-relevant accuracy: V0 0.6411, V1 (log1p) 0.6627, V2 (all rows, 300
  trees) 0.7200, V3 (A+B) 0.7420, V4 (A+B+more normal data) 0.8845; only V4 passes; FPR 0.0275. Selected by the
  pre-registered rule. Plan C (burst features, #137) was NOT needed and is NOT built.
- FINAL RESULT on seed 44 (#141), ML-relevant view (1410 positives = ml_only + staged, 1786 normal): TP 1056,
  FP 65, TN 1721, FN 354; accuracy 0.8689 (target > 0.75 MET), precision 0.9420, recall 0.7489, F1 0.8345,
  FPR(MEDIUM+) 0.0364 (54 MEDIUM + 11 HIGH), FPR(HIGH) 0.0062. All rows (adds rule_catchable): accuracy 0.8584.
  Baseline V0 (Stage 2): accuracy 0.6305, recall 0.1957, F1 0.3185, FPR 0.0263 (read_flood 0/900).
  Episodes caught (rows flagged): read_flood 30/30 (775/900), row_alternation 30/30, staged_evading 30/30
  (71/150), staged_catchable 30/30 (71/150), denial_run 30/30, restart_burst 30/30, deploy_rollback 26/30,
  off_hours_deploy 14/30, version_jump_deploy 5/30.
  Files for the thesis (git-ignored, copy them): backend/ml/data/generated/seed44/figures/ (metrics.json + 4 PNG:
  confusion matrix, metrics comparison, score distribution, scenario detection) = V4; seed44/figures_v0_baseline/
  = V0; seed45/study/variants.json = the study. The user checked the PNGs by eye; the assistant has not seen them.
- Gateway wiring (#129, #142-#149): app/gateway/ml_scoring.py (MlScorer, MlAssessment, get_ml_scorer).
  assess_risk(..., ml=None): None = old stub, so direct callers are unchanged. pipeline.evaluate(db, req, *,
  ml_scorer=None, now=None) scores AFTER every Step 1 stage passed (a BLOCK is never scored) and passes the pipeline
  start instant; handle_tool_request(db, mcp_client, req, ml_scorer=None); the route injects get_ml_scorer.
  final = max(rule, ml) and decide_from_risk() are unchanged: ML MEDIUM/HIGH -> APPROVAL_REQUIRED, reads included.
  Live window per identity (#55, #143): source='live' events only, the 4 newest events NOT older than 24 h (#148)
  plus all events of the last 60 minutes (exactly 2 SELECTs), the current request counted as outcome `pending`;
  window_len < 5 -> LOW + "ml=short_window". Reasons: ["ml_anomaly:medium"|"ml_anomaly:high"], "ml=model",
  "ml_score=0.xxxx" (admin-only; no ML field in any Gateway response, #60, #79, #145). Fail-open for ML only (#144):
  missing or damaged model -> LOW + "ml=unavailable" (load retried at most every 60 s), scoring error -> LOW +
  "ml=error"; hard checks, policy and rules are untouched. ML_SCORING_ENABLED (#149, read per request; off values
  0/false/no/off give the stub, any other value keeps ML on). tests/conftest.py has an autouse override that
  keeps the stub in HTTP tests; tests that want ML override get_ml_scorer.
- Reproduce (from backend/, venv active; the DB must hold the Phase 10 synthetic rows): `python -m
  ml.data.dataset_builder --seed 43 --anchor 2026-10-11T00:00:00+00:00 --days 30` and the same for seeds 44-48 with
  `--out ml/data/generated/seedN`; `python -m ml.data.train_export`; `python -m ml.training.train_model
  --version-columns no --preset v4`; `python -m ml.evaluation.phase14_report` (seed 44); `python -m
  ml.evaluation.improvement_study` (seed 45). The report refuses to run on the calibration, training or extra files.
- Known limitations (state in the final report):
  - Synthetic data written by us with the same feature schema (Section 23): every number is optimistic. The normal
    data contains NO bursts (at most about 4 requests in 10 minutes) and no gaps longer than about 22 hours.
  - FPR(MEDIUM+) 0.0364 on seed 44 is above the 0.03 ceiling used for the variant choice and the 0.02 design target
    (0.0275 on seed 45): thresholds rest on 1878 rows. About 1 in 27 normal requests would need an approval.
  - ANY burst above about 4 requests in 10 minutes is flagged, even by a human; scores saturate (values beyond the
    training range all score 0.6392 in the smoke test), so a flood is detected but not ranked. Approval fatigue:
    one user produced 34 pending approvals in about a minute. The pacing boundary is NOT measured (Phase 16 idea).
  - version_jump_deploy (5/30) and off_hours_deploy (14/30) are weak; row-level recall on staged episodes is about
    0.47-0.49 (the episode metric is lenient); denial_run and row_alternation contain easy denial signals (#114);
    rule_catchable is by construction (#114).
  - ML abstains for windows shorter than 5 (#128) and after more than 24 h of inactivity until 4 fresh events
    exist (#148; a weekend is about 63 h): the first requests of a new or returning identity have no ML cover.
  - Train/serve gaps: the current request is scored as `pending` (#143, #115); live `blocked` includes rejections;
    live production restarts are `pending`; live windows come from source='live' rows only (#65).
  - Fail-open: deleting, damaging or renaming the model file, or setting ML_SCORING_ENABLED=off, switches ML off
    (visible marker + log line). joblib is pickle: a tampered file runs code on load; the sha256 check only catches
    accidental damage, not an attacker who can write both files (#125).
  - Cost: 37.9 MB model, 22 ms per scored row offline, plus 2 queries and the feature function per request. The
    smoke latencies (median 76.6 ms flagged reads, 112-128 ms for ALLOWs that include the MCP call) are NOT
    comparable and are NOT the ML cost: E3 must compare the SAME path with ML on and off (#149).
  - The reason the gain came (more normal data + all-rows trees) is evidenced by the V0..V4 ladder, not by a
    separate ablation of V4's parts [Likely].
  - The assistant never ran code: every test, training run, report and smoke result above comes from the user's
    runs. The assistant read the repo (clone) and built patches only.
- Process notes: all decisions were written before the code that uses them, with the small-details decisions
  (#132, #134, #138, #140, #147) committed first. Mistakes found and corrected: #124 said 90 jump rows (it is 30,
  #132); the assistant's expected test counts were wrong twice (33/633 and 29/629 for Stage 3; the real numbers were
  29 and 629); the first smoke run showed the stale-window gap (#148); model_meta.json was left renamed after the
  fail-open check and had to be restored (check `dir backend\ml\models`). Untracked, outside the repo:
  D:\FYP\phase14_smoke.py. Old untracked files in the repo root (mutation_checks*.py, phase10_smoke/,
  phase11_smoke/) are not Phase 14 files.

## Phase 13 Summary (complete)
Pure code under backend/ml/; nothing is written to the DB; no model is trained.
- Feature function (#112, #120, ml/features/window_features.py): `compute_features(history, current)` is
  pure; window = last 5 events of ONE identity (#55) including the current one; rolling counts over
  (t-10m, t] and (t-60m, t]; 19 numeric features + a `window_len` column (not a feature).
  `feature_columns(include_version=False)` drops BOTH version columns (the #117 ablation). No
  deploy_then_rollback feature on purpose (that is rule S1). `features_for_all()` keeps identities apart.
- Datasets (#113, #118): TRAIN = the existing synthetic NORMAL rows in the DB (1844 rows: admin 467,
  junior_developer_1 456, senior_developer_1 443, senior_developer_2 478; outcomes allowed 1835,
  blocked 8, failed 1), exported by ml/data/train_export.py (read only; DB count 1880 before and after).
  HELD-OUT NORMAL = generator seed 43, 1894 rows, file only. ANOMALIES = 1710 rows, file only. Files
  go to backend/ml/data/generated/ (git-ignored) with manifest.json (seed, anchor, days, git commit,
  counts, sha256 of each file; the train export merges its own "train" section and hash).
- Labels (#111, #114, #121): side CSV files only; no migration. label_group: normal, rule_catchable
  (restart_burst, deploy_rollback, denial_run), ml_only (off_hours_deploy, version_jump_deploy with
  jumps 5/10/50, read_flood, row_alternation), staged (staged_evading, staged_catchable). 30 episodes
  per type = 270 episodes. Each episode is standalone and is spliced into context of the identity's
  normal events strictly before it. Scenario numbers are in ml/data/scenario_constants.py (uncalibrated).
  Eligible identities follow ownership and the seeded matrix: deploy-type scenarios only for
  senior_developer_1/2 (15 each); row_alternation only for senior_developer_1 and admin.
- Windows (#115): all outcomes stay in the window; `pending` is an attempt, not blocked/failed; short
  windows are written with window_len < 5 (Phase 14 trains on window_len == 5: 1828 of the 1844 rows).
- #116: no index. #117: version_jump_deploy gives delta 5/10/50 against normal delta <= 1 (tested);
  the "does the Isolation Forest SCORE move" check is Phase 14's first task.
- CLI (run from backend/): `python -m ml.data.dataset_builder --seed 43 --anchor 2026-10-11T00:00:00+00:00
  --days 30` and `python -m ml.data.train_export`. Same inputs give identical file hashes.
- Smoke (user-verified): builder run twice gave the same anomalies hash; counts 1894 / 1710; train export
  1844 rows; line counts 1845 / 1895 / 1711; manifest holds 3 hashes + "train"; 1828 full windows;
  git status shows no Phase 13 file as untracked.
- Known limitations (state in the final report):
  - Normal data is almost free of blocked/failed events (8 and 1 of 1844), so blocked_count_w5 and
    failed_count_w5 make denial-type anomalies easy to find. E2 reports rule-catchable and ML-only
    results separately (#114); do not present denial_run as ML evidence.
  - "rule_catchable" is by CONSTRUCTION, not proven (#114, #73). Phase 16 must replay those sequences
    through the real Gateway.
  - DEVIATION from Section 23 (#121): staged_evading does NOT span two services for the deploy->rollback
    pair (production deploy is approval-bound #48; a rollback needs a deploy on that row). It evades rule
    S1 by a gap above S1_WINDOW (the window is counted in actions, not minutes); only the reads and the
    restart touch two rows (senior_developer_1 only).
  - Anomalies and normal data are synthetic, written by us with the same feature schema: precision,
    recall and F1 will be optimistic (Section 23). Held-out normal is 1894 rows, so the FPR estimate is
    coarse (#113).
  - Train/serve gaps (#115): synthetic `blocked` = Ownership/Policy denials only, live `blocked` also
    includes human rejections and failed revalidation; live production restarts are `pending`, synthetic
    ones are `allowed`.
  - Only 4 identities; deploy scenarios use only 2 of them; distinct_services_60m is weak (max 2, #61).
  - The tool-count and tool-switch columns are my own encoding of "unusual tool sequences" [Guessing]
    that they are enough; Phase 14 may drop them (Section 31).
  - Training depends on the dev DB staying untouched; the manifest hash is the only guard (#118).
  - The planning doc still says the window is per (identity, service, environment): #55 supersedes it.
- Process notes: #119-#121 were approved before any code; #122 and #123 were written in the same reply
  as their code but committed first (docs commit, then code commit). One test of mine was wrong
  (bf42bff): it treated a BLOCKED deploy as a real deploy. The assistant ran nothing in the sandbox; every
  test and smoke result above comes from the user's runs. Untracked old files in the repo root
  (mutation_checks*.py, phase10_smoke/, phase11_smoke/) are not Phase 13 files.

## Phase 12 Summary (complete)
Backend (Stage 1; #91-#94, #96, #101; routers app/api/security.py and app/api/mock.py, admin only via
`require_admin` imported from api/approvals.py, role read from the DB, read only, no new table):
- GET /api/security/events?limit=50&decision=: newest first (created_at desc, request_id desc), limit
  default 50 / max 200 (else 422), decision filter validated against the Decision enum. Returns
  request_id, created_at, requester, agent, service_name, environment, tool, decision, reason,
  execution_status, risk {rule_risk_level, ml_risk_level, final_risk_level, reasons} or null,
  approval_status or null. The query selects COLUMNS only: raw_request and arguments are never loaded.
- GET /api/mock/services: service_name, environment, current_version, known_good_version, status, owner
  username; ordered by service_name then environment ("production" before "staging").
- CORS (main.py, #96): CORS_ALLOWED_ORIGINS (default http://localhost:3000), "*" dropped, GET/POST,
  Authorization + Content-Type, no credentials. http://127.0.0.1:3000 is a DIFFERENT origin.
- Tests: tests/test_dashboard_api.py (48): 401/403/503, role read from the DB, exact rows, order, ties,
  limit, filter, no leaks, one row per request, nothing written, seeded six services, CORS.
Frontend (Stages 2 and extras; Next.js 16.3.6, React 19, Tailwind import only, no UI or chart library):
- ONE route "/" (#90). components/dashboard.tsx holds the view (hero | login | dashboard). The JWT lives
  in React memory only (#95): a reload logs out; any 401 from a panel returns to login ("Session
  expired"); a login 401 is a login error (#104). Panels: Security Events, Approvals (status select,
  Approve/Reject using the existing endpoints, #98), Mock Services; each has Refresh and loading /
  error / empty states (#97). After approve/reject all panels reload. All values render as plain text.
- All backend calls go through lib/api.ts (NEXT_PUBLIC_API_BASE_URL, default http://127.0.0.1:8000);
  the UI never references the MCP route (Section 5). usePanelData derives loading from keys (#104).
- ALL styling is in app/dashboard.css (#99, #102): the user's palette tokens plus --accent-rgb (#105);
  placeholders --border, --ok, --bad, --warn, --radius are PROVISIONAL (#102). Dark only, no animation.
- Hero landing view (#105): static, content kept true to what is built. Restyle (#106): left icon
  sidebar, top header, glowing table header, risk LEVEL bar (LOW 4 / MEDIUM 8 / HIGH 12 ticks plus the
  text label; not a score). Visible Log out button beside the username (#107).
- Chat screen (#108-#110, components/chat-panel.tsx): the sidebar has Chat | Dashboard | Log out; Chat
  is the first view after login for EVERY role (the UI does not know the role); both views stay
  mounted (the inactive one is hidden). It calls only POST /api/chat through lib/api.ts. The agent
  reply is rendered as PLAIN TEXT (untrusted LLM output, #92); it shows the Gateway decision badge,
  a muted "agent proposed: <tool_request JSON>" line and the request_id. One message at a time,
  "Thinking..." while waiting, 2000-character UI cap (UX only), three example chips that only fill the
  input. A non-admin who opens Dashboard sees the server's "Forbidden." in each panel (#98).
Smoke (user-verified, real uvicorn + real browser): S1 (service state read), S2 (four production
requests -> APPROVAL_REQUIRED with the generic reason and no risk level), S3 (second approve of the
same approval -> HTTP 409; the first attempt failed only because the 60-minute admin token had
expired, the re-run with a fresh token passed). B1-B13 (browser: pending list and risk bars, admin
self-approval 403, self-reject, reject needs a reason, reject, approve + executed, version V -> V+1 with
known_good = V, TOCTOU revalidation failure naming a version field, approved/rejected views, events
columns, no /mcp request in the Network tab, Log out, junior sees "Forbidden.") were reported as all
PASS by the user; their screen output was not pasted to the assistant.
Chat smoke C1-C9 (user-verified in the browser; real Gemini + real uvicorn; C2-C6 outputs pasted):
senior_developer_1: logs of auth-service staging -> ALLOW with the logs; logs of notification-service
staging -> Ownership BLOCK (that row's staging owner is junior_developer_1, #8; Demo 6 shown by
accident); production restart of notification-service -> APPROVAL_REQUIRED; Dashboard -> "Forbidden."
in all three panels. admin: approved that request -> "Approved and executed", pending list empty.
junior_developer_1: deploy to notification-service staging -> Policy-stage BLOCK (role not permitted
to use deploy_service). Tab switch kept the messages, F5 returned to the hero, no /mcp request
(C7-C9 reported PASS, output not pasted). The assistant's first C2 expectation (ALLOW for
senior_developer_1 on notification-service staging) was WRONG; the Gateway was right.
- Known limitations (state in the final report):
  - The dashboard is admin only (#91): a senior developer cannot see their own requests.
  - The token is memory only (#95): a reload logs out; no refresh, no revocation (#42). The "Session
    expired" screen was NOT tested. There are NO automated frontend tests (#99); only the hand smoke.
  - Events show the latest 50 only, no pagination or filter UI (#93); leftover QA-... test rows
    appear. The approvals list has no pagination (#83). Refresh is manual (#97).
  - The risk bar shows the LEVEL, not a measured score (#106). Status colours and the border colour are
    placeholders (#102). --accent-rgb must be changed together with --accent (#105).
  - The hero page is presentation only; its text must stay true (#105): no ML claim before Phase 14.
  - `npm install` printed 4 vulnerabilities (3 high, 1 critical) in dependencies; NOT investigated
    [unverified]. Do not run `npm audit fix --force` blindly (it can change the Next.js version).
  - The seeded admin still cannot approve its own production request (#82); the UI only shows the 403.
  - POST /api/chat has min_length=1 and NO maximum message length (backend, unchanged in Phase 12);
    the 2000-character cap in the UI is not a control. The server keeps the last 20 messages per user
    (#29) and the UI cannot clear them; the transcript on screen is lost on logout or reload.
  - After every login three read-only admin GETs run even while Chat is shown; a non-admin gets three
    403s there (#108). The chat example chips use notification-service STAGING, which only
    junior_developer_1 owns: for other users they show an Ownership BLOCK (kept on purpose).
  - Simulated log lines have levels that do not match their text (random generator, #11); ML never
    reads log content.
  - No ML summary charts (#100 not built). Charts, if built later, are an illustration, never E1-E6
    evidence (the counts include test traffic).
- Process notes: all decisions #90-#110 were written before the code that uses them. #106 copied the
  reference's icon-only exit control as the only log out control, which the user could not find; #107
  fixed it. The assistant never ran any code in Phase 12 (no sandbox runs); every test, build and
  smoke result above comes from the user's own runs.

## Phase 11 Summary (complete)
Decision mapping (#78): `gateway/decision.py::decide_from_risk()` is pure: policy flag -> APPROVAL_REQUIRED;
LOW -> ALLOW; MEDIUM/HIGH -> APPROVAL_REQUIRED. There is NO BLOCK-class (Phase 15 decided none, #151). A policy
DENY is still a Step 1 BLOCK. `policy.evaluate_policy()` returns PolicyResult(block_reason,
requires_approval); `check_policy` is deleted. `assess_risk(requires_approval=...)` gets the real flag.
- APPROVAL_REQUIRED (#79, #80): response {request_id, decision, reason} with the generic reason
  "Approval stage: this action requires human approval; the request is pending review." No
  `risk_level` anywhere in a Gateway response. ONE commit writes security_requests
  (APPROVAL_REQUIRED, not_executed), risk_assessments (decision APPROVAL_REQUIRED, no interim marker)
  and approval_requests (pending + state_snapshot {current_version, known_good_version}); a failure
  rolls all three back (HTTP 500, no MCP). MCP is never called. A `pending` behavior event is
  written (own commit, fail-open). security_requests.decision is NEVER rewritten later.
- Endpoints (#83, app/api/approvals.py, sync def, admin only, role read from the DB): GET
  /api/approvals?status=pending|approved|rejected (oldest first; request, requester, agent, service,
  env, tool, arguments, reviewer, reason, revalidation, risk); POST /api/approvals/{id}/approve and
  /reject (reject needs a reason). 401 / 403 / 404 / 409 (already decided) / 422 / 502 (MCP failure).
- Decision logic (#82, app/approvals/service.py): admin only; reviewer must not be the requester
  (self-approval 403; an admin MAY reject their own request); ONE atomic UPDATE ... WHERE
  status='pending' so a double approve is 409; the human decision is committed BEFORE revalidation.
- Revalidation (#84, gateway/revalidation.py, read-only, only after an approval): requester and
  agent re-looked-up in the DB (the token is not stored), tool registered+enabled, stored arguments,
  service row, ownership, policy still permits, and the version snapshot unchanged (both fields, all
  three state-changing tools). policy requires_approval=True counts as SATISFIED (no approval loop).
  Risk is not recomputed. Fail -> BLOCK-style result (approval stays `approved`, revalidation holds the
  reason, execution_status stays not_executed, MCP not called). Pass -> "passed", MCP, then
  executed/failed (failed -> HTTP 502). Responses (#89): outcome executed | revalidation_failed |
  rejected.
- behavior_events (#85): ONE row per request: `pending` at request time, updated in place to allowed
  (+versions for deploy/rollback) / failed / blocked (rejected or revalidation-failed); timestamp
  stays the request time. `resolve_pending_event()` is fail-open.
- #86: "executed" in the S1/S3 history means execution_status=EXECUTED whatever the decision, so
  approved executions count (they were invisible because they filtered decision=ALLOW).
- Migration e7c1a4b9d2f6 (#81); round trip, an upgrade with an existing row (decided_at kept,
  state_snapshot '{}') and two migration mutants were checked in the sandbox.
- Tests: tests/test_approval_logic.py (68, Stage 1: decide, evaluate_policy, every revalidation
  check, approvals service, pending-event update, #86) and tests/test_approval_flow.py (26, Stage 2:
  Demo 4 end to end over HTTP and the real MCP seam, reject, TOCTOU for version/ownership/policy,
  401/403/404/409/422, self-approval, MCP 500 and unavailable -> 502, one-commit rollback, duplicate
  request_id, listing order and filters, #86 end to end, the policy flag alone forcing approval).
  Helpers: qa_cleanup.delete_approvals(); delete_requests() deletes approvals first; make_user
  teardown deletes approvals it REVIEWED (reviewer_id FK).
- Existing tests changed on purpose, list approved before editing (red-first run showed 14 behaviour
  reds + 2 direct check_policy callers, exactly as predicted): test_gateway_policy (matrix x6 and 2
  edge cases), test_gateway_risk_wiring (4), test_gateway_tool_request (1), test_chat_agent (1),
  test_behavior_live_hook (2) and one Stage 1 test removed.
- Mutation checks (sandbox, all killed): Stage 1 33 code mutants + 2 migration mutants; Stage 2 34
  mutants (pipeline, audit, execution, router, main). Scripts are not part of the repo.
- Known limitations (state in the final report):
  - The seeded admin CANNOT get approval for its own production restart/rollback (only one admin,
    #8, #82); it can only reject them. The report MUST say so.
  - "Re-authenticate the requester" is a DB re-lookup: the requester token is not stored (#44, #51);
    only the approver is freshly authenticated at approve time (#84).
  - Revalidation fails closed on ANY version change, strict even for a restart (#84).
  - No approval expiry, no requester status endpoint, no notifications, no pagination on GET
    (#83). A pending approval stays pending forever (#85).
  - A crash between the approve commit and the MCP call leaves the request approved +
    not_executed; there is no retry endpoint (a replay is 409, so nothing can run twice, #89).
  - Approved-then-failed and revalidation-blocked requests do not feed S2 or #57 (#86).
  - A staging rollback soon after a staging deploy now needs an admin (rule S1 = MEDIUM, #53): plan
    demos and smoke tests for it.
  - Section 17's example (risk_level in the response) differs: #79. Section 28's `gateway/` and
    `approvals/` layout is flat (#38, #88).
  - Fail-open pending write (#85): a swallowed write leaves no row to resolve (a warning only).
  - The planning doc still says the window is per (identity, service, environment): #55 supersedes
    it and the final report MUST say so.
  - Full suite ~90-135 s (argon2 hashing in `make_user`, not diagnosed).
- Process notes: #88 (Stage 1 implementation details) was written AFTER the Stage 1 code but before any
  Stage 2 code (a third slip of the standing rule, after #76/#77); #89 was written before its code.
  During Stage 1 the mutation harness left one file mutated in the working tree once (caught by
  diffing a backup, restored before the patch was built); after that it ran on a throwaway copy. The
  smoke driver is Python (`phase11_smoke/`, UNTRACKED like `phase10_smoke/`) because PowerShell could
  not be run in the sandbox. The sandbox smoke dry-run was skipped on purpose (usage limit); the first
  real run was the user's and passed.

## Phase 10 Summary (complete)
Two writers, ONE write path: `app.database.behavior.add_behavior_event()` (no flush/commit) is
used by the live hook and the generator, so the stored `off_hours_flag` and the NULL-version rules
cannot drift. It requires a timezone-aware timestamp and raises on versions for anything other
than an ALLOWED deploy_service/rollback_deployment (#66, #76). `is_off_hours(ts)`: fixed UTC+5,
09:00 <= t < 18:00, all seven days; constants FROZEN before Phase 16 (#67).
- Schema (#65, #66, #75): `source` {live, synthetic} NOT NULL default 'live' + CHECK;
  `request_id` String(32) nullable FK -> security_requests (NULL for synthetic); outcome CHECK is
  {allowed, blocked, pending, failed}. Downgrade deletes 'failed' rows first. No index yet.
  The N = 5 window is a QUERY (last 5 rows per identity_id by (timestamp, id)); no window column;
  `version_change_delta` and the window are derived, nothing derived is stored (#66, #68).
- Live hook (`gateway/behavior_log.py`, #69, #70, #77): logged iff user, agent, tool, service and
  environment all resolved (= ALLOW executed/failed, plus Ownership/Policy BLOCKs). ALLOW executed
  -> allowed; ALLOW + MCP failure -> failed (written before the 502); BLOCK -> blocked. NOT logged:
  Authentication, mismatched-claim, Agent/Tool/Arguments/Service BLOCKs, 409, 422, unexpected 500.
  Written AFTER the audit commit and after MCP, in its OWN commit, FAIL-OPEN (rollback + warning,
  response unchanged). Versions are copied from `result["result"]` for an executed deploy/rollback
  only (both ints, else NULL + warning). Event timestamp = pipeline start. ~2 ms median locally.
- Generator (`ml/data/generator.py`, #64, #71-#74): NORMAL behavior only, on demand, deterministic
  (`--seed`, required `--anchor`, `--days`; per-identity RNG). Direct inserts, source='synthetic',
  agent AG001. Seeded users act only on rows they own with tools the matrix permits without
  approval; no production deploy; normal deploy = current+1; rollback only when current >
  known_good; ~3% off-hours reads, never off-hours state changes. Every non-read event comes from
  one schedule spaced by MORE than the largest Phase 9 window (imported from risk_constants).
  A re-run purges only the generated identities' synthetic rows; live rows are never touched.
- Tests: `tests/test_behavior_events.py` (27), `tests/test_behavior_generator.py` (18),
  `tests/test_behavior_live_hook.py` (21). `tests/qa_cleanup.py::delete_requests()` now deletes
  live events first (request_id subquery); `delete_behavior_events()` removes synthetic rows. A
  generator test fixture must depend on `make_user` so it tears down before the users are deleted.
  Mutation checks (16 + a migration downgrade for Stage 1, 12 for Stage 2) were all caught; the
  scripts are not part of the repo.
- Known limitations (state in report): the normal profile numbers are mine and UNCALIBRATED, so
  synthetic precision/recall are optimistic (Section 23); only 4 identities / 6 rows (junior and
  senior_2 own one row each, "distinct services" is weak, #61/#72); executed state changes are only
  ~6.6% of generated events (18-39 per identity per 30 days) and rollbacks are rare (3 in 30
  days), so restart/deploy-frequency features are sparse on normal data; normal destructive actions
  look more regular than real usage (#73); synthetic events skip Gateway validation (#71, covered
  by the #72 test); the generator reads "continuous" loosely (#64); fail-open means a swallowed
  write leaves a hole in that identity's window (under-detection, #70); "timestamp at pipeline
  start" cannot be told apart from "at the hook" by a test (#77); late-night live testing is
  flagged off-hours (#67); the planning doc still says the window is per (identity, service,
  environment): #55 supersedes it and the final report MUST say so.
- Process notes: decisions #76 and #77 were recorded alongside the code, before commit, not before
  the first line (a deviation from the standing rule). Pre-existing test leak: unauthenticated
  BLOCK rows (`QA-R-auth...`, `QA-W-x...`, no user or service) are not removed by any teardown;
  harmless, but do not count rows in the dev DB expecting zero.

## Phase 9 Summary (complete)
`gateway/risk.py::assess_risk()` is pure and read-only; `evaluate()` calls it only after every
Step 1 stage passed and returns it as `Verdict.risk` (None for any BLOCK). `audit.record_decision()`
inserts security_requests + risk_assessments in ONE commit BEFORE any MCP call (#58, #63).
- rule_risk_level (#53, #54): reads LOW and exempt from every condition; owned staging
  restart/rollback/deploy LOW; production state change MEDIUM (restart) / HIGH (rollback, deploy)
  via the registry sensitivity (#1); policy approval flag HIGH (unreachable now, #48);
  repeated denials MEDIUM; S1 MEDIUM; S2 HIGH; S3 MEDIUM; highest wins.
- Sequence rules (#56, #62), history read from `security_requests` before the current row exists:
  S1 deploy->rollback per (user, service) 10 min; S2 three consecutive qualifying rows per user
  10 min (strictly consecutive); S3 third identical destructive action per (user, tool, service)
  5 min. Repeated denials (#57): >=3 Ownership/Policy BLOCKs of the authenticated user in 10 min,
  selected structurally (BLOCK with user_id, tool_id, service_id all non-null).
- ml_risk_level is a fixed LOW stub with the marker "ml=stub" (#59); final = max(rule, ml).
- Response contract UNCHANGED: no `risk_level` until Phase 11 (#60).
- All counts/windows live in `gateway/risk_constants.py`: uncalibrated; FREEZE before Phase 16.
- Per-request history-query cost (pinned by a test): reads 0, restart/deploy 3, rollback 4. E3
  must measure this.
- Tests: `tests/test_risk_engine.py` (engine, explicit created_at, boundaries, a real-pipeline
  check of the #57 filter) and `tests/test_gateway_risk_wiring.py` (rows, ordering, rollback,
  409). Every test teardown that deletes audit rows MUST use `tests/qa_cleanup.py::
  delete_requests()` (risk_assessments FK, #63).
- Known limitations (state in report): a bug in risk computation or the risk write fails ALL
  allowed traffic with HTTP 500 and leaves no trace of the request (fail closed, #58); S2 is
  evaded by one interleaved executed request or noise row (#62); window comparison uses the
  Python clock against DB-set `created_at` (fine on one host); #48 approval-bound Policy BLOCKs
  count toward repeated denials until Phase 11 (#57); "distinct services touched" is a weak
  feature (max 2); Section 15's "Ownership + ML" row overstates the ML role (#61); the planning
  doc still says the window is per (identity, service, environment): #55 supersedes it for
  Phase 10+ and the final report MUST state the deviation.

## Phase 8 Summary (complete)
Pipeline order (evaluate() is read-only and short-circuits on the first failing stage):
Authentication -> Agent identification -> Tool registry -> Arguments -> Service ->
Ownership -> Policy. Every BLOCK reason names its stage (#34, #41, #45).
- Authentication: PyJWT HS256 pinned, `JWT_SECRET` read at request time (unset, <32 chars or
  "changeme" fails closed); 60-minute tokens, no role claim, no refresh; argon2 passwords;
  `POST /api/auth/login` with one generic 401 (#42, #43). Seed passwords come from
  `SEED_USER_PASSWORD`; valid argon2 hashes are never overwritten.
- Identity: `/api/chat` requires a bearer token (401/503); the agent forwards it to the
  Gateway; the Gateway verifies it itself. The body `user_id` is only a claim and must equal
  the token subject. Role is always read from `users` (#44, #51).
- Auth failures at the Gateway are audited BLOCK decisions (HTTP 200), not 401 (#45). On a
  valid token with a mismatched claim the audit FK records the AUTHENTICATED user.
- Ownership: `services.owner_id == authenticated user.id` for the specific
  (service, environment) row, all five tools, admin does NOT bypass (#47, #52).
- Policy: 25 permit rows (junior 5, senior 10, admin 10), default-deny, only production
  deploy carries `requires_approval`; the approval-bound case is a fail-closed BLOCK until
  Phase 11 (#46, #48, #50). `seed_policies` reconciles the table to the matrix.
- Response contract unchanged (BLOCK -> {request_id, decision, reason}; ALLOW ->
  {request_id, decision, result}); no `risk_level` field yet (#38).
- Tests: autouse JWT and MCP seams, session-scoped `seed_policies`, `make_user`,
  `auth_headers`; full 3x5x2 matrix against throwaway services (#49, #52). Tests share the
  dev DB (#41), so seeds used by tests must stay convergent.
- Demo 3 consequence (#45): no junior owns a production row, so "junior deploys to
  production" blocks at Ownership. Use junior_developer_1 + deploy_service +
  notification-service STAGING to show a Policy-stage block.
- Known limitations (state in report): no brute-force protection or lockout; no token
  revocation (`users` has no status column, bounded by expiry); the agent holds the user's
  token, so a compromised agent acts as that user within that user's permissions;
  `agent_id` is identified, not authenticated; unauthenticated callers can write BLOCK audit
  rows and occupy request_ids (no rate limiting, no cleanup); one shared dev password for
  the four seeded users; the MCP trust boundary is logical, not a network boundary (#37).

## Phase 7 Summary (complete; stages superseded by Phase 8 are marked)
The Phase 5 skeleton endpoint became the real Gateway pipeline.
`POST /api/gateway/tool-request` (sync `def`, thin) -> `gateway/pipeline.py`:
- `evaluate()` is read-only. Phase 7 order was identity lookup -> tool registry ->
  arguments -> service -> placeholder policy. SUPERSEDED in Phase 8: the identity stage is
  now real authentication and the placeholder production rule is gone (see above).
- `handle_tool_request()` writes exactly ONE `security_requests` row and COMMITS it BEFORE
  any MCP call (#35). Unresolved FKs are NULL; `raw_request` keeps the submitted payload.
  Duplicate request_id -> 409, original row untouched (#36). request_id max 32 chars -> 422.
- ALLOW only: the Gateway calls MCP over HTTP via `McpClient` (injected through
  `get_mcp_client`) at `POST /mcp/tools/execute`, protected by `X-Internal-Token` vs
  `MCP_INTERNAL_TOKEN` (fail closed, generic 403). Then `execution_status` -> executed.
  Non-200 or `McpUnavailableError` -> `execution_status=failed` + HTTP 502 (never a 200 ALLOW).
- Known limitations (#41): a timeout after MCP already ran is recorded as `failed`; other
  unexpected exceptions leave the row `not_executed` (500).

## Phase 6 Summary (complete)
Python + LangChain agent on Gemini; proposes ONE structured tool request per chat turn and
submits it to `POST /api/gateway/tool-request` via an HTTP seam (`agent/gateway_client.py`).
Never imports MCP. Layout: `app/api/{gateway,chat}.py` (router split, #25), `app/agent/` flat
(#28), `main.py` pure bootstrap. `request_id = uuid4().hex` (#27). BLOCK/HTTP-error text
relayed verbatim (#23). LLM failure after ALLOW -> HTTP 200 "executed, summary unavailable"
(#27). System prompt has no security rules on purpose (#30). LLM mocked in tests (#24).
Phase 8: the agent now receives and forwards the caller's bearer token; history is keyed by
the authenticated username (#44).
Agent reply text is not evidence; evaluation uses Gateway decisions and DB state.

## Phase 4 / 5 Summary (complete, condensed)
- Phase 4: `app/mcp/{schemas,tools,registry,server}.py`, `execute_tool()` is a plain Python
  dispatcher (#11), mock logs/metrics generators (#12). Sensitivity: get_logs/get_metrics
  LOW, restart MEDIUM, rollback/deploy HIGH (#1). No security logic inside `execute_tool()`.
- Phase 5: walking-skeleton Gateway endpoint, tool-agnostic (#15), contract uses
  `arguments.service_name` (#14). Its placeholder rule (`BLOCK if production`) was removed
  in Phase 8.

## Open items
- Demo 8 (prompt injection) conflicts with #11 (no anomalous log content) and #27 (tool calls after a
  tool result are ignored). Resolve before Phase 16/17 (decide in that phase's Step 0). The chat screen
  does not change this: one tool call per turn still holds.
- Evaluation data mix: RESOLVED for the ML data in Phase 13 (#118: training reads only source='synthetic'
  rows of the four seeded users; held-out normal and anomalies are files). STILL OPEN for E1-E6 Gateway
  traffic (Phase 16 Step 0): tests, smoke runs, the dashboard and the chat all write to the SAME dev DB
  (#41). It holds QA-... test rows, smoke rows, old "interim: not enforced" rows (#58) and 36 live
  behavior_events rows. Use a separate evaluation DB, or tag and exclude rows by rule.
- Phase 12 optional follow-ups (not required): Stage 3 summary charts (#100: counts only, 3 plain
  bars, "demo data" label); sessionStorage if the reload logout annoys (#95); a service_state_history
  view (#94); event filters or pagination (#93); investigate the 4 npm vulnerabilities; change the
  chat example chips so they fit the viva user (#109); a server-side maximum message length for
  /api/chat (a backend change, needs its own decision).
- Phase 13 items are CLOSED (#111-#123). Inference windows read source='live' only (#65).
- Phase 14 items are CLOSED (#124-#150). Reuse: `ML_SCORING_ENABLED=off` gives the old stub path for demos
  of earlier phases and for the rules-only side of E2.
- Phase 15 items are CLOSED (#151-#159).
- Phase 16 items are CLOSED (#160-#174), except the two demos below.
- Demo 7 and Demo 8 are decided (#167) but NOT yet scripted or rehearsed.
- E2 (Phase 17): use ONLY rows with "ml=model" (#145); report rule_catchable, ml_only and staged separately (#61,
  #114); run the same traffic with ML on and off (ML_SCORING_ENABLED, #149). Windows need 5 fresh live events, so
  warm up each identity before an E-run (#128, #148). Consider a pacing sweep (requests per 10 minutes vs
  APPROVAL_REQUIRED rate) as a Phase 16 result: it gives the real FPR-versus-pacing boundary that is not measured.
- E3 (latency) must measure the Phase 14 additions on the SAME path with ML on and off (2 queries + features +
  about 22 ms scoring per request, first-request model load 0.23-0.9 s) as well as the Phase 9 history queries (reads 0, restart/deploy 3, rollback 4), the
  Phase 10 hook (two reloads + one INSERT + one COMMIT per logged request, #70, #77) AND the Phase 11
  additions: the three-row approval commit, the pending event, and approve = decision commit +
  revalidation queries + MCP + resolve.
- Final report must also state the Phase 15 limitations above (#151, #154, #155, #159).
- Final report must state: #82 (admin self-approval), #84 (re-lookup, strict snapshot), #79 (no
  risk_level in responses), #55 (window key), #91 (admin-only dashboard), #95 (memory token), #102
  (provisional colours), #106 (risk bar shows a level), #109 (chat reply as plain text, no maximum
  message length, server-side memory), #55 (window key), #133/#139/#141 (gate FAIL, study ladder, final numbers, FPR above the
  ceiling), #144/#125 (fail-open ML, pickle), #148 (24-hour window), the Phase 14 limitation list above, #114/#121 (rule_catchable is by construction;
  staged_evading deviation from Section 23), #115 (train/serve gaps), #113 (coarse FPR), the Section 23
  synthetic-data limitation, and the other known limitations listed above.
- Full suite takes ~90-135 s locally. Likely argon2 hashing in `make_user`; not diagnosed. Optional:
  `pytest tests -q --durations=8`.

## Next Task -- Phase 17
Security, ML, state-enforcement and performance evaluation, E1-E6 (Section 27 Phase 17; Sections 25, 26; M8).
Before coding: read Planning Sections 22, 23, 25, 26, 27 (Phase 17), 30, 31, the Phase 16 summary above and
decisions #61, #114, #145, #149, #160-#174.
Step 0 first (#175 and up): the exact metric formulas per experiment (blocked and held shown apart); E2 counted
on episodes the rules did not catch (#174); which runs (ML on/off, window/single); the E3 latency method (same
path, ML on and off, real server); how E5 state changes are checked; result tables and graphs. Check the freeze
before each run. Do not edit frozen files. Any existing test that must change is listed and approved first.

## Important
- Follow Planning Revision 6 and `docs/decisions.md` (174 entries).
- Do not reorder, remove, or add phases. Do not redo Phase 1-16 unless asked.
- Anything genuinely undecided mid-implementation gets a new decisions.md
  entry BEFORE code, not after.
