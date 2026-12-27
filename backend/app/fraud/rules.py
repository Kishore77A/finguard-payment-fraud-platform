"""Explicit, auditable business rules. Every constant lives in FraudPolicy, not in the model."""
from dataclasses import dataclass

from app.models.enums import FraudDecision


@dataclass(frozen=True)
class FraudPolicy:
    # Amounts are in paise (100 paise = 1 INR).
    review_amount_minor: int = 5_000_000  # INR 50,000
    new_device_amount_minor: int = 1_000_000  # INR 10,000
    country_mismatch_amount_minor: int = 1_000_000  # INR 10,000
    cold_start_amount_minor: int = 2_500_000  # INR 25,000
    cold_start_history: int = 3
    velocity_review_1h: int = 5
    velocity_decline_1h: int = 10
    failures_review_1h: int = 3
    failures_decline_1h: int = 6
    model_can_decline: bool = True


DEFAULT_POLICY = FraudPolicy()


@dataclass(frozen=True)
class RuleHit:
    code: str
    action: FraudDecision
    message: str


def _inr(amount_minor: int) -> str:
    return f"INR {amount_minor / 100:,.0f}"


def evaluate_rules(
    features: dict[str, float],
    amount_minor: int,
    policy: FraudPolicy = DEFAULT_POLICY,
    device_known: bool = True,
    country_known: bool = True,
) -> list[RuleHit]:
    hits: list[RuleHit] = []
    count_1h = int(features["txn_count_1h"])
    failed_1h = int(features["failed_attempts_1h"])

    if amount_minor >= policy.review_amount_minor:
        hits.append(
            RuleHit(
                "HIGH_AMOUNT",
                FraudDecision.REVIEW,
                f"Amount {_inr(amount_minor)} is at or above the review limit of {_inr(policy.review_amount_minor)}",
            )
        )
    if count_1h >= policy.velocity_decline_1h:
        hits.append(
            RuleHit("VELOCITY_EXTREME", FraudDecision.DECLINE, f"{count_1h} payments in the previous hour")
        )
    elif count_1h >= policy.velocity_review_1h:
        hits.append(RuleHit("VELOCITY", FraudDecision.REVIEW, f"{count_1h} payments in the previous hour"))
    if failed_1h >= policy.failures_decline_1h:
        hits.append(
            RuleHit(
                "REPEATED_FAILURES_EXTREME",
                FraudDecision.DECLINE,
                f"{failed_1h} failed payment attempts in the previous hour",
            )
        )
    elif failed_1h >= policy.failures_review_1h:
        hits.append(
            RuleHit(
                "REPEATED_FAILURES",
                FraudDecision.REVIEW,
                f"{failed_1h} failed payment attempts in the previous hour",
            )
        )
    if features["device_is_new"] >= 1 and amount_minor >= policy.new_device_amount_minor:
        hits.append(
            RuleHit(
                "NEW_DEVICE_HIGH_AMOUNT",
                FraudDecision.REVIEW,
                f"First payment from this device with amount {_inr(amount_minor)}",
            )
        )
    if features["country_mismatch"] >= 1 and amount_minor >= policy.country_mismatch_amount_minor:
        hits.append(
            RuleHit(
                "COUNTRY_MISMATCH_HIGH_AMOUNT",
                FraudDecision.REVIEW,
                f"Payment from an unusual country with amount {_inr(amount_minor)}",
            )
        )
    if features["history_count"] < policy.cold_start_history and amount_minor >= policy.cold_start_amount_minor:
        hits.append(
            RuleHit(
                "COLD_START_HIGH_AMOUNT",
                FraudDecision.REVIEW,
                f"Amount {_inr(amount_minor)} from a customer with almost no payment history",
            )
        )
    if (not device_known or not country_known) and amount_minor >= policy.new_device_amount_minor:
        hits.append(
            RuleHit(
                "MISSING_CONTEXT",
                FraudDecision.REVIEW,
                "Device or country information is missing on a high-value payment",
            )
        )
    return hits
