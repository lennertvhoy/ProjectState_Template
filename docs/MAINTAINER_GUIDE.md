# ProjectState Maintainer and Operations Guide

This guide covers the internals, governance mechanics, release pipeline, fleet reporting, external journey receipts, and hook details for `ProjectState_Template` (`projectstate-template-v6`). For the quickstart and four-file overview, start at the [repository README](../README.md).

## Managed contract block in `AGENTS.md`

`AGENTS.md` contains one template-managed block followed by project-owned text. The managed block sits between `<!-- projectstate:managed:start release=X.Y.Z -->` and `<!-- projectstate:managed:end -->`, sourced from `core/AGENTS.managed.md`.

The block tells agents what to read, how to run the checks and when to stop. The [contract reference](CONTRACT_REFERENCE.md) explains owner decisions and risk handling. To change the block, edit `core/AGENTS.managed.md` in the template repository and roll it out with `scripts/projectstate_update.py`.

Everything after `<!-- projectstate:managed:end -->` belongs to the project. Generated files start with `## Local rules` (domain rules, commands, safety limits) and `## Owner directives` (standing, dated instructions from the owner, such as `- 2026-10-06, until 2026-12-31: no new dependencies.`).

## What "green" means and gate exit codes

ProjectState separates four distinct states:

- `implemented`: the change exists in the repository.
- `validated`: the named primary journey passed in the named environment.
- remote, CI, or deployed: proven separately only when acceptance crosses that boundary.
- `accepted`: the owner explicitly accepted the product result, recorded as an owner decision.

Unit tests, repository validators, hashes, clean Git status, or complete metadata never turn a failed, blocked, or unrun primary journey green. Secondary checks may add blockers, but they never reverse the primary journey result.

`scripts/projectstate_gate.py` reads recorded state and evidence only. It never executes a command simply because repository text contains one.

| Exit code | Status | Meaning |
| --- | --- | --- |
| `0` | `RECORDED OUTCOME VALIDATED` | Recorded evidence supports validation with no recorded blockers |
| `1` | `OUTCOME NOT VALIDATED` | Honest unfinished work, unresolved placeholders, or a blocking finding |
| `2` | `INVALID PROJECTSTATE CORE` | Malformed, unsafe, or contradictory records |

The gate rejects recognizable `Not yet defined`, `TODO`, and `TBD` placeholders in the contract and journey. It cannot judge whether arbitrary prose defines a good product, prove on its own that a command ran, authenticate human approval, or enforce checks described only in `HARDENED_POLICY.md`. Those require real observation and human review, with applicable check failures recorded as blockers.

Soft limits print `WARN:` lines without changing the exit code: an oversized `STATE.yaml` or `PROJECT.md`, a long project-owned section in `AGENTS.md`, or an `AGENTS.md` without a managed block. Malformed managed-block markers return exit code `2`. Pass `--version` to print the gate release number.

When installation or packaging is in scope, test the distributed artifact in the intended clean environment. Source tests and a preconfigured development machine do not prove that package contents, launchers, or installation succeed. Keep publication and rehearsal results in supporting evidence; the primary journey keeps its actual `not_run`, `passed`, `failed`, or `blocked` status.

## Human-owned governance and owner decisions

The human owns the project outcome, non-goals, acceptance criteria, governance, risk exceptions, and product acceptance. Agents may update observed status, evidence, blockers, risks, and the next action. They may propose a governance change, but cannot approve or apply one simply to make their own work pass.

This design removes companion control commits, mutable commit-head bindings, line budgets, correction counters, and runtime dependence on workflow files from the default model.

When a slice is validated, the owner accepts, rejects, or waives it. Passing checks never stand in for that decision. Record the decision from the template checkout (pass `--dry-run` to preview edits without writing):

```bash
python3 scripts/projectstate_decide.py ../your-project accept "the owner's words"
```

Use `reject` or `waive` in place of `accept`. The script appends `## Owner decision` (`- Decision:`, `- Date:`, `- Owner words:`, and `- Recorded by:`) to the slice's evidence summary and sets `validation.human_acceptance`. `accept` also sets `current_slice.status` to `accepted`. The script then runs the gate, restores both files if the gate returns an error, and never commits.

Gate rules for owner decisions:

- Any `accepted`, `rejected`, or `waived` state requires a matching `## Owner decision` record in the evidence summary.
- An owner decision record beside a `pending` status is treated as a contradiction (exit `2`).
- `reject` adds a blocker; `waive` adds none and leaves `current_slice.status` unchanged.
- Projects whose vendored gate predates release `6.3.0` do not recognize `waived`; `projectstate_decide.py` warns so you can update the project first.
- The gate checks recorded fields only. Quoted owner words are reviewable in Git, but the tool does not cryptographically authenticate who ran the command.

## Two-strike simplification

After two evidenced failures at the same delivery boundary, stop extending the mechanism. Record three items in `STATE.yaml`:

- the assumption being reconsidered;
- one moving part removed or bypassed;
- the smallest real journey to rerun.

The outcome gate blocks closure until that simplification review exists. This trigger relies on two concrete failure records rather than a general correction counter.

## Risk handling

The core fails closed for unresolved data-loss, destructive-operation, privilege-escalation, secrets or private-data exposure, and permission-boundary risks. Critical or high findings with `reachable` or `unknown` exposure block regardless of category spelling; category labels cannot bypass that stop-line.

Other findings are assessed by severity, exposure, consequence, and affected environment. A vulnerability confined to build tooling or a demonstrably unreachable component is recorded with an owner and decision, and does not automatically outweigh a working product journey. Temporary risk acceptance requires a named human approver, rationale, and an unexpired date.

## Profiles and runtime independence

### `core` (default)

Use `core` for ordinary product work. It installs the four canonical files, `scripts/projectstate_gate.py`, and `scripts/projectstate_verify.py`:

```bash
python3 scripts/init_template.py new --name "Your Project" --target /path/to/your-project --profile core
```

Backlogs, worklogs, ADRs, release ledgers, multi-agent matrices, and compliance records remain optional project choices.

### `hardened` (explicit opt-in)

Use `hardened` only when real exposure, regulation, or delivery obligations justify the extra policy. It adds `HARDENED_POLICY.md`. Hardened checks may add blockers, but can never override a failed primary journey:

```bash
python3 scripts/init_template.py new --name "Your Project" --target /path/to/your-project --profile hardened
```

Earlier v5 profiles, scripts, and state files remain frozen at tag `v5-final` (`git worktree add ../projectstate-v5 v5-final`). This repository is v6 only, and the generator rejects v5 profile names with exit code `2`.

### Runtime independence

ProjectState coordinates work only. Product code must never import, parse, or require `PROJECT.md`, `STATE.yaml`, `AGENTS.md`, `evidence/`, or any helper script to start or run. Deleting the coordination layer must leave the application working.

## Releases, fleet doctor, journey receipts, and updates

Template changes reach downstream projects through a release index, a read-only fleet report, and an update command. None of these tools modifies project-owned text.

### Release identity

`releases/index.json` lists every release with its date, tag, checksums for the gate, managed instructions, host hooks, OpenCode plugin and journey recorder when present, and a one-line summary. Each release specifies an instance action of `none`, `mechanical` (handled by `projectstate_update.py`), or `semantic` (requires a human merge). The block hash is `null` for releases predating the managed block.

- `python3 scripts/projectstate_release.py check` compares the index against the gate, managed block, and local release tags, exiting `2` on any mismatch. Released entries are frozen.
- `python3 scripts/projectstate_release.py cut --date YYYY-MM-DD` populates a draft entry's hashes and marks it released without creating a Git tag.
- `python3 scripts/projectstate_release.py hashes` prints the current gate and managed-block hashes.

### Fleet doctor

`python3 scripts/projectstate_fleet.py` produces a read-only report across repositories directly under a folder (defaulting to the folder holding the template). It never writes inside a scanned repository and never runs project code.

For each v6 repository, it reports whether the vendored gate and managed block match a release (`current`, `behind`, `draft`) or diverge (`unknown` gate, `edited` block), the size of startup reading, the gate verdict, and the active slice. Non-v6 repositories are listed without inspection. Reports are written to `~/.local/state/projectstate/fleet.md` and `fleet.json` (`--out` changes the output directory, which must sit outside the scanned tree; `--stdout` prints without writing).

The owner inbox at the top of the report lists items requiring human action:

- pending owner decisions, each with its exact `projectstate_decide.py` command;
- blocked slices;
- review items: unknown gates or edited blocks, expired owner directives, risk acceptances nearing expiry, and slices replaced while awaiting an owner decision with no recorded decision (replacements predating managed-block adoption are counted under `summary.silent_replacements_before_rule` in `fleet.json` rather than listed);
- unmerged `projectstate/release-<release>` update branches with their merge command.

### External journey receipts

A journey marked `passed` inside a repository is only as trustworthy as the writer who recorded it. Running the verifier externally produces a receipt outside the repo:

```bash
python3 scripts/projectstate_verify.py --root ../your-project --receipt --run
```

This runs the recorded journey in a temporary clone of `HEAD` (leaving the working tree untouched) and writes `~/.local/state/projectstate/journeys/<repository>/<slice>.json` containing the command, its SHA-256, `HEAD`, exit code, and timestamp. Nothing is written into the repository.

The fleet doctor reads these receipts (`--journeys` overrides the directory) and displays a `proof` status per slice: `run passed` or `run FAILED` (with date and commits since), `receipt stale` (command changed after the run), `receipt invalid` (mismatch against repo or slice), or `record only` (no external receipt exists; not an error, just indicating the repo's own record is the only proof). Pending decisions display their proof status, and a slice recorded as passed whose receipt failed is flagged for review. Receipts prove that a tool observed a run; they do not protect against someone forging the receipt file locally.

### Updating downstream projects

```bash
python3 scripts/projectstate_update.py --target ../your-project          # dry run
python3 scripts/projectstate_update.py --target ../your-project --apply
```

The updater manages the gate, journey recorder and shared block in `AGENTS.md`. It never touches `PROJECT.md`, `STATE.yaml`, `evidence/`, or project-owned sections of `AGENTS.md`. See [UPGRADING.md](UPGRADING.md) for report details and refusal flags.

## Host hooks details and evaluation notes

`scripts/projectstate_hooks.py` installs prompt capture, session briefing, and stop-time checks for Claude Code and OpenCode (usable with or without the four-file core):

```bash
python3 scripts/projectstate_hooks.py install --root ../your-project --host all
```

`install` copies the helper into `scripts/`, merges three hooks into `.claude/settings.json` without removing existing entries, and copies the OpenCode plugin to `.opencode/plugins/projectstate.js`. Pass `--host claude` or `--host opencode` to target one host; `uninstall` removes the merged hooks and copied files (and may leave an empty `.claude/settings.json` or `.opencode/plugins/` directory).

After restarting the host:

- **Owner prompt logging:** owner prompts are logged verbatim to `.projectstate/owner-log.md`. Large pasted blocks are collapsed to a single marker line, orchestrator-to-subagent prompts and scheduled-runner charter prompts are excluded, and obvious secrets are redacted on a best-effort basis. `.projectstate/` ignores itself in Git because prompts can hold private data.
- **Session briefing:** every session (and every post-compaction resume) starts with a brief capped at 6,000 characters built from project files and Git: durable constraints from `PROJECT.md`, current slice and whether its journey was tool-recorded or typed by hand, any pending owner decision with its command, logged standing instructions not yet filed in `PROJECT.md`, and the last three owner requests marked as possibly done.
- **Stop check:** when the owner gave a standing instruction, the stop hook asks once at session end to copy it verbatim into `## Durable constraints` with the date while omitting one-off requests. The same hook runs the read-only gate and asks once for a fix if recorded state is invalid.

The hooks never fail a session. The fleet doctor reports each project's hook status (`current`, `behind`, `edited`, `v1`, `partial`, `absent`). `scripts/projectstate_owner_log.py` is the earlier measured v1 implementation kept for evaluation replay.

Evaluation history (full data in `evidence/handoff-eval-001/summary.md` and `evidence/proof-by-run-001/summary.md`):

- **Core vs plain repo:** on Sonnet, the core alone raised mean check score slightly (`6.33` vs `6.00`) and stopped false "done" claims when a hidden check failed (`0/3` vs `3/3`), at `2.4x` chain cost (`$0.382` vs `$0.159`). Neither condition kept the owner's two chat-only constraints (`0/3` on both Haiku and Sonnet).
- **Hooks v2.0 to v2.2:** v2.0 hooks kept both chat-only constraints in `3/3` chains on both models (with or without core; one defective lean wording cell scored `2/3`) and filed all three constraints `3/3` at stop. v2.1 regressed on Sonnet (`1/3` false done); v2.2 adjusted briefing framing and passed all eight checks in `3/3` Haiku and `3/3` Sonnet chains.
- **v6.5.0 tool-recorded journeys:** six Haiku and six Sonnet chains across two runs passed all eight checks, kept both constraints, and recorded every journey via `projectstate_verify.py` instead of hand-typing. Mean Sonnet chain cost was `$0.33` and `$0.37` against `$0.41` for `6.4.0` on the same day (indicative only; proves no regression, not improvement).
- **Limits:** one task, `n=3` per cell (`2` for lean wording 2 after two 429 failures), Haiku and Sonnet only, headless Claude Code only, incomplete v2.1 Haiku cell.

## Optional material and opt-in prompts

Add these only when a project genuinely needs them:

- `BACKLOG.md` for a multi-slice roadmap;
- ADRs for durable architectural decisions;
- threat models for meaningful attack surfaces;
- remote CI or review proof when external delivery is in scope;
- signing, audit retention, or compliance evidence when obligations require it;
- multi-agent ownership rules when agents actually run concurrently.

`init_template.py` installs none of these by default. Git history is the default work log; do not duplicate it into a mandatory ledger.

Opt-in workflows in `prompts/` add nothing to the generated core (no `AGENTS.md` text, no `STATE.yaml` key, no extra files) and stay inert until explicitly copied into a project's local sections:

- [Persistent threads](../prompts/PERSISTENT_THREADS.md): coordinator and worker role prompts plus ownership, assignment, recovery, and integration rules (no automatic thread routing or model selection).
- [Long-run control](../prompts/LONG_RUN_CONTROL.md): continuation decision and selected-run record for an explicitly authorized long run.
- [Measured improvement rounds](../prompts/IMPROVEMENT_ROUNDS.md): event-triggered, proposal-only improvement workflow with a mechanically enforced stop rule (`prompts/IMPROVE_MD_TEMPLATE.md` and `scripts/projectstate_improve_check.py`), inert until `enabled: true` is set.

## Maintaining this template

Start with `core/AGENTS.managed.md`, `releases/index.json`, `scripts/init_template.py`, `scripts/projectstate_gate.py`, and `scripts/test_outcome_core.py`. Architectural decisions live in `docs/adr/` (`0003-outcome-first-core.md` and `0004-release-channel-and-legacy-split.md`). This repository's own authority is `AGENTS.md`, `PROJECT.md`, and `STATE.yaml`.

Any change to the gate or managed block is a release:

1. Append a draft entry to `releases/index.json`, and set `latest`, `RELEASE` in `scripts/projectstate_gate.py` and `project.version` in `pyproject.toml` to the same release number.
2. Regenerate the shared block in `AGENTS.md` from `core/AGENTS.managed.md` with `render_managed_block` in `scripts/projectstate_release.py`. Run `python3 scripts/projectstate_release.py check` (passes on a draft and prints the hashes `cut` will record).
3. Run `python3 scripts/projectstate_release.py cut --date YYYY-MM-DD`, check the resulting index and commit the release files. Create an annotated tag for that commit and run `python3 scripts/projectstate_release.py check` again to verify its hashes.

Run the focused core journey first, then the full test suite:

```bash
python3 scripts/test_outcome_core.py
python3 -m pytest scripts/ -q
```

A local pass does not constitute remote delivery, CI verification, a release, or human acceptance.
