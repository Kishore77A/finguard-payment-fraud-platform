import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.models import JournalEntry, LedgerEntry, Transaction
from app.models.enums import JournalStatus
from tests.ledger_helpers import assert_consistent, capture, refund
from tests.payment_helpers import balances, pay, setup_payment_parties


def run_parallel(worker, count):
    """Run worker(client, index) in `count` threads released at the same instant."""
    barrier = threading.Barrier(count)

    def task(index):
        local_client = TestClient(app)
        barrier.wait(timeout=30)
        return worker(local_client, index)

    with ThreadPoolExecutor(max_workers=count) as pool:
        futures = [pool.submit(task, i) for i in range(count)]
        return [future.result(timeout=120) for future in futures]


def test_parallel_payments_cannot_overspend_an_account(client, session_factory):
    p = setup_payment_parties(client, session_factory, balance_minor=500_000)
    responses = run_parallel(lambda c, i: pay(c, p.payer, p, 100_000, key=f"par-{i}"), 10)
    assert all(r.status_code == 201 for r in responses)
    statuses = sorted(r.json()["status"] for r in responses)
    assert statuses == ["AUTHORIZED"] * 5 + ["DECLINED"] * 5
    assert balances(client, p.admin, p.source_id) == (0, 500_000)
    assert_consistent(client, p.admin)


def test_parallel_duplicate_idempotency_key_creates_one_payment(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    responses = run_parallel(lambda c, i: pay(c, p.payer, p, 150_000, key="same-key"), 8)
    assert all(r.status_code == 201 for r in responses)
    assert len({r.json()["id"] for r in responses}) == 1
    assert sum(1 for r in responses if "idempotent-replayed" not in r.headers) == 1
    assert balances(client, p.admin, p.source_id) == (350_000, 150_000)
    with session_factory() as db:
        assert len(db.scalars(select(Transaction)).all()) == 1


def test_parallel_captures_post_exactly_one_journal(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    payment_id = pay(client, p.payer, p, 150_000).json()["id"]
    responses = run_parallel(lambda c, i: capture(c, p.payer, payment_id), 6)
    assert all(r.status_code == 200 for r in responses)
    assert all(r.json()["status"] == "CAPTURED" for r in responses)
    assert balances(client, p.admin, p.source_id) == (350_000, 0)
    assert balances(client, p.admin, p.dest_id) == (150_000, 0)
    with session_factory() as db:
        journals = db.scalars(
            select(JournalEntry).where(JournalEntry.transaction_id == uuid.UUID(payment_id))
        ).all()
        assert len(journals) == 1
        entries = db.scalars(select(LedgerEntry).where(LedgerEntry.journal_id == journals[0].id)).all()
        assert len(entries) == 2
    assert_consistent(client, p.admin)


def test_parallel_refunds_post_exactly_one_reversal(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    payment_id = pay(client, p.payer, p, 150_000).json()["id"]
    capture(client, p.payer, payment_id)
    responses = run_parallel(lambda c, i: refund(c, p.admin, payment_id), 5)
    assert all(r.status_code == 200 for r in responses)
    assert all(r.json()["status"] == "REFUNDED" for r in responses)
    assert balances(client, p.admin, p.source_id) == (500_000, 0)
    assert balances(client, p.admin, p.dest_id) == (0, 0)
    with session_factory() as db:
        journals = db.scalars(
            select(JournalEntry).where(JournalEntry.transaction_id == uuid.UUID(payment_id))
        ).all()
    assert len(journals) == 2
    assert len([j for j in journals if j.status == JournalStatus.REVERSAL]) == 1
    assert_consistent(client, p.admin)
