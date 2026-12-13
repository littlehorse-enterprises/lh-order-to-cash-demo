"""Cascade's mock systems of record: CRM, ERP, inventory and payments.

Stand-ins, but the steps really call them (over HTTP, like real systems) and their records change.
"""

import threading
from dataclasses import asdict, dataclass
from typing import Any

from . import config


@dataclass
class Records:
    crm: str = ""
    erp: str = ""
    erp_repeats: int = (
        0  # repeated sales orders the ERP refused (a retry after a crash)
    )
    memo: str = ""
    inventory: str = ""
    payment: str = ""
    reminded: bool = False  # Raj got his reminder


class Systems:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_order: dict[str, Records] = {}

    def records(self, order: str) -> dict[str, Any]:
        with self._lock:
            return asdict(self._by_order.setdefault(order, Records()))

    def set_crm(self, order: str, status: str) -> None:
        with self._lock:
            self._by_order.setdefault(order, Records()).crm = status

    def call(self, call: str, order: str) -> dict[str, Any]:
        """What one call does to Cascade's records."""
        with self._lock:
            r = self._by_order.setdefault(order, Records())
            if call == "erp-order":
                if r.erp:  # the ERP refuses a second sales order with the same number
                    r.erp_repeats += 1
                    return {"created": False}
                r.erp = "posted"
                return {"created": True}
            if call == "erp-credit-memo":
                r.memo = config.CREDIT_MEMO
            elif call == "inventory-reserve":
                r.inventory = "reserved"
            elif call == "inventory-release":
                r.inventory = "released"
            elif call == "payment-received":
                r.payment = "received"
            elif call == "payment-returned":
                r.payment = "returned"
            elif call == "reminder":
                r.reminded = True
            else:
                raise ValueError(f"unknown system call: {call}")
            return {"ok": True}
