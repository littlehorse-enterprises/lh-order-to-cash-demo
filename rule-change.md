# Optional rule change: director approval

Add a second approval for orders over $150,000. This demonstrates WfSpec versioning: running orders stay on their original version; new orders use the registered version.

## Change

Add this required input beside the other declarations:

```python
    finance_director = wf.declare_str("finance-director").required()
```

After `wf.do_if(decision.is_equal_to("reject"), declined)`, add:

```python
    def director_signs_off(t: WorkflowThread) -> None:
        director = t.assign_user_task("cascade-director-approval", finance_director)
        decision.assign(director.with_json_path("$.decision"))
        t.do_if(decision.is_equal_to("reject"), declined)

    wf.do_if(amount.is_greater_than(150000), director_signs_off)
```

Placing it after the `declined` branch means the Director only sees orders Raj did not reject, and a Director rejection takes the same decline path.

`config.PEOPLE` already supplies `finance-director` as an order input.

## Register and verify

1. Save `process.py` and select **Load process changes**. The app registers a new WfSpec version.
2. Start an order over $150,000. Approve it as Raj; verify the Director task appears.
3. Start an order before registering the change and confirm it remains on its original version.
4. Restore baseline with **Revert process** or `./demo prepare`.

Review generated edits before loading them. The test `test_rule_change_runs_beside_orders_in_flight` applies and checks this change.
