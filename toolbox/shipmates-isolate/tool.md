---
name: shipmates-isolate
description: Shipmates: Provision and tear down isolated System-Under-Test (SUT) runtimes per worktree or chunk — cloned iOS Simulator UDIDs, isolated Android emulator ports, and ephemeral TCP ports + data directories — so parallel agents never clash. Never a slash command; use implicitly during live app verification.
---

# isolate

A deterministic helper for isolating external SUT runtimes per worktree/chunk during `/shipmates-auto-trunk` or `/shipmates-qa`.

## Run it

`isolate.py` sits next to this file.

```bash
# Provision an isolated iOS Simulator clone (never share global "booted")
python3 isolate.py provision --chunk chunk-01 --driver ios-sim --base-device "iPhone 16 Pro"

# Provision an isolated web/CLI port + data dir
python3 isolate.py provision --chunk chunk-02 --driver web

# List active isolated runtimes
python3 isolate.py list

# Unconditional cleanup (shutdown + delete cloned simulator, remove temp data)
python3 isolate.py teardown --chunk chunk-01 --keep-evidence
```

Exit codes: `0` success; `2` invalid input; `3` provisioning/runtime command failed.

## Returned environment variables

- `ios-sim`: `SHIPMATES_SIM_UDID`, `SHIPMATES_SIM_NAME`, `SHIPMATES_DATA_DIR`, `SHIPMATES_EVIDENCE_DIR`
- `android`: `SHIPMATES_ANDROID_PORT`, `SHIPMATES_ANDROID_SERIAL`, `SHIPMATES_DATA_DIR`, `SHIPMATES_EVIDENCE_DIR`
- `web` / `cli-http`: `SHIPMATES_PORT`, `SHIPMATES_DATA_DIR`, `SHIPMATES_EVIDENCE_DIR`
