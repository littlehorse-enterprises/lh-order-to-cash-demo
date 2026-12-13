"""Everything that talks to the LittleHorse server."""

import importlib.util
import ipaddress
import json
import time
from datetime import UTC, datetime, timedelta
from types import ModuleType
from typing import Any

import grpc
import littlehorse
from google.protobuf.timestamp_pb2 import Timestamp
from littlehorse.config import LHConfig
from littlehorse.model import (
    CompleteUserTaskRunRequest,
    CorrelatedEventConfig,
    DeleteWfRunRequest,
    ExternalEventDefId,
    GetLatestWfSpecRequest,
    LHStatus,
    ListNodeRunsRequest,
    NodeRun,
    PutCorrelatedEventRequest,
    PutUserTaskDefRequest,
    RunWfRequest,
    SearchWfRunRequest,
    SearchWfSpecRequest,
    UserTaskField,
    UserTaskRun,
    VariableId,
    VariableMatch,
    VariableType,
    VariableValue,
    WfRun,
    WfRunId,
)
from littlehorse.workflow import Workflow

from . import config

cfg = LHConfig()
stub = cfg.stub()

HUMAN_TASKS = (
    "cascade-approval",
    "cascade-director-approval",
    "cascade-confirm-reversal",
)
_attempts_cache: dict[
    str, int
] = {}  # task run id -> attempts, only for finished steps (they never change)


def check_server() -> str | None:
    """None if the LittleHorse server answers, otherwise a plain explanation."""
    try:
        stub.SearchWfSpec(SearchWfSpecRequest(limit=1), timeout=5)
        return None
    except grpc.RpcError as e:
        return f"The LittleHorse server did not answer ({e.code().name}). Is the 'littlehorse' container running?"


def check_local_server_target() -> str | None:
    """Prevent demo cleanup actions from running against a shared or customer server."""
    host = (cfg.get("LHC_API_HOST") or "localhost").strip().lower().strip("[]")
    if host == "localhost":
        return None
    try:
        if ipaddress.ip_address(host).is_loopback:
            return None
    except ValueError:
        pass
    return "Cascade is a local demo and only connects to localhost or a loopback IP. Unset LHC_API_HOST or set it to localhost."


def load_rule_book() -> ModuleType:
    """Read process.py fresh from disk, so edits made during the demo are picked up."""
    spec = importlib.util.spec_from_file_location("process", config.RULE_BOOK)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def register_definitions(step_functions: dict[str, Any]) -> None:
    for name in HUMAN_TASKS:
        stub.PutUserTaskDef(
            PutUserTaskDefRequest(
                name=name,
                fields=[
                    UserTaskField(name="decision", type=VariableType.STR, required=True)
                ],
            )
        )
    for name, fn in step_functions.items():
        littlehorse.create_task_def(fn, name, cfg)
    littlehorse.create_external_event_def(
        "contract-signed",
        cfg,
        correlated_event_config=CorrelatedEventConfig(
            delete_after_first_correlation=True
        ),
    )


def register_process() -> str:
    """Register process.py, then wait until the server serves that version: right after registering,
    asking for the latest version can still return the previous one, or nothing on a fresh server."""
    wf = (
        Workflow(config.PROCESS, load_rule_book().order_process)
        .with_retry_policy(retries=config.TASK_RETRIES)
        .with_task_timeout_seconds(config.TASK_TIMEOUT_SECONDS)
    )
    spec = stub.PutWfSpec(wf.compile())
    version = f"{spec.id.major_version}.{spec.id.revision}"
    for _ in range(50):
        try:
            if latest_version() == version:
                return version
        except grpc.RpcError as e:
            if e.code() != grpc.StatusCode.NOT_FOUND:
                raise
        time.sleep(0.2)
    raise RuntimeError(
        f"LittleHorse registered process version {version} but did not serve it within 10 seconds"
    )


def latest_version() -> str:
    spec = stub.GetLatestWfSpec(GetLatestWfSpecRequest(name=config.PROCESS))
    return f"{spec.id.major_version}.{spec.id.revision}"


def start_order(order: str, inputs: dict[str, Any]) -> bool:
    """Start the process for an order. False if this order number was already started (nothing new happens)."""
    try:
        stub.RunWf(
            RunWfRequest(wf_spec_name=config.PROCESS, id=order, variables=inputs)
        )
        return True
    except grpc.RpcError as e:
        if e.code() == grpc.StatusCode.ALREADY_EXISTS:
            return False
        raise


def order_inputs(order: str) -> dict[str, Any]:
    """Everything an order starts with, limited to the inputs the live process version declares
    (so the rule change can add an input, like the Finance Director, without breaking older versions)."""
    inputs = {
        "order-id": VariableValue(str=order),
        "demo-id": VariableValue(str=config.demo_id()),
        "amount": VariableValue(int=config.AMOUNT),
        "remind-after-seconds": VariableValue(int=config.REMIND_AFTER_SECONDS),
        "escalate-after-seconds": VariableValue(int=config.ESCALATE_AFTER_SECONDS),
        **{name: VariableValue(str=who) for name, who in config.PEOPLE.items()},
    }
    spec = stub.GetLatestWfSpec(GetLatestWfSpecRequest(name=config.PROCESS))
    declared = {v.var_def.name for v in spec.thread_specs["entrypoint"].variable_defs}
    return {name: value for name, value in inputs.items() if name in declared}


def read_order(order: str) -> tuple[WfRun | None, list[NodeRun]]:
    """The order's run and all its steps (every thread), or (None, []) if it has not started."""
    try:
        run = stub.GetWfRun(WfRunId(id=order))
    except grpc.RpcError as e:
        if e.code() == grpc.StatusCode.NOT_FOUND:
            return None, []
        raise
    # No thread number: returns steps from every thread (passing 0 returned none on 1.3.0).
    nodes = stub.ListNodeRuns(
        ListNodeRunsRequest(wf_run_id=WfRunId(id=order), limit=500)
    ).results
    return run, list(nodes)


def attempts(node: NodeRun) -> int:
    task_run_id = node.task.task_run_id
    key = f"{task_run_id.wf_run_id.id}/{task_run_id.task_guid}"
    if key not in _attempts_cache:
        _attempts_cache[key] = len(stub.GetTaskRun(task_run_id).attempts)
    return _attempts_cache[key]


def user_task(node: NodeRun) -> UserTaskRun:
    return stub.GetUserTaskRun(node.user_task.user_task_run_id)


def variable(order: str, name: str) -> Any:
    value = stub.GetVariable(
        VariableId(wf_run_id=WfRunId(id=order), thread_run_number=0, name=name)
    ).value
    return json.loads(value.json_obj) if value.HasField("json_obj") else value.str


def open_user_task(order: str, fragment: str) -> UserTaskRun | None:
    _, nodes = read_order(order)
    for node in nodes:
        if (
            fragment in node.node_name
            and node.HasField("user_task")
            and node.status == LHStatus.RUNNING
        ):
            return user_task(node)
    return None


def complete_user_task(task: UserTaskRun, decision: str, user_id: str) -> None:
    stub.CompleteUserTaskRun(
        CompleteUserTaskRunRequest(
            user_task_run_id=task.id,
            results={"decision": VariableValue(str=decision)},
            user_id=user_id,
        )
    )


def sign_contract(order: str) -> None:
    stub.PutCorrelatedEvent(
        PutCorrelatedEventRequest(
            key=order,
            external_event_def_id=ExternalEventDefId(name="contract-signed"),
            content=VariableValue(str="signed"),
        )
    )


def order_exists(order: str) -> bool:
    try:
        stub.GetWfRun(WfRunId(id=order))
        return True
    except grpc.RpcError as e:
        if e.code() == grpc.StatusCode.NOT_FOUND:
            return False
        raise  # no answer is not the same as no order


def first_free_order(n: int) -> str:
    """The first order number not used before. Numbers are never reused: on 1.3.0 a deleted order's
    pending timers and tasks still hit a new order with the same number. Deleted orders look free to
    order_exists, so the last number handed out is kept in a file."""
    try:
        last = int(config.LAST_ORDER_FILE.read_text())
    except (
        FileNotFoundError,
        ValueError,
    ):  # missing, or left empty by a kill mid-write
        last = 0
    n = max(n, last + 1)
    while order_exists(f"SO-{n}"):
        n += 1
    # Write beside it and rename over it, so a kill mid-write never leaves an empty file.
    tmp = config.LAST_ORDER_FILE.with_name(config.LAST_ORDER_FILE.name + ".tmp")
    tmp.write_text(str(n))
    tmp.replace(config.LAST_ORDER_FILE)
    return f"SO-{n}"


def cleanup(keep_seconds: int = config.KEEP_RECENT_SECONDS) -> int:
    """Delete old demo orders, keeping anything started in the last keep_seconds."""
    cutoff = Timestamp()
    cutoff.FromDatetime(datetime.now(UTC) - timedelta(seconds=keep_seconds))
    deleted, bookmark = 0, None
    while True:
        page = stub.SearchWfRun(
            SearchWfRunRequest(
                wf_spec_name=config.PROCESS,
                latest_start=cutoff,
                variable_filters=[
                    VariableMatch(
                        var_name="demo-id", value=VariableValue(str=config.demo_id())
                    )
                ],
                limit=100,
                bookmark=bookmark,
            )
        )
        for run_id in page.results:
            stub.DeleteWfRun(DeleteWfRunRequest(id=run_id))
            deleted += 1
        if not page.HasField("bookmark"):
            return deleted
        bookmark = page.bookmark
