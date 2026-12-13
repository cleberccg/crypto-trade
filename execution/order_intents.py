"""Durable order-intent ledger for LIVE execution (stdlib only, no exchange/DB-ORM imports).

Every order must be registered here, with its capital/inventory reservation, BEFORE any
request is sent to the exchange. The ledger is a local SQLite file (single host) that is
independent of the trading MySQL database, so a database outage cannot erase intents.

Guarantees (demonstrated only by simulation, see docs/recovery/ETAPA_02_INTEGRIDADE_FINANCEIRA.md):
  * intent + reservation are created in ONE transaction before dispatch;
  * dispatch permission (RESERVED -> SUBMITTING) is irreversible: a claimed intent is never resent;
  * timeout / network failure never means cancellation or rejection (-> UNKNOWN, reservation kept);
  * fills are deduplicated by (symbol, fill_id), fees are never counted twice;
  * resources are released only on terminal states reached with exchange evidence.
Real exchange semantics (idempotency window of client ids, query visibility) are NOT proven here.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from enum import Enum
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import uuid
from typing import Any, Callable, Iterable, Iterator, Mapping

SCHEMA_VERSION = "order-intents-v1"
CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,36}$")
FILL_TOLERANCE = Decimal("0.00000001")


class LedgerError(RuntimeError):
    """Invariant violation or invalid ledger request. Callers must fail closed."""


class EntryBlocked(LedgerError):
    """A new order is not allowed now. No intent was created and nothing may be sent."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class ExecutionUncertain(RuntimeError):
    """The order may or may not exist on the exchange. NEVER cancel the trade or resend."""

    def __init__(self, intent_id: str, client_order_id: str, reason: str) -> None:
        super().__init__(f"EXECUTION_UNCERTAIN intent={intent_id} client_order_id={client_order_id}: {reason}")
        self.intent_id = intent_id
        self.client_order_id = client_order_id
        self.reason = reason


class OrderState(str, Enum):
    CREATED = "CREATED"
    RESERVED = "RESERVED"
    SUBMITTING = "SUBMITTING"
    UNKNOWN = "UNKNOWN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCEL_PENDING = "CANCEL_PENDING"
    CANCELED = "CANCELED"
    REJECTED = "REJECTED"
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"


S = OrderState
TERMINAL = frozenset({S.FILLED, S.CANCELED, S.REJECTED})
# Outcome not known with certainty: entries stay blocked, reservations stay held.
UNCERTAIN = frozenset({S.SUBMITTING, S.UNKNOWN, S.CANCEL_PENDING, S.RECONCILIATION_REQUIRED})
RESTING = frozenset({S.ACKNOWLEDGED, S.PARTIALLY_FILLED})
NON_TERMINAL = frozenset(OrderState) - TERMINAL
TRANSITIONS: dict[OrderState, frozenset[OrderState]] = {
    S.CREATED: frozenset({S.RESERVED, S.REJECTED, S.RECONCILIATION_REQUIRED}),
    S.RESERVED: frozenset({S.SUBMITTING, S.CANCELED, S.RECONCILIATION_REQUIRED}),
    S.SUBMITTING: frozenset({S.UNKNOWN, S.ACKNOWLEDGED, S.PARTIALLY_FILLED, S.FILLED, S.CANCELED, S.REJECTED,
                             S.RECONCILIATION_REQUIRED}),
    S.UNKNOWN: frozenset({S.ACKNOWLEDGED, S.PARTIALLY_FILLED, S.FILLED, S.CANCELED, S.REJECTED,
                          S.RECONCILIATION_REQUIRED}),
    S.ACKNOWLEDGED: frozenset({S.PARTIALLY_FILLED, S.FILLED, S.CANCEL_PENDING, S.CANCELED, S.REJECTED,
                               S.RECONCILIATION_REQUIRED}),
    S.PARTIALLY_FILLED: frozenset({S.FILLED, S.CANCEL_PENDING, S.CANCELED, S.RECONCILIATION_REQUIRED}),
    S.CANCEL_PENDING: frozenset({S.CANCELED, S.FILLED, S.RECONCILIATION_REQUIRED}),
    S.RECONCILIATION_REQUIRED: frozenset({S.ACKNOWLEDGED, S.PARTIALLY_FILLED, S.FILLED, S.CANCELED, S.REJECTED}),
    S.FILLED: frozenset(),
    S.CANCELED: frozenset(),
    S.REJECTED: frozenset(),
}
EXCHANGE_STATUSES = frozenset({"NEW", "PARTIALLY_FILLED", "FILLED", "CANCELED", "EXPIRED", "REJECTED"})


def to_decimal(value: Any, *, allow_negative: bool = False) -> Decimal:
    """Exact Decimal. Floats are accepted only through their shortest repr (boundary conversion)."""
    try:
        if isinstance(value, bool):
            raise ValueError("bool")
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise LedgerError(f"INVALID_DECIMAL:{value!r}") from exc
    if not result.is_finite() or (result < 0 and not allow_negative):
        raise LedgerError(f"INVALID_DECIMAL:{value!r}")
    return result


def _text(value: Decimal) -> str:
    return format(value, "f")


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class IntentRequest:
    """What the strategy/risk layer wants to send. Quantity must already be exchange-valid."""

    symbol: str
    side: str
    quantity: Decimal
    reference_price: Decimal
    strategy: str
    decision_key: str
    context: Mapping[str, Any] = field(default_factory=dict)
    slippage_buffer: Decimal = Decimal("0.01")
    fee_buffer: Decimal = Decimal("0.002")
    cash_floor: Decimal = Decimal("0")


@dataclass(frozen=True)
class FillObservation:
    fill_id: str
    quantity: Decimal
    price: Decimal
    quote: Decimal
    fee: Decimal | None
    fee_asset: str | None


@dataclass(frozen=True)
class OrderObservation:
    client_order_id: str
    exchange_order_id: str
    symbol: str
    side: str
    status: str
    original_quantity: Decimal
    executed_quantity: Decimal
    cumulative_quote: Decimal
    fills: tuple[FillObservation, ...] = ()
    fills_complete: bool = True

    def digest(self) -> str:
        payload = {
            "c": self.client_order_id, "o": self.exchange_order_id, "s": self.symbol, "d": self.side,
            "st": self.status, "q": _text(self.original_quantity), "e": _text(self.executed_quantity),
            "cq": _text(self.cumulative_quote), "fc": self.fills_complete,
            "f": sorted((f.fill_id, _text(f.quantity), _text(f.price), _text(f.quote),
                         None if f.fee is None else _text(f.fee), f.fee_asset) for f in self.fills),
        }
        return hashlib.sha256(_json(payload).encode()).hexdigest()


@dataclass(frozen=True)
class IntentRecord:
    id: str
    decision_key: str
    client_order_id: str
    symbol: str
    side: str
    strategy: str
    context: dict[str, Any]
    state: OrderState
    reason: str
    quantity: Decimal
    reference_price: Decimal
    reserve_asset: str
    reserved: Decimal
    consumed: Decimal
    held: Decimal
    exchange_order_id: str | None
    attempts: int
    executed_quantity: Decimal
    cumulative_quote: Decimal
    base_delta: Decimal
    quote_delta: Decimal
    fees: dict[str, Decimal]
    accounting_complete: bool
    not_found_count: int
    first_not_found_at: str | None
    submitted_at: str | None
    position_applied_at: str | None
    created_at: str
    updated_at: str

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL

    @property
    def base_asset(self) -> str:
        return self.symbol.split("/")[0]

    @property
    def quote_asset(self) -> str:
        return self.symbol.split("/")[1]


_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS intents(
 id TEXT PRIMARY KEY,
 decision_key TEXT NOT NULL UNIQUE,
 client_order_id TEXT NOT NULL UNIQUE,
 symbol TEXT NOT NULL,
 side TEXT NOT NULL CHECK(side IN ('BUY','SELL')),
 strategy TEXT NOT NULL,
 context TEXT NOT NULL,
 quantity TEXT NOT NULL,
 reference_price TEXT NOT NULL,
 reserve_asset TEXT NOT NULL,
 reserved TEXT NOT NULL,
 consumed TEXT NOT NULL DEFAULT '0',
 held TEXT NOT NULL DEFAULT '0',
 state TEXT NOT NULL,
 reason TEXT NOT NULL DEFAULT '',
 exchange_order_id TEXT UNIQUE,
 attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts IN (0,1)),
 executed_qty TEXT NOT NULL DEFAULT '0',
 cumulative_quote TEXT NOT NULL DEFAULT '0',
 base_delta TEXT NOT NULL DEFAULT '0',
 quote_delta TEXT NOT NULL DEFAULT '0',
 fees TEXT NOT NULL DEFAULT '{}',
 accounting_complete INTEGER NOT NULL DEFAULT 1,
 last_observation TEXT,
 not_found_count INTEGER NOT NULL DEFAULT 0,
 first_not_found_at TEXT,
 submitted_at TEXT,
 position_applied_at TEXT,
 created_at TEXT NOT NULL,
 updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS transitions(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 intent_id TEXT NOT NULL REFERENCES intents(id),
 from_state TEXT, to_state TEXT NOT NULL, at TEXT NOT NULL, reason TEXT NOT NULL, detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS fills(
 symbol TEXT NOT NULL, fill_id TEXT NOT NULL, intent_id TEXT NOT NULL REFERENCES intents(id),
 payload TEXT NOT NULL, PRIMARY KEY(symbol, fill_id));
CREATE TABLE IF NOT EXISTS anomalies(
 id INTEGER PRIMARY KEY AUTOINCREMENT, intent_id TEXT REFERENCES intents(id),
 kind TEXT NOT NULL, detail TEXT NOT NULL, at TEXT NOT NULL,
 cleared_at TEXT, cleared_by TEXT, clear_note TEXT);
CREATE TABLE IF NOT EXISTS events(
 id INTEGER PRIMARY KEY AUTOINCREMENT, intent_id TEXT, at TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS intents_attempt_never_reset BEFORE UPDATE OF attempts ON intents
 WHEN OLD.attempts=1 AND NEW.attempts=0 BEGIN SELECT RAISE(ABORT,'DISPATCH_CLAIM_IS_IRREVERSIBLE'); END;
CREATE TRIGGER IF NOT EXISTS intents_terminal_is_final BEFORE UPDATE OF state ON intents
 WHEN OLD.state IN ('FILLED','CANCELED','REJECTED') AND NEW.state<>OLD.state BEGIN SELECT RAISE(ABORT,'TERMINAL_STATE_IS_FINAL'); END;
CREATE TRIGGER IF NOT EXISTS intents_no_delete BEFORE DELETE ON intents BEGIN SELECT RAISE(ABORT,'INTENTS_ARE_APPEND_ONLY'); END;
"""


def default_ledger_path() -> Path:
    configured = os.getenv("ORDER_INTENT_DB_PATH")
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[1] / "data" / "order_intents" / "order_intents.sqlite3"


class OrderIntentLedger:
    """Transactional intent + reservation ledger. Every public method is one BEGIN IMMEDIATE transaction."""

    def __init__(self, path: str | Path | None = None, *, clock: Callable[[], datetime] = utc_now,
                 fault: Callable[[str], None] | None = None) -> None:
        self.path = Path(path) if path is not None else default_ledger_path()
        self._clock = clock
        self._fault = fault
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    # ------------------------------------------------------------------ infrastructure
    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.path), timeout=30, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA synchronous=FULL")
        return connection

    def _initialize(self) -> None:
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            for statement in _split_statements(_SCHEMA):
                connection.execute(statement)
            row = connection.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
            if row is None:
                connection.execute("INSERT INTO meta(key,value) VALUES('schema_version',?)", (SCHEMA_VERSION,))
                connection.execute("INSERT INTO meta(key,value) VALUES('ledger_id',?)", (uuid.uuid4().hex,))
            elif row[0] != SCHEMA_VERSION:
                raise LedgerError("UNSUPPORTED_LEDGER_SCHEMA")
            connection.execute("COMMIT")
        except BaseException:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            self._hit("before_commit")
            connection.execute("COMMIT")
        except BaseException:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

    def _hit(self, stage: str) -> None:
        if self._fault is not None:
            self._fault(stage)

    def _now(self) -> str:
        return self._clock().astimezone(timezone.utc).isoformat()

    def _event(self, c: sqlite3.Connection, intent_id: str | None, kind: str, detail: Any) -> None:
        c.execute("INSERT INTO events(intent_id,at,kind,detail) VALUES(?,?,?,?)",
                  (intent_id, self._now(), kind, _json(detail)))

    @staticmethod
    def _client_id(intent_id: str, side: str) -> str:
        return f"ct{side[0].lower()}-{hashlib.sha256(intent_id.encode()).hexdigest()[:28]}"

    @staticmethod
    def _record(row: sqlite3.Row) -> IntentRecord:
        return IntentRecord(
            id=row["id"], decision_key=row["decision_key"], client_order_id=row["client_order_id"],
            symbol=row["symbol"], side=row["side"], strategy=row["strategy"], context=json.loads(row["context"]),
            state=OrderState(row["state"]), reason=row["reason"], quantity=Decimal(row["quantity"]),
            reference_price=Decimal(row["reference_price"]), reserve_asset=row["reserve_asset"],
            reserved=Decimal(row["reserved"]), consumed=Decimal(row["consumed"]), held=Decimal(row["held"]),
            exchange_order_id=row["exchange_order_id"], attempts=int(row["attempts"]),
            executed_quantity=Decimal(row["executed_qty"]), cumulative_quote=Decimal(row["cumulative_quote"]),
            base_delta=Decimal(row["base_delta"]), quote_delta=Decimal(row["quote_delta"]),
            fees={k: Decimal(v) for k, v in json.loads(row["fees"]).items()},
            accounting_complete=bool(row["accounting_complete"]), not_found_count=int(row["not_found_count"]),
            first_not_found_at=row["first_not_found_at"], submitted_at=row["submitted_at"],
            position_applied_at=row["position_applied_at"], created_at=row["created_at"], updated_at=row["updated_at"],
        )

    def _row(self, c: sqlite3.Connection, intent_id: str) -> sqlite3.Row:
        row = c.execute("SELECT * FROM intents WHERE id=?", (intent_id,)).fetchone()
        if row is None:
            raise LedgerError("UNKNOWN_INTENT")
        return row

    def _move(self, c: sqlite3.Connection, row: sqlite3.Row, target: OrderState, reason: str,
              detail: Mapping[str, Any] | None = None) -> None:
        current = OrderState(row["state"])
        if target == current:
            return
        if target not in TRANSITIONS[current]:
            raise LedgerError(f"INVALID_TRANSITION:{current.value}->{target.value}")
        c.execute("UPDATE intents SET state=?,reason=?,updated_at=? WHERE id=?",
                  (target.value, reason, self._now(), row["id"]))
        c.execute("INSERT INTO transitions(intent_id,from_state,to_state,at,reason,detail) VALUES(?,?,?,?,?,?)",
                  (row["id"], current.value, target.value, self._now(), reason, _json(detail or {})))

    def _anomaly(self, c: sqlite3.Connection, intent_id: str | None, kind: str, detail: Any) -> None:
        c.execute("INSERT INTO anomalies(intent_id,kind,detail,at) VALUES(?,?,?,?)",
                  (intent_id, kind, _json(detail), self._now()))

    def _held_total(self, c: sqlite3.Connection, asset: str, *, symbol: str | None = None) -> Decimal:
        total = Decimal(0)
        query = "SELECT held FROM intents WHERE reserve_asset=? AND state NOT IN ('FILLED','CANCELED','REJECTED')"
        params: tuple[Any, ...] = (asset,)
        if symbol is not None:
            query += " AND symbol=?"
            params += (symbol,)
        for (held,) in c.execute(query, params):
            total += Decimal(held)
        return total

    # ------------------------------------------------------------------ blocking rules
    def _entry_block(self, c: sqlite3.Connection, symbol: str) -> str | None:
        if c.execute("SELECT value FROM meta WHERE key='frozen'").fetchone():
            return "LEDGER_FROZEN"
        if c.execute("SELECT 1 FROM anomalies WHERE cleared_at IS NULL LIMIT 1").fetchone():
            return "OPEN_ANOMALY"
        row = c.execute("SELECT id,state FROM intents WHERE state IN ('SUBMITTING','UNKNOWN','CANCEL_PENDING',"
                        "'RECONCILIATION_REQUIRED') LIMIT 1").fetchone()
        if row:
            return f"UNCERTAIN_ORDER:{row['state']}:{row['id']}"
        row = c.execute("SELECT id FROM intents WHERE side='BUY' AND symbol=? AND state NOT IN "
                        "('FILLED','CANCELED','REJECTED') LIMIT 1", (symbol,)).fetchone()
        if row:
            return f"ACTIVE_BUY_SAME_SYMBOL:{row['id']}"
        row = c.execute("SELECT id FROM intents WHERE position_applied_at IS NULL AND executed_qty<>'0' "
                        "AND state IN ('FILLED','CANCELED') LIMIT 1").fetchone()
        if row:
            return f"FILLS_NOT_APPLIED_TO_POSITION:{row['id']}"
        return None

    def _exit_block(self, c: sqlite3.Connection, symbol: str) -> str | None:
        row = c.execute("SELECT id,state FROM intents WHERE symbol=? AND state IN ('SUBMITTING','UNKNOWN',"
                        "'CANCEL_PENDING','RECONCILIATION_REQUIRED') LIMIT 1", (symbol,)).fetchone()
        if row:
            return f"UNCERTAIN_ORDER:{row['state']}:{row['id']}"
        row = c.execute("SELECT id FROM intents WHERE side='SELL' AND symbol=? AND state NOT IN "
                        "('FILLED','CANCELED','REJECTED') LIMIT 1", (symbol,)).fetchone()
        if row:
            return f"ACTIVE_SELL_SAME_SYMBOL:{row['id']}"
        row = c.execute("SELECT id FROM intents WHERE symbol=? AND position_applied_at IS NULL AND executed_qty<>'0' "
                        "AND state IN ('FILLED','CANCELED')", (symbol,)).fetchone()
        if row:
            return f"FILLS_NOT_APPLIED_TO_POSITION:{row['id']}"
        return None

    def entry_block_reason(self, symbol: str) -> str | None:
        with self._tx() as c:
            return self._entry_block(c, symbol)

    def exit_block_reason(self, symbol: str) -> str | None:
        with self._tx() as c:
            return self._exit_block(c, symbol)

    # ------------------------------------------------------------------ intent creation
    def create_intent(self, request: IntentRequest, *, available: Any) -> IntentRecord:
        """Atomically persist intent (CREATED->RESERVED) and reserve capital/inventory.

        `available` is the exchange-free quote (BUY) or free base inventory (SELL) observed by the caller.
        Same decision_key returns the existing intent (local deduplication, no second reservation).
        """
        side = request.side.upper()
        if side not in ("BUY", "SELL") or not re.fullmatch(r"[A-Z0-9]{2,20}/[A-Z0-9]{2,20}", request.symbol):
            raise LedgerError("INVALID_REQUEST")
        if not request.decision_key or len(request.decision_key) > 200 or not request.strategy:
            raise LedgerError("INVALID_REQUEST")
        quantity, price = to_decimal(request.quantity).normalize(), to_decimal(request.reference_price)
        free = to_decimal(available)
        if quantity <= 0 or price <= 0:
            raise LedgerError("INVALID_REQUEST")
        base, quote = request.symbol.split("/")
        notional = quantity * price
        if side == "BUY":
            reserve_asset = quote
            reserved = notional * (1 + to_decimal(request.slippage_buffer)) * (1 + to_decimal(request.fee_buffer))
        else:
            reserve_asset, reserved = base, quantity
        floor = to_decimal(request.cash_floor) if side == "BUY" else Decimal(0)
        context = _json(dict(request.context))
        with self._tx() as c:
            existing = c.execute("SELECT * FROM intents WHERE decision_key=?", (request.decision_key,)).fetchone()
            if existing is not None:
                if (existing["symbol"], existing["side"], existing["quantity"]) != (request.symbol, side, _text(quantity)):
                    raise LedgerError("DECISION_KEY_PAYLOAD_CONFLICT")
                return self._record(existing)
            block = self._entry_block(c, request.symbol) if side == "BUY" else self._exit_block(c, request.symbol)
            if block:
                self._event(c, None, "ENTRY_BLOCKED" if side == "BUY" else "EXIT_BLOCKED",
                            {"decision_key": request.decision_key, "reason": block})
                c.execute("COMMIT")
                raise EntryBlocked(block)
            intent_id = uuid.uuid4().hex
            client_id = self._client_id(intent_id, side)
            if not CLIENT_ID_RE.fullmatch(client_id):
                raise LedgerError("INVALID_CLIENT_ORDER_ID")
            now = self._now()
            c.execute(
                "INSERT INTO intents(id,decision_key,client_order_id,symbol,side,strategy,context,quantity,"
                "reference_price,reserve_asset,reserved,held,state,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (intent_id, request.decision_key, client_id, request.symbol, side, request.strategy, context,
                 _text(quantity), _text(price), reserve_asset, _text(reserved), "0", S.CREATED.value, now, now))
            c.execute("INSERT INTO transitions(intent_id,from_state,to_state,at,reason,detail) VALUES(?,?,?,?,?,?)",
                      (intent_id, None, S.CREATED.value, now, "INTENT_CREATED", _json({"decision_key": request.decision_key})))
            self._hit("after_intent_insert")
            row = self._row(c, intent_id)
            unreserved = free - self._held_total(c, reserve_asset) - floor
            if unreserved < reserved:
                self._move(c, row, S.REJECTED, "INSUFFICIENT_UNRESERVED_FUNDS",
                           {"available": _text(free), "held": _text(self._held_total(c, reserve_asset)),
                            "floor": _text(floor), "needed": _text(reserved)})
            else:
                c.execute("UPDATE intents SET held=? WHERE id=?", (_text(reserved), intent_id))
                self._move(c, row, S.RESERVED, "RESOURCE_RESERVED",
                           {"asset": reserve_asset, "amount": _text(reserved)})
            self._hit("before_create_commit")
            return self._record(self._row(c, intent_id))

    # ------------------------------------------------------------------ dispatch
    def claim_dispatch(self, intent_id: str) -> IntentRecord | None:
        """Irreversible permission to send. None means: do NOT send (already claimed or not RESERVED)."""
        with self._tx() as c:
            row = self._row(c, intent_id)
            if OrderState(row["state"]) != S.RESERVED or row["attempts"]:
                return None
            self._move(c, row, S.SUBMITTING, "DISPATCH_CLAIMED", {"client_order_id": row["client_order_id"]})
            c.execute("UPDATE intents SET attempts=1,submitted_at=? WHERE id=?", (self._now(), intent_id))
            self._hit("before_claim_commit")
            return self._record(self._row(c, intent_id))

    def abort_never_dispatched(self, intent_id: str, reason: str) -> IntentRecord:
        """Release a reservation ONLY if no dispatch claim ever existed (provably never sent)."""
        with self._tx() as c:
            row = self._row(c, intent_id)
            if OrderState(row["state"]) in TERMINAL:
                return self._record(row)
            if row["attempts"] or OrderState(row["state"]) not in (S.CREATED, S.RESERVED):
                raise LedgerError("NO_RELEASE_AFTER_DISPATCH_CLAIM")
            if OrderState(row["state"]) == S.CREATED:
                self._move(c, row, S.REJECTED, reason)
            else:
                self._move(c, row, S.CANCELED, reason)
            c.execute("UPDATE intents SET held='0' WHERE id=?", (intent_id,))
            return self._record(self._row(c, intent_id))

    def release_stale_reservations(self, older_than: timedelta) -> list[IntentRecord]:
        """Crash-before-send recovery: RESERVED intents with no dispatch claim are provably unsent."""
        cutoff = (self._clock().astimezone(timezone.utc) - older_than).isoformat()
        with self._tx() as c:
            ids = [r["id"] for r in c.execute(
                "SELECT id FROM intents WHERE state IN ('CREATED','RESERVED') AND attempts=0 AND updated_at<=?", (cutoff,))]
        return [self.abort_never_dispatched(i, "NEVER_DISPATCHED_STALE_RESERVATION") for i in ids]

    def record_submission_error(self, intent_id: str, *, definitive_rejection: bool, reason: str) -> IntentRecord:
        """Definitive = the exchange ANSWERED with an explicit rejection. Anything else is UNKNOWN."""
        with self._tx() as c:
            row = self._row(c, intent_id)
            state = OrderState(row["state"])
            if state != S.SUBMITTING:
                self._event(c, intent_id, "LATE_SUBMISSION_ERROR", {"reason": reason, "state": state.value})
                return self._record(row)
            if definitive_rejection:
                self._move(c, row, S.REJECTED, reason)
                c.execute("UPDATE intents SET held='0' WHERE id=?", (intent_id,))
            else:
                self._move(c, row, S.UNKNOWN, reason)
            return self._record(self._row(c, intent_id))

    def mark_unknown_if_in_flight(self, intent_id: str, reason: str, *, grace: timedelta = timedelta(seconds=0)) -> IntentRecord:
        """SUBMITTING older than `grace` (e.g. after restart) -> UNKNOWN. Reservation untouched."""
        with self._tx() as c:
            row = self._row(c, intent_id)
            submitted = row["submitted_at"]
            if (OrderState(row["state"]) == S.SUBMITTING and submitted
                    and self._clock().astimezone(timezone.utc) - datetime.fromisoformat(submitted) >= grace):
                self._move(c, row, S.UNKNOWN, reason)
            return self._record(self._row(c, intent_id))

    def request_cancel(self, intent_id: str) -> IntentRecord:
        with self._tx() as c:
            row = self._row(c, intent_id)
            self._move(c, row, S.CANCEL_PENDING, "CANCEL_REQUESTED")
            return self._record(self._row(c, intent_id))

    def note_not_found(self, intent_id: str) -> IntentRecord:
        """Exchange lookup returned nothing. This is NEVER proof of absence; counters only."""
        with self._tx() as c:
            row = self._row(c, intent_id)
            c.execute("UPDATE intents SET not_found_count=not_found_count+1,"
                      "first_not_found_at=COALESCE(first_not_found_at,?) WHERE id=?", (self._now(), intent_id))
            self._event(c, intent_id, "LOOKUP_NOT_FOUND", {"state": row["state"]})
            return self._record(self._row(c, intent_id))

    def require_reconciliation(self, intent_id: str, reason: str, evidence: Any = None) -> IntentRecord:
        with self._tx() as c:
            row = self._row(c, intent_id)
            if OrderState(row["state"]) in TERMINAL or OrderState(row["state"]) == S.RECONCILIATION_REQUIRED:
                self._anomaly(c, intent_id, "EVIDENCE_CONFLICT_AFTER_TERMINAL" if OrderState(row["state"]) in TERMINAL
                              else "REPEATED_RECONCILIATION_REQUEST", {"reason": reason, "evidence": evidence})
                return self._record(row)
            self._move(c, row, S.RECONCILIATION_REQUIRED, reason, {"evidence": evidence})
            self._anomaly(c, intent_id, "RECONCILIATION_REQUIRED", {"reason": reason})
            return self._record(self._row(c, intent_id))

    # ------------------------------------------------------------------ evidence
    def record_anomaly(self, intent_id: str | None, kind: str, detail: Any = None) -> None:
        """Open a blocking anomaly (cleared only by an operator through clear_anomaly)."""
        with self._tx() as c:
            self._anomaly(c, intent_id, kind, detail or {})

    def record_observation(self, intent_id: str, obs: OrderObservation, *, resolving_by: str | None = None) -> IntentRecord:
        """Apply exchange evidence idempotently. Conflicts never mutate money: they require reconciliation."""
        digest = obs.digest()
        with self._tx() as c:
            row = self._row(c, intent_id)
            state = OrderState(row["state"])
            if row["last_observation"] == digest:
                return self._record(row)
            if state == S.RECONCILIATION_REQUIRED and resolving_by is None:
                self._event(c, intent_id, "OBSERVATION_IGNORED_RECONCILIATION_REQUIRED", {"digest": digest})
                return self._record(row)
            try:
                plan = self._plan_observation(c, row, obs)
            except _Stale as stale:
                self._event(c, intent_id, "STALE_OBSERVATION", {"reason": str(stale), "digest": digest})
                return self._record(row)
            except _Conflict as conflict:
                c.execute("UPDATE intents SET last_observation=? WHERE id=?", (digest, intent_id))
                self._event(c, intent_id, "EVIDENCE_CONFLICT", {"reason": str(conflict), "observation": digest})
                if state in TERMINAL:
                    self._anomaly(c, intent_id, "EVIDENCE_CONFLICT_AFTER_TERMINAL", {"reason": str(conflict)})
                    c.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('frozen',?)", (f"{intent_id}:{conflict}",))
                else:
                    self._move(c, row, S.RECONCILIATION_REQUIRED, f"EVIDENCE_CONFLICT:{conflict}")
                    self._anomaly(c, intent_id, "EVIDENCE_CONFLICT", {"reason": str(conflict)})
                return self._record(self._row(c, intent_id))
            for fill in plan.new_fills:
                c.execute("INSERT INTO fills(symbol,fill_id,intent_id,payload) VALUES(?,?,?,?)",
                          (obs.symbol, fill.fill_id, intent_id, _fill_payload(fill)))
            self._hit("after_fills_insert")
            target = plan.state
            if state == S.RECONCILIATION_REQUIRED and resolving_by:
                self._event(c, intent_id, "RECONCILIATION_RESOLVED", {"by": resolving_by, "to": target.value})
            self._move(c, row, target, plan.reason, {"digest": digest, "executed": _text(plan.executed)})
            held = Decimal(0) if target in TERMINAL else max(Decimal(0), Decimal(row["reserved"]) - plan.consumed)
            c.execute(
                "UPDATE intents SET exchange_order_id=?,last_observation=?,executed_qty=?,cumulative_quote=?,"
                "base_delta=?,quote_delta=?,fees=?,accounting_complete=?,consumed=?,held=?,updated_at=? WHERE id=?",
                (obs.exchange_order_id, digest, _text(plan.executed), _text(plan.cumulative_quote),
                 _text(plan.base_delta), _text(plan.quote_delta), _json({k: _text(v) for k, v in plan.fees.items()}),
                 int(plan.complete), _text(plan.consumed), _text(held), self._now(), intent_id))
            if plan.consumed > Decimal(row["reserved"]):
                self._anomaly(c, intent_id, "RESERVATION_OVERRUN",
                              {"reserved": row["reserved"], "consumed": _text(plan.consumed)})
            if not plan.complete and plan.executed > 0:
                self._anomaly(c, intent_id, "FILLS_OR_FEES_INCOMPLETE", {"executed": _text(plan.executed)})
            if plan.complete:
                c.execute("UPDATE anomalies SET cleared_at=?,cleared_by='system',clear_note='ACCOUNTING_COMPLETED' "
                          "WHERE intent_id=? AND kind='FILLS_OR_FEES_INCOMPLETE' AND cleared_at IS NULL",
                          (self._now(), intent_id))
            if state == S.RECONCILIATION_REQUIRED and resolving_by:
                c.execute("UPDATE anomalies SET cleared_at=?,cleared_by=?,clear_note='RESOLVED_WITH_EXCHANGE_EVIDENCE' "
                          "WHERE intent_id=? AND cleared_at IS NULL", (self._now(), resolving_by, intent_id))
            self._event(c, intent_id, "OBSERVATION", {"digest": digest, "state": target.value})
            return self._record(self._row(c, intent_id))

    def _plan_observation(self, c: sqlite3.Connection, row: sqlite3.Row, obs: OrderObservation) -> "_Plan":
        state = OrderState(row["state"])
        if (obs.client_order_id != row["client_order_id"] or obs.symbol != row["symbol"] or obs.side != row["side"]):
            raise _Conflict("ORDER_IDENTITY_MISMATCH")
        if not obs.exchange_order_id or len(obs.exchange_order_id) > 100:
            raise _Conflict("MISSING_EXCHANGE_ORDER_ID")
        if row["exchange_order_id"] and row["exchange_order_id"] != obs.exchange_order_id:
            raise _Conflict("EXCHANGE_ORDER_ID_CHANGED")
        owner = c.execute("SELECT id FROM intents WHERE exchange_order_id=? AND id<>?",
                          (obs.exchange_order_id, row["id"])).fetchone()
        if owner:
            raise _Conflict("ORDER_ID_OWNED_BY_ANOTHER_INTENT")
        if not row["attempts"]:
            raise _Conflict("EVIDENCE_FOR_NEVER_DISPATCHED_INTENT")
        if obs.status not in EXCHANGE_STATUSES:
            raise _Conflict("UNKNOWN_EXCHANGE_STATUS")
        quantity = Decimal(row["quantity"])
        if obs.original_quantity != quantity:
            raise _Conflict("ORIGINAL_QUANTITY_MISMATCH")
        executed, cumulative = obs.executed_quantity, obs.cumulative_quote
        if executed < 0 or cumulative < 0 or executed > quantity:
            raise _Conflict("EXECUTED_OUT_OF_RANGE")
        stored = Decimal(row["executed_qty"])
        rank = {"NEW": 0, "PARTIALLY_FILLED": 1}
        if state in TERMINAL:
            terminal_status = {S.FILLED: {"FILLED"}, S.CANCELED: {"CANCELED", "EXPIRED"}, S.REJECTED: {"REJECTED"}}[state]
            if obs.status in rank:
                raise _Stale("NON_TERMINAL_AFTER_TERMINAL")
            if obs.status not in terminal_status or executed != stored:
                raise _Conflict("TERMINAL_CONTRADICTION")
        elif executed < stored:
            raise _Stale("EXECUTED_BELOW_RECORDED")
        if obs.status == "FILLED" and executed != quantity:
            raise _Conflict("FILLED_QUANTITY_MISMATCH")
        if obs.status in ("NEW", "REJECTED") and executed != 0:
            raise _Conflict("ZERO_FILL_STATUS_CONFLICT")
        if obs.status == "PARTIALLY_FILLED" and not (0 < executed < quantity):
            raise _Conflict("PARTIAL_QUANTITY_MISMATCH")
        base, quote = row["symbol"].split("/")
        stored_fills = {r["fill_id"]: r["payload"] for r in c.execute(
            "SELECT fill_id,payload FROM fills WHERE intent_id=?", (row["id"],))}
        seen: dict[str, FillObservation] = {}
        new_fills: list[FillObservation] = []
        for fill in obs.fills:
            if not fill.fill_id or len(fill.fill_id) > 100 or fill.quantity <= 0 or fill.quote <= 0 or fill.price <= 0:
                raise _Conflict("INVALID_FILL")
            if fill.fill_id in seen:
                if _fill_payload(seen[fill.fill_id]) != _fill_payload(fill):
                    raise _Conflict("DUPLICATE_FILL_CONFLICT")
                continue
            seen[fill.fill_id] = fill
            owner_row = c.execute("SELECT intent_id,payload FROM fills WHERE symbol=? AND fill_id=?",
                                  (obs.symbol, fill.fill_id)).fetchone()
            if owner_row:
                if owner_row["intent_id"] != row["id"]:
                    raise _Conflict("FILL_OWNED_BY_ANOTHER_INTENT")
                if owner_row["payload"] != _fill_payload(fill):
                    raise _Conflict("FILL_PAYLOAD_CHANGED")
            else:
                new_fills.append(fill)
        if obs.fills_complete:
            if sum((f.quantity for f in seen.values()), Decimal(0)) != executed:
                raise _Conflict("FILL_QUANTITY_TOTAL_MISMATCH")
            if abs(sum((f.quote for f in seen.values()), Decimal(0)) - cumulative) > FILL_TOLERANCE * max(1, len(seen)):
                raise _Conflict("FILL_QUOTE_TOTAL_MISMATCH")
            missing = [k for k in stored_fills if k not in seen]
            if missing:
                raise _Conflict("PREVIOUS_FILL_OMITTED")
        all_fills = dict(seen)
        if not obs.fills_complete:
            for fill_id, payload in stored_fills.items():
                all_fills.setdefault(fill_id, _fill_from_payload(payload))
        complete = obs.fills_complete and (executed == 0 or bool(all_fills))
        fees: dict[str, Decimal] = {}
        fills_qty = fills_quote = Decimal(0)
        for fill in all_fills.values():
            fills_qty += fill.quantity
            fills_quote += fill.quote
            if fill.fee is None or not fill.fee_asset:
                complete = False
                continue
            fees[fill.fee_asset] = fees.get(fill.fee_asset, Decimal(0)) + fill.fee
        if fills_qty != executed and all_fills:
            complete = False
        base_fee, quote_fee = fees.get(base, Decimal(0)), fees.get(quote, Decimal(0))
        if base_fee > executed:
            raise _Conflict("BASE_FEE_EXCEEDS_EXECUTED")
        if row["side"] == "BUY":
            base_delta, quote_delta = executed - base_fee, -(cumulative + quote_fee)
            consumed = -quote_delta
        else:
            base_delta, quote_delta = -(executed + base_fee), cumulative - quote_fee
            consumed = -base_delta
        mapping = {"NEW": S.ACKNOWLEDGED, "PARTIALLY_FILLED": S.PARTIALLY_FILLED, "FILLED": S.FILLED,
                   "CANCELED": S.CANCELED, "EXPIRED": S.CANCELED, "REJECTED": S.REJECTED}
        target = mapping[obs.status]
        if state == S.CANCEL_PENDING and target in (S.ACKNOWLEDGED, S.PARTIALLY_FILLED):
            target = S.CANCEL_PENDING
        if state in (S.ACKNOWLEDGED, S.PARTIALLY_FILLED) and target == S.ACKNOWLEDGED:
            target = state
        if target != state and target not in TRANSITIONS[state]:
            raise _Conflict(f"INVALID_TRANSITION:{state.value}->{target.value}")
        return _Plan(target, f"OBSERVED_{obs.status}", executed, cumulative, base_delta, quote_delta, fees,
                     complete, consumed, tuple(new_fills))

    def mark_position_applied(self, intent_id: str) -> IntentRecord:
        """Record, exactly once, that fills reached the position/ownership state."""
        with self._tx() as c:
            row = self._row(c, intent_id)
            if row["position_applied_at"] is None:
                if OrderState(row["state"]) not in TERMINAL:
                    raise LedgerError("INTENT_NOT_TERMINAL")
                c.execute("UPDATE intents SET position_applied_at=? WHERE id=?", (self._now(), intent_id))
                self._event(c, intent_id, "POSITION_APPLIED", {})
            return self._record(self._row(c, intent_id))

    def resolve_reconciliation(self, intent_id: str, *, operator: str, observation: OrderObservation | None = None,
                               no_execution_evidence: Mapping[str, Any] | None = None) -> IntentRecord:
        """Only exit from RECONCILIATION_REQUIRED: consistent exchange evidence or attested absence."""
        if not operator.strip():
            raise LedgerError("OPERATOR_REQUIRED")
        if observation is not None:
            return self.record_observation(intent_id, observation, resolving_by=operator)
        required = ("checked_order_by_client_id", "checked_open_orders", "checked_trade_history", "checked_balance_delta")
        evidence = dict(no_execution_evidence or {})
        if not all(evidence.get(key) is True for key in required):
            raise LedgerError("INSUFFICIENT_ABSENCE_EVIDENCE")
        with self._tx() as c:
            row = self._row(c, intent_id)
            if OrderState(row["state"]) != S.RECONCILIATION_REQUIRED or Decimal(row["executed_qty"]) != 0:
                raise LedgerError("NOT_RESOLVABLE_AS_NO_EXECUTION")
            self._move(c, row, S.REJECTED, "OPERATOR_ATTESTED_NO_EXECUTION", {"operator": operator, "evidence": evidence})
            c.execute("UPDATE intents SET held='0' WHERE id=?", (intent_id,))
            c.execute("UPDATE anomalies SET cleared_at=?,cleared_by=?,clear_note=? WHERE intent_id=? AND cleared_at IS NULL",
                      (self._now(), operator, "NO_EXECUTION_ATTESTED", intent_id))
            return self._record(self._row(c, intent_id))

    def clear_anomaly(self, anomaly_id: int, *, operator: str, note: str) -> None:
        if not operator.strip() or not note.strip():
            raise LedgerError("OPERATOR_AND_NOTE_REQUIRED")
        with self._tx() as c:
            c.execute("UPDATE anomalies SET cleared_at=?,cleared_by=?,clear_note=? WHERE id=? AND cleared_at IS NULL",
                      (self._now(), operator, note, anomaly_id))
            if not c.execute("SELECT 1 FROM anomalies WHERE cleared_at IS NULL").fetchone():
                c.execute("DELETE FROM meta WHERE key='frozen'")

    # ------------------------------------------------------------------ queries
    def get(self, intent_id: str) -> IntentRecord:
        with self._tx() as c:
            return self._record(self._row(c, intent_id))

    def find(self, *, client_order_id: str | None = None, decision_key: str | None = None) -> IntentRecord | None:
        with self._tx() as c:
            if client_order_id is not None:
                row = c.execute("SELECT * FROM intents WHERE client_order_id=?", (client_order_id,)).fetchone()
            else:
                row = c.execute("SELECT * FROM intents WHERE decision_key=?", (decision_key,)).fetchone()
            return self._record(row) if row else None

    def list_intents(self, states: Iterable[OrderState] | None = None, *, symbol: str | None = None) -> list[IntentRecord]:
        with self._tx() as c:
            rows = c.execute("SELECT * FROM intents ORDER BY created_at, id").fetchall()
        wanted = set(states) if states is not None else None
        return [r for r in (self._record(x) for x in rows)
                if (wanted is None or r.state in wanted) and (symbol is None or r.symbol == symbol)]

    def unresolved(self) -> list[IntentRecord]:
        with self._tx() as c:
            rows = c.execute("SELECT * FROM intents WHERE state IN ('SUBMITTING','UNKNOWN','ACKNOWLEDGED',"
                             "'PARTIALLY_FILLED','CANCEL_PENDING') ORDER BY created_at,id").fetchall()
        return [self._record(r) for r in rows]

    def pending_position_application(self) -> list[IntentRecord]:
        """Terminal intents whose outcome was not yet applied to trade/position state (once-only marker)."""
        with self._tx() as c:
            rows = c.execute("SELECT * FROM intents WHERE position_applied_at IS NULL AND state IN "
                             "('FILLED','CANCELED','REJECTED') ORDER BY created_at,id").fetchall()
        return [self._record(r) for r in rows]

    def history(self, intent_id: str) -> list[dict[str, Any]]:
        with self._tx() as c:
            return [dict(r) for r in c.execute("SELECT * FROM transitions WHERE intent_id=? ORDER BY id", (intent_id,))]

    def open_anomalies(self) -> list[dict[str, Any]]:
        with self._tx() as c:
            return [dict(r) for r in c.execute("SELECT * FROM anomalies WHERE cleared_at IS NULL ORDER BY id")]

    def held(self, asset: str, *, symbol: str | None = None) -> Decimal:
        with self._tx() as c:
            return self._held_total(c, asset, symbol=symbol)

    def ledger_inventory(self, symbol: str) -> dict[str, Decimal]:
        """Net base/quote movement from FILLED/PARTIAL fills of this ledger (not exchange truth)."""
        base = quote = Decimal(0)
        for record in self.list_intents(symbol=symbol):
            base += record.base_delta
            quote += record.quote_delta
        return {"base": base, "quote": quote}

    def audit(self) -> dict[str, Any]:
        with self._tx() as c:
            frozen = c.execute("SELECT value FROM meta WHERE key='frozen'").fetchone()
            counts = {r[0]: r[1] for r in c.execute("SELECT state,COUNT(*) FROM intents GROUP BY state")}
            return {"frozen": frozen[0] if frozen else None, "states": counts,
                    "open_anomalies": [dict(r) for r in c.execute("SELECT * FROM anomalies WHERE cleared_at IS NULL")]}

    def check_invariants(self) -> bool:
        """Raise LedgerError on any inconsistency between intents, reservations, fills and transitions."""
        with self._tx() as c:
            for row in c.execute("SELECT * FROM intents"):
                state, reserved, held = OrderState(row["state"]), Decimal(row["reserved"]), Decimal(row["held"])
                consumed = Decimal(row["consumed"])
                if not CLIENT_ID_RE.fullmatch(row["client_order_id"]):
                    raise LedgerError("BAD_CLIENT_ID")
                if state in TERMINAL and held != 0:
                    raise LedgerError(f"TERMINAL_HOLD_NOT_RELEASED:{row['id']}")
                if state in (S.RESERVED, S.SUBMITTING, S.UNKNOWN, S.ACKNOWLEDGED, S.PARTIALLY_FILLED, S.CANCEL_PENDING,
                             S.RECONCILIATION_REQUIRED):
                    if held != max(Decimal(0), reserved - consumed) and state != S.RECONCILIATION_REQUIRED:
                        raise LedgerError(f"RESERVATION_MISMATCH:{row['id']}")
                    if held < max(Decimal(0), reserved - consumed):
                        raise LedgerError(f"PREMATURE_RELEASE:{row['id']}")
                if state in (S.SUBMITTING, S.UNKNOWN, S.ACKNOWLEDGED, S.PARTIALLY_FILLED, S.CANCEL_PENDING,
                             S.FILLED) and not row["attempts"]:
                    raise LedgerError(f"STATE_WITHOUT_DISPATCH_CLAIM:{row['id']}")
                chain = c.execute("SELECT from_state,to_state FROM transitions WHERE intent_id=? ORDER BY id",
                                  (row["id"],)).fetchall()
                previous = None
                for step in chain:
                    if step["from_state"] != previous:
                        raise LedgerError(f"BROKEN_TRANSITION_CHAIN:{row['id']}")
                    previous = step["to_state"]
                if previous != row["state"]:
                    raise LedgerError(f"STATE_NOT_IN_HISTORY:{row['id']}")
                if row["accounting_complete"] and Decimal(row["executed_qty"]) > 0:
                    total = sum((Decimal(json.loads(r["payload"])["quantity"]) for r in c.execute(
                        "SELECT payload FROM fills WHERE intent_id=?", (row["id"],))), Decimal(0))
                    if total != Decimal(row["executed_qty"]):
                        raise LedgerError(f"FILL_TOTAL_MISMATCH:{row['id']}")
        return True


@dataclass(frozen=True)
class _Plan:
    state: OrderState
    reason: str
    executed: Decimal
    cumulative_quote: Decimal
    base_delta: Decimal
    quote_delta: Decimal
    fees: dict[str, Decimal]
    complete: bool
    consumed: Decimal
    new_fills: tuple[FillObservation, ...]


class _Conflict(Exception):
    pass


class _Stale(Exception):
    pass


def _fill_payload(fill: FillObservation) -> str:
    return _json({"fill_id": fill.fill_id, "quantity": _text(fill.quantity), "price": _text(fill.price),
                  "quote": _text(fill.quote), "fee": None if fill.fee is None else _text(fill.fee),
                  "fee_asset": fill.fee_asset})


def _fill_from_payload(payload: str) -> FillObservation:
    data = json.loads(payload)
    return FillObservation(data["fill_id"], Decimal(data["quantity"]), Decimal(data["price"]), Decimal(data["quote"]),
                           None if data["fee"] is None else Decimal(data["fee"]), data["fee_asset"])


def _split_statements(script: str) -> list[str]:
    """Split the schema into statements (triggers contain ';' inside BEGIN..END)."""
    statements: list[str] = []
    buffer: list[str] = []
    in_trigger = False
    for line in script.strip().splitlines():
        buffer.append(line)
        stripped = line.strip().upper()
        if stripped.startswith("CREATE TRIGGER"):
            in_trigger = True
        if in_trigger:
            if stripped.endswith("END;"):
                statements.append("\n".join(buffer))
                buffer, in_trigger = [], False
        elif stripped.endswith(";"):
            statements.append("\n".join(buffer))
            buffer = []
    return [s.rstrip().rstrip(";") for s in statements if s.strip()]
