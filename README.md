# subroutiner

Runs subroutines: pipelines of **trigger → process → output**, fed by inputs.

- `inputs.py`: where events come from (`clock`: every minute; `cli`: lines typed into the running engine)
- `engine.py`: loads the pipeline file and runs every pipeline whose trigger matches an event
- `outputs.py`: where text goes (`print` only, for now)
- `health.py`: `GET /health` for monitor-hub
- `pipelines.example.json`: two example pipelines

## Run

```bash
python3 engine.py pipelines.example.json
python3 -m unittest
```

Python 3.9 standard library only.

As a service (starts at login, restarts if it stops):

```bash
./launchd/install.sh
```

## Port and health

`PORT` (default 8796), on 127.0.0.1 only: nothing off this Mac can reach it, so it's not on the
tailnet either. `GET /health` answers `ok`, or `issues: clock fell behind` (no clock event for
2 minutes) or `issues: N pipeline(s) failed on their last run`. It gives counts only, never names.
Registered on monitor-hub (`SERVICES` in `~/projects/monitor-hub/src/server.js`).

## Data

`~/.subroutiner/` (owner-only): `pipelines.json`, the live pipelines (install copies the example
the first time only), and `engine.log`, where the `print` output and errors go.

## Not yet

No catseye events, no textbot or orchestra.

## Exceptions and flags

- Missed minutes (the Mac asleep, or the engine down) are skipped, with no catch-up yet.
- Nothing is remembered between runs.
- Under launchd there is no terminal, so the `cli` input ends at once.
