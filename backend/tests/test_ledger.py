import uuid

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.exc import DBAPIError

from app.models import Account, JournalEntry, LedgerEntry, User
from app.models.enums import EntryType, JournalStatus, UserRole
from app.services.ledger_service import LedgerService, Line, UnbalancedJournal
from app.services.system_accounts import SYSTEM_CASH_ACCOUNT_ID
from tests.helpers import headers, register_and_login
from tests.ledger_helpers import assert_consistent, capture, reconciliation, refund
from tests.payment_helpers import balances, pay, setup_payment_parties


def _journals_for(session_factory, payment_id):
    with session_factory() as db:
        return db.scalars(
            select(JournalEntry).where(JournalEntry.transaction_id == uuid.UUID(payment_id))
        ).all()


def _authorized_payment(client, p, amount=150_000, key="key-1"):
    response = pay(client, p.payer, p, amount, key=key)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_funding_posts_a_balanced_journal(client, session_factory):
    p = setup_payment_parties(client, session_factory, balance_minor=500_000)
    with session_factory() as db:
        journals = db.scalars(select(JournalEntry)).all()
        entries = db.scalars(select(LedgerEntry)).all()
    assert len(journals) == 1
    assert journals[0].transaction_id is None
    assert len(entries) == 2
    debits = sum(e.amount_minor for e in entries if e.entry_type == EntryType.DEBIT)
    credits = sum(e.amount_minor for e in entries if e.entry_type == EntryType.CREDIT)
    assert debits == credits == 500_000
    assert {e.account_id for e in entries} == {SYSTEM_CASH_ACCOUNT_ID, uuid.UUID(p.source_id)}
    assert_consistent(client, p.admin)


def test_capture_moves_money_and_posts_a_journal(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    payment_id = _authorized_payment(client, p)
    response = capture(client, p.payer, payment_id)
    assert response.status_code == 200
    assert response.json()["status"] == "CAPTURED"
    assert balances(client, p.admin, p.source_id) == (350_000, 0)
    assert balances(client, p.admin, p.dest_id) == (150_000, 0)

    with session_factory() as db:
        journal = db.scalars(
            select(JournalEntry).where(JournalEntry.transaction_id == uuid.UUID(payment_id))
        ).one()
        entries = db.scalars(select(LedgerEntry).where(LedgerEntry.journal_id == journal.id)).all()
    assert journal.status == JournalStatus.POSTED
    by_type = {e.entry_type: e for e in entries}
    assert by_type[EntryType.DEBIT].account_id == uuid.UUID(p.source_id)
    assert by_type[EntryType.CREDIT].account_id == uuid.UUID(p.dest_id)
    assert by_type[EntryType.DEBIT].amount_minor == by_type[EntryType.CREDIT].amount_minor == 150_000
    assert_consistent(client, p.admin)


def test_capture_is_idempotent(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    payment_id = _authorized_payment(client, p)
    assert capture(client, p.payer, payment_id).status_code == 200
    assert capture(client, p.payer, payment_id).status_code == 200
    assert len(_journals_for(session_factory, payment_id)) == 1
    assert balances(client, p.admin, p.dest_id) == (150_000, 0)


def test_capture_requires_an_authorized_payment(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    payment_id = _authorized_payment(client, p, amount=100_666)  # gateway declines this amount
    response = capture(client, p.payer, payment_id)
    assert response.status_code == 409
    assert _journals_for(session_factory, payment_id) == []


def test_capture_permissions(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    payment_id = _authorized_payment(client, p)
    other = register_and_login(client, "other@example.com")
    assert capture(client, other, payment_id).status_code == 404
    response = capture(client, p.admin, payment_id)
    assert response.status_code == 200
    assert response.json()["status"] == "CAPTURED"


def test_capture_is_blocked_when_an_account_is_frozen(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    payment_id = _authorized_payment(client, p)
    frozen = client.patch(
        f"/api/v1/accounts/{p.dest_id}/status", json={"status": "FROZEN"}, headers=headers(p.admin)
    )
    assert frozen.status_code == 200
    assert capture(client, p.payer, payment_id).status_code == 409
    current = client.get(f"/api/v1/payments/{payment_id}", headers=headers(p.payer)).json()
    assert current["status"] == "AUTHORIZED"
    assert balances(client, p.admin, p.source_id) == (350_000, 150_000)


def test_refund_reverses_a_capture_without_editing_history(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    payment_id = _authorized_payment(client, p)
    capture(client, p.payer, payment_id)
    response = refund(client, p.admin, payment_id)
    assert response.status_code == 200
    assert response.json()["status"] == "REFUNDED"
    assert balances(client, p.admin, p.source_id) == (500_000, 0)
    assert balances(client, p.admin, p.dest_id) == (0, 0)

    journals = _journals_for(session_factory, payment_id)
    assert len(journals) == 2
    posted = next(j for j in journals if j.status == JournalStatus.POSTED)
    reversal = next(j for j in journals if j.status == JournalStatus.REVERSAL)
    assert reversal.reverses_journal_id == posted.id
    with session_factory() as db:
        lines = db.scalars(select(LedgerEntry).where(LedgerEntry.journal_id == reversal.id)).all()
    by_type = {line.entry_type: line for line in lines}
    assert by_type[EntryType.DEBIT].account_id == uuid.UUID(p.dest_id)
    assert by_type[EntryType.CREDIT].account_id == uuid.UUID(p.source_id)
    assert_consistent(client, p.admin)


def test_refund_requires_admin(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    payment_id = _authorized_payment(client, p)
    capture(client, p.payer, payment_id)
    assert refund(client, p.payer, payment_id).status_code == 403


def test_refund_requires_a_captured_payment(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    payment_id = _authorized_payment(client, p)
    assert refund(client, p.admin, payment_id).status_code == 409


def test_refund_is_idempotent(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    payment_id = _authorized_payment(client, p)
    capture(client, p.payer, payment_id)
    assert refund(client, p.admin, payment_id).status_code == 200
    assert refund(client, p.admin, payment_id).status_code == 200
    reversals = [j for j in _journals_for(session_factory, payment_id) if j.status == JournalStatus.REVERSAL]
    assert len(reversals) == 1
    assert balances(client, p.admin, p.source_id) == (500_000, 0)


def test_refund_is_blocked_when_destination_cannot_cover_it(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    payment_id = _authorized_payment(client, p)
    capture(client, p.payer, payment_id)
    with session_factory() as db:  # simulate the merchant having spent the money
        db.execute(update(Account).where(Account.id == uuid.UUID(p.dest_id)).values(available_balance_minor=0))
        db.commit()
    assert refund(client, p.admin, payment_id).status_code == 409
    current = client.get(f"/api/v1/payments/{payment_id}", headers=headers(p.admin)).json()
    assert current["status"] == "CAPTURED"


def test_ledger_history_access_and_paging(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    payment_id = _authorized_payment(client, p)
    capture(client, p.payer, payment_id)

    url = f"/api/v1/ledger/{p.source_id}"
    response = client.get(url, headers=headers(p.payer))
    assert response.status_code == 200
    entries = response.json()
    assert len(entries) == 2  # the funding credit and the capture debit
    assert {e["entry_type"] for e in entries} == {"CREDIT", "DEBIT"}
    assert sum(e["effect_minor"] for e in entries) == 350_000
    debit = next(e for e in entries if e["entry_type"] == "DEBIT")
    assert debit["transaction_id"] == payment_id
    assert debit["journal_status"] == "POSTED"

    shop_entries = client.get(f"/api/v1/ledger/{p.dest_id}", headers=headers(p.shop)).json()
    assert sum(e["effect_minor"] for e in shop_entries) == 150_000

    other = register_and_login(client, "other@example.com")
    assert client.get(url, headers=headers(other)).status_code == 404
    assert client.get(url, headers=headers(p.admin)).status_code == 200
    assert len(client.get(f"{url}?limit=1", headers=headers(p.payer)).json()) == 1
    assert client.get(f"{url}?limit=0", headers=headers(p.payer)).status_code == 422


def test_reconciliation_is_consistent_and_detects_tampering(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    payment_id = _authorized_payment(client, p)
    capture(client, p.payer, payment_id)
    assert_consistent(client, p.admin)

    with session_factory() as db:  # someone edits a balance behind the ledger's back
        db.execute(
            update(Account)
            .where(Account.id == uuid.UUID(p.dest_id))
            .values(available_balance_minor=Account.available_balance_minor + 1)
        )
        db.commit()
    body = reconciliation(client, p.admin)
    assert body["consistent"] is False
    assert len(body["mismatches"]) == 1
    mismatch = body["mismatches"][0]
    assert mismatch["account_id"] == p.dest_id
    assert mismatch["cached_minor"] == 150_001
    assert mismatch["ledger_minor"] == 150_000


def test_reconciliation_is_admin_only(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    assert client.get("/api/v1/admin/reconciliation", headers=headers(p.payer)).status_code == 403
    assert client.get("/api/v1/admin/reconciliation").status_code == 401


def _seed_two_accounts(db):
    user = User(full_name="Seed", email="seed@example.com", password_hash="x", role=UserRole.CUSTOMER)
    db.add(user)
    db.flush()
    first, second = Account(user_id=user.id), Account(user_id=user.id)
    db.add_all([first, second])
    db.flush()
    return first, second


def test_database_rejects_an_unbalanced_journal(session_factory):
    with session_factory() as db:
        first, _ = _seed_two_accounts(db)
        journal = JournalEntry(transaction_id=None, status=JournalStatus.POSTED)
        db.add(journal)
        db.flush()
        db.add(
            LedgerEntry(
                journal_id=journal.id, account_id=first.id, entry_type=EntryType.DEBIT, amount_minor=100
            )
        )
        with pytest.raises(DBAPIError):
            db.commit()


def test_database_accepts_a_balanced_journal(session_factory):
    with session_factory() as db:
        first, second = _seed_two_accounts(db)
        journal = JournalEntry(transaction_id=None, status=JournalStatus.POSTED)
        db.add(journal)
        db.flush()
        db.add_all(
            [
                LedgerEntry(journal_id=journal.id, account_id=first.id, entry_type=EntryType.DEBIT, amount_minor=100),
                LedgerEntry(journal_id=journal.id, account_id=second.id, entry_type=EntryType.CREDIT, amount_minor=100),
            ]
        )
        db.commit()
    with session_factory() as db:
        assert len(db.scalars(select(LedgerEntry)).all()) == 2


def test_ledger_rows_are_append_only(session_factory):
    with session_factory() as db:
        first, second = _seed_two_accounts(db)
        journal = JournalEntry(transaction_id=None, status=JournalStatus.POSTED)
        db.add(journal)
        db.flush()
        entry = LedgerEntry(
            journal_id=journal.id, account_id=first.id, entry_type=EntryType.DEBIT, amount_minor=100
        )
        db.add_all(
            [
                entry,
                LedgerEntry(journal_id=journal.id, account_id=second.id, entry_type=EntryType.CREDIT, amount_minor=100),
            ]
        )
        db.commit()
        entry_id, journal_id = entry.id, journal.id

    with session_factory() as db:
        with pytest.raises(DBAPIError):
            db.execute(update(LedgerEntry).where(LedgerEntry.id == entry_id).values(amount_minor=1))
    with session_factory() as db:
        with pytest.raises(DBAPIError):
            db.execute(delete(LedgerEntry).where(LedgerEntry.id == entry_id))
    with session_factory() as db:
        with pytest.raises(DBAPIError):
            db.execute(
                update(JournalEntry).where(JournalEntry.id == journal_id).values(status=JournalStatus.REVERSAL)
            )


A, B = uuid.uuid4(), uuid.uuid4()


@pytest.mark.parametrize(
    "lines",
    [
        [Line(A, EntryType.DEBIT, 100)],
        [Line(A, EntryType.DEBIT, 100), Line(B, EntryType.CREDIT, 99)],
        [Line(A, EntryType.DEBIT, 0), Line(B, EntryType.CREDIT, 0)],
        [Line(A, EntryType.DEBIT, -5), Line(B, EntryType.CREDIT, -5)],
    ],
    ids=["single-line", "unbalanced", "zero-amount", "negative-amount"],
)
def test_post_journal_rejects_invalid_journals(lines):
    with pytest.raises(UnbalancedJournal):
        LedgerService(None).post_journal(lines, transaction_id=None)
