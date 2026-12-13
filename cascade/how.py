"""The "how it's built" page.

Business view: Cascade's rules in plain words, and how LittleHorse keeps and runs them (no code).
Developer view: the architecture, and the real code for each part, read from disk on every request so the live
rule change shows up immediately.
"""

from pathlib import Path
from typing import Any

from . import config, engine, steps

# One entry per rule, anchored to the lines between its first and last marker (searched in process.py, not
# hard-coded line numbers, so edits don't break them). Business text for the business view, developer text for the
# margin of the WfSpec in the developer view.
NOTES: list[dict[str, Any]] = [
    {
        "from": "declare_",
        "to": "declare_",
        "last": True,
        "title": "Every order starts with its details",
        "kind": "Order details",
        "business": "The order number and amount, who approves credit and their team, who handles fulfillment, and how "
        "long to wait for people. People are chosen per order, never written into the rules.",
        "developer": "Inputs and state. People and timers are per-order inputs; demo-id scopes local cleanup to this "
        "checkout. credit-brief, decision and outcome are filled in as the order runs; outcome is searchable.",
    },
    {
        "from": 'execute("credit-brief"',
        "to": 'execute("credit-brief"',
        "title": "Run the credit check",
        "kind": "System step",
        "business": "A credit brief for finance: payment history, open balance, and a recommendation. Here it is a fixed sample.",
        "developer": "A task. A worker polls for it; the returned JSON lands in credit-brief.",
    },
    {
        "from": 'assign_user_task("cascade-approval"',
        "to": "decision.assign(approval",
        "title": "Finance approves",
        "kind": "Human in the loop",
        "business": "The credit approver (Raj, on this order) decides. If he hasn't acted after a day, he's reminded. "
        "After two days, anyone on the finance team can decide.",
        "developer": "A user task for a person and a group. The reminder and the release to the group are timers on "
        "the Kernel.",
    },
    {
        "from": "def director_signs_off",
        "to": "director_signs_off)",
        "new": True,
        "title": "Big orders: the Finance Director signs off",
        "kind": "Human in the loop",
        "business": "Orders over $150,000 that finance approved also need the Finance Director. If she says no, the order is declined.",
        "developer": "Added live: a second user task, only when amount > 150000 and finance did not reject. Running orders keep the old version.",
    },
    {
        "from": "def declined",
        "to": 'do_if(decision.is_equal_to("reject")',
        "title": "If finance says no",
        "kind": "A branch",
        "business": "Tell the account executive (Dana), record the order as declined, and stop.",
        "developer": "Branch on the decision; complete() ends the run.",
    },
    {
        "from": "wait_for_event",
        "to": 'do_if(outcome.is_equal_to("expired: not signed")',
        "title": "Wait for the customer's signature",
        "kind": "Waits for the customer",
        "business": "The order waits up to a week for the signed contract, then closes and tells Dana.",
        "developer": "The run parks at an external event node keyed by order ID, with a timeout. A signature event from any source can correlate to that order. A TIMEOUT error handler records the outcome; the branch after it notifies Dana and ends the run. Nothing is booked yet, so there is nothing to undo.",
    },
    {
        "from": "spawn_thread",
        "to": "wait_for_threads",
        "title": "Book the order and the stock",
        "kind": "Two systems at once",
        "business": "Create the sales order in the ERP and reserve the stock at the same time. If the workers go down, "
        "the step waits and carries on when they're back.",
        "developer": "Two child threads, joined. Every task has a timeout and retries, so a worker crash is recovered.",
    },
    {
        "from": "def take_deposit",
        "to": 'do_if(decision.is_equal_to("approve-with-deposit")',
        "title": "Take the deposit, if finance asked",
        "kind": "Undo if it fails",
        "business": "If the bank returns the deposit: release the stock, issue a credit memo, and ask the fulfillment "
        "lead (Luis) to confirm. Nothing is quietly deleted.",
        "developer": "deposit-returned is a named business EXCEPTION: not retried; its handler thread runs the undo.",
    },
    {
        "from": 'wf.execute("notify-account-executive"',
        "to": 'wf.execute("notify-account-executive"',
        "title": "Tell the account executive how it went",
        "kind": "System step",
        "business": "Dana gets one message with the result. LittleHorse records how every order ended.",
        "developer": "The final task. The run ends COMPLETED; outcome says how.",
    },
]

# The developer view's code panels: the real functions, by name.
PANELS: list[dict[str, Any]] = [
    {
        "id": "spec",
        "tab": "The WfSpec",
        "parts": [("process.py", "order_process")],
        "caption": "Cascade's whole order process. This function runs once, when the app registers it: the Python SDK "
        "compiles it into a WfSpec and the Kernel stores it. Orders run on the Kernel, not in this code. "
        "Register a changed file and the Kernel keeps it as a new version; orders already running keep theirs.",
    },
    {
        "id": "register",
        "tab": "1  Register",
        "parts": [
            ("cascade/engine.py", "register_definitions"),
            ("cascade/engine.py", "register_process"),
        ],
        "caption": "At startup the app registers what the process uses: a TaskDef per worker function, a UserTaskDef "
        "for each form a person fills in, and the correlated contract-signed ExternalEventDef. Then the WfSpec, with a "
        "retry policy and a timeout for every task.",
    },
    {
        "id": "start",
        "tab": "2  Start an order",
        "parts": [("cascade/engine.py", "start_order")],
        "caption": "Called when Dana confirms the order in chat, or by the deal-closed webhook. The order number is the "
        "WfRun ID, and the Kernel allows one WfRun per ID: a repeated webhook or a double click gets "
        "ALREADY_EXISTS instead of a second order.",
    },
    {
        "id": "worker",
        "tab": "3-5  Task workers",
        "parts": [("cascade/steps.py", "collect_deposit"), ("cascade/steps.py", "run")],
        "caption": "Each step is a plain async function. LHTaskWorker connects out to the Kernel, waits for work on its "
        "task queue, runs the function and reports the result. An uncaught error or a timeout is retried. "
        "LHTaskException is a named business exception: not retried, handled by the WfSpec.",
    },
    {
        "id": "people",
        "tab": "6  People and events",
        "parts": [
            ("cascade/engine.py", "complete_user_task"),
            ("cascade/engine.py", "sign_contract"),
        ],
        "caption": "A person's decision completes their UserTaskRun; the result becomes the node's output in the WfSpec. "
        "The customer's signature is an ExternalEvent posted to the order's WfRun. The run waits at both, "
        "for days if needed, without tying up a worker.",
    },
    {
        "id": "setup",
        "tab": "Setup",
        "parts": [],
        "caption": "Everything the demo needs.",
        "text": [
            "# 1. LittleHorse, locally: Kernel, Kafka and dashboard in one container",
            "docker run --name littlehorse -d --restart unless-stopped \\",
            "    -e KAFKA_DATA_DIR=/data/kafka -v littlehorse-data:/data \\",
            "    -p 2023:2023 -p 8080:8080 -p 9092:9092 \\",
            "    ghcr.io/littlehorse-enterprises/littlehorse/lh-standalone:1.3.0",
            "",
            "# 2. The SDK, for the WfSpec, the workers and the API calls (also Java, Go, .NET, JavaScript)",
            "uv pip install littlehorse-client==1.3.0",
            "",
            "# 3. Where the Kernel is: LHConfig() reads LHC_ settings (these match a local server)",
            "export LHC_API_HOST=localhost",
            "export LHC_API_PORT=2023",
            "",
            "# 4. Optional: the CLI",
            "brew install littlehorse-enterprises/lh/lhctl",
            "lhctl get wfSpec cascade-demo-order",
            "lhctl get wfRun SO-10482",
        ],
    },
]


def _block(path: Path, name: str) -> list[list[Any]]:
    """A top-level function, as [line number, text]."""
    lines = path.read_text().splitlines()
    start = next(
        (
            i
            for i, line in enumerate(lines)
            if line.startswith((f"def {name}(", f"async def {name}("))
        ),
        None,
    )
    if (
        start is None
    ):  # mid-edit, or the function was renamed: show nothing rather than fail the page
        return []
    end = next(
        (
            i
            for i in range(start + 1, len(lines))
            if lines[i] and not lines[i][0].isspace()
        ),
        len(lines),
    )
    while end > start and not lines[end - 1].strip():
        end -= 1
    return [[i + 1, lines[i]] for i in range(start, end)]


def _anchor(rows: list[list[Any]], note: dict[str, Any]) -> dict[str, Any] | None:
    hits = [n for n, text in rows if note["from"] in text]
    if not hits:
        return None  # e.g. the Director note before the rule change
    first = hits[0]
    ends = [n for n, text in rows if note["to"] in text and n >= first]
    if (
        not ends
    ):  # a live edit wrote the rule differently: anchor the note to its first line
        ends = [first]
    last = ends[-1] if note.get("last") else ends[0]
    return {
        "start": first,
        "end": last,
        "new": note.get("new", False),
        **{k: note[k] for k in ("title", "kind", "business", "developer")},
    }


def page() -> dict[str, Any]:
    rows = _block(config.RULE_BOOK, "order_process")
    panels = []
    for p in PANELS:
        parts = [
            {"file": f, "rows": _block(config.ROOT / f, name)} for f, name in p["parts"]
        ]
        panels.append(
            {
                "id": p["id"],
                "tab": p["tab"],
                "caption": p["caption"],
                "parts": parts,
                "text": p.get("text"),
            }
        )
    return {
        "version": engine.latest_version(),
        "process": config.PROCESS,
        "notes": sorted(
            (a for a in (_anchor(rows, note) for note in NOTES) if a),
            key=lambda a: a["start"],
        ),
        "panels": panels,
        "task_defs": list(steps.STEPS),
        "user_tasks": list(engine.HUMAN_TASKS),
    }
