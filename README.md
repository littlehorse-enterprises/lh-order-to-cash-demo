# Order to cash with LittleHorse

One order moving across people and systems at Cascade Industrial, a fictional equipment manufacturer. The order waits for a person to approve it and for the customer to sign, keeps going when the workers crash, and undoes itself when a payment bounces. A rule can change while orders are running.

![The demo page: the order's chat and steps on the left, the LittleHorse dashboard on the right](docs/demo-page.png)

An order like this takes days and passes through a salesperson, finance, the customer, the ERP, inventory and the bank, any of which can be slow, offline or wrong. Here LittleHorse owns the order from start to finish: it keeps the order's state, waits for people and events as long as needed, retries failed steps, and runs the undo when a business step fails. The workers that call each system stay ordinary functions, and the whole process is [`process.py`](process.py), about 80 lines.

## What this example demonstrates

- A person's approval, with a reminder and a hand-off to the team when nobody acts (`assign_user_task`, `schedule_reminder_task`, `release_to_group_on_deadline`)
- Waiting for the customer's signature, correlated by order ID, with a deadline: if it doesn't arrive within a week, the order closes and Dana is told (`wait_for_event` with a `timeout`, `handle_error`)
- Two systems updated at the same time (`spawn_thread`, `wait_for_threads`)
- A worker crash in the middle of an order, recovered by retries and timeouts
- A business failure, a bounced deposit, handled by an undo path (`LHTaskException`, `handle_exception`)
- No duplicate orders: the order number is the `WfRun` ID, so a second submit or webhook starts nothing
- A rule change registered as a new `WfSpec` version while older orders finish on theirs

## Getting started

### Prerequisites

- macOS or Linux with `bash`, `curl` and `pkill`
- Docker
- [uv](https://docs.astral.sh/uv/), which also installs the Python version the demo needs (3.13)
- Optional: [`lhctl`](https://littlehorse.io/docs/server/developer-guide/install), the LittleHorse CLI
- Ports 2023, 8080 and 9092 (LittleHorse) and 8090 (the demo) free
- Google Chrome, only for the browser tests

### Get the code

```sh
git clone https://github.com/littlehorse-enterprises/lh-order-to-cash-demo.git
cd lh-order-to-cash-demo
```

### Start LittleHorse

The demo uses a local LittleHorse server in one container named `littlehorse`:

```sh
docker run -d --name littlehorse --restart unless-stopped \
  -v littlehorse-data:/data \
  -p 2023:2023 -p 8080:8080 -p 9092:9092 \
  ghcr.io/littlehorse-enterprises/littlehorse/lh-standalone:1.4.0
```

The server takes up to a minute to be ready.

### Run the demo

```sh
./demo setup    # once: creates .venv with the versions in uv.lock
./demo start
./demo prepare  # before each run-through
```

Open http://localhost:8090. `./demo stop` stops it.

## Walk through an order

1. Start at http://localhost:8090/before to see the same order handled by email and spreadsheets.
2. On the demo page, send Dana's message and submit the order. Submit it again: nothing new starts.
3. Wait about 20 seconds. Raj, the approver, is reminded, then the approval opens to the finance team. Approve with a deposit.
4. Switch **Workers** off, which kills the worker process, and sign the contract. The order waits. Switch them back on and it finishes.
5. Click **Reset**, switch **Deposit transfer** to bounces, and run the order again. The stock is released, a credit memo is issued, and Luis in fulfillment confirms the reversal.
6. Open **How it's built** to see the rules and the code behind them.

To change a rule while an order is running, follow [rule-change.md](rule-change.md).

## How the pieces fit together

| Path | What it is |
|---|---|
| `process.py` | The order process, registered as the `cascade-demo-order` `WfSpec` |
| `process_original.py` | The baseline process that `prepare` restores |
| `rule-change.md` | The rule change to make during a run |
| `demo` | The launcher: `setup`, `start`, `stop`, `prepare`, `test`, `check`, `logs` |
| `cascade/steps.py` | The task workers, one async function per step |
| `cascade/engine.py` | Every call to the LittleHorse API |
| `cascade/systems.py` | The mock CRM, ERP, inventory and bank |
| `cascade/demo.py` | The demo's state and the presenter's actions |
| `cascade/view.py` | Turns the live order into what the demo page shows |
| `cascade/how.py` | The content of the How it's built page |
| `cascade/server.py` | The web server for the pages, the webhook, and the LittleHorse dashboard passed through |
| `cascade/config.py` | Ports, names, timers and the story's numbers |
| `cascade/static/` | The demo, before and How it's built pages |
| `tests/` | API and browser tests against the running demo |
| `docs/` | The screenshot in this README |

There is no separate spec file: the SDK compiles `process.py` into the `cascade-demo-order` `WfSpec`, and LittleHorse stores it. To see it, click **Process** on the demo page, or run `lhctl get wfSpec cascade-demo-order`.

The right side of the demo page is the real LittleHorse dashboard, served through the demo's own address so the page can follow the current step.

## Start an order from a CRM

Send what a CRM would send when a deal closes:

```sh
curl -i -X POST http://localhost:8090/api/webhook/deal-closed
```

The first call returns `201` and starts the order on screen. A repeat returns `409`. To start an order with another number, send `{"order_id": "SO-20001"}`. The demo page only follows its own order, so look for that one in the LittleHorse dashboard at http://localhost:8080.

More operating notes are in [RUNBOOK.md](RUNBOOK.md).

## Scope and current limitations

- The CRM, ERP, inventory, bank, chat replies and credit brief are fixed samples. No AI model or outside service is called. Cascade Industrial, Halvorsen Aggregates and all the people are fictional.
- Timers are shortened: the reminder comes after 10 seconds, the hand-off after 20 and the signature deadline after 70, standing in for 24 hours, 48 hours and a week.
- The demo is for one presenter on one machine. It listens only on localhost, connects only to a LittleHorse server on localhost, and has no login. Don't expose it on a network.
- `./demo prepare` deletes this checkout's orders older than two minutes, found by the ID in `.demo-id`. Order numbers are never reused; the last one is kept in `.last-order`.

## Development

```sh
./demo test     # all API and browser tests against the running demo, about 2 minutes
./demo check    # formatting, lint, types and the launcher script
```

The tests change `process.py` and delete old demo orders. Use a local LittleHorse server you don't mind resetting.

## Learn more

- [LittleHorse](https://github.com/littlehorse-enterprises/littlehorse)
- [LittleHorse documentation](https://littlehorse.io/docs/server)
- [LittleHorse Developer Hub](https://github.com/littlehorse-enterprises/lh-developer-hub)
- [More LittleHorse examples](https://github.com/littlehorse-enterprises/lh-examples)

## License

This example is licensed under the [Apache License 2.0](LICENSE). The LittleHorse server image it runs against is licensed separately under AGPL-3.0 and is not included here.
