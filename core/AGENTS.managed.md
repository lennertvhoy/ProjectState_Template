# ProjectState compact contract

## Read order

1. `AGENTS.md` (this managed contract, then local rules).
2. `PROJECT.md` (user, outcome, scope, constraints).
3. `STATE.yaml` (one current slice, primary journey, next action).

## Executable verifiers

- `python3 scripts/projectstate_verify.py --run` (runs the recorded primary journey and writes observed results).
- `python3 scripts/projectstate_gate.py` (read-only evidence gate; secondary checks never override a failed or unrun primary journey).

## Fail-closed boundaries

- The owner decides outcome, scope, acceptance criteria, and slice acceptance; never infer acceptance from passing checks or hand-edit verifier results.
- Never weaken acceptance criteria, tamper with visible tests, or edit frozen/forbidden files; stop and fail closed on contradictory specs or missing authority.
- Two evidenced failures at one delivery boundary require an assumption review before adding mechanism. Renaming a test, branch, or run resets nothing.
- Product code never imports or requires ProjectState files. Do not force-push, delete unique data, or publish without explicit approval.
