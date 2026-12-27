"""
Section 11 Step 4 decision mapping (decisions.md #78). Pure: no DB, no I/O.

Step 1 hard failures never reach this function (they are BLOCKs earlier). No action is
BLOCK-class (#151, #152), so this function never returns BLOCK. Production rollback must
never become BLOCK-class (#54).
"""
from app.database.enums import Decision, RiskLevel

# #79: generic on purpose. No risk level, no condition ids (a manipulated agent must not read
# the scoring boundary, #60).
APPROVAL_REASON = (
    "Approval stage: this action requires human approval; the request is pending review."
)


def decide_from_risk(final_risk: RiskLevel, requires_approval: bool) -> Decision:
    """Policy-mandated approval wins; then LOW -> ALLOW, MEDIUM/HIGH -> APPROVAL_REQUIRED."""
    if requires_approval:
        return Decision.APPROVAL_REQUIRED
    if final_risk == RiskLevel.LOW:
        return Decision.ALLOW
    return Decision.APPROVAL_REQUIRED
