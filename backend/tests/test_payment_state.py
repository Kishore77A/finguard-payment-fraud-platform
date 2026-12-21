from types import SimpleNamespace

import pytest

from app.models.enums import PaymentStatus as S
from app.services.payment_state import ALLOWED_TRANSITIONS, InvalidPaymentTransition, transition

LEGAL = [
    (S.PENDING, S.PROCESSING),
    (S.PROCESSING, S.AUTHORIZED),
    (S.PROCESSING, S.REQUIRES_REVIEW),
    (S.PROCESSING, S.DECLINED),
    (S.PROCESSING, S.FAILED),
    (S.REQUIRES_REVIEW, S.AUTHORIZED),
    (S.REQUIRES_REVIEW, S.DECLINED),
    (S.AUTHORIZED, S.CAPTURED),
    (S.AUTHORIZED, S.FAILED),
    (S.CAPTURED, S.REFUNDED),
]
ILLEGAL = [(c, t) for c in S for t in S if (c, t) not in LEGAL]


def test_every_status_has_an_entry():
    assert set(ALLOWED_TRANSITIONS) == set(S)


@pytest.mark.parametrize("current,target", LEGAL)
def test_legal_transitions(current, target):
    payment = SimpleNamespace(status=current)
    assert transition(payment, target) == current
    assert payment.status == target


@pytest.mark.parametrize("current,target", ILLEGAL)
def test_illegal_transitions_are_rejected(current, target):
    payment = SimpleNamespace(status=current)
    with pytest.raises(InvalidPaymentTransition):
        transition(payment, target)
    assert payment.status == current


def test_terminal_states_have_no_exits():
    for terminal in (S.DECLINED, S.FAILED, S.REFUNDED):
        assert ALLOWED_TRANSITIONS[terminal] == set()
