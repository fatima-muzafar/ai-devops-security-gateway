"""
Phase 13 scenario numbers (decisions.md #114, #121, #122). ONE module on purpose: uncalibrated,
not from the planning doc. Window sizes of the Phase 9 rules are NOT copied here: scenarios.py
imports them from app.gateway.risk_constants (#73).
"""

SEQUENCES_PER_TYPE = 30  # Section 25: E6 wants at least 25-30 staged sequences

# scenario -> label_group, in output order (#114).
SCENARIO_GROUPS = {
    "restart_burst": "rule_catchable",
    "deploy_rollback": "rule_catchable",
    "denial_run": "rule_catchable",
    "off_hours_deploy": "ml_only",
    "version_jump_deploy": "ml_only",
    "read_flood": "ml_only",
    "row_alternation": "ml_only",
    "staged_evading": "staged",
    "staged_catchable": "staged",
}

EPISODE_MARGIN_S = 2 * 3600  # work-hours start leaves this much room before 18:00 local

RESTART_BURST_COUNT = 4
RESTART_BURST_GAP_S = 60

DEPLOY_ROLLBACK_GAP_S = (120, 300)  # inclusive range

DENIAL_RUN_COUNT = 3
DENIAL_GAP_S = (30, 90)
DENIAL_FINAL_GAP_S = 60

OFF_HOURS_LOCAL_START_S = 1 * 3600  # 01:00 local
OFF_HOURS_LOCAL_SPAN_S = 4 * 3600  # up to 05:00 local

VERSION_JUMPS = (5, 10, 50)

READ_FLOOD_COUNT = 30
READ_FLOOD_GAP_S = 10  # 30 reads span 290 s

ALTERNATION_RESTARTS = 4
ALTERNATION_GAP_S = 90
ALTERNATION_DENIAL_AT_S = 135

STAGED_STEP_GAP_S = (60, 180)
STAGED_EVADING_EXTRA_GAP_S = (60, 360)  # added to S1_WINDOW
STAGED_CATCHABLE_GAP_S = (60, 180)
