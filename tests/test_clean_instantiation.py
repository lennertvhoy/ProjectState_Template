#!/usr/bin/env python3
"""Clean-instantiation positive and negative tests for ProjectState_Template."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INIT = ROOT / "scripts" / "init_template.py"


def _run(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=False)


def test_clean_instantiation_passes_then_fails_on_broken_evidence(tmp_path: Path) -> None:
    project_dir = tmp_path / "clean-project"

    init_res = _run(
        [sys.executable, str(INIT), "new", "--name", "Clean Smoke", "--target", str(project_dir)],
        cwd=ROOT,
    )
    assert init_res.returncode == 0, init_res.stdout + init_res.stderr

    # Fill minimal outcome and journey fields, then verify via projectstate_verify.py --run.
    project_md = project_dir / "PROJECT.md"
    project_md.write_text(
        "# Clean Smoke\n\n## User\n\nA template adopter.\n\n"
        "## Outcome\n\nA freshly instantiated project validates end-to-end.\n\n"
        "## Scope\n\n- Smoke check.\n\n## Non-goals\n\n- None.\n\n"
        "## Durable constraints\n\n- Standard library only.\n",
        encoding="utf-8",
    )

    state_path = project_dir / "STATE.yaml"
    original_state = state_path.read_text(encoding="utf-8")
    state_text = (
        original_state.replace(
            'description: "Not yet defined — derive the smallest end-to-end user journey from PROJECT.md."',
            'description: "Run deterministic smoke probe."',
        )
        .replace(
            'command: "Not yet defined — record the exact human-authorized command."',
            'command: "python3 -c \\"print(\'ok\')\\""',
        )
        .replace(
            'environment: "Not yet defined — record the representative environment."',
            'environment: "clean temporary directory"',
        )
        .replace(
            'blockers:\n  - "Primary user and product outcome require human confirmation."',
            "blockers: []",
        )
        .replace("automated_tests: not_run", "automated_tests: passed")
    )
    assert 'command: "python3' in state_text, "Failed to replace placeholder journey command"
    state_path.write_text(state_text, encoding="utf-8")

    verify_res = _run(
        [sys.executable, "scripts/projectstate_verify.py", "--run"],
        cwd=project_dir,
    )
    assert verify_res.returncode == 0, verify_res.stdout + verify_res.stderr

    gate_ok = _run([sys.executable, "scripts/projectstate_gate.py"], cwd=project_dir)
    assert gate_ok.returncode == 0, gate_ok.stdout + gate_ok.stderr

    # Deliberately break the evidence invariant (remove referenced summary.md) and assert gate fails.
    (project_dir / "evidence" / "bootstrap-001" / "summary.md").unlink()
    gate_broken = _run([sys.executable, "scripts/projectstate_gate.py"], cwd=project_dir)
    assert gate_broken.returncode != 0, "Expected projectstate_gate.py to fail when evidence summary is missing"
