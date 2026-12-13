"""Settings for the Cascade Industrial demo. Ports, names, timers and story numbers live here."""

import contextlib
import os
from pathlib import Path
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parent.parent
STATIC = Path(__file__).resolve().parent / "static"

PORT = 8090  # the demo page
DASHBOARD = (
    "localhost",
    8080,
)  # the LittleHorse dashboard, passed through by the demo page

PROCESS = "cascade-demo-order"  # dedicated name so cleanup cannot touch unrelated workflow runs
RULE_BOOK = ROOT / "process.py"
RULE_BOOK_ORIGINAL = ROOT / "process_original.py"
DEMO_ID_FILE = ROOT / ".demo-id"  # stable per-checkout marker used to scope cleanup

FIRST_ORDER_NUMBER = 10482
LAST_ORDER_FILE = (
    ROOT / ".last-order"
)  # order numbers are never reused, even after a restart (see engine.first_free_order)
REMIND_AFTER_SECONDS = 10  # Raj gets a reminder
ESCALATE_AFTER_SECONDS = 20  # the approval opens to the finance team
# Demo time is compressed. What the timers stand for in real life:
REAL_REMIND = "24 hours"
REAL_ESCALATE = "48 hours"
TASK_TIMEOUT_SECONDS = 10  # a step that hangs (crashed systems) is retried after this
TASK_RETRIES = 3
KEEP_RECENT_SECONDS = 120  # cleanup never deletes orders started this recently

# Who does what. Passed to each order as inputs; the rule book never names people.
PEOPLE = {
    "approver": "raj",  # Raj Patel, Finance Manager
    "approver-team": "finance",
    "fulfillment-lead": "luis",  # Luis Ortega, Fulfillment Lead
    "finance-director": "elena",  # used once the live rule change adds the Director
}

# The story
CUSTOMER = "Halvorsen Aggregates"
AMOUNT = 180000
DEPOSIT = 54000
LINE_ITEMS = ["1 × RC-450 Rock Crusher, $128,000", "1 × CV-30 Conveyor, $52,000"]
CREDIT_MEMO = "CM-2207"


def demo_id() -> str:
    """Return a stable identifier for this checkout, creating it on first run."""
    try:
        return UUID(DEMO_ID_FILE.read_text().strip()).hex
    except FileNotFoundError:
        pass
    except ValueError:  # damaged: start a new marker (orders tagged with the old one are no longer cleaned up)
        DEMO_ID_FILE.unlink(missing_ok=True)
    # Write it beside the marker, then link it into place: the marker appears complete or not at all,
    # and if another process got there first, its marker wins.
    tmp = DEMO_ID_FILE.with_name(f"{DEMO_ID_FILE.name}.{uuid4().hex}")
    tmp.write_text(uuid4().hex)
    with contextlib.suppress(FileExistsError):
        os.link(tmp, DEMO_ID_FILE)
    tmp.unlink()
    return UUID(DEMO_ID_FILE.read_text().strip()).hex
