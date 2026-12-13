#!/usr/bin/env bash
# Release 6.5.1 up to, and not including, the push. Run only after the owner said "release 6.5.1".
# Usage: evidence/worker-conformance-001/release-6.5.1.sh [REPO]   (REPO defaults to <repo-root>)
# Stops at the first failure. Undo before the push: see release-6.5.1-runbook.md "Undo".
set -euo pipefail
REPO=${1:-$(cd "$(dirname "$0")/../.." && pwd)}
B295=worker/295-report-projectstate-template-p1-20261119
B289=worker/289-report-projectstate-template-p1-20261119
cd "$REPO"
[ -z "$(git status --short)" ] || { echo "STOP: working tree not clean"; exit 1; }
[ "$(git branch --show-current)" = main ] || { echo "STOP: not on main"; exit 1; }
W=${WORK_ROOT:-<work-dir>}
# bring in the two draft branches from their clones when the repo does not have them yet
git rev-parse --verify -q "$B295" >/dev/null || git fetch -q "$W/295-report-projectstate-template-p1" "$B295:$B295"
git rev-parse --verify -q "$B289" >/dev/null || git fetch -q "$W/289-report-projectstate-template-p1" "$B289:$B289"
for b in $B295 $B289; do git rev-parse --verify -q "$b" >/dev/null || { echo "STOP: branch $b missing"; exit 1; }; done
START=$(git rev-parse HEAD); echo "start commit $START (undo: git reset --hard $START; git tag -d v6.5.1)"
git merge --ff-only "$B295" || git merge --no-edit "$B295"
git merge --no-edit "$B289"
python3 -B -m pytest scripts/ evals/ -q -o addopts="" -p no:cacheprovider | tail -2
python3 -B scripts/projectstate_gate.py | head -1
python3 -B scripts/projectstate_release.py check | tail -1
D=$(date +%F)
python3 -B scripts/projectstate_release.py cut --date "$D"
sed -i "s/^## 6\.5\.1 - unreleased (draft)/## 6.5.1 - $D/" CHANGELOG.md
python3 -B scripts/projectstate_release.py check | tail -2
git add releases/index.json CHANGELOG.md evidence/worker-conformance-001/summary.md
git commit -m "release 6.5.1: a recorded owner decision also sets STATE.yaml"
git tag v6.5.1
python3 -B scripts/projectstate_release.py check | tail -3
echo "DONE up to the push. Next, by hand: gitleaks git --log-opts=\"origin/main..main\" && git push origin main v6.5.1"
