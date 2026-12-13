"""Turns the live order in LittleHorse into what the demo page shows: the steps, the decision
someone owes, Dana's result message, and the code behind each step."""

from typing import Any

from littlehorse.model import LHStatus, NodeRun, WfRun

from . import config, engine

# (node-name fragment, label) in story order. Status always comes from LittleHorse.
MAIN = [
    ("credit-brief", "Credit brief (sample)"),
    ("cascade-approval", "Finance approval"),
    ("contract-signed", "Customer signature"),
    ("create-sales-order", "Create sales order"),
    ("reserve-inventory", "Reserve inventory"),
    ("collect-deposit", "Collect deposit"),
]
DIRECTOR = (
    "cascade-director-approval",
    "Director approval",
)  # appears once the rule change is loaded
UNDO = [
    ("release-inventory", "Release reservation"),
    ("issue-credit-memo", "Issue credit memo"),
    ("cascade-confirm-reversal", "Luis confirms reversal"),
]
LAST = [("notify-account-executive", "Notify account executive (Dana)")]
# How the app shows the people the process assigns work to (the app's directory, not the rule book).
PEOPLE = {
    "raj": "Raj",
    "luis": "Luis",
    "elena": "the Finance Director",
    "finance": "Finance team",
}
# Extra words that pull a step's related lines out of the rule book.
ALIASES = {
    "cascade-approval": ["approval,", "approval."],
    "cascade-director-approval": ["director", "150000"],
    "collect-deposit": ["deposit"],
}
DECISION_BUTTONS = [
    ["approve", "Approve"],
    ["approve-with-deposit", "Approve with deposit"],
    ["reject", "Reject"],
]

_code_cache: dict[str, Any] = {"mtime": None, "lines": []}


def rule_book_lines() -> list[str]:
    mtime = config.RULE_BOOK.stat().st_mtime
    if _code_cache["mtime"] != mtime:
        _code_cache.update(mtime=mtime, lines=config.RULE_BOOK.read_text().splitlines())
    return _code_cache["lines"]


def code_for(key: str) -> list[list[Any]]:
    """The lines of order_process that define this step, as [line number, text]."""
    lines = rule_book_lines()
    start = next(
        (i for i, line in enumerate(lines) if line.startswith("def order_process")),
        None,
    )
    if (
        start is None
    ):  # mid-edit, or the function was renamed: show no code rather than fail the page
        return []
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("def ")),
        len(lines),
    )
    words = [key, *ALIASES.get(key, [])]
    return [
        [i + 1, lines[i].strip()]
        for i in range(start, end)
        if any(w in lines[i] for w in words)
    ]


def describe(node: NodeRun, systems_up: bool) -> tuple[str, str]:
    """(kind, word) for one step: kind drives the color, word is what the page says."""
    status = node.status
    if status == LHStatus.COMPLETED:
        if node.HasField("task") and engine.attempts(node) > 1:
            return (
                "done",
                "Done on retry",
            )  # the first attempt died with the workers
        return "done", "Done"
    if node.HasField("external_event") and any(
        f.failure_name == "TIMEOUT" for f in node.failures
    ):
        return "warn", "Not signed in time"
    if status == LHStatus.EXCEPTION and node.failures:  # a named business outcome
        return "failed", node.failures[-1].failure_name.replace("-", " ").capitalize()
    if status in (LHStatus.ERROR, LHStatus.EXCEPTION):
        return "failed", "Did not complete"
    if status in (LHStatus.HALTING, LHStatus.HALTED):
        return "warn", "Paused"
    if node.HasField("user_task"):
        task = engine.user_task(node)
        if task.user_id:
            return "active", f"Waiting for {PEOPLE.get(task.user_id, task.user_id)}"
        return "warn", f"Opened to {PEOPLE.get(task.user_group, task.user_group)}"
    if node.HasField("external_event"):
        return "active", "Waiting for customer"
    if not systems_up:
        return "warn", "Systems down, waiting"
    return "active", "Running"


def steps(
    run: WfRun | None, nodes: list[NodeRun], systems_up: bool
) -> list[dict[str, Any]]:
    by_key = {}
    for node in nodes:
        for key, _ in MAIN + UNDO + LAST + [DIRECTOR]:
            if key in node.node_name:
                by_key[key] = node
    main = MAIN[:2] + ([DIRECTOR] if DIRECTOR[0] in by_key else []) + MAIN[2:]
    plan = main + (UNDO if any(k in by_key for k, _ in UNDO) else []) + LAST
    finished = run is not None and run.status == LHStatus.COMPLETED
    result = []
    for key, label in plan:
        if key in by_key:
            kind, word = describe(by_key[key], systems_up)
        else:
            kind, word = "wait", "Skipped" if finished else "Waiting"
        result.append(
            {
                "label": label,
                "kind": kind,
                "word": word,
                "undo": (key, label) in UNDO,
                "node": by_key[key].node_name if key in by_key else "",
                "code": code_for(key),
            }
        )
    return result


def action(order: str, nodes: list[NodeRun], reminded: bool) -> dict[str, Any] | None:
    """The decision a person owes the process right now, with the data the process gathered for it."""
    for node in nodes:
        if node.status != LHStatus.RUNNING:
            continue
        name = node.node_name
        if "cascade-approval" in name:
            task = engine.user_task(node)
            brief = engine.variable(order, "credit-brief")
            if task.user_id:
                who = "Raj Patel · Finance Manager" + (
                    " · reminder sent" if reminded else ""
                )
                whose = "Raj's screen"
            else:
                who = f"Finance team · Raj did not respond within {config.ESCALATE_AFTER_SECONDS} seconds ({config.REAL_ESCALATE} in real life)"
                whose = "Finance team's screen"
            return {
                "kind": "approval",
                "who": who,
                "app": "Cascade Approvals",
                "whose": whose,
                "title": f"Approve credit for {config.CUSTOMER}, ${config.AMOUNT:,}",
                "tag": f"Sample credit brief · {brief['risk']} risk · advice only",
                "lead": f"Recommends: {brief['recommendation']}",
                "facts": brief["facts"],
                "suggested": brief["suggested"],
                "buttons": DECISION_BUTTONS,
                "note": f"Demo time: the reminder at {config.REMIND_AFTER_SECONDS}s and the hand-off to finance at "
                f"{config.ESCALATE_AFTER_SECONDS}s stand for {config.REAL_REMIND} and {config.REAL_ESCALATE}.",
            }
        if "cascade-director-approval" in name:
            brief = engine.variable(order, "credit-brief")
            raj = {
                "approve": "Approve",
                "approve-with-deposit": "Approve with 30% deposit",
                "reject": "Reject",
            }[engine.variable(order, "decision")]
            return {
                "kind": "approval",
                "who": "Finance Director",
                "app": "Cascade Approvals",
                "whose": "The Finance Director's screen",
                "title": "Second approval: orders over $150,000",
                "tag": f"Raj decided: {raj}",
                "lead": f"Sample credit brief: {brief['risk']} risk. {brief['recommendation']}",
                "facts": brief["facts"],
                "suggested": "",
                "buttons": DECISION_BUTTONS,
            }
        if "contract-signed" in name:
            terms = {
                "approve": "Net 30",
                "approve-with-deposit": f"30% deposit (${config.DEPOSIT:,}), net 30",
            }[engine.variable(order, "decision")]
            return {
                "kind": "sign",
                "who": f"{config.CUSTOMER} · customer",
                "app": "Contract signing page",
                "whose": "The customer's screen",
                "title": f"Sign the contract for {order}",
                "facts": [*config.LINE_ITEMS, f"Terms approved by finance: {terms}"],
                "buttons": [["sign", "Sign contract"]],
                "note": "Real life: a signature can take days. The order waits here, tracked, for as long as it takes.",
            }
        if "cascade-confirm-reversal" in name:
            return {
                "kind": "confirm",
                "who": "Luis Ortega · Fulfillment Lead",
                "app": "Cascade Fulfillment tasks",
                "whose": "Luis's screen",
                "title": f"Confirm reversal of {order}",
                "facts": [
                    f"The ${config.DEPOSIT:,} deposit was returned by the bank",
                    "Inventory reservation already released",
                    f"Credit memo {config.CREDIT_MEMO} issued against the posted order",
                ],
                "buttons": [["confirm", "Confirm reversal"]],
            }
    return None


def draft_card(order: str) -> dict[str, Any]:
    """The chat assistant's reply. A fixed sample: always the Halvorsen order."""
    return {
        "who": "assistant",
        "type": "card",
        "text": "Order summary, ready to submit. Does this look right?",
        "lines": [
            f"{config.CUSTOMER} · ${config.AMOUNT:,} · Net 30",
            *config.LINE_ITEMS,
            f"Order number {order}",
        ],
    }


def result_message(outcome: str, decision: str) -> tuple[dict[str, Any], str]:
    """Dana's one message when the order ends, and the CRM status that goes with it."""
    if outcome == "declined":
        return _msg(
            f"Finance declined the {config.CUSTOMER} order. Nothing was booked.", "warn"
        ), "Declined"
    if outcome == "expired: not signed":
        return _msg(
            f"{config.CUSTOMER} did not sign within a week, so the order was closed. Nothing was booked. "
            "Follow up with the customer and resubmit if they still want it.",
            "warn",
        ), "Won · contract not signed"
    if outcome.startswith("reversed"):
        return _msg(
            f"{config.CUSTOMER} order was reversed: the ${config.DEPOSIT:,} deposit was returned by the bank. "
            f"Inventory released, credit memo {config.CREDIT_MEMO} issued. Tell the customer the order is on hold until payment clears.",
            "warn",
        ), "Won · order reversed"
    if decision != "approve-with-deposit":
        return _msg(
            f"{config.CUSTOMER} order is complete on net 30 terms. Ships Thursday.",
            "good",
        ), "Won · order complete"
    return _msg(
        f"{config.CUSTOMER} order is complete. Deposit received, ships Thursday.",
        "good",
    ), "Won · order complete"


def _msg(text: str, tone: str) -> dict[str, Any]:
    return {"who": "assistant", "type": "result", "text": text, "tone": tone}
