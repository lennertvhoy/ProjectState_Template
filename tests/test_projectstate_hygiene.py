#!/usr/bin/env python3
"""Comprehensive tests for projectstate_hygiene.py, gate verified_at_commit receipts, and fleet hygiene."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import projectstate_fleet as fleet  # noqa: E402
import projectstate_gate as gate  # noqa: E402
import projectstate_hygiene as hygiene  # noqa: E402


def _git(repo: Path, *args: str) -> str:
    env = dict(os.environ)
    env.update(
        GIT_AUTHOR_NAME="Test",
        GIT_AUTHOR_EMAIL="test@example.com",
        GIT_COMMITTER_NAME="Test",
        GIT_COMMITTER_EMAIL="test@example.com",
    )
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    return proc.stdout.strip()


def _init_git_repo(repo: Path) -> str:
    _git(repo, "init", "-b", "main")
    (repo / "README.md").write_text("# Demo\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "init")
    return _git(repo, "rev-parse", "HEAD")


def _write_valid_projectstate(
    repo: Path,
    *,
    automated_tests: str = "passed",
    verified_at_commit: str | None = None,
) -> None:
    (repo / "PROJECT.md").write_text(
        "# Demo\n\n## User\n\nA developer.\n\n## Outcome\n\nWorks.\n\n"
        "## Scope\n\n- Demo.\n\n## Non-goals\n\n- None.\n\n"
        "## Durable constraints\n\n- Safe.\n",
        encoding="utf-8",
    )
    (repo / "AGENTS.md").write_text(
        "<!-- projectstate:managed:start release=6.5.1 -->\n"
        "# ProjectState contract\n"
        "<!-- projectstate:managed:end -->\n\n# Local\n",
        encoding="utf-8",
    )
    ev = repo / "evidence" / "demo-001"
    ev.mkdir(parents=True, exist_ok=True)
    (ev / "summary.md").write_text(
        "# demo-001\n\n## Primary journey\n\n"
        "- Command: `python3 demo.py`\n"
        "- Environment: `local`\n"
        "- Result: passed\n"
        "- Exit code: 0\n\n"
        "## Secondary checks\n\n- ok\n\n"
        "## Artifacts\n\n- none\n\n"
        "## Limitations\n\n- none\n",
        encoding="utf-8",
    )
    commit_line = f'  verified_at_commit: "{verified_at_commit}"\n' if verified_at_commit is not None else ""
    (repo / "STATE.yaml").write_text(
        'version: "projectstate-template-v6"\n'
        "profile: core\n"
        "project:\n"
        '  outcome_ref: "PROJECT.md#outcome"\n'
        "current_slice:\n"
        "  id: demo-001\n"
        '  objective: "Ship demo."\n'
        "  status: validated\n"
        "  acceptance:\n"
        '    - "Works end to end."\n'
        "  primary_journey:\n"
        '    description: "Run demo."\n'
        '    command: "python3 demo.py"\n'
        '    environment: "local"\n'
        "    status: passed\n"
        '    evidence: "evidence/demo-001/summary.md"\n'
        "validation:\n"
        "  primary_journey: passed\n"
        f"  automated_tests: {automated_tests}\n"
        f"{commit_line}"
        "  human_acceptance: pending\n"
        "delivery_boundary:\n"
        "  name: demo\n"
        "  failed_attempts: []\n"
        "  simplification_review: null\n"
        "blockers: []\n"
        "risks: []\n"
        'next_action: "Ask owner."\n',
        encoding="utf-8",
    )


class ProjectStateHygieneTests(unittest.TestCase):
    def test_clean_repo_passes_with_zero_findings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_git_repo(repo)
            (repo / "pyproject.toml").write_text(
                '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n\n'
                '[tool.ruff.lint]\nselect = ["E", "F"]\n',
                encoding="utf-8",
            )
            (repo / "tests").mkdir()
            (repo / "tests" / "test_ok.py").write_text(
                "def test_ok():\n    assert 1 + 1 == 2\n",
                encoding="utf-8",
            )
            (repo / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
            (repo / "AGENTS.md").write_text("# Rules\n\nKeep it concise.\n", encoding="utf-8")
            (repo / "PROJECT.md").write_text("# Project\n", encoding="utf-8")

            report = hygiene.scan_repo(repo)
            self.assertTrue(report["ok"], report)
            self.assertEqual(report["counts"]["total"], 0, report)

    def test_rule1_zero_drop_test_discovery_catches_split_brain_and_empty_tests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "scripts").mkdir()
            (repo / "scripts" / "verify.py").write_text(
                'import subprocess\nsubprocess.run(["python3", "-m", "unittest", "discover", "tests"])\n',
                encoding="utf-8",
            )
            (repo / "tests").mkdir()
            (repo / "tests" / "test_pytest_style.py").write_text(
                "import pytest\n\ndef test_orphan():\n    assert True\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_empty.py").write_text(
                "# no test functions at all\nHELPER = 1\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_valid_unittest.py").write_text(
                "import unittest\nclass Good(unittest.TestCase):\n    def test_good(self):\n        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            findings = hygiene.check_zero_drop_test_discovery(repo)
            codes = {(f["code"], f.get("path")) for f in findings}
            self.assertIn(("S11_runner_split_brain", "tests/test_pytest_style.py"), codes)
            self.assertIn(("S11_zero_test_file", "tests/test_empty.py"), codes)
            self.assertFalse(any(f.get("path") == "tests/test_valid_unittest.py" for f in findings))

    def test_rule2_suppression_audit_catches_allowlist_bare_nosec_and_ci_masking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "tests").mkdir()
            (repo / "tests" / "test_nosec_policy.py").write_text(
                'SCAN_FILES = ["a.py", "b.py", "c.py"]\n'
                'def test_nosec():\n    assert "nosec" in "nosec"\n',
                encoding="utf-8",
            )
            (repo / "src").mkdir()
            (repo / "src" / "runner.py").write_text(
                "import subprocess\n"
                "x = subprocess.run(['true'])  # nosec\n"
                "y = subprocess.run(['true'])  # nosec B603 - fixed static command\n",
                encoding="utf-8",
            )
            wf = repo / ".github" / "workflows"
            wf.mkdir(parents=True)
            (wf / "ci.yml").write_text(
                "jobs:\n  gate:\n    steps:\n"
                "      - name: outcome-gate\n"
                "        continue-on-error: true\n"
                "        run: python3 scripts/projectstate_gate.py\n",
                encoding="utf-8",
            )
            findings = hygiene.check_suppression_audit(repo)
            codes = [f["code"] for f in findings]
            self.assertIn("S16_hardcoded_nosec_allowlist", codes)
            self.assertIn("S16_unreviewed_nosec", codes)
            self.assertIn("S16_ci_continue_on_error_masks_exit2", codes)
            # The justified nosec on line 3 should NOT be flagged
            nosec_lines = [f["line"] for f in findings if f["code"] == "S16_unreviewed_nosec"]
            self.assertEqual(nosec_lines, [2])

    def test_rule3_explicit_linter_config_catches_missing_ruff_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "scripts").mkdir()
            (repo / "scripts" / "verify.py").write_text(
                'import subprocess\nsubprocess.run(["ruff", "check", "."])\n',
                encoding="utf-8",
            )
            findings = hygiene.check_explicit_linter_config(repo)
            self.assertEqual(len(findings), 1)
            self.assertEqual(findings[0]["code"], "missing_ruff_lint_config")

            # Adding [tool.ruff.lint] resolves it
            (repo / "pyproject.toml").write_text('[tool.ruff.lint]\nselect = ["E", "F"]\n', encoding="utf-8")
            self.assertEqual(hygiene.check_explicit_linter_config(repo), [])

    def test_rule4_evidence_binary_bloat_catches_large_tracked_binaries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_git_repo(repo)
            ev = repo / "evidence" / "slice-01"
            ev.mkdir(parents=True)
            (ev / "small.png").write_bytes(b"\x89PNG" + b"0" * 1024)
            (ev / "huge.png").write_bytes(b"\x89PNG" + b"0" * (210 * 1024))
            (ev / "untracked_huge.pdf").write_bytes(b"%PDF" + b"0" * (250 * 1024))
            _git(repo, "add", "evidence/slice-01/small.png", "evidence/slice-01/huge.png")
            _git(repo, "commit", "-m", "add evidence")

            findings = hygiene.check_evidence_binary_bloat(repo)
            self.assertEqual(len(findings), 1)
            self.assertEqual(findings[0]["code"], "S15_evidence_binary_bloat")
            self.assertEqual(findings[0]["path"], "evidence/slice-01/huge.png")

    def test_rule5_synthetic_test_bleed_and_workstation_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "app").mkdir()
            (repo / "app" / "config.py").write_text(
                'IRI = "https://booststack.test/xapi"\n'
                'GROUP = "synthetic-learners"\n'
                'CACHE = "/home/lennert/cache"\n'
                'DOC_HINT = "/home/user/example"\n',
                encoding="utf-8",
            )
            # Same patterns inside tests/ and fixtures/ must be ignored
            (repo / "tests").mkdir()
            (repo / "tests" / "test_demo.py").write_text(
                'URL = "https://demo.test/synthetic-learners"\nPATH = "/home/lennert/x"\n',
                encoding="utf-8",
            )
            findings = hygiene.check_synthetic_test_bleed(repo)
            codes = {f["code"] for f in findings}
            self.assertEqual(codes, {"S13_synthetic_domain", "S13_synthetic_learners", "S13_workstation_home_path"})
            self.assertTrue(all(f["path"] == "app/config.py" for f in findings))

    def test_rule6_duplicate_i18n_keys_in_php_json_yaml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            lang = repo / "lang" / "nl"
            lang.mkdir(parents=True)
            (lang / "plugin.php").write_text(
                "<?php\n"
                "$string['chapternext'] = 'Volgend';\n"
                "// $string['chapternext'] = 'Commented';\n"
                "$string['chapternext'] = 'Shadowed';\n",
                encoding="utf-8",
            )
            (lang / "messages.json").write_text(
                '{"save": "Opslaan", "cancel": "Annuleren", "save": "Bewaren"}\n',
                encoding="utf-8",
            )
            (lang / "labels.yaml").write_text(
                "nav:\n  home: Start\n  home: Home\n",
                encoding="utf-8",
            )
            findings = hygiene.check_duplicate_i18n_keys(repo)
            paths = {f["path"] for f in findings}
            self.assertEqual(paths, {"lang/nl/plugin.php", "lang/nl/messages.json", "lang/nl/labels.yaml"})

    def test_rule7_worktree_nested_git_and_root_debris(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            _init_git_repo(repo)
            # Add 3 linked worktrees -> total 4 (>3)
            for idx in range(1, 4):
                wt = base / f"wt-{idx}"
                _git(repo, "worktree", "add", "-b", f"branch-{idx}", str(wt))
            # Nested .git dir
            nested = repo / "subdir" / ".git"
            nested.mkdir(parents=True)
            # Root debris
            (repo / "STATE.yaml.gateout.12345").write_text("out\n", encoding="utf-8")
            (repo / "crash.err").write_text("err\n", encoding="utf-8")
            (repo / "empty.log").write_bytes(b"")
            (repo / "nonempty.log").write_text("kept\n", encoding="utf-8")

            findings = hygiene.check_worktree_branch_debris(repo)
            codes = {f["code"] for f in findings}
            self.assertIn("IDEA66_excess_worktrees", codes)
            self.assertIn("IDEA66_nested_git_dir", codes)
            debris_paths = {f["path"] for f in findings if f["code"] == "IDEA66_root_temp_debris"}
            self.assertEqual(debris_paths, {"STATE.yaml.gateout.12345", "crash.err", "empty.log"})

    def test_rule8_instruction_context_bloat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "AGENTS.md").write_text("line\n" * 160, encoding="utf-8")
            (repo / "PROJECT.md").write_text("x" * (16 * 1024), encoding="utf-8")
            findings = hygiene.check_instruction_context_bloat(repo)
            codes = {f["code"] for f in findings}
            self.assertEqual(codes, {"IDEA68_agents_bloat", "IDEA68_project_bloat"})

    def test_cli_json_output_and_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "app.py").write_text('X = "https://leak.test/api"\n', encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "projectstate_hygiene.py"), "--repo", str(repo), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 1)
            data = json.loads(proc.stdout)
            self.assertFalse(data["ok"])
            self.assertEqual(data["counts"]["errors"], 1)


class GateVerifiedCommitReceiptTests(unittest.TestCase):
    def test_gate_warns_when_automated_passed_missing_verified_at_commit_in_git_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_git_repo(repo)
            _write_valid_projectstate(repo, automated_tests="passed", verified_at_commit=None)
            errors, blockers, warnings = gate.validate(repo)
            self.assertEqual(errors, [])
            self.assertEqual(blockers, [])
            self.assertTrue(any("verified_at_commit" in w for w in warnings), warnings)

    def test_gate_accepts_fresh_verified_at_commit_with_no_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            head = _init_git_repo(repo)
            _write_valid_projectstate(repo, automated_tests="passed", verified_at_commit=head)
            errors, blockers, warnings = gate.validate(repo)
            self.assertEqual(errors, [])
            self.assertEqual(blockers, [])
            self.assertEqual(warnings, [])

    def test_gate_warns_when_verified_at_commit_is_more_than_25_commits_behind(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            old_sha = _init_git_repo(repo)
            for idx in range(26):
                (repo / "README.md").write_text(f"step {idx}\n", encoding="utf-8")
                _git(repo, "add", "README.md")
                _git(repo, "commit", "-m", f"step {idx}")
            _write_valid_projectstate(repo, automated_tests="passed", verified_at_commit=old_sha)
            errors, blockers, warnings = gate.validate(repo)
            self.assertEqual(errors, [])
            self.assertEqual(blockers, [])
            self.assertTrue(any("26 commits behind HEAD" in w for w in warnings), warnings)


class FleetHygieneTests(unittest.TestCase):
    def test_fleet_hygiene_report_surfaces_worktrees_nested_git_and_root_debris(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "proj"
            repo.mkdir()
            _init_git_repo(repo)
            for idx in range(1, 4):
                _git(repo, "worktree", "add", "-b", f"wt-{idx}", str(base / f"wt-{idx}"))
            (repo / "nested" / ".git").mkdir(parents=True)
            (repo / "STATE.yaml.gateout.9999").write_text("gate\n", encoding="utf-8")
            (repo / "run.err").write_text("boom\n", encoding="utf-8")

            git_info = fleet.git_facts(repo)
            report = fleet.hygiene_report(repo, git_info)
            self.assertEqual(report["worktrees"], 4)
            self.assertTrue(report["worktree_warning"])
            self.assertEqual(report["nested_git_dirs"], ["nested/.git"])
            self.assertEqual(report["root_debris"], ["STATE.yaml.gateout.9999", "run.err"])
            self.assertEqual(len(report["flags"]), 3)


if __name__ == "__main__":
    unittest.main()
