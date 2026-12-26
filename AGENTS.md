---
repo_role: template_repository
projectstate_mode: template-maintenance
projectstate_version: "projectstate-template-v6"
initialized_on: 2026-04-26
last_updated: 2026-12-26
project: ProjectState_Template
---

<!-- projectstate:managed:start release=6.5.2 -->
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
<!-- projectstate:managed:end -->


## Template repository rules

- `core` is the default profile and uses only the four canonical coordination
  artifacts plus the small outcome gate and the journey-recording tool.
- `hardened` is explicit opt-in for justified security, compliance, review, or
  delivery controls. Its checks can add blockers but never override the journey.
- `scripts/`, `prompts/`, and `docs/` each have a nested `AGENTS.md`; changes
  there also obey the nearest one.
- Before claiming a template slice, validate default `new` and `adopt`
  generation, the adversarial primary-journey case, and profile isolation.

The managed block's source is core/AGENTS.managed.md. Never edit the block in this file by hand; regenerate it. Every release records its gate and block hashes in releases/index.json and states the instance action.

## Owner directives

- 2026-10-06, until the CTO roadmap completes: the owner selected a coordinator with Sonnet workers. The coordinator integrates and alone writes STATE.yaml and evidence; workers use separate worktrees and do not edit coordination files.
