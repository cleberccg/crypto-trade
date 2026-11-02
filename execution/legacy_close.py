"""Opt-in legacy exits. No CLI, credentials, schema creation or background executor.

Only the owning LIVE loop calls tick. Intents survive ambiguous submissions;
an intent is NEVER automatically submitted a second time, even after not-found.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass
from decimal import Decimal, ROUND_CEILING, ROUND_DOWN
from datetime import datetime, timezone
import hashlib
import json
from typing import Any

from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.exc import IntegrityError

from sqlalchemy import Column, DateTime, Integer, MetaData, String, Table, Text, func, select, text


metadata = MetaData()
evidence_text = Text().with_variant(LONGTEXT(), "mysql")
requests = Table(
    "live_legacy_close_requests", metadata,
    Column("trade_id", Integer, primary_key=True),
    Column("request_id", String(64), nullable=False, unique=True),
    Column("payload", evidence_text, nullable=False),
    Column("state", evidence_text, nullable=False),
    mysql_engine="InnoDB",
)
fills = Table(
    "live_legacy_close_fills", metadata,
    Column("symbol", String(24), primary_key=True),
    Column("fill_id", String(64), primary_key=True),
    Column("trade_id", Integer, nullable=False),
    Column("local_order_id", Integer, nullable=False),
    Column("payload", evidence_text, nullable=False),
    Column("recorded_at", DateTime, server_default=func.current_timestamp(), nullable=False),
    mysql_engine="InnoDB",
)
events = Table(
    "live_legacy_close_events", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("trade_id", Integer, nullable=False),
    Column("payload", evidence_text, nullable=False),
    Column("recorded_at", DateTime, server_default=func.current_timestamp(), nullable=False),
    mysql_engine="InnoDB",
)


class Blocked(RuntimeError):
    pass


def dec(value: Any) -> Decimal:
    result = Decimal(str(value))
    if not result.is_finite():
        raise Blocked("NON_FINITE_VALUE")
    return result


def encode(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str, allow_nan=False)


@dataclass(frozen=True)
class CloseRequest:
    request_id: str
    trade_id: int
    quantity: str
    minimum_price: str
    entry_order_id: str
    # Explicit, separately authorized unassigned BNB; never inferred from surplus.
    bnb_budget: str = "0"
    bnb_authorization: str = ""
    minimum_net_profit: str = "0"

    def validate(self):
        if not self.request_id or len(self.request_id) > 64 or self.trade_id <= 0:
            raise Blocked("INVALID_REQUEST_ID")
        if min(dec(self.quantity), dec(self.minimum_price)) <= 0:
            raise Blocked("INVALID_QUANTITY_OR_PRICE")
        if min(dec(self.bnb_budget), dec(self.minimum_net_profit)) < 0:
            raise Blocked("INVALID_BUDGET_OR_PROFIT")
        if not self.entry_order_id:
            raise Blocked("ENTRY_ORDER_REQUIRED")
        if dec(self.bnb_budget) > 0 and not self.bnb_authorization.strip():
            raise Blocked("BNB_AUTHORIZATION_REQUIRED")


class LegacyCloseRepository:
    """Uses the LIVE MySQL engine; installation of metadata is an explicit DBA step."""

    def __init__(self, engine):
        self.engine = engine

    def enqueue(self, request: CloseRequest):
        request.validate()
        payload = encode(asdict(request))
        try:
            with self.engine.begin() as c:
                existing = c.execute(select(requests).where(requests.c.trade_id == request.trade_id)).mappings().first()
                if existing:
                    if existing["payload"] != payload:
                        raise Blocked("TRADE_ALREADY_HAS_AN_INTENT")
                    return
                c.execute(requests.insert().values(trade_id=request.trade_id,
                    request_id=request.request_id, payload=payload,
                    state=encode({"phase": "REQUESTED", "cancel": False})))
                self.audit(c, request.trade_id, {"requested": asdict(request)})
        except IntegrityError:
            # A simultaneous insert may win after our SELECT. Read in a NEW
            # transaction, outside the failed MySQL snapshot/transaction.
            with self.engine.connect() as c:
                existing = c.execute(select(requests).where(requests.c.trade_id == request.trade_id)).mappings().first()
                if existing and existing["payload"] == payload:
                    return
                if existing:
                    raise Blocked("TRADE_ALREADY_HAS_AN_INTENT") from None
                used = c.execute(select(requests.c.trade_id).where(requests.c.request_id == request.request_id)).first()
                if used:
                    raise Blocked("REQUEST_ID_ALREADY_USED") from None
            raise

    def cancel(self, trade_id: int):
        with self.engine.begin() as c:
            row = c.execute(select(requests).where(requests.c.trade_id == trade_id).with_for_update()).mappings().one()
            state = json.loads(row["state"])
            state["cancel"] = True
            self.save(c, trade_id, state)

    @contextmanager
    def worker_lock(self):
        # Connection scoped advisory lock: never use a renewable lease that could
        # expire while a request is in flight. A crashed sender leaves SUBMITTING.
        with self.engine.connect() as c:
            mysql = c.dialect.name == "mysql"
            if not mysql:
                raise Blocked("MYSQL_WORKER_LOCK_REQUIRED")
            engines = c.execute(text("SELECT TABLE_NAME,ENGINE FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME IN ('trades','orders','live_legacy_close_requests','live_legacy_close_fills','live_legacy_close_events')")).all()
            if len(engines) != 5 or any(str(row[1]).upper() != "INNODB" for row in engines):
                raise Blocked("TRANSACTIONAL_SCHEMA_NOT_INSTALLED")
            precise = {"trades": {"quantity", "entry_price", "stake_amount", "exit_price", "pnl", "pnl_pct", "fee", "total_fees_usdt", "gross_pnl", "original_quantity", "entry_fee_usdt", "entry_fee_allocated_usdt", "exit_fee_usdt"},
                       "orders": {"quantity", "filled_quantity", "price", "fee", "fee_usdt", "fee_conversion_price", "base_fee_quantity"}}
            columns = c.execute(text("SELECT TABLE_NAME,COLUMN_NAME,DATA_TYPE FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME IN ('trades','orders')")).all()
            found = {(r[0], r[1]) for r in columns if str(r[2]).lower() in ("double", "decimal")}
            if any((table, column) not in found for table, names in precise.items() for column in names):
                raise Blocked("LEGACY_ACCOUNTING_PRECISION_MIGRATION_REQUIRED")
            large_columns = c.execute(text("SELECT TABLE_NAME,COLUMN_NAME,DATA_TYPE FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME IN ('live_legacy_close_requests','live_legacy_close_fills','live_legacy_close_events')")).all()
            if any(str(r[2]).lower() != "longtext" for r in large_columns if r[1] in ("payload", "state")):
                raise Blocked("LEGACY_EVIDENCE_CAPACITY_MIGRATION_REQUIRED")
            acquired = c.execute(text("SELECT GET_LOCK('crypto:legacy-close',0)")).scalar() == 1
            c.commit()
            try:
                yield acquired
            finally:
                if acquired:
                    c.execute(text("SELECT RELEASE_LOCK('crypto:legacy-close')"))
                    c.commit()

    def list_requests(self):
        with self.engine.connect() as c:
            return [dict(r) for r in c.execute(select(requests)).mappings()]

    def load_trade(self, c, trade_id):
        suffix = " FOR UPDATE" if c.dialect.name == "mysql" else ""
        row = c.execute(text("SELECT * FROM trades WHERE id=:id" + suffix), {"id": trade_id}).mappings().one()
        return dict(row)

    def ownership(self, c, asset):
        rows = c.execute(text("SELECT quantity FROM trades WHERE is_paper=0 AND status IN ('OPEN','DUST') AND symbol LIKE :symbol"),
                         {"symbol": asset + "/%"}).scalars()
        return sum((dec(q) for q in rows), Decimal(0))

    def audit(self, c, trade_id, payload):
        c.execute(events.insert().values(trade_id=trade_id, payload=encode(payload)))

    def save(self, c, trade_id, state):
        c.execute(requests.update().where(requests.c.trade_id == trade_id).values(state=encode(state)))

    def checkpoint(self, trade_id, state):
        with self.engine.begin() as c:
            # Preserve cancellation requested concurrently by an operator.
            row = c.execute(select(requests.c.state).where(requests.c.trade_id == trade_id).with_for_update()).scalar_one()
            durable = json.loads(row)
            if state.get("phase") in ("REQUESTED", "PREPARED") and durable["phase"] not in ("REQUESTED", "PREPARED"):
                return  # An error in an obsolete preflight must not unclaim intent.
            state["cancel"] = bool(state.get("cancel") or json.loads(row).get("cancel"))
            self.save(c, trade_id, state)

    def claim_submission(self, trade_id, state):
        with self.engine.begin() as c:
            durable = json.loads(c.execute(select(requests.c.state).where(requests.c.trade_id == trade_id).with_for_update()).scalar_one())
            if durable["phase"] not in ("REQUESTED", "PREPARED"):
                return False
            state["cancel"] = bool(state.get("cancel") or durable.get("cancel"))
            state["phase"] = "CANCELLED" if state["cancel"] else "SUBMITTING"
            self.save(c, trade_id, state)
            return not state["cancel"]


class LegacyCloseCoordinator:
    def __init__(self, repository: LegacyCloseRepository, gateway_factory, fee_authorizer=None):
        self.repo = repository
        self.gateway_factory = gateway_factory
        # A user-supplied string is not proof of ownership. Deployment must bind
        # an independently reviewed authorization/reservation ledger. None blocks.
        self.fee_authorizer = fee_authorizer

    def refresh(self, service):
        """DB is authoritative; no stale legacy snapshot may be written to JSON."""
        current = service._db_load_all_open_trade_states()
        service._preserved_positions = {
            tid: current[tid] for tid in service._preserved_positions if tid in current
        }
        # DUST participates in the JSON merge too; never let a stale copy
        # override the authoritative preserved position after reconciliation.
        if hasattr(service, "_dust_positions"):
            service._dust_positions = {
                tid: current[tid] for tid in service._dust_positions
                if tid in current and current[tid].status == "DUST"
            }
        pending = {r["trade_id"] for r in self.repo.list_requests()
                   if json.loads(r["state"])["phase"] in ("SUBMITTING", "WORKING")}
        for tid, position in service._preserved_positions.items():
            position.exit_pending = tid in pending

    def tick(self, service, exchange, target_contexts):
        if getattr(service, "_legacy_close_coordinator", None) is not self:
            raise Blocked("ONLY_OWNING_LIVE_LOOP")
        with self.repo.worker_lock() as acquired:
            if not acquired:
                return
            gateway = self.gateway_factory(exchange)
            for row in self.repo.list_requests():
                request = CloseRequest(**json.loads(row["payload"]))
                state = json.loads(row["state"])
                if state["phase"] in ("DONE", "CANCELLED", "BLOCKED"):
                    continue
                try:
                    self._advance(service, gateway, request, state, target_contexts)
                except Exception as exc:
                    # No automatic retry of a possibly sent order. Polling the same
                    # client ID is safe; a timeout never returns to REQUESTED.
                    # A rolled-back fill transaction may have mutated the local
                    # dict to DONE. Recover ONLY the last committed checkpoint.
                    durable = next(r for r in self.repo.list_requests() if r["trade_id"] == request.trade_id)
                    state = json.loads(durable["state"])
                    state["error"] = str(exc) if isinstance(exc, Blocked) else type(exc).__name__
                    self.repo.checkpoint(request.trade_id, state)
            self.refresh(service)

    def _prepare(self, service, gateway, request, state, contexts):
        request.validate()
        if any(json.loads(row["state"]).get("review_required") for row in self.repo.list_requests()):
            raise Blocked("COMMISSION_REVIEW_REQUIRED")
        if not request.bnb_authorization or dec(request.bnb_budget) <= 0:
            raise Blocked("BNB_COMMISSION_PROVENANCE_REQUIRED")
        if self.fee_authorizer is None or not self.fee_authorizer(request):
            raise Blocked("BNB_AUTHORIZATION_NOT_VERIFIED")
        with self.repo.engine.begin() as c:
            trade = self.repo.load_trade(c, request.trade_id)
            if trade["is_paper"] or trade["status"] != "OPEN":
                raise Blocked("ONLY_LIVE_OPEN")
            context = (trade["symbol"], trade["strategy_name"], trade["timeframe"])
            if context in contexts or request.trade_id not in service._preserved_positions:
                raise Blocked("NOT_A_PRESERVED_LEGACY_POSITION")
            if not trade["symbol"].endswith("/USDT") or trade["symbol"].startswith("BNB/"):
                raise Blocked("UNSUPPORTED_BASE_OR_QUOTE_REQUIRES_REVIEW")
            if dec(trade["quantity"]) != dec(request.quantity):
                raise Blocked("OWNED_QUANTITY_CHANGED")
            local = c.execute(text("SELECT * FROM orders WHERE trade_id=:id"), {"id": request.trade_id}).mappings().all()
            if not local or any(r["side"].upper() != "BUY" or str(r["exchange_order_id"]) != request.entry_order_id for r in local):
                raise Blocked("ENTRY_ONLY_HISTORY_REQUIRED")
            if any(str(r["status"]).upper() not in ("CLOSED", "FILLED") for r in local):
                raise Blocked("LOCAL_PENDING_ORDER")
            if sum((dec(r["filled_quantity"]) for r in local), Decimal(0)) != dec(request.quantity):
                raise Blocked("LOCAL_ENTRY_QUANTITY_MISMATCH")
            base = trade["symbol"].split("/")[0]
            owned = self.repo.ownership(c, base)
            owned_bnb = self.repo.ownership(c, "BNB")
            # No second approved budget may compete for the same fungible BNB.
            for row in c.execute(select(requests)).mappings():
                other = json.loads(row["payload"])
                if row["trade_id"] != request.trade_id and dec(other["bnb_budget"]) > 0:
                    raise Blocked("BNB_BUDGET_ALREADY_RESERVED")
        snapshot = gateway.preflight(trade["symbol"], request.entry_order_id)
        if snapshot["open_orders"]:
            raise Blocked("EXCHANGE_PENDING_ORDER")
        if dec(snapshot["base_free"]) < owned:
            raise Blocked("AGGREGATE_OWNERSHIP_NOT_COVERED")
        if dec(snapshot["bnb_free"]) - owned_bnb < dec(request.bnb_budget):
            raise Blocked("AUTHORIZED_BNB_NOT_FREE_OUTSIDE_TRACKED_POSITIONS")
        entry = snapshot["entry_fills"]
        if not entry or any(not f["isBuyer"] or str(f["orderId"]) != request.entry_order_id for f in entry):
            raise Blocked("ENTRY_EXECUTION_EVIDENCE_REQUIRED")
        if len({str(f["id"]) for f in entry}) != len(entry):
            raise Blocked("DUPLICATE_ENTRY_EXECUTION")
        if any(f["commissionAsset"] not in ("BNB", "USDT") for f in entry):
            raise Blocked("BASE_ENTRY_FEE_REQUIRES_REVIEW")
        if any(f.get("fee_usdt") is None for f in entry):
            raise Blocked("ENTRY_FEE_CONVERSION_UNAVAILABLE")
        quantity = sum((dec(f["qty"]) for f in entry), Decimal(0))
        if quantity != dec(request.quantity) or quantity != dec(snapshot["entry_executed"]):
            raise Blocked("ENTRY_QUANTITY_MISMATCH")
        cost = sum((dec(f["quoteQty"]) for f in entry), Decimal(0))
        entry_fee = sum((dec(f["fee_usdt"]) for f in entry), Decimal(0))
        filters = snapshot["filters"]
        step, tick = dec(filters["step"]), dec(filters["tick"])
        if step <= 0 or tick <= 0:
            raise Blocked("INVALID_FILTERS")
        sell = (quantity / step).to_integral_value(rounding=ROUND_DOWN) * step
        price = (dec(request.minimum_price) / tick).to_integral_value(rounding=ROUND_CEILING) * tick
        gateway.validate_limit(snapshot, sell, price)
        gross = sell * price
        net = gross * (1 - dec(snapshot["fee_rate_ceiling"])) - (cost + entry_fee) * sell / quantity
        if net <= dec(request.minimum_net_profit):
            raise Blocked("NET_PROFIT_NOT_POSITIVE_AT_LIMIT")
        required_bnb = gross * dec(snapshot["fee_rate_ceiling"]) / dec(snapshot["bnb_price_floor"])
        if required_bnb > dec(request.bnb_budget):
            raise Blocked("AUTHORIZED_BNB_BUDGET_INSUFFICIENT")
        state.update(symbol=trade["symbol"], original_quantity=str(quantity),
            quantity=str(sell), price=str(price), entry_cost=str(cost), entry_fee=str(entry_fee),
            entry_evidence=entry, filters=filters,
            client_id="lc-" + hashlib.sha256(request.request_id.encode()).hexdigest()[:28],
            phase="PREPARED", before=trade,
            preflight_evidence={k: snapshot.get(k) for k in ("base_free", "bnb_free", "open_orders", "fee_rate_ceiling", "bnb_price_floor", "commission_evidence")},
            fee_rate_ceiling=str(snapshot["fee_rate_ceiling"]),
            estimated_net_at_limit=str(net))
        with self.repo.engine.begin() as c:
            self.repo.audit(c, request.trade_id, {"before": trade, "preparation": state})
        return state

    def _advance(self, service, gateway, request, state, contexts):
        if state["phase"] == "REQUESTED":
            if state.get("cancel"):
                state["phase"] = "CANCELLED"
                self.repo.checkpoint(request.trade_id, state)
                return
        if state["phase"] in ("REQUESTED", "PREPARED"):
            # Recovery of PREPARED always repeats every preflight, never a stale quote.
            self._prepare(service, gateway, request, state, contexts)
            if not self.repo.claim_submission(request.trade_id, state):
                return
            gateway.submit_limit(state["symbol"], state["quantity"], state["price"], state["client_id"])
        # Always query, including immediately after submit. Response is not a fill.
        order, confirmed = gateway.confirm(state["symbol"], state["client_id"])
        if state.get("cancel") and order["status"] not in gateway.TERMINAL:
            gateway.cancel(state["symbol"], str(order["orderId"]))
            order, confirmed = gateway.confirm(state["symbol"], state["client_id"])
        self._apply(request, state, order, confirmed)

    def _apply(self, request, state, order, confirmed):
        if (order["symbol"] != state["symbol"].replace("/", "") or order["side"] != "SELL"
                or order["clientOrderId"] != state["client_id"] or order["type"] != "LIMIT"
                or order.get("timeInForce") != "IOC"
                or dec(order["origQty"]) != dec(state["quantity"]) or dec(order["price"]) != dec(state["price"])):
            raise Blocked("ORDER_IDENTITY_MISMATCH")
        if sum((dec(f["qty"]) for f in confirmed), Decimal(0)) != dec(order["executedQty"]):
            raise Blocked("INCOMPLETE_FILL_PAGE")
        if len({str(f["id"]) for f in confirmed}) != len(confirmed):
            raise Blocked("DUPLICATE_CONFIRMED_EXECUTION")
        if any(dec(f["qty"]) <= 0 or dec(f["price"]) < dec(state["price"]) or dec(f["commission"]) < 0 for f in confirmed):
            raise Blocked("INVALID_CONFIRMED_EXECUTION")
        if any(abs(dec(f["qty"])*dec(f["price"])-dec(f["quoteQty"])) > dec("0.00000001") for f in confirmed):
            raise Blocked("CONFIRMED_QUOTE_MISMATCH")
        if any(f.get("symbol", order["symbol"]) != order["symbol"] for f in confirmed):
            raise Blocked("FILL_SYMBOL_MISMATCH")
        with self.repo.engine.begin() as c:
            trade = self.repo.load_trade(c, request.trade_id)
            previous = [json.loads(p) for p in c.execute(select(fills.c.payload).where(fills.c.trade_id == request.trade_id)).scalars()]
            prior_debit = sum((dec(f["qty"]) + (dec(f["commission"]) if f["commissionAsset"] == state["symbol"].split("/")[0] else 0) for f in previous), Decimal(0))
            if abs(dec(trade["quantity"]) - (dec(state["original_quantity"]) - prior_debit)) > dec("0.000000000001"):
                raise Blocked("PERSISTENCE_QUANTITY_CHANGED_OUTSIDE_COORDINATOR")
            for f in confirmed:
                if str(f["orderId"]) != str(order["orderId"]) or f["isBuyer"]:
                    raise Blocked("FILL_IDENTITY_MISMATCH")
                old = c.execute(select(fills).where(fills.c.symbol == state["symbol"], fills.c.fill_id == str(f["id"]))).mappings().first()
                if old:
                    recorded = json.loads(old["payload"])
                    identity = ("id", "orderId", "price", "qty", "quoteQty", "commission", "commissionAsset", "time", "isBuyer")
                    if old["trade_id"] != request.trade_id or any(recorded.get(k) != f.get(k) for k in identity):
                        raise Blocked("FILL_CONFLICT")
                    if recorded.get("fee_usdt") is None and f.get("fee_usdt") is not None:
                        c.execute(fills.update().where(fills.c.symbol == state["symbol"], fills.c.fill_id == str(f["id"])).values(payload=encode(f)))
                        c.execute(text("UPDATE orders SET fee_usdt=:fee,fee_source=:source,fee_conversion_price=:price WHERE id=:id AND trade_id=:tid"),
                                  {"fee": float(f["fee_usdt"]), "source": f["fee_source"], "price": f["conversion_price"], "id": old["local_order_id"], "tid": request.trade_id})
                    continue
                # Existing order 166 is untouched; each new confirmed fill has a
                # deduplication key in the ledger and an ordinary order row.
                inserted = c.execute(text("INSERT INTO orders (trade_id,exchange_order_id,symbol,order_type,side,status,price,quantity,filled_quantity,fee,fee_currency,fee_usdt,fee_source,fee_conversion_price,base_fee_quantity,timestamp) VALUES (:tid,:oid,:symbol,'LIMIT','SELL',:status,:price,:qty,:qty,:fee,:asset,:fee_usdt,:source,:conversion,:base_fee,:time)"),
                    {"tid": request.trade_id, "oid": str(order["orderId"]), "symbol": state["symbol"],
                     "status": order["status"], "price": float(f["price"]), "qty": float(f["qty"]),
                     "fee": float(f["commission"]), "asset": f["commissionAsset"],
                     "fee_usdt": float(f["fee_usdt"]) if f.get("fee_usdt") is not None else None,
                     "source": f.get("fee_source", "MISSING"), "conversion": f.get("conversion_price"),
                     "base_fee": float(f["commission"]) if f["commissionAsset"] == state["symbol"].split("/")[0] else 0,
                     "time": datetime.fromtimestamp(int(f["time"])/1000, timezone.utc).replace(tzinfo=None)})
                c.execute(fills.insert().values(symbol=state["symbol"], fill_id=str(f["id"]), trade_id=request.trade_id, local_order_id=inserted.lastrowid, payload=encode(f)))
            all_fills = [json.loads(p) for p in c.execute(select(fills.c.payload).where(fills.c.trade_id == request.trade_id)).scalars()]
            sold = sum((dec(f["qty"]) for f in all_fills), Decimal(0))
            base_fee = sum((dec(f["commission"]) for f in all_fills if f["commissionAsset"] == state["symbol"].split("/")[0]), Decimal(0))
            original = dec(state["original_quantity"])
            remaining = original - sold - base_fee
            if remaining < 0:
                raise Blocked("CONFIRMED_SELL_EXCEEDS_OWNERSHIP")
            if trade["status"] not in ("OPEN", "DUST", "CLOSED") or dec(trade["quantity"]) < remaining:
                raise Blocked("PERSISTENCE_CONFLICT")
            complete = all(f.get("fee_usdt") is not None and f["commissionAsset"] in ("BNB", "USDT") for f in all_fills)
            exit_fee = sum((dec(f["fee_usdt"]) for f in all_fills if f.get("fee_usdt") is not None), Decimal(0))
            allocated = dec(state["entry_fee"]) * sold / original
            gross = sum((dec(f["quoteQty"]) for f in all_fills), Decimal(0)) - dec(state["entry_cost"]) * sold / original
            net = gross - allocated - exit_fee if complete else None
            terminal = order["status"] in ("FILLED", "CANCELED", "EXPIRED", "EXPIRED_IN_MATCH", "REJECTED")
            rounded = (remaining / dec(state["filters"]["step"])).to_integral_value(rounding=ROUND_DOWN) * dec(state["filters"]["step"])
            status = "CLOSED" if remaining == 0 else "DUST" if terminal and (rounded < dec(state["filters"]["min_qty"]) or rounded * dec(state["price"]) < dec(state["filters"]["min_notional"])) else "OPEN"
            if not all_fills:
                # An accepted/unfilled order must not repair or close a trade.
                status = trade["status"]
            else:
                c.execute(text("UPDATE trades SET quantity=:remaining, status=:status, original_quantity=:original, entry_price=:entry_price, stake_amount=:cost, entry_fee_usdt=:entry_fee, entry_fee_allocated_usdt=:allocated, gross_pnl=:gross, exit_fee_usdt=:exit_fee, total_fees_usdt=:total_fee, fee_accounting_complete=:complete, fee=:compat_fee, pnl=:net, pnl_pct=:pct, exit_price=:exit_price, exit_time=:exit_time, exit_reason=:reason, updated_at=CURRENT_TIMESTAMP WHERE id=:id AND is_paper=0"),
                    {"id": request.trade_id, "remaining": float(remaining), "status": status,
                     "original": float(original), "entry_price": float(dec(state["entry_cost"])/original),
                     "cost": float(dec(state["entry_cost"])), "entry_fee": float(dec(state["entry_fee"])),
                     "allocated": float(allocated), "gross": float(gross), "exit_fee": float(exit_fee),
                     "total_fee": float(dec(state["entry_fee"])+exit_fee) if complete else None,
                     "compat_fee": float(dec(state["entry_fee"])+exit_fee) if complete else 0,
                     "complete": complete, "net": float(net) if net is not None else None,
                     "pct": float(net/dec(state["entry_cost"])*100) if net is not None else None,
                     "exit_price": float(sum((dec(f["quoteQty"]) for f in all_fills),Decimal(0))/sold) if status == "CLOSED" else None,
                     "exit_time": datetime.fromtimestamp(max(int(f["time"]) for f in all_fills)/1000, timezone.utc).replace(tzinfo=None) if status == "CLOSED" else None,
                     "reason": "LEGACY_COORDINATED_LIMIT" if status == "CLOSED" else None})
            used = sum((dec(f["commission"]) for f in all_fills if f["commissionAsset"] == "BNB"), Decimal(0))
            state.update(phase="DONE" if terminal and complete else "WORKING", order_id=str(order["orderId"]),
                         remaining=str(remaining), bnb_used=str(used))
            # Actual fills remain facts even when the estimate/authorization
            # is violated. Persist them atomically, quarantine future intents,
            # and never repair the discrepancy with another order/asset debit.
            anomaly = None
            if any(f["commissionAsset"] not in ("BNB", "USDT") and dec(f["commission"]) > 0 for f in all_fills):
                anomaly = "UNEXPECTED_COMMISSION_ASSET"
            actual_quote = sum((dec(f["quoteQty"]) for f in all_fills), Decimal(0))
            if complete and exit_fee > actual_quote * dec(state["fee_rate_ceiling"]):
                anomaly = "ACTUAL_FEE_EXCEEDS_ESTIMATE"
            if used > dec(request.bnb_budget):
                anomaly = "ACTUAL_BNB_FEE_EXCEEDS_AUTHORIZATION"
            if anomaly:
                state.update(cancel=True, review_required=True, error=anomaly)
            latest = c.execute(select(requests.c.state).where(requests.c.trade_id == request.trade_id).with_for_update()).scalar_one()
            state["cancel"] = bool(state.get("cancel") or json.loads(latest).get("cancel"))
            self.repo.audit(c, request.trade_id, {"order": order, "confirmed_fills": confirmed, "remaining": str(remaining)})
            self.repo.save(c, request.trade_id, state)
            c.execute(text("UPDATE orders SET status=:status WHERE trade_id=:tid AND exchange_order_id=:oid AND side='SELL'"),
                      {"status": order["status"], "tid": request.trade_id, "oid": str(order["orderId"])})
