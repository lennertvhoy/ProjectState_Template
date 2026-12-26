# ProjectState Template

ProjectState gives you and your coding agent a shared record of what should work, what you tried and what happened. Pick one task a user needs to complete. If that task fails, passing unit tests cannot mark the work as validated.

[Version 6.5.2](docs/UPGRADING.md) uses four plain files and two Python scripts. You need Git and Python 3.11 through 3.14. The examples use Bash on Linux or macOS. The core scripts use only the Python standard library and need no hosted account.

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

Run these commands from the directory where you want to keep your projects. They create `your-project` next to the template checkout. If your project already exists, skip the last line and follow the adoption steps below.

```bash
git clone https://github.com/lennertvhoy/ProjectState_Template.git
cd ProjectState_Template
project="$(dirname "$PWD")/your-project"
python3 scripts/init_template.py new --name "Your Project" --target "$project"
```

For an existing `your-project` directory, preview adoption and then apply it. Your existing `README.md` stays in place.

```bash
python3 scripts/init_template.py adopt --name "Your Project" --target "$project" --dry-run
python3 scripts/init_template.py adopt --name "Your Project" --target "$project"
```

In `your-project/PROJECT.md`, describe the user and the result they need. In `STATE.yaml`, define one piece of work (a “slice”) and the command that tests it (the “primary journey”). Review the command before running it. The first script records what happens and the second checks that record.

```bash
cd "$project"
python3 scripts/projectstate_verify.py --run
python3 scripts/projectstate_gate.py
```

The first gate run is expected to fail (`OUTCOME NOT VALIDATED`) until placeholders are replaced and the real journey passes.

See the [setup guide](docs/GETTING_STARTED_5_MIN.md) for both paths, [follow a typical session](docs/WORKFLOW_FOR_BEGINNERS.md) or [try a failure and recovery](docs/WORKED_EXAMPLE.md).

## The four plain files

| Path | Responsibility |
| --- | --- |
| `PROJECT.md` | Human-owned user, observable outcome, scope, non-goals, and durable constraints |
| `STATE.yaml` | One active slice, its acceptance criteria, primary journey, blockers, risks, and exact next action |
| `AGENTS.md` | One template-managed contract block plus your project's own local rules and dated owner directives |
| `evidence/<slice-id>/summary.md` | Commands run, environment, exit codes, artifacts, owner decision, and unresolved limitations |

The template includes two scripts. `scripts/projectstate_verify.py` executes the recorded primary journey and writes the observed result, and `scripts/projectstate_gate.py` validates contract and evidence consistency without executing arbitrary repository text. Product code never imports or depends on ProjectState files at runtime.

Passing unit tests, clean Git status, or complete metadata never turn a failed, blocked, or unrun primary journey green. Once a slice is validated, the project owner records acceptance, rejection, or waiver explicitly with `scripts/projectstate_decide.py` from the template checkout.

## Host hooks and measured results

Rules written in `AGENTS.md` alone do not stop coding agents from losing constraints spoken only in chat. Installing the optional host hooks (for Claude Code and OpenCode) lets the host itself log owner prompts locally to `.projectstate/owner-log.md` (git-ignored), inject a concise start-of-session brief (repeated after compaction), and prompt once at session end to copy standing constraints into `PROJECT.md` and fix any invalid state records. Run this from the template checkout.

```bash
python3 scripts/projectstate_hooks.py install --root ../your-project --host all   # add --dry-run to preview
```

Could an agent remember two rules about formatting and overwriting files if they appeared only in chat? After 30 intervening prompts, a fresh session had to build a small command-line tool that followed both rules. The [first comparison](evidence/handoff-eval-001/summary.md) and [follow-up](evidence/proof-by-run-001/summary.md) record the runs.

| Setup | Chat-only constraints kept | Constraints filed to repo | Notes |
| --- | --- | --- | --- |
| Plain repo (no ProjectState files, no hooks) | 0/3 (Haiku & Sonnet) | 0/3 | Sonnet reported done while a hidden check still failed (3/3) |
| ProjectState core files only (no hooks) | 0/3 (Haiku & Sonnet) | 0/3 | Stopped false "done" claims on Sonnet (0/3), not on Haiku (3/3) |
| Earlier host hooks (with or without core files) | 3/3 (Haiku & Sonnet) | 3/3 | One experimental shortened-contract prompt variant scored 2/3 due to a wording bug |
| v6.5.0 before and after review fixes | 6/6 (Haiku & Sonnet) | 6/6 | All 8 hidden acceptance checks passed in every run. Every session recorded its journey via the script |

These results cover one task in Claude Code on Haiku and Sonnet. The initial comparison used three runs per setup and model. The v6.5.0 check used six per model. The evidence summaries give the full results and costs.

## Why the instructions got shorter

The shared part of `AGENTS.md` went from 112 lines to 19 in 6.5.2. The gate still checks the same evidence. The [contract reference](docs/CONTRACT_REFERENCE.md) explains the rules for maintainers.

The [benchmark paper](https://lennertvhoy.github.io/StatePort-Site/papers/stateport-empirical-benchmark-v1.0.html) reports 316 trials across 11 model configurations. **The compact ProjectState experiment used 12 runs**, all on Gemini 4 Neon High. Three task pairs informed the choice and one pair tested it on a task held back until the end. Both versions passed all hidden checks. The [combined penalty](https://github.com/lennertvhoy/stateport-scaffolding-bench/blob/main/docs/TEMPLATE_VALUE_OPTIMIZATION.md) fell from 0.0444 to 0.0254, partly because the scoring formula rewards shorter instructions. The experiment used a prototype. It cannot tell us how well the released files support a team over several weeks.

In a separate set of cloud runs, code passed the visible tests but failed hidden checks in 5 of 104 ProjectState runs and 31 of 34 [StudyState](https://github.com/lennertvhoy/StudyState_Template) runs on study software. That’s why the command you choose matters. A successful run only proves what the command tested.

## Further reading

- [Read Field Note #02 on the harness and template A/B experiments](https://lennertvhoy.github.io/field-notes/harness-benchmark/) (English walkthrough with audio companion).
- [Read the Dutch account of the experiments](https://lennertvhoy.github.io/harness-benchmark/) [NL].
- [Explore the coding tasks and hidden tests](https://github.com/lennertvhoy/stateport-scaffolding-bench) or see how [StatePort](https://lennertvhoy.github.io/StatePort-Site/) isolates agent runs and lets you review edits.
- [Walk through a ProjectState workflow](https://lennertvhoy.github.io/Lenny_Guides/workflows/projectstate/) and see how to verify a run independently.

Sibling A/B-tested templates in the same plain-file family:

- [StudyState_Template](https://github.com/lennertvhoy/StudyState_Template): spaced-repetition study and exam preparation using FSRS-5 (an open spaced-repetition algorithm).
- [RunbookState_Template](https://github.com/lennertvhoy/RunbookState_Template): operational runbooks, freeze locks, and change-safety gates.
- [CourseState_Template](https://github.com/lennertvhoy/CourseState_Template): IT courses, rubrics, and hands-on coding labs with starter leak checks.
- [ResearchState_Template](https://github.com/lennertvhoy/ResearchState_Template): reproducible benchmarks, SHA-256 preregistration locks, and case-level regression checks.

For maintenance, see the [maintainer guide](docs/MAINTAINER_GUIDE.md), [upgrade instructions](docs/UPGRADING.md), [contribution guide](CONTRIBUTING.md), [security policy](SECURITY.md) and [code of conduct](CODE_OF_CONDUCT.md).

## License

**Source available with teaching rights reserved.** ProjectState Template is released under the [ProjectState Free Use License - Teaching Rights Reserved](LICENSE). It is free of charge for personal and commercial use, and permits use, copying, modification, redistribution, sublicensing, and sale provided the copyright and license notices remain intact. Teaching, training, coaching, courses, workshops, and tutorials built on the software or the ProjectState workflow require prior written permission from the copyright holder. See [LICENSE_FAQ.md](LICENSE_FAQ.md) for a plain-language summary. [LICENSE](LICENSE) is authoritative.
