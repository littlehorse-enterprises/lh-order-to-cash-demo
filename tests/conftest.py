"""Checks run against the running demo (./demo start), exactly as it runs on a call.

Each test starts from ./demo prepare (the same action). Run them all with: ./demo test
"""

import json
import time
import urllib.request

import pytest

BASE = "http://localhost:8090"


def api(path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    method = "POST" if data is not None or path.startswith(("act/", "chat")) else "GET"
    req = urllib.request.Request(
        f"{BASE}/api/{path}",
        data=data or (b"{}" if method == "POST" else None),
        method=method,
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def act(name: str) -> str:
    return api(f"act/{name}")["msg"]


def state() -> dict:
    return api("state")


def wait_for(check, timeout: float = 30, every: float = 0.5) -> dict:
    """Poll the demo until check(state) is true; return that state."""
    end = time.time() + timeout
    while True:
        s = state()
        if check(s):
            return s
        if time.time() > end:
            raise AssertionError(f"timed out; last state: {json.dumps(s['steps'])}")
        time.sleep(every)


def word(s: dict, label: str) -> str:
    return next(x["word"] for x in s["steps"] if x["label"] == label)


def start_order() -> dict:
    """Dana's chat message, the draft card, and her submit. Returns the state once Raj's card is up."""
    api("chat", {"text": "Closed Halvorsen Aggregates, $180K, net 30"})
    assert "received" in act("submit")
    return wait_for(lambda s: s["action"] and s["action"]["kind"] == "approval")


@pytest.fixture(autouse=True)
def prepared():
    assert "Ready for a call" in act("prepare")
    yield
    act("prepare")
