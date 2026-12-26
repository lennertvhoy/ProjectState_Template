# ProjectState Template

Coding agents routinely forget constraints mid-session and report "done" after passing unit tests even when the real product is still broken. **ProjectState (`projectstate-template-v6`) keeps one human-owned goal, one active slice, and tool-observed run evidence in four plain repository files so a failed user journey always outranks passing secondary checks.**

```text
PROJECT.md                 STATE.yaml
human-owned outcome  ---> one current slice
                               |
                               v
                       primary user journey
                               |
                     +---------+---------+
                     |                   |
                   fails               passes
                     |                   |
          simplify the assumption       v
                     |          secondary checks may
                     +--------> add blockers only
                                         |
                                         v
                                human accepts or rejects
```

## Five-minute quickstart

**Requirements:** Python 3.11+ and Git.

Clone the template repository first:

```bash
git clone https://github.com/lennertvhoy/ProjectState_Template.git
cd ProjectState_Template
```

Start a new repository (`--target` must be an absolute path without `..`):

```bash
python3 scripts/init_template.py new --name "Your Project" --target /path/to/your-project
```

Or adopt an existing repository without overwriting its `README.md`:

```bash
python3 scripts/init_template.py adopt --name "Your Project" --target /path/to/your-project --dry-run
python3 scripts/init_template.py adopt --name "Your Project" --target /path/to/your-project
```

Switch into your project directory, confirm the user and outcome in `PROJECT.md`, define one current slice and primary journey command in `STATE.yaml`, let the verification tool run the journey and record the result, and run the read-only gate:

```bash
cd /path/to/your-project
python3 scripts/projectstate_verify.py --run
python3 scripts/projectstate_gate.py
```

The first gate run is expected to fail (`OUTCOME NOT VALIDATED`) until placeholders are replaced and the real journey passes.

- **[Five-Minute Setup Guide](docs/GETTING_STARTED_5_MIN.md)**: step-by-step first run for new and adopted repos.
- **[Outcome-First Workflow for Beginners](docs/WORKFLOW_FOR_BEGINNERS.md)**: one-page walkthrough of a normal session and who decides what.
- **[Worked Example](docs/WORKED_EXAMPLE.md)**: a runnable failure, handoff, recovery, and restart lesson.

## The four plain files

| Path | Responsibility |
| --- | --- |
| `PROJECT.md` | Human-owned user, observable outcome, scope, non-goals, and durable constraints |
| `STATE.yaml` | One active slice, its acceptance criteria, primary journey, blockers, risks, and exact next action |
| `AGENTS.md` | One template-managed contract block plus your project's own local rules and dated owner directives |
| `evidence/<slice-id>/summary.md` | Commands run, environment, exit codes, artifacts, owner decision, and unresolved limitations |

Two small dependency-free scripts ship alongside those files: `scripts/projectstate_verify.py` executes the recorded primary journey and writes the observed result, and `scripts/projectstate_gate.py` validates contract and evidence consistency without executing arbitrary repository text. Product code never imports or depends on ProjectState files at runtime.

Passing unit tests, clean Git status, or complete metadata never turn a failed, blocked, or unrun primary journey green. Once a slice is validated, the project owner records acceptance, rejection, or waiver explicitly via `scripts/projectstate_decide.py`.

## Host hooks and measured results

Rules written in `AGENTS.md` alone do not stop coding agents from losing constraints spoken only in chat. Installing the optional host hooks (for Claude Code and OpenCode) lets the host itself log owner prompts locally to `.projectstate/owner-log.md` (git-ignored), inject a concise start-of-session brief (repeated after compaction), and prompt once at session end to copy standing constraints into `PROJECT.md` and fix any invalid state records:

```bash
python3 scripts/projectstate_hooks.py install --root ../your-project --host all   # add --dry-run to preview
```

Measured across repeated multi-session coding runs where the owner gave formatting and overwrite rules only in chat, followed by 30 unrelated prompts before a fresh session had to build a small CLI graded against 8 hidden acceptance checks ([`evidence/handoff-eval-001/summary.md`](evidence/handoff-eval-001/summary.md) and [`evidence/proof-by-run-001/summary.md`](evidence/proof-by-run-001/summary.md)):

| Setup | Chat-only constraints kept | Constraints filed to repo | Notes |
| --- | --- | --- | --- |
| Plain repo (no ProjectState files, no hooks) | 0/3 (Haiku & Sonnet) | 0/3 | Sonnet reported done while a hidden check still failed (3/3) |
| ProjectState core files only (no hooks) | 0/3 (Haiku & Sonnet) | 0/3 | Stopped false "done" claims on Sonnet (0/3), not on Haiku (3/3) |
| Earlier host hooks (with or without core files) | 3/3 (Haiku & Sonnet) | 3/3 | One experimental shortened-contract prompt variant scored 2/3 due to a wording bug |
| Current v6.5.0 core + tool-recorded journey + current host hooks | 6/6 (Haiku & Sonnet) | 6/6 | All 8 hidden acceptance checks passed in every run; every session recorded its journey via the script |

Limits: measured on one task in headless Claude Code (`n=3` runs per setup in the initial hook comparison, `n=6` runs per model in the v6.5.0 run) on Haiku and Sonnet only. Full tables and cost figures are in the evidence summaries.

## Live empirical benchmark (316 trials across 11 models)

ProjectState's compact contract design was tested in the open [stateport-scaffolding-bench](https://github.com/lennertvhoy/stateport-scaffolding-bench) benchmark: **316 live GUI trials across 11 models** (7 cloud models on interactive sessions and 4 local quantized 7B checkpoints on single-prompt repair loops, analyzed separately), executed inside [StatePort](https://lennertvhoy.github.io/StatePort-Site/) (an early-alpha local runtime that sandboxes coding agents and stages diffs for review) and graded against independent hidden tests outside the agent workspace.

- **Prose vs. capability crossover (`C2`):** Heavy v5 process prose (`H2_v5`) degraded non-frontier cloud models relative to frontier models by `-2.29 pp` (`95% CI [-3.60, -0.56]`, Holm-adjusted `p_Holm = 0.0344`, `n = 20`). Moving to compact executable gates (`H3_v65`) eliminated that crossover (`+0.0 pp`).
- **Visible smoke tests miss hidden defects (`E4`):** Across valid cloud runs, `26.1%` (`36/138`) passed all visible smoke tests while failing hidden acceptance checks (`4.8%` on ProjectState tasks, `91.2%` on StudyState tasks).
- **Round 1 A/B contract promotion (`PROMOTE`, holdout-verified):** Trimming `AGENTS.md` prose by `~86%` (`6,512 B` / `132` lines down to `882 B` / `28` lines in the benchmark treatment; `core/AGENTS.managed.md` here trimmed from `5,970 B` / `112` lines to `1,133 B` / `19` lines) while keeping both executable verifiers (`scripts/projectstate_verify.py` and `scripts/projectstate_gate.py`) intact preserved `100%` hidden correctness (`0%` green lies) and lowered composite human-value loss `L(T)` from `0.0444` to `0.0254` (`ΔL = -0.0190` combined; `ΔL = -0.0342` holdout). Detailed human guidance moved to [docs/CONTRACT_REFERENCE.md](docs/CONTRACT_REFERENCE.md) outside the mandatory agent read order.

Limits: the benchmark grades bounded single-session Python tasks and does not measure multi-week team handoffs.

## Further reading

- **[StatePort Empirical Benchmark v1.0 (Paper)](https://lennertvhoy.github.io/StatePort-Site/papers/stateport-empirical-benchmark-v1.0.html)**: full statistical methodology, model breakdown, and Round 1 A/B results.
- **[Harness Benchmark Essay [NL]](https://lennertvhoy.github.io/harness-benchmark/)**: Dutch empirical essay covering the 316 trials and 10 tested developer assumptions.
- **[stateport-scaffolding-bench](https://github.com/lennertvhoy/stateport-scaffolding-bench)**: raw JSONL telemetry, task fixtures, hidden graders, and reproduction scripts.
- **[StatePort (early alpha)](https://lennertvhoy.github.io/StatePort-Site/)**: local-first sandboxed runtime and diff-review workbench used to run the benchmark.
- **[ProjectState v6 in Lenny Guides](https://lennertvhoy.github.io/Lenny_Guides/workflows/projectstate/)**: hook evaluations and why external journey receipts beat self-reported status.
- **[Contract Reference](docs/CONTRACT_REFERENCE.md)**: full human reference for owner decisions, hand-recorded journeys, outcome precedence, simplification, and risk stop-lines.
- **[Maintainer Guide](docs/MAINTAINER_GUIDE.md)**: gate exit codes, owner decision recording, two-strike simplification, risk stop-lines, `hardened` profile, fleet doctor, external journey receipts, updates, optional workflows, and template release steps.
- **[Upgrading Guide](docs/UPGRADING.md)**: mechanical updates for v6 projects and migration notes from v5 (`v5-final` tag).
- **Community**: contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

## License

**Source-available (teaching rights reserved; not OSI open source).** ProjectState Template is released under the [ProjectState Free Use License - Teaching Rights Reserved](LICENSE). It is free of charge for personal and commercial use, and permits use, copying, modification, redistribution, sublicensing, and sale provided the copyright and license notices remain intact. Teaching, training, coaching, courses, workshops, and tutorials built on the software or the ProjectState workflow require prior written permission from the copyright holder. See [LICENSE_FAQ.md](LICENSE_FAQ.md) for a plain-language summary; [LICENSE](LICENSE) is authoritative.
