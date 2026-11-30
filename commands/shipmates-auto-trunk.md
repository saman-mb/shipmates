---
name: shipmates-auto-trunk
description: "Shipmates: Run an isolated, self-verifying, trunk-based development loop — parse a goal into vertical chunks, isolate each chunk in its own git worktree and isolated SUT runtime (e.g., cloned iOS Simulator), code + test, self-verify by driving the live app, ratchet defects into tests/evals, and commit/push to trunk. Repeat until the task list is empty and checks are green."
argument-hint: <goal> [mode=plan|run] [push=no-push|push] [sut=auto|ios-sim|android|web|cli-http|off] [isolate=on|off] [stop-after=N] [verify-command=<cmd>] [eval-command=<cmd>]
allowed-tools: Bash, Read, Write, Edit, Agent, Grep, Glob
disable-model-invocation: true
---
# /shipmates-auto-trunk — Isolated, self-verifying trunk loop

<!-- shipmates:bootstrap -->
Take a single goal and run it to done on the default branch: break it into an
ordered list of small vertical chunks, isolate each chunk in a dedicated git
worktree and isolated System-Under-Test (SUT) runtime, write or modify a failing
test before every source change, implement the smallest change, run the repo's
deterministic verification command, **self-verify by driving the live built app**
(e.g., cloned iOS Simulator, Android emulator, or isolated web/CLI port), ratchet
any discovered defect into a test/eval before fixing, and land each certified
chunk directly onto trunk. Keep looping until the chunk list is empty and all
gates stay green.

This is the workflow for a repo where you want every change to land as a
small, proven commit on the main line rather than as a reviewed PR — without
trusting unit tests alone. By default it **plans only** (`mode=plan`) and
**never pushes** (`push=no-push`). Both commits and pushes are opt-in, and the
run stops for the captain whenever a hard bound is hit.

**Scope vs `/shipmates-ship-issue`.** `/shipmates-ship-issue` takes a tracked
issue to a reviewed PR. `/shipmates-auto-trunk` takes a free-text goal straight to
trunk commits with zero issue/ticket ceremony.

The goal and optional knobs come from the Runtime input section at the end of
this workflow.

---

## Config

- `MODE` = `plan` (default) — build the chunk list, preview the intended commits
  and SUT strategy, and stop without writing to the working tree. `run` —
  execute the full isolated loop and commit each certified chunk to
  `COMMIT_TARGET`.
- `PUSH_MODE` = `no-push` (default). `push` pushes commits to the remote after
  each green landing, only when `MODE=run`.
- `SUT_DRIVER` = `auto` (default) — discover live app driver (`ios-sim`,
  `android`, `web`, `cli-http`) from repo docs (`{{project-instructions}}`,
  `README.md`, `Makefile`); `off` skips live SUT verification and gates on
  `VERIFY_COMMAND` only.
- `ISOLATE` = `on` (default) — run each chunk in a dedicated git worktree and
  provision an isolated SUT runtime via `toolbox/shipmates-isolate/isolate.py`
  so parallel agents never clash on shared simulators, emulators, ports, or
  mutable data dirs.
- `COMMIT_TARGET` = the repo's default branch
  (`gh repo view --json defaultBranchRef -q .defaultBranchRef.name`, or
  `git symbolic-ref refs/remotes/origin/HEAD` when offline).
- `VERIFY_COMMAND` = deterministic build/unit/lint command discovered from repo
  docs or CI config.
- `EVAL_COMMAND` = optional accuracy/eval command discovered from repo docs or
  supplied via `eval-command=<cmd>`.
- `MAX_RED_ROUNDS` = `3` — max fix/ratchet rounds per chunk before stopping and
  escalating.
- `STOP_AFTER` = `10` — hard brake on the number of chunks processed in one run.

## Stage 0 — Intake & repo context

Parse the runtime input first:
- **`mode=run`** — set `MODE=run`. Anything else keeps `plan`.
- **`push=push`** — set `PUSH_MODE=push`. Anything else keeps `no-push`.
- **`sut=<driver>`** — override `SUT_DRIVER` (`auto|ios-sim|android|web|cli-http|off`).
- **`isolate=off`** — disable worktree/SUT runtime isolation (not recommended for
  parallel runs).
- **`stop-after=<N>`** — override `STOP_AFTER`; `<N>` must be a positive integer.
- **`verify-command=<cmd>`** — override `VERIFY_COMMAND` (echoed in report).
- **`eval-command=<cmd>`** — override `EVAL_COMMAND` (echoed in report).
- Everything else is the `<goal>`.

Then read the repo context:
1. Default branch and whether it is protected. If the default branch cannot
   accept direct pushes, record the protection status; Stage 2 degrades to
   branch+PR or stops loudly rather than failing mid-loop.
2. Whether the repo has tests (`no-test repo` is stated explicitly).
3. `VERIFY_COMMAND`, `EVAL_COMMAND`, and live-app run/drive tooling from repo
   docs (`{{project-instructions}}`, `README.md`, `Makefile`).
4. Required commit trailers from the session context.

## Stage 1 — Build the chunk list  (agent: `product-manager`)

Spawn the `product-manager` to turn the `<goal>` into an ordered list of 1–10
small, vertical chunks. Each chunk includes:
- A single discrete change (bug fix, feature slice, or unblocking refactor).
- Explicit **Live SUT Acceptance Criteria** when `SUT_DRIVER != off` (what real
  user journey or behavior must be observed on the running app).
- Dependencies between chunks.

In `plan` mode, stop after this stage and print the chunk list, discovered
`VERIFY_COMMAND`, `SUT_DRIVER`, and `COMMIT_TARGET`. No file is changed.

## Stage 2 — Isolated self-verifying trunk loop  (agents: `sdet`, `senior-engineer`)

While the chunk list is not empty and the chunk counter is below `STOP_AFTER`:

1. **Select the next unblocked chunk.**
2. **Isolate worktree & SUT runtime (`ISOLATE=on`).**
   - `git fetch origin` and cut a dedicated worktree at
     `.shipmates/worktrees/<chunk-id>` from `origin/<COMMIT_TARGET>`.
   - If `SUT_DRIVER != off`, provision an isolated runtime with
     `toolbox/shipmates-isolate/isolate.py provision --chunk <chunk-id> --driver <driver>`:
     - `ios-sim`: clones a dedicated simulator UDID (`SHIPMATES_SIM_UDID`). Target
       **only** that UDID in all `xcodebuild` / `simctl` / `idb` commands — never
       global `"booted"`.
     - `android`: allocates `SHIPMATES_ANDROID_SERIAL` / `SHIPMATES_ANDROID_PORT`.
     - `web` / `cli-http`: allocates ephemeral `SHIPMATES_PORT` + isolated
       `SHIPMATES_DATA_DIR`.
   - Register unconditional teardown (`isolate.py teardown --chunk <chunk-id> --keep-evidence`
     and `git worktree remove`) so failures never leak simulators or worktrees.
3. **Write or update a failing test.** Spawn the `sdet` inside the worktree to
   add or modify a test that asserts the expected behaviour and **fails now**
   (skip and note if `no-test repo`).
4. **Implement the minimal change.** Spawn a `senior-engineer` inside the
   worktree to make the smallest change that passes the test.
5. **Run deterministic gates (`VERIFY_COMMAND` + `EVAL_COMMAND`).** The `sdet`
   runs them in the worktree. If red, iterate with `senior-engineer` within
   `MAX_RED_ROUNDS`.
6. **Self-verify by driving the live app (`SUT_DRIVER != off`).**
   - Build and launch the app inside the isolated runtime (`$SHIPMATES_SIM_UDID`,
     `$SHIPMATES_ANDROID_SERIAL`, or `$SHIPMATES_PORT`).
   - Spawn `sdet` to drive the chunk's acceptance journeys and adversarial edge
     cases (empty/long inputs, rapid taps, scroll/viewport clipping, rendered
     state accuracy) via accessibility/UI-tree inspection and live log streams.
     Capture screenshots to `$SHIPMATES_EVIDENCE_DIR` only at failure/checkpoint
     boundaries — avoid slow per-step screenshot pixel-peeping.
   - **Defect Ratchet:** If live SUT verification finds any defect:
     1. Log the repro steps and observed vs. expected output.
     2. Add a reproducing automated test or eval case first so the suite catches
        it permanently.
     3. Fix the root cause with `senior-engineer`, rebuild, and re-run both
        deterministic gates and live SUT verification (bounded by `MAX_RED_ROUNDS`).
   - If `MAX_RED_ROUNDS` is exhausted without passing, tear down the worktree and
     isolated runtime, record the failure + evidence path, and stop/move on
     without touching `COMMIT_TARGET`.
7. **Serialized commit & push to `COMMIT_TARGET` (`MODE=run`).**
   - Acquire a repo-local trunk lock (`.git/shipmates-trunk.lock`).
   - Fetch `origin/<COMMIT_TARGET>` and rebase the certified worktree onto it.
   - If `origin/<COMMIT_TARGET>` advanced during this chunk's run, re-run
     `VERIFY_COMMAND` (and live SUT smoke when `SUT_DRIVER != off`) on the
     rebased tree before landing.
   - Fast-forward `COMMIT_TARGET` to the rebased commit (conventional commit
     message + required trailers).
   - If `PUSH_MODE=push`, push to `origin/<COMMIT_TARGET>` (no force push). If
     rejected by protection/hook, release lock and stop loudly.
   - Release `.git/shipmates-trunk.lock`, run `isolate.py teardown --keep-evidence`,
     and remove the worktree.
8. **Discover new chunks & loop.** Append any newly uncovered follow-ups to the
   chunk list and advance to the next chunk.

## Stage 3 — Stop & report

Stop when the chunk list is empty (or `STOP_AFTER` / `MAX_RED_ROUNDS` is hit),
all committed changes are verified green on `COMMIT_TARGET`, and all temporary
worktrees and isolated runtimes are torn down.

Report:
- Mode (`plan` / `run`), `PUSH_MODE`, `SUT_DRIVER`, and `ISOLATE`.
- Chunks completed, rolled back, and newly discovered.
- Commits landed (messages and SHAs) + tests/evals ratcheted from live QA.
- Evidence directory paths (`.shipmates/isolate/<chunk-id>/evidence`).
- Any remaining chunks, blocked pushes, or escalated failures.

---

### Guardrails

- **No force push.** Never rewrite trunk history.
- **No shared simulator/port clobbering.** With `ISOLATE=on`, never target
  global `"booted"` simulators or hardcoded shared ports; always tear down cloned
  simulators on exit.
- **No unit-test-only false positives.** When `SUT_DRIVER != off`, a chunk is
  not certified until the live built app passes its acceptance journeys.
- **Bounded loops.** `MAX_RED_ROUNDS` and `STOP_AFTER` are hard caps.
- **Protected-branch degrade.** Direct push to a protected branch is detected up
  front; the run falls back to a branch+PR workflow or stops loudly.
- **Green trunk.** Never leave `COMMIT_TARGET` red; abort/teardown dirty
  worktrees on unrecovered failures.
- **Plan by default.** `mode=run` and `push=push` remain opt-in.

## Parameters

| Name | Required | Token | Values | Default | Mutates | Help |
|------|----------|-------|--------|---------|---------|------|
| goal | yes | `<goal>` | free text | — | — | Natural-language objective; becomes the ordered chunk list. |
| mode | no | `mode=plan` / `mode=run` | plan / run | plan | yes | `run` executes and commits to trunk; `plan` previews only. |
| push | no | `push=no-push` / `push=push` | no-push / push | no-push | yes | Whether to push commits to the remote; only honored when `mode=run`. |
| sut | no | `sut=auto\|ios-sim\|android\|web\|cli-http\|off` | driver | auto | — | Live app driver for self-verification (`off` = unit checks only). |
| isolate | no | `isolate=on` / `isolate=off` | on / off | on | — | Isolate each chunk in a git worktree and cloned/ephemeral SUT runtime. |
| stop-after | no | `stop-after=<N>` | positive integer | 10 | — | Safety brake: max chunks before a forced pause. |
| verify-command | no | `verify-command=<cmd>` | shell string | repo default | — | Override the deterministic verification command; captain-supplied. |
| eval-command | no | `eval-command=<cmd>` | shell string | repo default | — | Optional eval/accuracy suite command; captain-supplied. |

## Runtime input

Parse `$ARGUMENTS` as follows: the first contiguous run of non-knob tokens is
the `<goal>`; recognized knob tokens (`mode=...`, `push=...`, `sut=...`,
`isolate=...`, `stop-after=...`, `verify-command=...`, `eval-command=...`) may
appear anywhere. If the invocation is empty, stop and ask for the goal.

Examples:
- `/shipmates-auto-trunk Fix every bug from the chat scroll UX`
- `/shipmates-auto-trunk "Add offline meal cache and verify onboarding flow" mode=run push=push`
- `/shipmates-auto-trunk "Refactor auth middleware" mode=run sut=cli-http`
