"""Cascade Industrial's order process. This file is the business rule book.

Edit it, then press "Load process changes" on the demo page: LittleHorse
registers it as a new version. Orders already running finish on the version they
started on.
"""

from littlehorse.model import CorrelatedEventConfig, LHErrorType
from littlehorse.workflow import SpawnedThreads, WorkflowThread


def order_process(wf: WorkflowThread) -> None:
    order = wf.declare_str("order-id").required()
    # marks this checkout's orders, so cleanup touches nothing else
    wf.declare_str("demo-id").required().searchable()
    # for rules that depend on size (see rule-change.md)
    amount = wf.declare_int("amount").required()
    remind_after = wf.declare_int("remind-after-seconds").required()
    escalate_after = wf.declare_int("escalate-after-seconds").required()
    # who approves credit, and their team: set per order
    approver = wf.declare_str("approver").required()
    approver_team = wf.declare_str("approver-team").required()
    fulfillment_lead = wf.declare_str("fulfillment-lead").required()
    brief = wf.declare_json_obj("credit-brief")
    decision = wf.declare_str("decision")
    # how the order ended, for the order history
    outcome = wf.declare_str("outcome", "completed").searchable()

    brief.assign(wf.execute("credit-brief", order))

    approval = wf.assign_user_task("cascade-approval", approver, approver_team)
    wf.schedule_reminder_task(approval, remind_after, "remind-approver", order)
    wf.release_to_group_on_deadline(approval, escalate_after)
    decision.assign(approval.with_json_path("$.decision"))

    def declined(t: WorkflowThread) -> None:
        outcome.assign("declined")
        t.execute("notify-account-executive", order)
        t.complete()

    wf.do_if(decision.is_equal_to("reject"), declined)

    # Match a signature event to this order even when an external system only
    # knows the business key. The customer has a week to sign.
    signature = wf.wait_for_event(
        "contract-signed",
        timeout=70,  # a week, at the demo's compressed time
        correlation_id=order,
        correlated_event_config=CorrelatedEventConfig(
            delete_after_first_correlation=True
        ),
        return_type=str,
    )

    def not_signed(t: WorkflowThread) -> None:
        outcome.assign("expired: not signed")

    def expired(t: WorkflowThread) -> None:
        t.execute("notify-account-executive", order)
        t.complete()

    # Nothing is booked before the signature, so there is nothing to undo.
    wf.handle_error(signature, not_signed, LHErrorType.TIMEOUT)
    wf.do_if(outcome.is_equal_to("expired: not signed"), expired)

    erp = wf.spawn_thread(lambda t: t.execute("create-sales-order", order), "erp")
    stock = wf.spawn_thread(lambda t: t.execute("reserve-inventory", order), "stock")
    wf.wait_for_threads(SpawnedThreads.from_list(erp, stock))

    def take_deposit(t: WorkflowThread) -> None:
        deposit = t.execute("collect-deposit", order)

        def undo(u: WorkflowThread) -> None:
            outcome.assign("reversed: deposit returned")
            u.execute("release-inventory", order)
            u.execute("issue-credit-memo", order)
            u.assign_user_task("cascade-confirm-reversal", fulfillment_lead)

        # If the bank returns the deposit, undo what was done.
        # A crash is not this: it is retried instead.
        t.handle_exception(deposit, undo, "deposit-returned")

    wf.do_if(decision.is_equal_to("approve-with-deposit"), take_deposit)
    wf.execute("notify-account-executive", order)
