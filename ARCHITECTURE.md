# ProjectState Architecture

ProjectState is the software-delivery member of the State template suite alongside
[StudyState_Template](https://github.com/lennertvhoy/StudyState_Template) and
[cognitionstate-template](https://github.com/lennertvhoy/cognitionstate-template).

## Authoritative Files

- `PROJECT.md` — human-owned user, outcome, scope, non-goals, and durable constraints.
- `STATE.yaml` — single active slice (`current_slice`), acceptance criteria, primary journey, `validation`, `blockers`, `risks`, and `next_action`.
- `AGENTS.md` — one template-managed contract block (`core/AGENTS.managed.md` between `projectstate:managed` markers) plus project-owned `## Local rules` and `## Owner directives`.

## Derived State

- `README.md` documents the product and is never treated as a second state surface.
- External journey receipts (`~/.local/state/projectstate/journeys/<repo>/<slice>.json` via `scripts/projectstate_verify.py --receipt`) and fleet reports (`scripts/projectstate_fleet.py`) are derived views that never replace `STATE.yaml`.

## Evidence

- `evidence/<slice-id>/summary.md` and `evidence/<slice-id>/last-journey-run.txt` store observed command, environment, exit code, result, artifacts, and limitations.
- `scripts/projectstate_verify.py --run` executes the recorded primary journey and writes both `STATE.yaml` and `summary.md` so results are tool-observed rather than hand-typed.

## Validation

- `python3 scripts/projectstate_gate.py` validates schema bounds, managed-block integrity, and recorded evidence consistency without executing repo text (`0` = closure-ready, `1` = honest/incomplete, `2` = invalid).
- Secondary unit tests and linters (`pytest`, `ruff`) can add blockers but never override a missing or failed primary journey, and passing validation never grants human approval.

## Human Acceptance

- `validation.human_acceptance` in `STATE.yaml` (`pending`, `accepted`, `rejected`, `waived`) and owner decisions recorded in evidence remain strictly human-owned.
- Only the project owner may accept a slice outcome or authorize releases and external side effects.

## Compatibility

| Aspect | Value |
|---|---|
| Supported Python | `3.11` – `3.14` (`>=3.11,<3.15`) |
| State schema version | `projectstate-template-v6` (`STATE.yaml` `version`, `VERSION`) |
| Primary verification command | `python3 scripts/projectstate_gate.py` (journey run: `python3 scripts/projectstate_verify.py --run`) |
| Backward-compatibility policy | v5 legacy profiles (`minimal`, `solo`, `team`, `regulated`) stay frozen on tag `v5-final`; v6 instances upgrade managed blocks and vendored scripts via `scripts/projectstate_update.py` (`docs/UPGRADING.md`). |
