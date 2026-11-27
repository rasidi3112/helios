from __future__ import annotations

import threading
from dataclasses import dataclass, field
from decimal import Decimal

from helios_core import new_id
from helios_prov import ActorRef, ProvenanceLedger, ProvEventDraft, utcnow

ZERO = Decimal("0")


class BudgetExceeded(Exception):
    ...


@dataclass
class _Node:
    id: str
    name: str
    parent: str | None
    run_id: str | None
    limit_usd: Decimal
    limit_tokens: int | None
    allocated_usd: Decimal = ZERO
    reserved_usd: Decimal = ZERO
    reserved_tokens: int = 0
    spent_usd: Decimal = ZERO
    spent_tokens: int = 0
    open_reservations: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class Reservation:
    id: str
    node_id: str
    usd: Decimal
    tokens: int


@dataclass(frozen=True)
class BudgetStatus:
    node_id: str
    name: str
    limit_usd: Decimal
    spent_usd: Decimal
    reserved_usd: Decimal
    remaining_usd: Decimal
    spent_tokens: int
    overrun: bool


class BudgetLedger:
    ACTOR = ActorRef(kind="system", id="budget-ledger", version="0.0.1")

    def __init__(self, ledger: ProvenanceLedger | None = None, *, tenant_id: str = "local"):
        self._nodes: dict[str, _Node] = {}
        self._lock = threading.Lock()
        self._ledger = ledger
        self._tenant_id = tenant_id

    def allocate(self, parent: str | None, name: str, usd: Decimal | str | int, tokens: int | None = None,
                 *, run_id: str | None = None) -> str:
        usd = Decimal(usd)
        if usd < 0:
            raise ValueError("budget must be non-negative")
        with self._lock:
            if parent is not None:
                p = self._nodes[parent]
                if p.allocated_usd + usd > p.limit_usd:
                    raise BudgetExceeded(f"cannot allocate ${usd} to {name!r}: {p.name!r} has ${p.limit_usd - p.allocated_usd} unallocated")
                p.allocated_usd += usd
                run_id = run_id or p.run_id
            node = _Node(id=new_id("bud"), name=name, parent=parent, run_id=run_id, limit_usd=usd, limit_tokens=tokens)
            self._nodes[node.id] = node
            return node.id

    def reserve(self, node_id: str, usd: Decimal, tokens: int = 0) -> Reservation:
        with self._lock:
            chain = self._chain(node_id)
            for n in chain:
                if n.spent_usd + n.reserved_usd + usd > n.limit_usd:
                    raise BudgetExceeded(
                        f"reservation of ${usd} exceeds budget {n.name!r} "
                        f"(limit ${n.limit_usd}, spent ${n.spent_usd}, reserved ${n.reserved_usd})"
                    )
                if n.limit_tokens is not None and n.spent_tokens + n.reserved_tokens + tokens > n.limit_tokens:
                    raise BudgetExceeded(f"reservation of {tokens} tokens exceeds budget {n.name!r}")
            res = Reservation(id=new_id("rsv"), node_id=node_id, usd=usd, tokens=tokens)
            for n in chain:
                n.reserved_usd += usd
                n.reserved_tokens += tokens
            chain[0].open_reservations.add(res.id)
            return res

    def release(self, reservation: Reservation) -> None:
        with self._lock:
            self._unreserve(reservation)

    def settle(self, reservation: Reservation, usd: Decimal, tokens: int, *, cause_event_id: str | None = None) -> BudgetStatus:
        started = utcnow()
        with self._lock:
            self._unreserve(reservation)
            for n in self._chain(reservation.node_id):
                n.spent_usd += usd
                n.spent_tokens += tokens
            status = self._status(reservation.node_id, overrun=usd > reservation.usd)
            run_id = self._nodes[reservation.node_id].run_id
        if self._ledger is not None and run_id is not None:
            self._ledger.append(ProvEventDraft(
                tenant_id=self._tenant_id, run_id=run_id, type="budget.charge", actor=self.ACTOR,
                activity={
                    "budget_node": status.name, "budget_node_id": status.node_id, "reservation_id": reservation.id,
                    "reserved_usd": str(reservation.usd), "actual_usd": str(usd), "tokens": tokens,
                    "remaining_usd": str(status.remaining_usd), "overrun": status.overrun, "cause_event_id": cause_event_id,
                },
                started_at=started, ended_at=utcnow(),
            ))
        return status

    def status(self, node_id: str) -> BudgetStatus:
        with self._lock:
            return self._status(node_id, overrun=False)

    def remaining(self, node_id: str) -> Decimal:
        return self.status(node_id).remaining_usd

    def _chain(self, node_id: str) -> list[_Node]:
        chain, cur = [], self._nodes[node_id]
        while True:
            chain.append(cur)
            if cur.parent is None:
                return chain
            cur = self._nodes[cur.parent]

    def _unreserve(self, reservation: Reservation) -> None:
        node = self._nodes[reservation.node_id]
        if reservation.id not in node.open_reservations:
            raise ValueError(f"reservation {reservation.id} is not open")
        node.open_reservations.discard(reservation.id)
        for n in self._chain(reservation.node_id):
            n.reserved_usd -= reservation.usd
            n.reserved_tokens -= reservation.tokens

    def _status(self, node_id: str, *, overrun: bool) -> BudgetStatus:
        node = self._nodes[node_id]
        remaining = min(n.limit_usd - n.spent_usd - n.reserved_usd for n in self._chain(node_id))
        return BudgetStatus(
            node_id=node.id, name=node.name, limit_usd=node.limit_usd, spent_usd=node.spent_usd,
            reserved_usd=node.reserved_usd, remaining_usd=remaining, spent_tokens=node.spent_tokens,
            overrun=overrun or node.spent_usd > node.limit_usd,
        )
