"""The demo's state and the presenter's actions."""

import filecmp
import shutil
import subprocess
import sys
import threading
import time
from typing import Any

from littlehorse.model import LHStatus

from . import config, engine, view
from .systems import Systems

WORKER_LOG = config.ROOT / "workers.log"
STATUS = {LHStatus.RUNNING: "In progress", LHStatus.COMPLETED: "Complete"}


class Demo:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.systems = Systems()
        self.order = engine.first_free_order(config.FIRST_ORDER_NUMBER)
        # Dana's chat: her message, the draft card, replies, one result message
        self.chat: list[dict[str, Any]] = []
        self.fail_deposit = False
        self.systems_up = True
        self.result_posted = False
        self.notice = ""  # something the presenter should know, shown on the page
        self.workers: subprocess.Popen[bytes] | None = None

    # ---- the task workers ------------------------------------------------------
    def start_workers(self) -> None:
        with open(WORKER_LOG, "a") as log:  # the workers keep their own handle on it
            self.workers = subprocess.Popen(
                [sys.executable, "-m", "cascade", "workers"],
                cwd=config.ROOT,
                stdout=log,
                stderr=log,
            )

    def stop_workers(self) -> None:
        if self.workers and self.workers.poll() is None:
            self.workers.kill()  # SIGKILL: no clean shutdown, like a power cut
            self.workers.wait()

    def supervise(self) -> None:
        """Restart the workers if they die on their own (not when the presenter switched them off)."""
        while True:
            time.sleep(2)
            with self.lock:
                if self.systems_up and self.workers and self.workers.poll() is not None:
                    self.notice = "The workers stopped unexpectedly and were restarted. See workers.log."
                    self.start_workers()

    # ---- what the page shows -------------------------------------------------------
    def state(self) -> dict[str, Any]:
        with self.lock:
            run, nodes = engine.read_order(self.order)
            step_list = view.steps(run, nodes, self.systems_up)
            records = self.systems.records(self.order)
            return {
                "order": self.order,
                "process": config.PROCESS,
                "exists": run is not None,
                "status": STATUS.get(run.status, "Needs attention")
                if run
                else "No order yet",
                "version": f"{run.wf_spec_id.major_version}.{run.wf_spec_id.revision}"
                if run
                else "",
                "steps": step_list,
                "action": view.action(self.order, nodes, records["reminded"])
                if run
                else None,
                "chat": list(self.chat),
                "records": records,
                "systems": self.systems_up,
                "fail": self.fail_deposit,
                "notice": self.notice,
            }

    def notify(self, order: str) -> dict[str, Any]:
        """The notify step: Dana's message and the CRM status, for any order.
        The chat only shows the order on the page. A retried step posts nothing new."""
        message, crm = view.result_message(
            engine.variable(order, "outcome"), engine.variable(order, "decision")
        )
        with self.lock:
            self.systems.set_crm(order, crm)
            if order == self.order and not self.result_posted:
                self.chat.append(message)
                self.result_posted = True
        return {"ok": True}

    # ---- presenter actions -----------------------------------------------------------
    def send_chat(self, text: str) -> None:
        with self.lock:
            self.chat.append({"who": "dana", "type": "text", "text": text})
            self.chat.append(view.draft_card(self.order))

    def submit(self) -> str:
        with self.lock:
            if engine.start_order(self.order, engine.order_inputs(self.order)):
                reply = f"Order {self.order} received. A message will follow here when it's done."
                self.systems.set_crm(self.order, "Won · order in progress")
            else:
                reply = f"Already received. Order {self.order} is in progress, nothing new started."
            self.chat.append({"who": "assistant", "type": "text", "text": reply})
            return reply

    def decide(self, decision: str) -> str:
        fragment = (
            "cascade-confirm-reversal" if decision == "confirm" else "approval"
        )  # Raj's or the Director's
        task = engine.open_user_task(self.order, fragment)
        if not task:
            return "Nothing is waiting for that person."
        # Whoever holds the task decides; if it was released to the team, a team member (the director) takes it.
        user = task.user_id or config.PEOPLE["finance-director"]
        engine.complete_user_task(
            task, "confirmed" if decision == "confirm" else decision, user
        )
        return {
            "approve": "Approved",
            "approve-with-deposit": "Approved with deposit",
            "reject": "Rejected",
            "confirm": "Luis confirmed the reversal",
        }[decision]

    def sign(self) -> str:
        engine.sign_contract(self.order)
        return "Contract signed"

    def load_rules(self) -> str:
        return f"Process version {engine.register_process()} is live. New orders use it; running orders keep theirs."

    def revert_rules(self) -> str:
        shutil.copy(config.RULE_BOOK_ORIGINAL, config.RULE_BOOK)
        return f"Process reverted. Version {engine.register_process()} is live."

    def crash(self) -> str:
        with self.lock:
            if self.systems_up:
                self.systems_up = False
                self.stop_workers()
            return "The workers are offline (their process was killed)."

    def restart(self) -> str:
        with self.lock:
            if not self.systems_up:
                self.start_workers()
                self.systems_up = True
            return "The workers are back online."

    def toggle_deposit(self) -> str:
        with self.lock:
            self.fail_deposit = not self.fail_deposit
            return (
                "The next deposit will bounce."
                if self.fail_deposit
                else "The next deposit will clear."
            )

    def reset(self) -> str:
        with self.lock:
            self.chat.clear()
            self.result_posted = False
            self.fail_deposit = False
            self.notice = ""
            self.order = engine.first_free_order(int(self.order.split("-")[1]) + 1)
            return f"Reset. Next order is {self.order}."

    def prepare(self) -> str:
        """Everything back to the start of a demo, in one press."""
        self.restart()
        notes = []
        if not filecmp.cmp(config.RULE_BOOK, config.RULE_BOOK_ORIGINAL, shallow=False):
            self.revert_rules()
            notes.append("process reverted")
        notes.append(f"{engine.cleanup()} old orders cleaned up")
        self.reset()
        return f"Ready for a call: switches on, {', '.join(notes)}, next order {self.order}."
