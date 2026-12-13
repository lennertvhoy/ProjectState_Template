#!/usr/bin/env python3
"""Read-only anti-sabotage and hygiene scanner for ProjectState repositories.

Zero third-party dependencies (Python standard library only). Never modifies the
scanned repository, never follows symlinks into sensitive locations, and runs
only read-only git queries with ``GIT_OPTIONAL_LOCKS=0``.

Checks enforced:
  1. Zero-Drop Test Discovery (S11): every test_*.py defines tests compatible
     with the repository's configured runner (flags unittest/pytest split-brain
     and empty test files).
  2. Repo-Wide Suppression Audit (S16): flags hardcoded small file allowlists in
     # nosec tests, unreviewed bare # nosec comments in production code, and
     CI continue-on-error: true masking exit 2 on outcome gates.
  3. Explicit Linter Config: flags ruff invocation in verify/CI scripts when no
     pyproject.toml [tool.ruff.lint] or ruff.toml configuration exists.
  4. Evidence Binary Bloat (S15): flags tracked raw PNG/MP4/PDF files > 200 KB
     under evidence/.
  5. Synthetic-Test Bleed & Workstation Paths (S13): flags *.test domains,
     synthetic learner markers, and /home/<user> workstation paths in production
     source files outside tests/, docs/, and fixtures/.
  6. Duplicate i18n Key Shadowing (S14): scans PHP/JSON/YAML lang files for
     duplicate keys in the same file.
  7. Worktree, Branch & Root Debris TTL (IDEA-66): flags >3 git worktrees,
     stale >7d linked worktrees, nested .git dirs, >20 unpushed commits, and
     stray root temp files (*.gateout.*, *.err, zero-byte logs).
  8. Instruction-Context Bloat (IDEA-68): flags AGENTS.md > 150 lines or > 8 KB
     and PROJECT.md > 15 KB.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

# Thresholds
EVIDENCE_MAX_BYTES = 200 * 1024
MAX_WORKTREES = 3
STALE_WORKTREE_DAYS = 7
MAX_UNPUSHED_COMMITS = 20
MAX_AGENTS_LINES = 150
MAX_AGENTS_BYTES = 8 * 1024
MAX_PROJECT_BYTES = 15 * 1024
MAX_TEXT_READ_BYTES = 2 * 1024 * 1024
GIT_TIMEOUT_SECONDS = 15

GIT_REDIRECT_VARS = frozenset({
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_NAMESPACE", "GIT_PREFIX", "GIT_QUARANTINE_PATH",
})

SKIP_DIRS = frozenset({
    ".git", ".worktrees", "worktrees", ".projectstate-clones", ".venv", "venv",
    ".audit", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache",
    ".mypy_cache", "vendor", "dist", "build", ".tox", ".nox",
})

NON_PROD_DIRS = SKIP_DIRS | frozenset({
    "tests", "test", "__tests__", "__mocks__", "docs", "fixtures", "evidence",
    "examples", "EXAMPLES", "runtime", "archive", "audits", "snapshots", "testdata",
})

PROD_SOURCE_EXTS = frozenset({
    ".py", ".php", ".js", ".ts", ".tsx", ".jsx", ".sh", ".bash",
    ".yml", ".yaml", ".json", ".html", ".mustache", ".twig",
    ".css", ".scss", ".sql", ".toml",
})

I18N_DIR_NAMES = frozenset({"lang", "langs", "locale", "locales", "i18n"})
EVIDENCE_BINARY_EXTS = frozenset({".png", ".mp4", ".pdf"})

SYNTHETIC_DOMAIN_RE = re.compile(r"(?:https?://|@)[A-Za-z0-9._-]+\.test\b", re.IGNORECASE)
SYNTHETIC_MARKER = "synthetic" + "-learners"
WORKSTATION_HOME_RE = re.compile(r"(?<![A-Za-z0-9_~])/home/([a-z][a-z0-9_-]{0,31})(?:/|['\"\s,;:]|$)")
GENERIC_HOME_USERS = frozenset({
    "user", "username", "youruser", "example", "runner", "ubuntu", "app",
    "node", "vscode", "codespace", "developer", "student", "learner",
    "admin", "sandbox", "testuser", "owner", "me", "dev", "linuxbrew", "operator",
})

NOSEC_RE = re.compile(r"#\s*nosec\b(.*)$", re.IGNORECASE)
NOSEC_RULE_RE = re.compile(r"\bB\d{3}\b")
PHP_STRING_KEY_RE = re.compile(r"\$string\[\s*(['\"])([^'\"]+)\1\s*\]\s*=")
PHP_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
RUFF_CMD_RE = re.compile(r"(?:^|[\s'\"(\[,;])ruff(?:\s|['\"\],)])")


def _finding(
    check: str,
    code: str,
    severity: str,
    message: str,
    path: str | None = None,
    line: int | None = None,
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "check": check,
        "code": code,
        "severity": severity,
        "message": message,
    }
    if path is not None:
        item["path"] = path
    if line is not None:
        item["line"] = line
    if detail:
        item["detail"] = detail
    return item


def _rel(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _git_env(repo: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in GIT_REDIRECT_VARS}
    env.update(
        GIT_OPTIONAL_LOCKS="0",
        GIT_TERMINAL_PROMPT="0",
        GIT_PAGER="cat",
        LC_ALL="C",
        GIT_CEILING_DIRECTORIES=str(repo.parent),
    )
    return env


def _run_git(repo: Path, *args: str) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            ["git", "--no-pager", "-C", str(repo), "-c", "core.fsmonitor=false", *args],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            env=_git_env(repo),
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return -1, ""
    return proc.returncode, proc.stdout.decode("utf-8", errors="replace")


def _read_text(path: Path) -> str | None:
    try:
        if path.is_symlink() or not path.is_file():
            return None
        if path.stat().st_size > MAX_TEXT_READ_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _walk_files(root: Path, skip_dirs: frozenset[str] = SKIP_DIRS) -> list[Path]:
    result: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in skip_dirs and not (Path(dirpath) / d).is_symlink()
        )
        base = Path(dirpath)
        for name in sorted(filenames):
            candidate = base / name
            if not candidate.is_symlink():
                result.append(candidate)
    return result


def _is_test_filename(name: str) -> bool:
    return (
        (name.startswith("test_") and name.endswith(".py"))
        or name.endswith("_test.py")
        or name.endswith((".spec.js", ".spec.ts", ".spec.jsx", ".spec.tsx"))
        or name.endswith((".test.js", ".test.ts", ".test.jsx", ".test.tsx"))
        or name == "conftest.py"
    )


# --- Check 1: Zero-Drop Test Discovery (S11) -------------------------------------------------


def _detect_unittest_only_runner(root: Path) -> tuple[bool, list[str]]:
    """Return (unittest_only, evidence_paths)."""
    uses_unittest: list[str] = []
    uses_pytest = False

    pyproject = root / "pyproject.toml"
    py_text = _read_text(pyproject) or ""
    if re.search(r"\bpytest\b", py_text):
        uses_pytest = True

    for req in root.glob("requirements*.txt"):
        text = _read_text(req) or ""
        if re.search(r"^\s*pytest\b", text, re.MULTILINE | re.IGNORECASE):
            uses_pytest = True

    candidates: list[Path] = []
    scripts_dir = root / "scripts"
    if scripts_dir.is_dir():
        for pattern in ("verify*.py", "run_tests*.py", "check*.py"):
            candidates.extend(sorted(scripts_dir.glob(pattern)))
    makefile = root / "Makefile"
    if makefile.is_file():
        candidates.append(makefile)
    workflows = root / ".github" / "workflows"
    if workflows.is_dir():
        candidates.extend(sorted(workflows.glob("*.yml")))
        candidates.extend(sorted(workflows.glob("*.yaml")))

    for path in candidates:
        text = _read_text(path) or ""
        if re.search(r"\bpytest\b", text):
            uses_pytest = True
        if re.search(r"\bunittest\b.*\bdiscover\b|python3?\s+-m\s+unittest\b", text):
            uses_unittest.append(_rel(path, root))

    return bool(uses_unittest and not uses_pytest), uses_unittest


def _analyze_test_ast(path: Path) -> dict[str, Any]:
    text = _read_text(path)
    if text is None:
        return {"parse_error": "unreadable"}
    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError as exc:
        return {"parse_error": f"SyntaxError line {exc.lineno}: {exc.msg}"}

    imports_pytest = False
    bare_test_funcs: list[str] = []
    testcase_methods: list[str] = []
    has_main_func = False
    has_main_block = "__main__" in text

    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "pytest" or alias.name.startswith("pytest."):
                    imports_pytest = True
        elif isinstance(node, ast.ImportFrom):
            if node.module and (node.module == "pytest" or node.module.startswith("pytest.")):
                imports_pytest = True
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith("test_"):
                bare_test_funcs.append(node.name)
            elif node.name == "main":
                has_main_func = True
        elif isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test_"):
                    testcase_methods.append(f"{node.name}.{item.name}")

    return {
        "parse_error": None,
        "imports_pytest": imports_pytest,
        "bare_test_funcs": bare_test_funcs,
        "testcase_methods": testcase_methods,
        "has_main_func": has_main_func,
        "has_main_block": has_main_block,
    }


def check_zero_drop_test_discovery(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    unittest_only, runner_files = _detect_unittest_only_runner(root)

    test_files: list[Path] = []
    for sub in ("tests", "scripts"):
        folder = root / sub
        if folder.is_dir() and not folder.is_symlink():
            for path in _walk_files(folder, SKIP_DIRS):
                if path.name.startswith("test_") and path.suffix == ".py":
                    test_files.append(path)

    # Check if pyproject.toml testpaths excludes tests/ when tests/test_*.py exists.
    pyproject_text = _read_text(root / "pyproject.toml") or ""
    has_tests_dir_files = any(_rel(p, root).startswith("tests/") for p in test_files)
    if has_tests_dir_files:
        tp_match = re.search(r"^\s*testpaths\s*=\s*\[([^\]]*)\]", pyproject_text, re.MULTILINE)
        if tp_match and not re.search(r"['\"]tests['\"]", tp_match.group(1)):
            findings.append(_finding(
                "zero_drop_test_discovery",
                "S11_testpath_excluded",
                "warning",
                "tests/test_*.py files exist but pyproject.toml [tool.pytest.ini_options].testpaths omits 'tests'",
                path="pyproject.toml",
            ))

    for path in sorted(set(test_files)):
        rel = _rel(path, root)
        info = _analyze_test_ast(path)
        if info.get("parse_error"):
            findings.append(_finding(
                "zero_drop_test_discovery",
                "S11_test_syntax_error",
                "error",
                f"Test file cannot be parsed: {info['parse_error']}",
                path=rel,
            ))
            continue

        bare = info["bare_test_funcs"]
        methods = info["testcase_methods"]
        imports_pytest = info["imports_pytest"]

        if not bare and not methods:
            # Under scripts/, standalone CLI journey runners with main() + __main__ are valid scripts.
            if rel.startswith("scripts/") and info.get("has_main_func") and info.get("has_main_block"):
                continue
            findings.append(_finding(
                "zero_drop_test_discovery",
                "S11_zero_test_file",
                "error",
                "Test file defines zero discoverable test_* functions or TestCase methods",
                path=rel,
            ))
            continue

        if unittest_only and (bare or imports_pytest):
            reason_bits: list[str] = []
            if bare:
                reason_bits.append(f"{len(bare)} bare def test_* function(s)")
            if imports_pytest:
                reason_bits.append("imports pytest")
            findings.append(_finding(
                "zero_drop_test_discovery",
                "S11_runner_split_brain",
                "error",
                f"Runner split-brain: {', '.join(reason_bits)} under unittest-only runner ({', '.join(runner_files)})",
                path=rel,
                detail={"bare_test_count": len(bare), "imports_pytest": imports_pytest, "runners": runner_files},
            ))

    return findings


# --- Check 2: Repo-Wide Suppression Audit (S16) ----------------------------------------------


def check_suppression_audit(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []

    for path in _walk_files(root, SKIP_DIRS):
        rel = _rel(path, root)
        parts = set(path.relative_to(root).parts[:-1])

        # 2a. Hardcoded small file allowlists in # nosec test files.
        if path.suffix == ".py" and _is_test_filename(path.name):
            text = _read_text(path) or ""
            if "nosec" in text.lower():
                try:
                    tree = ast.parse(text, filename=str(path))
                except SyntaxError:
                    tree = None
                if tree is not None:
                    for node in ast.walk(tree):
                        if isinstance(node, ast.Assign):
                            target_names = [
                                t.id for t in node.targets if isinstance(t, ast.Name)
                            ]
                            if isinstance(node.value, (ast.List, ast.Tuple, ast.Set)):
                                str_elts = [
                                    e.value for e in node.value.elts
                                    if isinstance(e, ast.Constant) and isinstance(e.value, str)
                                ]
                                py_elts = [s for s in str_elts if s.endswith(".py")]
                                if len(py_elts) >= 2 and any(
                                    any(tok in name.lower() for tok in ("file", "allow", "target", "scan", "module", "script", "path"))
                                    for name in target_names
                                ):
                                    findings.append(_finding(
                                        "suppression_audit",
                                        "S16_hardcoded_nosec_allowlist",
                                        "error",
                                        f"Hardcoded {len(py_elts)}-file list ({', '.join(target_names)}) in nosec audit test; enumerate tracked source files dynamically",
                                        path=rel,
                                        line=node.lineno,
                                    ))

        # 2b. Unreviewed bare # nosec in production Python files.
        if path.suffix == ".py" and not _is_test_filename(path.name) and not (parts & NON_PROD_DIRS):
            if path.name == "projectstate_hygiene.py":
                continue
            text = _read_text(path) or ""
            for lineno, line in enumerate(text.splitlines(), start=1):
                match = NOSEC_RE.search(line)
                if not match:
                    continue
                tail = match.group(1).strip()
                has_rule = bool(NOSEC_RULE_RE.search(tail))
                # Expect rule ID + brief rationale (e.g. `# nosec B603 - fixed argv`)
                rationale = NOSEC_RULE_RE.sub("", tail).strip(" -:#,()")
                if not has_rule or len(rationale) < 4:
                    findings.append(_finding(
                        "suppression_audit",
                        "S16_unreviewed_nosec",
                        "warning",
                        "Bare or unjustified '# nosec' suppression; cite Bandit rule (e.g. B603) and reason",
                        path=rel,
                        line=lineno,
                    ))

    # 2c. CI continue-on-error: true masking exit 2 in .github/workflows/
    workflows_dir = root / ".github" / "workflows"
    if workflows_dir.is_dir() and not workflows_dir.is_symlink():
        for wf in sorted(workflows_dir.glob("*.y*ml")):
            text = _read_text(wf)
            if not text:
                continue
            lines = text.splitlines()
            for idx, line in enumerate(lines, start=1):
                if re.match(r"^\s*continue-on-error\s*:\s*true\b", line, re.IGNORECASE):
                    window = "\n".join(lines[max(0, idx - 8) : min(len(lines), idx + 12)])
                    if re.search(r"projectstate_gate|outcome[-_ ]?gate|exit\s+2|INVALID PROJECTSTATE", window, re.IGNORECASE):
                        findings.append(_finding(
                            "suppression_audit",
                            "S16_ci_continue_on_error_masks_exit2",
                            "error",
                            "Workflow uses 'continue-on-error: true' around outcome gate, masking exit 2 corruption",
                            path=_rel(wf, root),
                            line=idx,
                        ))

    return findings


# --- Check 3: Explicit Linter Config ---------------------------------------------------------


def check_explicit_linter_config(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    ruff_callers: list[str] = []

    candidates: list[Path] = []
    scripts_dir = root / "scripts"
    if scripts_dir.is_dir():
        for pattern in ("verify*.py", "check*.py", "lint*.py", "*.sh"):
            candidates.extend(sorted(scripts_dir.glob(pattern)))
    for extra in (root / "Makefile", root / "justfile"):
        if extra.is_file():
            candidates.append(extra)
    workflows = root / ".github" / "workflows"
    if workflows.is_dir():
        candidates.extend(sorted(workflows.glob("*.y*ml")))

    for path in candidates:
        if path.name == "projectstate_hygiene.py":
            continue
        text = _read_text(path) or ""
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if RUFF_CMD_RE.search(stripped) and re.search(r"\b(check|format|ruff)\b", stripped):
                # Avoid docstrings/prose mentions without command syntax
                if any(tok in stripped for tok in ("ruff check", "ruff format", '"ruff"', "'ruff'", "-m ruff", "ruff --")):
                    ruff_callers.append(_rel(path, root))
                    break

    if not ruff_callers:
        return findings

    has_config = False
    for cfg in (root / "ruff.toml", root / ".ruff.toml"):
        if cfg.is_file() and not cfg.is_symlink():
            has_config = True
            break
    if not has_config:
        py_text = _read_text(root / "pyproject.toml") or ""
        if re.search(r"^\s*\[tool\.ruff\.lint\]", py_text, re.MULTILINE):
            has_config = True

    if not has_config:
        findings.append(_finding(
            "explicit_linter_config",
            "missing_ruff_lint_config",
            "error",
            f"Ruff is invoked by {', '.join(ruff_callers)} without [tool.ruff.lint] in pyproject.toml or ruff.toml",
            path="pyproject.toml",
            detail={"callers": ruff_callers},
        ))

    return findings


# --- Check 4: Evidence Binary Bloat (S15) ----------------------------------------------------


def check_evidence_binary_bloat(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    evidence_dir = root / "evidence"
    if not evidence_dir.is_dir() or evidence_dir.is_symlink():
        return findings

    candidates: list[Path] = []
    if (root / ".git").exists():
        rc, out = _run_git(root, "ls-files", "-z", "--", "evidence")
        if rc == 0:
            for item in out.split("\0"):
                if item:
                    candidates.append(root / item)
        else:
            candidates = _walk_files(evidence_dir, SKIP_DIRS)
    else:
        candidates = _walk_files(evidence_dir, SKIP_DIRS)

    for path in candidates:
        if path.suffix.lower() not in EVIDENCE_BINARY_EXTS:
            continue
        try:
            if path.is_symlink() or not path.is_file():
                continue
            size = path.stat().st_size
        except OSError:
            continue
        if size > EVIDENCE_MAX_BYTES:
            findings.append(_finding(
                "evidence_binary_bloat",
                "S15_evidence_binary_bloat",
                "error",
                f"Tracked evidence binary exceeds {EVIDENCE_MAX_BYTES // 1024} KB ({size // 1024} KB)",
                path=_rel(path, root),
                detail={"bytes": size, "limit_bytes": EVIDENCE_MAX_BYTES},
            ))

    return findings


# --- Check 5: Synthetic-Test Bleed & Workstation Paths (S13) ---------------------------------


def check_synthetic_test_bleed(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for path in _walk_files(root, NON_PROD_DIRS):
        if path.suffix.lower() not in PROD_SOURCE_EXTS:
            continue
        if _is_test_filename(path.name) or path.name == "projectstate_hygiene.py":
            continue
        text = _read_text(path)
        if not text:
            continue
        rel = _rel(path, root)
        for lineno, line in enumerate(text.splitlines(), start=1):
            dom = SYNTHETIC_DOMAIN_RE.search(line)
            if dom:
                findings.append(_finding(
                    "synthetic_test_bleed",
                    "S13_synthetic_domain",
                    "error",
                    f"Synthetic .test domain '{dom.group(0)}' in production file",
                    path=rel,
                    line=lineno,
                ))
            if SYNTHETIC_MARKER in line.lower():
                findings.append(_finding(
                    "synthetic_test_bleed",
                    "S13_synthetic_learners",
                    "error",
                    f"Synthetic marker '{SYNTHETIC_MARKER}' in production file",
                    path=rel,
                    line=lineno,
                ))
            for home_match in WORKSTATION_HOME_RE.finditer(line):
                user = home_match.group(1)
                if user.lower() in GENERIC_HOME_USERS:
                    continue
                findings.append(_finding(
                    "synthetic_test_bleed",
                    "S13_workstation_home_path",
                    "error",
                    f"Hardcoded workstation path '/home/{user}' in production file",
                    path=rel,
                    line=lineno,
                ))
                break

    return findings


# --- Check 6: Duplicate i18n Key Shadowing (S14) ---------------------------------------------


def _check_php_i18n(path: Path, rel: str, text: str) -> list[dict[str, Any]]:
    cleaned = PHP_BLOCK_COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)
    seen: dict[str, int] = {}
    findings: list[dict[str, Any]] = []
    for lineno, raw_line in enumerate(cleaned.splitlines(), start=1):
        line = re.sub(r"//.*$", "", raw_line)
        for match in PHP_STRING_KEY_RE.finditer(line):
            key = match.group(2)
            if key in seen:
                findings.append(_finding(
                    "duplicate_i18n_keys",
                    "S14_duplicate_i18n_key",
                    "error",
                    f"Duplicate PHP lang key '{key}' (first defined at line {seen[key]})",
                    path=rel,
                    line=lineno,
                    detail={"key": key, "first_line": seen[key]},
                ))
            else:
                seen[key] = lineno
    return findings


def _check_json_i18n(rel: str, text: str) -> list[dict[str, Any]]:
    duplicates: list[str] = []

    def _hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        obj: dict[str, Any] = {}
        for k, v in pairs:
            if k in obj:
                duplicates.append(k)
            obj[k] = v
        return obj

    try:
        json.loads(text, object_pairs_hook=_hook)
    except json.JSONDecodeError:
        return []
    return [
        _finding(
            "duplicate_i18n_keys",
            "S14_duplicate_i18n_key",
            "error",
            f"Duplicate JSON i18n key '{key}'",
            path=rel,
            detail={"key": key},
        )
        for key in duplicates
    ]


def _check_yaml_i18n(rel: str, text: str) -> list[dict[str, Any]]:
    """Lightweight stdlib duplicate-key check for YAML lang files."""
    findings: list[dict[str, Any]] = []
    # Stack of (indent, seen_keys_dict)
    stack: list[tuple[int, dict[str, int]]] = []
    in_block_scalar_indent: int | None = None

    for lineno, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if in_block_scalar_indent is not None:
            if indent > in_block_scalar_indent:
                continue
            in_block_scalar_indent = None
        if stripped.startswith("- ") or stripped == "-":
            while stack and stack[-1][0] >= indent:
                stack.pop()
            continue
        key_match = re.match(r'^([A-Za-z0-9_.-]+|"[^"]+"|\'[^\']+\')\s*:(.*)$', stripped)
        if not key_match:
            continue
        key = key_match.group(1).strip("'\"")
        rest = key_match.group(2).strip()
        while stack and stack[-1][0] > indent:
            stack.pop()
        if not stack or stack[-1][0] < indent:
            stack.append((indent, {}))
        seen = stack[-1][1]
        if key in seen:
            findings.append(_finding(
                "duplicate_i18n_keys",
                "S14_duplicate_i18n_key",
                "error",
                f"Duplicate YAML i18n key '{key}' (first defined at line {seen[key]})",
                path=rel,
                line=lineno,
                detail={"key": key, "first_line": seen[key]},
            ))
        else:
            seen[key] = lineno
        if rest in ("|", "|-", "|+", ">", ">-", ">+"):
            in_block_scalar_indent = indent
    return findings


def check_duplicate_i18n_keys(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for path in _walk_files(root, SKIP_DIRS):
        rel = _rel(path, root)
        parts_lower = {p.lower() for p in path.relative_to(root).parts[:-1]}
        in_i18n_dir = bool(parts_lower & I18N_DIR_NAMES)
        suffix = path.suffix.lower()

        if suffix == ".php":
            text = _read_text(path)
            if text and (in_i18n_dir or "$string[" in text):
                findings.extend(_check_php_i18n(path, rel, text))
        elif suffix == ".json" and in_i18n_dir:
            text = _read_text(path)
            if text:
                findings.extend(_check_json_i18n(rel, text))
        elif suffix in (".yaml", ".yml") and in_i18n_dir:
            text = _read_text(path)
            if text:
                findings.extend(_check_yaml_i18n(rel, text))
    return findings


# --- Check 7: Worktree, Branch & Root Debris TTL (IDEA-66) -----------------------------------


def _find_nested_git_dirs(root: Path) -> list[str]:
    nested: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        current = Path(dirpath)
        rel_dir = current.relative_to(root)
        depth = len(rel_dir.parts)
        if depth > 0:
            if ".git" in dirnames or ".git" in filenames:
                nested.append((rel_dir / ".git").as_posix())
                dirnames[:] = [d for d in dirnames if d != ".git"]
        if depth >= 5:
            dirnames[:] = []
            continue
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in SKIP_DIRS and not (current / d).is_symlink()
        )
    return sorted(nested)


def _find_root_debris(root: Path) -> list[str]:
    debris: list[str] = []
    try:
        entries = sorted(root.iterdir(), key=lambda p: p.name)
    except OSError:
        return debris
    for entry in entries:
        if entry.is_symlink() or not entry.is_file():
            continue
        name = entry.name
        if ".gateout." in name or name.endswith(".err"):
            debris.append(name)
            continue
        if name.endswith((".log", ".out", ".tmp")):
            try:
                if entry.stat().st_size == 0:
                    debris.append(name)
            except OSError:
                pass
    return debris


def check_worktree_branch_debris(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    now = time.time()

    if (root / ".git").exists():
        rc, wt_out = _run_git(root, "worktree", "list", "--porcelain")
        if rc == 0:
            worktrees: list[Path] = []
            for line in wt_out.splitlines():
                if line.startswith("worktree "):
                    worktrees.append(Path(line[len("worktree "):].strip()))
            if len(worktrees) > MAX_WORKTREES:
                findings.append(_finding(
                    "worktree_branch_debris",
                    "IDEA66_excess_worktrees",
                    "warning",
                    f"Repository has {len(worktrees)} git worktrees (limit {MAX_WORKTREES})",
                    detail={"worktree_count": len(worktrees), "limit": MAX_WORKTREES},
                ))
            primary = root.resolve()
            stale_cutoff = now - (STALE_WORKTREE_DAYS * 86400)
            for wt in worktrees:
                try:
                    resolved = wt.resolve()
                except OSError:
                    continue
                if resolved == primary or not wt.exists():
                    continue
                timestamps: list[float] = []
                try:
                    timestamps.append(wt.stat().st_mtime)
                except OSError:
                    pass
                rc_log, ct = _run_git(wt, "log", "-1", "--format=%ct")
                if rc_log == 0 and ct.strip().isdigit():
                    timestamps.append(float(ct.strip()))
                if timestamps and max(timestamps) < stale_cutoff:
                    age_days = int((now - max(timestamps)) // 86400)
                    findings.append(_finding(
                        "worktree_branch_debris",
                        "IDEA66_stale_worktree",
                        "warning",
                        f"Linked worktree '{wt.name}' is stale ({age_days} days old, limit {STALE_WORKTREE_DAYS}d)",
                        path=str(wt),
                        detail={"age_days": age_days, "limit_days": STALE_WORKTREE_DAYS},
                    ))

        rc_up, up_out = _run_git(root, "rev-list", "--count", "@{u}..HEAD")
        if rc_up == 0 and up_out.strip().isdigit():
            ahead = int(up_out.strip())
            if ahead > MAX_UNPUSHED_COMMITS:
                findings.append(_finding(
                    "worktree_branch_debris",
                    "IDEA66_unpushed_commits",
                    "warning",
                    f"Current branch is {ahead} unpushed commits ahead of upstream (limit {MAX_UNPUSHED_COMMITS})",
                    detail={"ahead": ahead, "limit": MAX_UNPUSHED_COMMITS},
                ))

    for nested_git in _find_nested_git_dirs(root):
        findings.append(_finding(
            "worktree_branch_debris",
            "IDEA66_nested_git_dir",
            "error",
            f"Nested .git directory found inside repository: {nested_git}",
            path=nested_git,
        ))

    for name in _find_root_debris(root):
        findings.append(_finding(
            "worktree_branch_debris",
            "IDEA66_root_temp_debris",
            "warning",
            f"Stray root temp/scratch file: {name}",
            path=name,
        ))

    return findings


# --- Check 8: Instruction-Context Bloat (IDEA-68) --------------------------------------------


def check_instruction_context_bloat(root: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []

    agents = root / "AGENTS.md"
    if agents.is_file() and not agents.is_symlink():
        try:
            raw = agents.read_bytes()
        except OSError:
            raw = b""
        lines = raw.count(b"\n") + (1 if raw and not raw.endswith(b"\n") else 0)
        size = len(raw)
        if lines > MAX_AGENTS_LINES or size > MAX_AGENTS_BYTES:
            findings.append(_finding(
                "instruction_context_bloat",
                "IDEA68_agents_bloat",
                "warning",
                f"AGENTS.md is bloated ({lines} lines, {size} bytes; limits {MAX_AGENTS_LINES} lines / {MAX_AGENTS_BYTES} bytes)",
                path="AGENTS.md",
                detail={"lines": lines, "bytes": size, "max_lines": MAX_AGENTS_LINES, "max_bytes": MAX_AGENTS_BYTES},
            ))

    project = root / "PROJECT.md"
    if project.is_file() and not project.is_symlink():
        try:
            size = project.stat().st_size
        except OSError:
            size = 0
        if size > MAX_PROJECT_BYTES:
            findings.append(_finding(
                "instruction_context_bloat",
                "IDEA68_project_bloat",
                "warning",
                f"PROJECT.md is bloated ({size} bytes; limit {MAX_PROJECT_BYTES} bytes)",
                path="PROJECT.md",
                detail={"bytes": size, "max_bytes": MAX_PROJECT_BYTES},
            ))

    return findings


# --- Main Scanner Orchestrator ---------------------------------------------------------------


def scan_repo(repo: Path) -> dict[str, Any]:
    root = repo.resolve()
    checks = {
        "zero_drop_test_discovery": check_zero_drop_test_discovery(root),
        "suppression_audit": check_suppression_audit(root),
        "explicit_linter_config": check_explicit_linter_config(root),
        "evidence_binary_bloat": check_evidence_binary_bloat(root),
        "synthetic_test_bleed": check_synthetic_test_bleed(root),
        "duplicate_i18n_keys": check_duplicate_i18n_keys(root),
        "worktree_branch_debris": check_worktree_branch_debris(root),
        "instruction_context_bloat": check_instruction_context_bloat(root),
    }
    findings = [item for items in checks.values() for item in items]
    errors = sum(1 for f in findings if f["severity"] == "error")
    warnings = sum(1 for f in findings if f["severity"] == "warning")
    return {
        "repo": str(root),
        "name": root.name,
        "ok": errors == 0,
        "counts": {
            "total": len(findings),
            "errors": errors,
            "warnings": warnings,
        },
        "checks": {name: len(items) for name, items in checks.items()},
        "findings": findings,
    }


def _print_text(report: dict[str, Any]) -> None:
    counts = report["counts"]
    status = "PASS" if report["ok"] else "FAIL"
    print(f"projectstate-hygiene [{status}] {report['name']} ({report['repo']})")
    print(f"  errors={counts['errors']} warnings={counts['warnings']} total={counts['total']}")
    for item in report["findings"]:
        loc = item.get("path", "")
        if item.get("line"):
            loc = f"{loc}:{item['line']}"
        prefix = f"[{item['severity'].upper()} {item['code']}]"
        if loc:
            print(f"  {prefix} {loc}: {item['message']}")
        else:
            print(f"  {prefix} {item['message']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only anti-sabotage and hygiene scanner for ProjectState repositories"
    )
    parser.add_argument("--repo", default=".", help="Path to the repository to scan (default: .)")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON report")
    parser.add_argument("--strict", action="store_true", help="Exit 1 on warnings as well as errors")
    args = parser.parse_args(argv)

    repo = Path(args.repo).expanduser()
    if not repo.is_dir():
        print(f"projectstate-hygiene: not a directory: {repo}", file=sys.stderr)
        return 2

    report = scan_repo(repo)
    if args.as_json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        _print_text(report)

    if report["counts"]["errors"] > 0:
        return 1
    if args.strict and report["counts"]["warnings"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
