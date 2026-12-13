"""Every path of the demo, end to end, against the running app and the real LittleHorse server."""

import json
import time
import urllib.error
import urllib.request

import pytest

from cascade import config, engine

from .conftest import BASE, act, start_order, state, wait_for, word


def complete(s: dict) -> bool:
    return s["status"] == "Complete"


def test_good_day_with_deposit():
    s = start_order()
    assert s["action"]["whose"] == "Raj's screen"
    assert s["action"]["suggested"] == "approve-with-deposit"
    assert "Already received" in act("submit")  # one order in, one order out
    act("approve-with-deposit")
    s = wait_for(lambda s: s["action"] and s["action"]["kind"] == "sign")
    assert "30% deposit" in s["action"]["facts"][-1]
    act("sign")
    s = wait_for(complete)
    assert all(x["word"] == "Done" for x in s["steps"])
    assert s["records"] == {
        **s["records"],
        "erp": "posted",
        "erp_repeats": 0,
        "inventory": "reserved",
        "payment": "received",
        "crm": "Won · order complete",
    }
    assert (
        s["chat"][-1]["tone"] == "good" and "Deposit received" in s["chat"][-1]["text"]
    )
    assert engine.variable(s["order"], "outcome") == "completed"


def test_approve_without_deposit_skips_it():
    start_order()
    act("approve")
    wait_for(lambda s: s["action"] and s["action"]["kind"] == "sign")
    act("sign")
    s = wait_for(complete)
    assert word(s, "Collect deposit") == "Skipped"
    assert s["records"]["payment"] == ""
    assert "net 30" in s["chat"][-1]["text"]


def test_reject_declines_the_order():
    start_order()
    act("reject")
    s = wait_for(complete)
    assert word(s, "Customer signature") == "Skipped"
    assert s["records"]["erp"] == "" and s["records"]["crm"] == "Declined"
    assert "declined" in s["chat"][-1]["text"]
    assert engine.variable(s["order"], "outcome") == "declined"


def test_bounced_deposit_is_undone():
    act("fail")
    start_order()
    act("approve-with-deposit")
    wait_for(lambda s: s["action"] and s["action"]["kind"] == "sign")
    act("sign")
    s = wait_for(lambda s: s["action"] and s["action"]["kind"] == "confirm")
    assert word(s, "Collect deposit") == "Deposit returned"
    assert (
        s["records"]["payment"] == "returned"
        and s["records"]["inventory"] == "released"
    )
    assert s["records"]["memo"] == config.CREDIT_MEMO
    act("confirm")
    s = wait_for(complete)
    assert "reversed" in s["chat"][-1]["text"]
    assert engine.variable(s["order"], "outcome") == "reversed: deposit returned"
    # LittleHorse records the named exception on the deposit step
    _, nodes = engine.read_order(s["order"])
    deposit = next(n for n in nodes if "collect-deposit" in n.node_name)
    assert [f.failure_name for f in deposit.failures] == ["deposit-returned"]


def test_raj_is_reminded_then_finance_takes_over():
    s = start_order()
    started = time.time()
    s = wait_for(
        lambda s: "reminder sent" in (s["action"] or {}).get("who", ""), timeout=35
    )
    assert time.time() - started < 20
    s = wait_for(
        lambda s: word(s, "Finance approval") == "Opened to Finance team", timeout=40
    )
    assert s["action"]["whose"] == "Finance team's screen"
    act("approve")  # the finance team can still decide
    wait_for(lambda s: s["action"] and s["action"]["kind"] == "sign")


def test_crash_while_waiting_loses_nothing():
    start_order()
    act("approve-with-deposit")
    wait_for(lambda s: s["action"] and s["action"]["kind"] == "sign")
    act("crash")
    act("sign")  # the customer signs while the workers are offline
    time.sleep(5)
    s = state()
    assert not s["systems"]
    assert word(s, "Create sales order") == "Systems down, waiting"
    assert s["records"]["erp"] == ""
    act("restart")
    s = wait_for(complete, timeout=40)
    assert s["records"]["erp"] == "posted" and s["records"]["payment"] == "received"


def test_crash_mid_step_retries_without_a_duplicate():
    start_order()
    act("approve-with-deposit")
    wait_for(lambda s: s["action"] and s["action"]["kind"] == "sign")
    act("sign")
    wait_for(
        lambda s: s["records"]["erp"] == "posted", timeout=10, every=0.1
    )  # the ERP call happened...
    act("crash")  # ...and the step dies before it reports back
    time.sleep(2)
    act("restart")
    s = wait_for(complete, timeout=60)
    assert word(s, "Create sales order") == "Done on retry"
    assert (
        s["records"]["erp"] == "posted" and s["records"]["erp_repeats"] == 1
    )  # the ERP refused the repeat


def test_unsigned_contract_closes_the_order():
    deadline = "        timeout=70,"
    rule_book = config.RULE_BOOK.read_text()
    assert rule_book.count(deadline) == 1
    config.RULE_BOOK.write_text(rule_book.replace(deadline, "        timeout=3,"))
    try:
        act("load")  # a three-second deadline, so the test doesn't wait a week
        start_order()
        act("approve")
        s = wait_for(complete)
        assert word(s, "Customer signature") == "Not signed in time"
        assert word(s, "Create sales order") == "Skipped"
        assert s["records"]["erp"] == "" and s["records"]["inventory"] == ""
        assert s["records"]["crm"] == "Won · contract not signed"
        assert "did not sign" in s["chat"][-1]["text"]
        assert engine.variable(s["order"], "outcome") == "expired: not signed"
    finally:
        act("revert")
    assert config.RULE_BOOK.read_text() == config.RULE_BOOK_ORIGINAL.read_text()


def test_rule_change_runs_beside_orders_in_flight():
    rule_book = config.RULE_BOOK.read_text()
    old = start_order()  # waits at Raj on the current version
    decl = '    fulfillment_lead = wf.declare_str("fulfillment-lead").required()\n'
    marker = '    wf.do_if(decision.is_equal_to("reject"), declined)\n'
    edited = rule_book.replace(
        decl,
        decl + '    finance_director = wf.declare_str("finance-director").required()\n',
        1,
    )
    edited = edited.replace(
        marker,
        marker
        + (
            "\n    def director_signs_off(t: WorkflowThread) -> None:\n"
            '        director = t.assign_user_task("cascade-director-approval", finance_director)\n'
            '        decision.assign(director.with_json_path("$.decision"))\n'
            '        t.do_if(decision.is_equal_to("reject"), declined)\n\n'
            "    wf.do_if(amount.is_greater_than(150000), director_signs_off)\n"
        ),
        1,
    )
    assert edited.count("finance_director") == 2
    config.RULE_BOOK.write_text(edited)
    try:
        assert "is live" in act("load")
        act(
            "approve"
        )  # the order already running finishes on its own version: no Director
        s = wait_for(lambda s: s["action"] and s["action"]["kind"] == "sign")
        assert s["version"] == old["version"]
        assert "Director approval" not in [x["label"] for x in s["steps"]]

        act("reset")
        new = start_order()
        assert new["version"] != old["version"]
        act("approve")
        s = wait_for(
            lambda s: (
                s["action"] and s["action"]["whose"] == "The Finance Director's screen"
            )
        )
        assert word(s, "Director approval").startswith("Waiting")
        director = next(x for x in s["steps"] if x["label"] == "Director approval")
        assert any(
            "150000" in line for _, line in director["code"]
        )  # "view code" shows the new rule
        act("reject")  # the Director can decline what finance approved
        s = wait_for(complete)
        assert word(s, "Customer signature") == "Skipped"
        assert engine.variable(s["order"], "outcome") == "declined"

        act("reset")
        start_order()
        act("reject")  # Raj's rejection ends it: the Director is never asked
        s = wait_for(complete)
        assert "Director approval" not in [x["label"] for x in s["steps"]]
        assert word(s, "Customer signature") == "Skipped"
    finally:
        act("revert")
    assert config.RULE_BOOK.read_text() == config.RULE_BOOK_ORIGINAL.read_text()


def test_webhook_starts_an_order_once():
    order = state()["order"]
    body = json.dumps({"order_id": order}).encode()

    def call():
        req = urllib.request.Request(
            f"{BASE}/api/webhook/deal-closed", data=body, method="POST"
        )
        try:
            with urllib.request.urlopen(req) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    assert call() == 201
    assert call() == 409
    wait_for(lambda s: s["exists"])


def refused(path: str, data: bytes = b"", **headers) -> tuple[int, str]:
    """POST something the demo should turn down. Returns the status and the error it gives."""
    req = urllib.request.Request(
        f"{BASE}/api/{path}", data=data, headers=headers, method="POST"
    )
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    return e.value.code, json.load(e.value)["error"]


def test_errors_are_reported_not_swallowed():
    assert refused("act/no-such-thing") == (400, "unknown action: no-such-thing")


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"order_id": 5}'])
def test_webhook_refuses_a_bad_body(body):
    code, error = refused("webhook/deal-closed", body)
    assert code == 400 and "must" in error
    assert not state()["exists"]


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://example.com"},
        {"Origin": "null"},
        {"Host": "example.com:8090"},
    ],
)
def test_other_websites_cannot_press_the_buttons(headers):
    assert refused("act/submit", **headers)[0] == 403
    assert not state()["exists"]


def test_reset_puts_the_deposit_switch_back():
    act("fail")
    assert state()["fail"]
    act("reset")
    assert not state()["fail"]
