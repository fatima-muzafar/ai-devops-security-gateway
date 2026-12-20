"""
ML risk scoring for the Gateway (Section 11 Step 2; decisions.md #129, #142-#145, #147).

MlScorer.score() turns the identity's recent LIVE behavior_events + the current request into the SAME
features the model was trained on (ml.features.window_features.compute_features, #112), scores them
with the saved Isolation Forest and maps the score to LOW / MEDIUM / HIGH with the calibrated thresholds.

FAIL-OPEN FOR ML ONLY (#144): a missing/damaged model or an error while scoring gives LOW plus a visible
marker and a log line. Authentication, validation, ownership, policy and rule risk are never touched, and ML
can only RAISE the final level (max, Section 5 / 11 Step 3); it can never grant anything.

score() is read-only: it executes SELECT statements only and never raises.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.behavior import is_off_hours
from app.database.enums import Environment, EventOutcome, EventSource, RiskLevel
from app.database.models import BehaviorEvent, Service, Tool
from ml.features.window_features import LONG_SPAN, WINDOW_N, FeatureEvent, compute_features
from ml.training.isolation_forest import (
    MODELS_DIR,
    LoadedModel,
    anomaly_scores,
    load_model,
    matrix_for_model,
    score_to_level,
)

logger = logging.getLogger(__name__)

MARKER_ML_MODEL = "ml=model"
MARKER_ML_SHORT_WINDOW = "ml=short_window"
MARKER_ML_UNAVAILABLE = "ml=unavailable"
MARKER_ML_ERROR = "ml=error"
COND_ML_MEDIUM = "ml_anomaly:medium"
COND_ML_HIGH = "ml_anomaly:high"

RETRY_AFTER_SECONDS = 60.0  # #144: a failed model load is retried at most this often
HISTORY_TAIL = WINDOW_N - 1  # the 4 events before the current one
WINDOW_MAX_AGE = timedelta(hours=24)  # #148: older events are not part of the window (training max span: 22.1 h)

_OFF_VALUES = frozenset({"0", "false", "no", "off"})
_ON_VALUES = frozenset({"", "1", "true", "yes", "on"})


@dataclass(frozen=True)
class MlAssessment:
    level: RiskLevel
    reasons: tuple[str, ...]


def _base_query(user_id: int):
    return (
        select(BehaviorEvent, Service.service_name, Tool.tool_name)
        .join(Service, Service.id == BehaviorEvent.service_id)
        .join(Tool, Tool.id == BehaviorEvent.tool_id)
        .where(BehaviorEvent.identity_id == user_id, BehaviorEvent.source == EventSource.LIVE)
    )


def load_history(db: Session, user_id: int, now: datetime) -> list[FeatureEvent]:
    """The identity's LIVE events up to `now`, oldest first: the 4 newest that are NOT older than 24 hours (#148)
    plus everything newer than 60 minutes (#143). Exactly 2 SELECT statements."""
    base = _base_query(user_id)
    tail = db.execute(
        base.where(BehaviorEvent.timestamp <= now, BehaviorEvent.timestamp > now - WINDOW_MAX_AGE)
        .order_by(BehaviorEvent.timestamp.desc(), BehaviorEvent.id.desc())
        .limit(HISTORY_TAIL)
    ).all()
    recent = db.execute(
        base.where(BehaviorEvent.timestamp > now - LONG_SPAN, BehaviorEvent.timestamp <= now)
        .order_by(BehaviorEvent.timestamp, BehaviorEvent.id)
    ).all()
    merged = {ev.id: (ev, service_name, tool_name) for ev, service_name, tool_name in [*tail, *recent]}
    ordered = sorted(merged.values(), key=lambda t: (t[0].timestamp, t[0].id))
    return [
        FeatureEvent(
            user_key=str(user_id),
            service_key=(service_name, ev.environment),
            tool_name=tool_name,
            outcome=ev.outcome,
            timestamp=ev.timestamp,
            off_hours=ev.off_hours_flag,  # the stored flag, never recomputed (#67)
            version_before=ev.version_before,
            version_after=ev.version_after,
        )
        for ev, service_name, tool_name in ordered
    ]


class MlScorer:
    def __init__(self, models_dir=MODELS_DIR, loader=load_model, clock=time.monotonic):
        self._models_dir = models_dir
        self._loader = loader
        self._clock = clock
        self._lock = threading.Lock()
        self._loaded: LoadedModel | None = None
        self._failed_at: float | None = None

    def _get_model(self) -> LoadedModel | None:
        if self._loaded is not None:
            return self._loaded
        with self._lock:
            if self._loaded is not None:
                return self._loaded
            if self._failed_at is not None and self._clock() - self._failed_at < RETRY_AFTER_SECONDS:
                return None
            try:
                self._loaded = self._loader(self._models_dir)
                self._failed_at = None
            except Exception as exc:  # any load problem: ML off, rules stay on (#144)
                self._failed_at = self._clock()
                logger.warning("ML model unavailable (%s); ml_risk_level is LOW with marker %s.", exc, MARKER_ML_UNAVAILABLE)
            return self._loaded

    def score(
        self,
        db: Session,
        *,
        user_id: int,
        tool_name: str,
        service_name: str,
        environment: Environment,
        now: datetime | None = None,
    ) -> MlAssessment:
        now = now or datetime.now(timezone.utc)
        try:
            loaded = self._get_model()
            if loaded is None:
                return MlAssessment(RiskLevel.LOW, (MARKER_ML_UNAVAILABLE,))
            history = load_history(db, user_id, now)
            current = FeatureEvent(
                user_key=str(user_id),
                service_key=(service_name, environment),
                tool_name=tool_name,
                outcome=EventOutcome.PENDING,  # the result is not known yet (#143, #115)
                timestamp=now,
                off_hours=is_off_hours(now),
            )
            row = compute_features(history, current)
            if row["window_len"] < WINDOW_N:
                return MlAssessment(RiskLevel.LOW, (MARKER_ML_SHORT_WINDOW,))
            X = matrix_for_model([row], loaded.columns, loaded.log1p_columns)
            value = float(anomaly_scores(loaded.model, X)[0])
            level = score_to_level(value, loaded.thresholds)
            reasons: list[str] = []
            if level is RiskLevel.MEDIUM:
                reasons.append(COND_ML_MEDIUM)
            elif level is RiskLevel.HIGH:
                reasons.append(COND_ML_HIGH)
            reasons += [MARKER_ML_MODEL, f"ml_score={value:.4f}"]
            return MlAssessment(level, tuple(reasons))
        except Exception as exc:  # fail-open for ML only (#144)
            logger.warning("ML scoring failed (%s); ml_risk_level is LOW with marker %s.", exc, MARKER_ML_ERROR, exc_info=True)
            return MlAssessment(RiskLevel.LOW, (MARKER_ML_ERROR,))


_scorer: MlScorer | None = None
_scorer_lock = threading.Lock()


def ml_scoring_enabled() -> bool:
    """#149: ML_SCORING_ENABLED, read at request time. Unknown values keep ML ON (ML can only escalate)."""
    raw = (os.getenv("ML_SCORING_ENABLED") or "").strip().lower()
    if raw in _OFF_VALUES:
        return False
    if raw not in _ON_VALUES:
        logger.warning("Unknown ML_SCORING_ENABLED value %r; ML scoring stays ON.", raw)
    return True


def get_ml_scorer() -> MlScorer | None:
    """FastAPI dependency: one process-wide scorer, created on first use (#142); None when the switch is off (#149)."""
    global _scorer
    if not ml_scoring_enabled():
        return None
    if _scorer is None:
        with _scorer_lock:
            if _scorer is None:
                _scorer = MlScorer()
    return _scorer
