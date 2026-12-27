"""The risk decision engine. Pure logic: rules and a model score go in, one decision comes out.

The model only ranks risk. This module applies explicit policy, so the model never moves money.
"""
import logging
from dataclasses import dataclass
from typing import Any, Protocol

from app.fraud.rules import DEFAULT_POLICY, FraudPolicy, RuleHit, evaluate_rules
from app.models.enums import FraudDecision, RiskLevel

logger = logging.getLogger(__name__)

_SEVERITY = {FraudDecision.APPROVE: 0, FraudDecision.REVIEW: 1, FraudDecision.DECLINE: 2}
_RISK_LEVEL = {
    FraudDecision.APPROVE: RiskLevel.LOW,
    FraudDecision.REVIEW: RiskLevel.MEDIUM,
    FraudDecision.DECLINE: RiskLevel.HIGH,
}


class ScoringModel(Protocol):
    version: str
    review_threshold: float
    decline_threshold: float

    def score(self, features: dict[str, float]) -> float: ...

    def explain(self, features: dict[str, float], top_n: int = 3) -> list[Any]: ...


@dataclass(frozen=True)
class RiskAssessment:
    risk_score: float | None
    risk_level: RiskLevel
    decision: FraudDecision
    model_version: str | None
    model_status: str  # OK, UNAVAILABLE or ERROR
    reasons: list[dict[str, Any]]
    features: dict[str, float]


def worse(a: FraudDecision, b: FraudDecision) -> FraudDecision:
    return a if _SEVERITY[a] >= _SEVERITY[b] else b


def decision_from_rules(hits: list[RuleHit]) -> FraudDecision:
    decision = FraudDecision.APPROVE
    for hit in hits:
        decision = worse(decision, hit.action)
    return decision


def combine(
    hits: list[RuleHit],
    score: float | None,
    review_threshold: float,
    decline_threshold: float,
    policy: FraudPolicy = DEFAULT_POLICY,
) -> FraudDecision:
    """Rules first, then the model may escalate. Nothing here can lower a rule's decision."""
    decision = decision_from_rules(hits)
    if score is None:
        return decision
    if policy.model_can_decline and score >= decline_threshold:
        return FraudDecision.DECLINE
    if score >= review_threshold:
        return worse(decision, FraudDecision.REVIEW)
    return decision


def assess(
    features: dict[str, float],
    amount_minor: int,
    model: ScoringModel | None,
    policy: FraudPolicy = DEFAULT_POLICY,
    device_known: bool = True,
    country_known: bool = True,
) -> RiskAssessment:
    hits = evaluate_rules(features, amount_minor, policy, device_known, country_known)
    reasons: list[dict[str, Any]] = [
        {"source": "rule", "code": hit.code, "message": hit.message} for hit in hits
    ]

    score: float | None = None
    model_version: str | None = None
    model_status = "UNAVAILABLE"
    if model is not None:
        try:
            score = float(model.score(features))
            model_version = model.version
            model_status = "OK"
        except Exception:
            logger.exception("fraud model scoring failed")
            score = None
            model_status = "ERROR"

    if score is None:
        # Fail safe: without a model score a payment is never silently approved.
        decision = worse(decision_from_rules(hits), FraudDecision.REVIEW)
        reasons.append(
            {
                "source": "system",
                "code": "MODEL_UNAVAILABLE",
                "message": "Risk model unavailable, so the payment is routed to manual review",
            }
        )
    else:
        decision = combine(hits, score, model.review_threshold, model.decline_threshold, policy)
        if policy.model_can_decline and score >= model.decline_threshold:
            reasons.append(
                {
                    "source": "model",
                    "code": "MODEL_HIGH_RISK",
                    "message": f"Model risk score {score:.2f} is at or above the decline threshold {model.decline_threshold:.2f}",
                }
            )
        elif score >= model.review_threshold:
            reasons.append(
                {
                    "source": "model",
                    "code": "MODEL_ELEVATED_RISK",
                    "message": f"Model risk score {score:.2f} is at or above the review threshold {model.review_threshold:.2f}",
                }
            )
        if decision != FraudDecision.APPROVE:
            try:
                for factor in model.explain(features):
                    reasons.append(
                        {
                            "source": "model_factor",
                            "code": factor.feature.upper(),
                            "message": factor.message,
                            "impact": round(float(factor.impact), 4),
                        }
                    )
            except Exception:
                logger.exception("fraud explanation failed")

    return RiskAssessment(
        risk_score=score,
        risk_level=_RISK_LEVEL[decision],
        decision=decision,
        model_version=model_version,
        model_status=model_status,
        reasons=reasons,
        features={name: round(float(value), 4) for name, value in features.items()},
    )
