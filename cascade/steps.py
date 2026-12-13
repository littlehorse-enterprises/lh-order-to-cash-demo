"""The steps of the process: what runs when LittleHorse hands out work.

Runs in its own process ("Workers" on the demo page) so the demo can kill it for real.
"""

import asyncio
import json
import urllib.request
from typing import Any

import littlehorse
from littlehorse.config import LHConfig
from littlehorse.exceptions import LHTaskException
from littlehorse.worker import LHTaskWorker

from . import config

API = f"http://localhost:{config.PORT}/api"


def fetch(request: urllib.request.Request | str) -> dict[str, Any]:
    with urllib.request.urlopen(request, timeout=5) as r:
        return json.load(r)


async def system(call: str, order: str) -> dict[str, Any]:
    """Call one of Cascade's mock systems. In a thread, so a slow system never holds up the other workers."""
    body = json.dumps({"order": order}).encode()
    return await asyncio.to_thread(
        fetch, urllib.request.Request(f"{API}/sys/{call}", data=body, method="POST")
    )


async def deposit_will_bounce() -> bool:
    """The presenter's "deposit transfer" switch, read from the demo page."""
    return (await asyncio.to_thread(fetch, f"{API}/flags"))["fail_deposit"]


async def credit_brief(order: str) -> dict[str, Any]:
    """The credit brief for finance. A fixed sample: no model is called."""
    await asyncio.sleep(1.5)
    return {
        "risk": "Medium",
        "recommendation": f"Approve with 30% deposit (${config.DEPOSIT:,}), net 30",
        "suggested": "approve-with-deposit",
        "facts": [
            "14 invoices in the past 12 months, 3 paid late, 11 days late on average",
            "Open balance $42,300 against a $250,000 credit limit",
            "This order brings exposure to 89% of the limit",
        ],
    }


async def create_sales_order(order: str) -> str:
    result = await system("erp-order", order)
    await asyncio.sleep(1.5)
    return "created" if result["created"] else "already existed"


async def reserve_inventory(order: str) -> str:
    await system("inventory-reserve", order)
    await asyncio.sleep(1.5)
    return "reserved"


async def collect_deposit(order: str) -> str:
    await asyncio.sleep(1.5)
    bounced = await deposit_will_bounce()
    await system("payment-returned" if bounced else "payment-received", order)
    if bounced:
        # A business outcome, not a technical error: LittleHorse records it by name and does not retry it.
        raise LHTaskException(
            "deposit-returned",
            f"The ${config.DEPOSIT:,} deposit transfer was returned by the bank",
        )
    return "received"


async def release_inventory(order: str) -> str:
    await system("inventory-release", order)
    await asyncio.sleep(1)
    return "released"


async def issue_credit_memo(order: str) -> str:
    await system("erp-credit-memo", order)
    await asyncio.sleep(1)
    return config.CREDIT_MEMO


async def notify_account_executive(order: str) -> str:
    await asyncio.sleep(1.5)
    await system("notify-account-executive", order)  # Dana's message and the CRM
    return "notified"


async def remind_approver(order: str) -> str:
    await system("reminder", order)
    return "reminded"


STEPS = {
    "credit-brief": credit_brief,
    "create-sales-order": create_sales_order,
    "reserve-inventory": reserve_inventory,
    "collect-deposit": collect_deposit,
    "release-inventory": release_inventory,
    "issue-credit-memo": issue_credit_memo,
    "notify-account-executive": notify_account_executive,
    "remind-approver": remind_approver,
}


def run() -> None:
    cfg = LHConfig()
    workers = [LHTaskWorker(fn, name, cfg) for name, fn in STEPS.items()]
    asyncio.run(
        littlehorse.start(*workers)
    )  # the SDK wants the main thread for its signal handlers
