import enum
from dataclasses import dataclass
from typing import Protocol


class GatewayOutcome(str, enum.Enum):
    APPROVED = "APPROVED"
    DECLINED = "DECLINED"
    ERROR = "ERROR"


@dataclass(frozen=True)
class GatewayResult:
    outcome: GatewayOutcome


class PaymentGateway(Protocol):
    def authorize(self, amount_minor: int, currency: str) -> GatewayResult: ...


class SimulatedGateway:
    """Deterministic fake card network, for demos and tests only.

    Amounts ending in 666 paise are declined, amounts ending in 500 paise simulate a
    gateway outage, everything else is approved.
    """

    DECLINE_SUFFIX = 666
    ERROR_SUFFIX = 500

    def authorize(self, amount_minor: int, currency: str) -> GatewayResult:
        suffix = amount_minor % 1000
        if suffix == self.DECLINE_SUFFIX:
            return GatewayResult(GatewayOutcome.DECLINED)
        if suffix == self.ERROR_SUFFIX:
            return GatewayResult(GatewayOutcome.ERROR)
        return GatewayResult(GatewayOutcome.APPROVED)


def get_gateway() -> PaymentGateway:
    return SimulatedGateway()
