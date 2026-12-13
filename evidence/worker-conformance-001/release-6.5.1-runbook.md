# Release 6.5.1: runbook for any agent

Do this only after the owner said "release 6.5.1" (or equivalent) in the conversation at hand.
A release, a tag and a push need his word; this file is not that word.

The draft is two branches on top of `main`, both containing `713031b` (his `main` on 2026-11-19):

- `worker/295-report-projectstate-template-p1-20261119`: the opt-in host hooks stop taking a scheduler's charter for
  the owner's words (`scripts/projectstate_hooks.py`, three new tests), the changelog and README note for it, this
  runbook.
- `worker/289-report-projectstate-template-p1-20261119`: the managed-block wording measured on 2026-11-19 — a recorded
  owner decision also sets `STATE.yaml`, new work waits with a slice proven by eye, a decision is appended — and the
  grader test for it.

On top of `713031b` the two merge in that order without a conflict; the combined tree passes the full suite
(644 passed, 1 skipped), the gate and the release check (checked in a scratch clone on 2026-11-19; both branches were
fetched there, his repository was only read). Everything below runs in `<repo-root>`.

## 0. Measurement: done, do not re-run

Three runs per scenario with `evals/worker/conformance.py` on 2026-11-19:

| tree | DeepSeek V4.1 Flash (the worker) | DeepSeek V4 Pro (the verifier) |
|---|---|---|
| 6.5.0, `main` | 4/9 — `.../evals/worker-20261119-deepseek-main/` | 4/9 — `.../worker-20261119-v4pro-main/` |
| draft `d6ab9af` (before the final wording) | 5/9 — `.../worker-20261119-deepseek-draft651/` | 4/9 — `.../worker-20261119-v4pro-draft651/` |
| draft `88362ad` (final wording) | **9/9** — `.../worker-20261119-deepseek-289a3/` (6 runs) + `...-289a3-next/` (3 runs) | not re-run |

The paths are under `<state-dir>/`. The final-wording results.json hold 6 and 3 graded runs; every
graded run in the table has no `host_error`.
`core/AGENTS.managed.md`, `evals/worker/conformance.py` and `scripts/projectstate_gate.py` are byte-identical between
`88362ad` and the combined tree, so a new run would measure the same text with the same grader:

```bash
git diff 88362ad..HEAD -- AGENTS.md core/AGENTS.managed.md evals/worker/conformance.py   # empty
```

Re-run only if a later commit changes `core/AGENTS.managed.md` or `evals/worker/`, in the tree being released:
`python3 -B evals/worker/conformance.py --agent opencode:opencode-go/deepseek-v4.1-flash --repeats 3` (about 15
minutes of Go quota; read `quota-check` first and start nothing while a window is at or above 90%).

## 1. Merge the draft

Sections 1 and 2 as one script, tested end to end in a scratch clone (stops before the push):
`bash <work-dir>/295-report-projectstate-template-p1/evidence/worker-conformance-001/release-6.5.1.sh` (it fetches both branches from their worker clones itself, then merges). The steps below are what it does.

```bash
cd <repo-root>
git status --short                       # must be empty; stop otherwise
git branch --list 'worker/295-*' 'worker/289-*'   # both must be here; the coordinator fetches an item's branch when taking it
git merge --ff-only worker/295-report-projectstate-template-p1-20261119
git merge --no-edit worker/289-report-projectstate-template-p1-20261119
git log --oneline -3                     # the first is a fast-forward, the second a merge
```

If a branch is missing, fetch it from its worker clone first (`git fetch <clone> <branch>:<branch>`). If the release is
run from the integration branch `worker/ready` instead, it must contain both branches' tips (`88362ad` is 289's):
`git log --oneline worker/ready | head -5`; on 2026-11-19 it was at `164e856`, 295's parent.

If `--ff-only` refuses, `main` moved since `713031b`: merge without `--ff-only` and fix conflicts in `STATE.yaml` or
the evidence by keeping `main`'s version. If the second merge conflicts, keep both sides in `CHANGELOG.md` and
`docs/UPGRADING.md` (289's bullets plus 295's charter bullet).

## 2. Check, cut, tag

```bash
python3 -B -m pytest scripts/ evals/ -q -o addopts="" -p no:cacheprovider   # expect 644 passed, 1 skipped
python3 -B scripts/projectstate_gate.py | head -1                            # expect RECORDED OUTCOME VALIDATED
python3 -B scripts/projectstate_release.py check                             # expect "latest 6.5.1 (draft)"
python3 -B scripts/projectstate_release.py cut --date "$(date +%F)"
python3 -B scripts/projectstate_release.py check                             # expect "latest 6.5.1"
```

In `CHANGELOG.md`, change `## 6.5.1 - unreleased (draft)` to `## 6.5.1 - <the same date>`. Then:

```bash
git add releases/index.json CHANGELOG.md evidence/worker-conformance-001/summary.md
git commit -m "release 6.5.1: a recorded owner decision also sets STATE.yaml"
git tag v6.5.1
python3 -B scripts/projectstate_release.py check      # now also "tag v6.5.1: ... matches"
```

Push only with the owner's word, after a secrets scan of the range:

```bash
gitleaks git --log-opts="origin/main..main"
git push origin main v6.5.1
```

## 3. Roll out to the instances

List them: `python3 -B scripts/projectstate_fleet.py --stdout | grep "behind"`. For each instance REPO that is on
6.5.0, has no live agent session (`active agent sessions`) and has no uncommitted change to `AGENTS.md`,
`scripts/projectstate_gate.py` or `scripts/projectstate_hooks.py`:

```bash
cd <fleet-root>/REPO
python3 -B scripts/projectstate_gate.py >/dev/null; echo "before=$?"
python3 -B <repo-root>/scripts/projectstate_update.py --target . --apply
python3 -B scripts/projectstate_gate.py >/dev/null; echo "after=$?"
git add AGENTS.md scripts/projectstate_gate.py
git commit -m "projectstate: update to release 6.5.1 (gate release line, contract block)"
```

`before` and `after` must be equal; if not, `git restore AGENTS.md scripts/projectstate_gate.py` and report the
repository. The update refuses edited copies; never pass `--replace-edited-gate` or `--replace-edited-contract`
without the owner. StatePort and its siblings pin the gate: leave them to their own sessions.

6.5.1 also changes the opt-in host hooks tool, and `projectstate_update.py` does not install those. An instance that
has them installed shows its hooks as `behind` in the fleet doctor; re-install them from the released template and
commit the copy:

```bash
python3 -B <repo-root>/scripts/projectstate_hooks.py install --root .            # claude only
python3 -B <repo-root>/scripts/projectstate_hooks.py install --root . --host all # also opencode
git add scripts/projectstate_hooks.py .claude/settings.json .opencode/plugins/projectstate.js
git commit -m "projectstate: reinstall the 6.5.1 host hooks"
```

`install` refuses a copy it does not recognise as a released older one; do not pass `--replace-edited` without the
owner.

## Undo

Before the push: `git reset --hard <commit before the first merge>` and `git tag -d v6.5.1` in the template; in an
instance, `git revert` the update commit (or `projectstate_hooks.py uninstall --root .` for the hooks commit).
