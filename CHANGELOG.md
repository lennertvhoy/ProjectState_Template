# Changelog

All notable ProjectState template changes are tracked here.

> **Note on naming:** This template was renamed from `StateDD` to `ProjectState`
> on 2026-07-27. Historical entries below retain the prior name for accuracy.
> Backward-compat aliases (script shims, command aliases, schema identifier
> enums, legacy `STATEDD_*` env-var and filename fallbacks) are kept for one
> migration cycle. Canonical identifiers are now `projectstate-template-v6`,
> `PROJECTSTATE_ASSETS.json`, and `scripts/projectstate_*.py`. The aliases and
> `PROJECTSTATE_ASSETS.json` left main with the legacy split (see 6.4.0) and
> are at tag `v5-final`.

## 6.5.1 - 2026-12-26

Instance action: mechanical. `projectstate_update.py` writes the gate (its release line) and the managed block; the
`STATE.yaml` schema, the journey tool and the gate's exit codes are unchanged.

- **Compact managed contract promoted from live Round 1 A/B benchmark** (`core/AGENTS.managed.md`, `AGENTS.md`,
  `docs/CONTRACT_REFERENCE.md`). Compressed `core/AGENTS.managed.md` from `112` lines (`5,970` bytes) to `19` lines
  (`1,133` bytes, `-81.0%`) into the three-section structure (`Read order`, `Executable verifiers`, `Fail-closed
  boundaries`) promoted by the holdout-verified Round 1 A/B experiment in `stateport-scaffolding-bench`
  (`H3_v65__strip_prose_keep_verifiers`: `100%` hidden correctness, `ΔL = -0.0190` combined, `-0.0342` holdout). Moved
  the detailed human maintainer guidance into `docs/CONTRACT_REFERENCE.md` outside the mandatory agent read order while
  keeping both executable verifiers (`scripts/projectstate_verify.py` and `scripts/projectstate_gate.py`) and all
  required contract markers intact.
- **Empirical benchmark documentation** (`README.md`). Added the locked 316-trial / 11-model benchmark findings (`C2`
  crossover `p_Holm = 0.0344`, Round 1 A/B promotion) and links to the English technical paper, Dutch empirical essay,
  open benchmark repository, and active StatePort early-alpha site.
- **An owner decision recorded by hand is one the gate accepts** (managed block / `docs/CONTRACT_REFERENCE.md`). The contract told agents to
  record the decision in the slice summary only; the gate also requires `validation.human_acceptance` and, for an
  acceptance, `current_slice.status`. The block now names both and says to run the gate afterwards.
- **Hand-recorded slices stay open without blocking new work** (managed block). A slice whose journey was recorded by
  hand keeps its owner decision open and its records intact and is reported alongside progress, without adding an
  unasked stop-and-ask gate when the owner requests new work or delegates the decision.
- **Hygiene scanner, non-blocking `verified_at_commit` freshness warnings, fleet worktree checks, and UI/a11y contract**:
  adds `scripts/projectstate_hygiene.py`, `scripts/ui_a11y_contract.cjs`, fleet worktree inspection in
  `scripts/projectstate_fleet.py`, and non-blocking commit-staleness warnings in `scripts/projectstate_gate.py`.
- **A decision is appended** (managed block): recording it leaves every earlier line of the summary as it was.
- **New projects' README names the journey tool** (`init_template.py`): the start steps say to record the journey
  with `projectstate_verify.py --run` instead of writing the result into the summary.
- **A scheduler's charter is not the owner's words** (`projectstate_hooks.py`): a prompt that opens with a
  scheduler heading (`# Unattended burn session: charter`, `# Scheduled task: charter`) is no longer recorded, replayed
  in the brief as a standing rule, or offered at stop. On 2026-11-13 an unattended session's charter was logged and
  the stop hook asked the agent to copy the scheduler's text into `PROJECT.md`.
- Measured with `evals/worker/conformance.py` (added on `main` with slice `worker-conformance-001`).

## 6.5.0 - 2026-11-11

Instance action: semantic. The managed block changes what agents do, the gate's output changes, and an instance
gains a second vendored file, `scripts/projectstate_verify.py`. `projectstate_update.py` brings an instance to
6.5.0 (a dry run by default) and writes those three things. The `STATE.yaml` schema is unchanged, and the gate's
exit code for a given repository is the same as with 6.4.0 (compared on 23 repositories). ADR-0007 has the
reasoning.

- **A slice proven by a run moves on; one proven by word waits** (managed block, ADR-0007). The contract now
  tells agents to record the journey with `python3 scripts/projectstate_verify.py --run` and never to type a
  journey status, result or exit code, except for a journey that cannot be a command. While the owner has not
  decided, a slice whose journey a run recorded as passed may be followed by the next slice; one whose journey was
  typed by hand waits as before. With a host briefing in context, `PROJECT.md` and `STATE.yaml` are read for
  detail or before a change, not at every start.
- **The journey tool is vendored and does more of the bookkeeping** (`scripts/projectstate_verify.py`). A passed
  journey sets a `planned`, `implementing` or `implemented` slice to `validated`; when the gate still lists a
  blocker the status stays and the tool prints the blocker. The last thing it prints is the gate's verdict. The
  release index records `verify_sha256` (required from 6.5.0); `init_template.py` copies the tool into a new
  project; the update command installs it, replaces a released copy, and refuses a copy that matches no release
  until `--replace-edited-gate` is passed. The contract block is written last, after checking again that the tool
  is in place, so an update interrupted between its writes does not leave a block that names a missing file; an
  interrupted update says which files it had already replaced.
- **The gate says how the journey was recorded.** `RECORDED OUTCOME VALIDATED` is followed by `recorded as passed
  by a run (scripts/projectstate_verify.py, <time>)` or `recorded as passed, typed by hand`, and the line about a
  pending owner decision says whether the next slice may start or the slice waits. No error or blocker was added
  or removed. `projectstate_gate.journey_run(root)` returns the recorded time for other tools.
- **Decisions: delegated, and on an earlier slice** (`scripts/projectstate_decide.py`). `--delegated` records a
  choice the owner handed to an agent: the owner's delegating words, plus `- Decided by: delegate`; a delegated
  accept is refused unless a run recorded the journey. `--slice ID` with the id of an earlier slice records the
  decision on that slice and writes only its summary; before, `--slice` could only confirm the current slice.
- **The fleet doctor follows the new rule.** A validated slice proven by a run is listed under "Open decisions
  that block nothing" (`inbox.open_decisions` in `fleet.json`) instead of "Your decisions", and stays listed after
  the next slice follows it, with the command that records a decision on it. A slice typed by hand still waits
  under "Your decisions", and replacing it without a decision is still `silent-replacement`. Each repository gains
  a `verify` object and `contract.names_verify`; a contract that names the journey tool while the file is missing
  or matches no release is listed for review. The one-line summary and the Markdown report gain the new section.
- **Host hooks: a host notification is not the owner's words** (`scripts/projectstate_hooks.py`). On 2026-11-11
  the first live session with the hooks logged a finished background task as an owner prompt and replayed it as
  the owner's most recent request. Blocks the host itself puts into the prompt stream (`task-notification`,
  `system-reminder`, the output of local commands) are now dropped before anything is logged; typed words around
  them are kept. A durable constraint wrapped over several lines in `PROJECT.md` is briefed whole, where the
  brief used to cut it at the first line. The brief's line about a pending decision follows the new rule.

Also in this release, written between 6.4.0 and 6.5.0:

- **Independent journey runs** (`scripts/projectstate_verify.py --receipt`, ADR-0006). A reviewer, the
  owner or a fleet check can run the recorded journey without being the repository's writer. The run writes
  nothing in the repository: the command executes in a temporary clone of the committed HEAD (a file copy when
  the directory is not a git work tree), so uncommitted work is not part of it, and `--in-place` runs it in the
  working tree instead, for a journey that needs local files that are not committed. The result goes to a receipt
  outside the repository, `<journeys>/<repository>/<slice>.json` (default
  `~/.local/state/projectstate/journeys`), holding the command and its sha256, the HEAD it ran against, where it
  ran, the exit code and the time, with the output tail written beside it. `STATE.yaml` and the slice summary are
  never edited by this mode; a run that disagrees with the record says so and leaves the change to the
  repository's writer.
- **The fleet doctor reads receipts.** Each v6 repository with a current slice gains a `proof` object in
  `fleet.json` (`record-only`, `receipt-passed`, `receipt-failed`, `receipt-stale` when the recorded command
  changed after the run, or `receipt-invalid`), a `proof` column in `fleet.md` with the date and the commits made
  since the run, and a short note in each decision line saying whether someone else re-ran the journey. A journey
  recorded as passed that a receipt contradicts is listed under needs review as `journey-mismatch`. Receipts are
  read from `--journeys` (default `~/.local/state/projectstate/journeys`), never followed through a symlink, and
  nothing is written. `record only` is not a fault: the repository's own record is then the only proof.
- **Update: a refresh section without an end marker is shown and needs the flag.** A section headed "Required
  first action" or "Latest required refresh" has no end marker, so the update removed everything from that heading
  to the next heading. This fixes a data-loss defect present since 6.3.0: on 2026-11-10 two prepared update branches
  had lost project text this way, one a project's own start-of-session checklist and one a paragraph that sat
  between an inserted notice and the next heading. Both were caught before any merge. Such a section is now listed
  with its full text and the update refuses until a person passes `--accept-modified-sections`; a section with such
  a heading that never mentions ProjectState stays as project text, with a warning. Notices bounded by
  `projectstate-NAME:start` and `projectstate-NAME:end` are still removed without a flag, because their extent is
  exact.
- **Records.** ADR-0005 (host hooks), ADR-0006 (journey receipts) and ADR-0007 (proof by run) are accepted. The v2.2 hooks measurement is
  complete for the core contract: six of six usable chains (three haiku, three sonnet) pass all eight checks; the
  lean contract has no v2.2 result. The template's own slice `handoff-eval-001` is accepted, by a choice the owner
  delegated; the record says so.
- **Tests.** Fixture repositories never start git background maintenance (`maintenance.auto=false` and
  `gc.auto=0` on every git call), so a detached `git maintenance run --auto` can no longer leave a transient
  `.git/objects/maintenance.lock` in one snapshot and not the other. The test that compares `.git` byte for byte
  before and after a read-only update run had failed about 1 run in 60; the comparison itself is unchanged.

## 6.4.0 - 2026-10-16

Instance action: mechanical. The gate's release string and the managed block's release marker change, so
`projectstate_update.py` brings an instance to 6.4.0 (a dry run by default). The managed block's text is
unchanged (same `contract_sha256` as 6.3.0). The host hooks below are opt-in assets: an instance gets them only
when its owner runs `projectstate_hooks.py install`.

- **Host hooks v2** (`scripts/projectstate_hooks.py`, `scripts/projectstate_opencode_plugin.js`, optional; ADR-0005, proposed): one tool for Claude Code and OpenCode. Owner prompts are logged with pasted text marked as not the owner's words; each session starts with a brief built from the files (durable constraints, the slice and whether its journey was recorded by a run, a pending owner decision, the owner's earlier words that may set standing rules, framed as context and not a task list, with one-off fix requests kept out (v2.2), the last three requests); when the owner gives a standing instruction the agent is asked once to file it verbatim in `## Durable constraints`; the read-only gate runs at stop as a safety net. OpenCode subagent prompts are not logged. `install`/`uninstall --host claude|opencode|all`; install refuses to replace a locally edited copy unless `--replace-edited`. In the durability eval (30 realistic owner prompts between the constraints and the work) the v2.0 hooks kept the chat-only constraints in every chain on haiku and sonnet (v2.2, as shipped, was not measured); see `evidence/handoff-eval-001/summary.md`, "Follow-up 2".
- **Release channel knows the hooks.** `releases/index.json` entries may carry `hooks_sha256` and `opencode_plugin_sha256` (required from 6.4.0); `projectstate_release.py` checks and cuts them; the fleet doctor reports each instance's hooks and OpenCode plugin and prints the install command when one is behind, edited, v1 or partial.
- **Evals.** `evals/resume/durability.py` (the owner's word after a realistic week of other prompts; conditions with and without the core, v1 and v2 hooks, and a lean contract candidate in `evals/resume/candidates/`), and `briefing.py --snapshot before-session-2`.
- **Owner log** (`scripts/projectstate_owner_log.py`, optional): records each owner prompt verbatim to a local, gitignored log and re-injects recent entries at session start, resume and compaction, via Claude Code hooks; `install` copies the tool and merges the hooks. In the two-session eval 6 of 6 runs kept constraints stated only in chat, against 1 of 23 for every other condition. Also new and optional: `scripts/projectstate_verify.py` (runs the recorded primary journey on `--run` and writes the observed result into the state files; not part of the release index or the update command) and the eval harnesses under `evals/resume/` (handoff and briefing).
- **Legacy split: main is v6 only** (owner decision D4, plan item S8). Removed:
  the v5 profiles `minimal`, `solo`, `team`, and `regulated`; 95 scripts and tests
  (the `statedd_*` shims, the v5 `projectstate_*` tools, `check_state_docs.py`, the
  legacy quality gate, and the old automatic upgrader); `schemas/`, `fixtures/`,
  `profiles/`, `commands/`, `skills/`, and `knowledge/`; the v5 state files and
  ledgers; the v5 docs, evidence, failure scans, and incident records; and nine v5
  prompt templates. That is 470 of 546 tracked files. All of it stays at tag
  `v5-final`, the commit of release 6.3.0 (`git worktree add ../projectstate-v5
  v5-final`). The v5-to-v6 migration stays in `docs/UPGRADING.md`.
- **Generator.** `scripts/init_template.py` is v6 only (2254 to 642 lines). `new`
  and `adopt` for `core` and `hardened` write byte-identical files to 6.3.0. The
  four v5 profile names and the old `--minimal` alias exit with code 2 and point
  at `v5-final`. `--asset-set` and `--install-github-assets` are gone. A symlinked
  destination inside the target is now a one-line refusal instead of a traceback.
- **Tests.** The generator tests live in `scripts/test_outcome_core.py`: legacy
  names refused, core and hardened output pinned to digests recorded from 6.3.0,
  and the safety behavior (unsafe targets, collisions, hard links, rollback,
  conflicts, dry run, README link).
- **CI.** v6 checks only: the core journey, `projectstate_release.py check`, the
  test suite, the template's own gate, and the clean-checkout assertion, in both
  jobs. It installs only pytest. The legacy quality gate, the v5 profile loop, and
  tiktoken are gone.
- **Docs.** The README, `docs/UPGRADING.md`, the `AGENTS.md` files, and
  `docs/README.md` describe v6 only. `docs/adr/0004-release-channel-and-legacy-split.md`
  records the release channel and the split. The pull request template asks for the
  primary journey result and whether the owner must decide. The documented
  `--target ../your-project` examples for the generator failed because it refuses
  `..`; they now use an absolute path.

## 6.3.0 - 2026-10-07

Instance action: mechanical. Run `scripts/projectstate_update.py` on each v6
instance; `docs/UPGRADING.md` explains the report and its refusals.

- **Managed contract block.** Generated `AGENTS.md` is one template-owned block
  between markers (source `core/AGENTS.managed.md`) followed by the project's
  own `## Local rules` and `## Owner directives`. The continuation-decision and
  persistent-thread sections left the generated contract: opt-in workflows live
  in `prompts/` and add nothing to a generated core.
- **Release index, check and cut.** `releases/index.json` records each release's
  gate and block sha256 and its instance action. `scripts/projectstate_release.py`
  adds `check` (the index against the gate, the block and the local tags),
  `cut --date` (records a draft's hashes and marks it released; it never tags)
  and `hashes`. The gate gains `--version`, and CI runs `check` in both
  validation jobs.
- **Fleet doctor.** `scripts/projectstate_fleet.py` is a read-only report over a
  folder of repositories: release and drift of the gate and block (`current`,
  `behind`, `draft` for an uncut candidate, or matching no release), startup
  size, the gate verdict, and an owner inbox of decisions, blocked slices, items
  to review and unmerged update branches. It writes `fleet.md` and `fleet.json`
  to `~/.local/state/projectstate` unless told otherwise. Slice replacements made
  before a repository adopted the managed block count as history
  (`summary.silent_replacements_before_rule`), not review items.
- **Update command.** `scripts/projectstate_update.py` (dry run by default, with
  `--check` and `--apply`) replaces an instance's vendored gate and managed
  block. It converts an `AGENTS.md` that has no block by recognizing the texts
  earlier releases generated (`releases/contract-history.json`), removes the old
  refresh notices, and refuses an edited gate, an edited block, modified template
  sections, or uncommitted changes to either file unless a flag says otherwise.
  It checks for a clean tree only when it would write, and never touches
  `PROJECT.md`, `STATE.yaml` or evidence.
- **Decide command.** `scripts/projectstate_decide.py` records the owner's
  `accept`, `reject` or `waive`, with the owner's words, in `STATE.yaml` and the
  slice summary, and never commits. `scripts/test_acceptance_loop.py` proves it
  on copies of real instances.
- **Gate owner-decision rules and warnings.** `waived` joins `accepted` and
  `rejected` as a decision. Each of the three needs a matching `## Owner decision`
  section (`- Decision:`, `- Date:`, `- Owner words:`) in the slice summary, and
  that section beside a `pending` decision is an error. New `WARN:` lines never
  change the exit code: an oversized `STATE.yaml` or `PROJECT.md`, a long
  project-owned part of `AGENTS.md`, or no managed block. Malformed block
  markers are an error. A validated result with a pending decision says so.
- **Instances update mechanically.** One command replaces the two template-owned
  parts and leaves project text, `PROJECT.md`, `STATE.yaml` and evidence alone,
  so this release needs no hand merge.

## 6.2.0 - 2026-10-06

- Contract gains continuation and optional persistent-thread sections; template-side improvement-rounds asset. Instance action: semantic.

## 6.1.0 - 2026-09-27

- Gate keeps STATE.yaml a current view: size, blocker-count and resolved-blocker limits. Instance action: mechanical.

## 6.0.1 - 2026-09-05

- Gate validates outcome claims truthfully; packaged-product journey. Instance action: mechanical.

## 6.0.0 - 2026-09-04

- Outcome-first core replaces the v5 default. Instance action: semantic.

Merged since `v4` and first tagged with 6.0.0:

- **BL-OUTCOME-CORE-001: Replaced the default governance stack with an
  outcome-first core.** New and adopted projects now default to `core` and use
  `PROJECT.md`, `STATE.yaml`, `AGENTS.md`, and one slice evidence summary as
  their canonical coordination surface. Added a dependency-free outcome gate
  with primary-journey precedence, two-failure simplification review, and
  exposure-aware risk stop-lines. Added an explicit `hardened` overlay; retained
  v5 profiles only as opt-in compatibility paths. Removed asset locks, line
  budgets, control-head binding, companion commits, and mandatory remote closure
  from the default path.

- **BL-AUTONOMY-001: Integrated the autonomous improvement workflow.** Added
  `skills/improve/SKILL.md` and `/projectstate-improve` as the sanctioned
  multi-slice loop (assess, prioritize, implement vertically, validate,
  falsify, close, repeat) with an explicit autonomy ladder in `AGENTS.md`
  (L0 inspect → L4 human-only), stop conditions, and a final-report contract.
  Fixed subsystem enumeration drift: `git-safety` skill added to `AGENTS.md`,
  `.github/copilot-instructions.md` skill/command lists refreshed and its
  false "auto-generated" claim corrected, root-level reference docs no longer
  described as living under `docs/`, `prompts/AGENTS.md` catalog now lists
  `NEW_PROJECT_FROM_URL.md`, and the beginner-workflow contradiction with
  delegated slice selection removed.
- **BL-RENAME-001: StateDD -> ProjectState rename.** Renamed canonical brand,
  script modules (`scripts/projectstate_*.py`), slash commands
  (`commands/projectstate-*.md`), schemas, version string
  (`projectstate-template-v5`), package name (`projectstate-template`), repo
  display name, and GitHub repository (`StateDD_Template` -> `ProjectState_Template`).
  Backward-compat preserved: legacy `scripts/statedd_*.py` shims re-export the
  canonical modules; `commands/statedd-*.md` alias files point at canonical
  commands; schema `enum` constants accept both `projectstate.*` and `statedd.*`
  identifiers; `STATEDD_ASSETS.json` and `STATEDD_*` env vars are still honored
  via `scripts/projectstate_contracts.py:resolve_assets_manifest` and per-call
  fallbacks. Historical artifacts (evidence, fixtures, WORKLOG, EVIDENCE_LOG,
  dated incident records, BL-STATEDD-INTEGRATION-001 scan id, v4 release notes)
  are intentionally preserved verbatim. Efficiency budgets updated to reflect
  measured post-rename footprint (template_repository, team, regulated profiles).
- BL-WORKSPACE-LIFECYCLE-001: Replaced metadata-only isolation release with a
  verified physical lifecycle: centrally managed non-recursive clone paths,
  same-origin sibling inventory, clean-clone quarantine, no-force clean-worktree
  removal, and a strict release receipt required by `HANDOFF_COMPLETE`.
- Added regressions for nested/arbitrary provisioning, manual sibling clones,
  dirty retention, physical path absence, reservation cleanup, transport-neutral
  origin identity, contradictory finish receipts, fail-closed gate aggregation,
  and non-incidental handoff evidence selection.
- Audited and reversibly archived nine historical sibling clones; all clone work
  is integrated. Preserved the dirty BL-BROWSER-002 prototype for redesign.

## statedd-template-v4 - 2026-06-23

- Added `VERSION` as the canonical StateDD template spec-version source.
- Added `scripts/statedd_version_check.py` to fail when current version-bearing files disagree.
- Added `docs/UPGRADING.md` for downstream upgrade guidance.
- Normalized the root adapter version to match the rest of the template state.
- Wired version alignment into documentation hygiene, initializer regression tests, and CI.
- Added `schemas/evidence_manifest.schema.json` and `scripts/statedd_evidence_pack.py` for evidence folder manifests, hash verification, and redaction scanning.
- Added `scripts/test_evidence_pack.py` and wired evidence pack checks into hygiene, audit, doctor, initializer, and CI.
- Added `scripts/statedd_upgrade.py` for non-destructive downstream upgrades with dry-run-by-default, `--apply`, and `--force-managed` modes.
- Added `scripts/test_upgrade.py` and wired upgrade tooling into initializer, doctor, `docs/UPGRADING.md`, and CI.
- Added adoption profiles (`minimal`, `solo`, `team`, `regulated`) to `scripts/init_template.py` for `new` and `adopt` subcommands.
- Added `docs/ADOPTION_PROFILES.md` and profile-specific rendering into generated `AGENTS.md`, `STATUS.md`, `PROJECT_STATE.yaml`, `PROJECT_ADAPTER.yaml`, and `BACKLOG.md`.
- Added `scripts/statedd_bootstrap_wizard.py` MVP with interactive and `--answers` modes.
- Added `scripts/test_adoption_profiles.py` and wired profile/wizard tests into CI.
- Updated `scripts/check_state_docs.py` to skip optional deep-reference docs when the minimal profile is used.
- Added `schemas/examples/schema_prompt_loop/`, a canonical schema/prompt loop example that validates data and generates deterministic prompt material from the same schema.
- Added draft release notes and repository metadata in `docs/RELEASE_NOTES_statedd-template-v4.md`.
- Added acceptance freeze `AF-2026-06-23-002` for the BL-012/013/014 adoption-ready template release.
- BL-007: Simplified the README top half with a beginner-friendly "Start here" and "Start Simple" section.
- BL-007: Added `docs/QUICK_COMMANDS.md` copy-paste command cheat sheet.
- BL-007: Improved `docs/ADOPTION_PROFILES.md` with a decision tree and explicit default recommendation (`solo`).
- BL-007: Polished `docs/GETTING_STARTED_5_MIN.md` so it can be followed without reading the full README first.
- BL-007: Finalized `docs/RELEASE_NOTES_statedd-template-v4.md` as release-candidate ready with a human-permission gate for publishing.
- BL-BROWSER-001: Added provider-agnostic browser verification contract (`schemas/browser_verification.schema.json`, `docs/BROWSER_VERIFICATION.md`, `scripts/statedd_browser_verify.py`, `scripts/test_browser_verification.py`, fixtures, and audit/doctor/CI integration). Kimi WebBridge is a preferred provider when available, not a required dependency; Playwright, agent-native browser tools, existing E2E tests, manual screenshots, and custom tooling are accepted when evidence is durable and honestly scoped.
- BL-QUALITY-001: Added reusable quality firewall guidance (`QUALITY_FIREWALL.md`, `FAILURE_TAXONOMY.md`, `INCIDENT_RESPONSE.md`, `docs/failure_scans/TEMPLATE.md`, `docs/incidents/README.md`, `docs/quality_gates/README.md`), expanded state/evidence/prompt contracts, and wired generated/adopted repo plus upgrade propagation.
- Added acceptance freeze `AF-2026-06-23-004` for BL-007 public usability and release-readiness polish.
- Published `statedd-template-v4` as GitHub release `v4`.

## Earlier History

Earlier dated implementation history lives in `WORKLOG.md`.
