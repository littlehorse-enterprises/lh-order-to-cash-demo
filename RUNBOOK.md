# Operating notes

Setup, the walkthrough and the webhook are in [README.md](README.md). This file covers what runs where, logs and troubleshooting.

## What runs where

| Component | Address or behavior |
|---|---|
| LittleHorse API | `localhost:2023` |
| LittleHorse dashboard | `localhost:8080`, also shown inside the demo page through port 8090 |
| Demo server | `localhost:8090`: `/` demo, `/before` the manual process, `/how` how it's built |
| Task workers | A separate child process, stopped and restarted by the **Workers** switch |
| Demo records | In memory, reset when the demo restarts |
| Order state | Stored by LittleHorse |
| Next order number | `.last-order` |
| This checkout's ID | `.demo-id`, used to find this checkout's orders |

## Orders and cleanup

- `./demo prepare` restores `process_original.py`, registers it, resets the switches, starts the workers, deletes this checkout's orders older than two minutes and picks a new order number. Don't run it against a LittleHorse server with data you want to keep.
- Order numbers are never reused on the same server. Keep `.last-order`; if it's lost, write a number into it that is higher than any order already on the server.
- The webhook accepts any `SO-<digits>` number. The demo page only follows its own current order.

## Process changes

Edit `process.py`, then click **Load process changes** or run:

```sh
curl -X POST http://localhost:8090/api/act/load
```

New orders use the new version. Running orders finish on the version they started on. **Revert process** and `./demo prepare` both restore `process_original.py`.

## Logs and shutdown

```sh
./demo logs
./demo stop
```

The logs are `demo.log` and `workers.log`. `./demo stop` stops the demo server and its workers; LittleHorse data stays.

## Troubleshooting

| Symptom | Check |
|---|---|
| The demo doesn't start | Docker is running, the `littlehorse` container is up, and ports 2023, 8080 and 8090 are free. See `demo.log`. |
| The dashboard is blank | The container publishes port 8080. |
| An order doesn't move | The workers show as online on the demo page. See `workers.log`. |
| "Already received" on the first submit | Click **Reset** for a new order number. |
| The process is still changed after a rule-change run | Run `./demo prepare` or click **Revert process**. |
