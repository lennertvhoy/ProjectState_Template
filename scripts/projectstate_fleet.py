#!/usr/bin/env python3
"""Read-only fleet doctor: one report over every ProjectState repository under a root folder.

For each repository below ``--root`` it shows which template release the repository runs, whether its
vendored gate and managed ``AGENTS.md`` block match ``releases/index.json``, whether the opt-in host
hooks (the vendored ``scripts/projectstate_hooks.py`` with its Claude Code hook entries, and the
optional ``.opencode`` plugin) are current, how large its startup context is, what the template gate
says about its recorded state, and which decisions wait for the owner.

The doctor never writes inside a repository and never runs instance code. It reads files without
following symlinks, runs a small set of read-only ``git`` commands (no network), and uses only this
checkout's gate module to parse and validate. Its only output files are ``fleet.md`` and ``fleet.json``
in ``--out``, which must lie outside ``--root``; ``--stdout`` writes nothing at all.

For each current slice it also reads, never writes, a journey receipt from ``--journeys`` (default
``~/.local/state/projectstate/journeys``): the file ``<repository directory name>/<slice id>.json`` that
``projectstate_verify.py --receipt`` writes when someone who is not the repository's writer runs the
recorded journey. The ``proof`` of a slice is ``record-only`` without a receipt (not a fault: the repository's
own record is then the only proof), ``receipt-passed`` or ``receipt-failed`` for a receipt that matches the
repository, slice and recorded command, ``receipt-stale`` when the recorded command changed after the run, and
``receipt-invalid`` for anything else. A receipt is untrusted input: it is never followed through a symlink, and
it is evidence that a tool observed a run, not protection against someone who forges the file.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterator, NamedTuple


SCRIPT_DIR = Path(__file__).resolve().parent


def _load_siblings() -> tuple[Any, Any]:
    """Import the gate and release helpers next to this script without leaving bytecode behind."""
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True  # a __pycache__ beside the siblings could sit inside a repository
    try:
        import projectstate_gate
        import projectstate_release
    finally:
        sys.dont_write_bytecode = previous
    return projectstate_gate, projectstate_release


gate_mod, release_mod = _load_siblings()

FORMAT = "projectstate-fleet/1"
DEFAULT_OUT = "~/.local/state/projectstate"
DEFAULT_JOURNEYS = "~/.local/state/projectstate/journeys"
RECEIPT_FORMAT = "projectstate-journey-receipt/1"
RECEIPT_MAX_BYTES = 64 * 1024
GIT_TIMEOUT_SECONDS = 30
MAX_READ_BYTES = 16 * 1024 * 1024
HISTORY_LIMIT = 50
EXPIRY_WINDOW_DAYS = 14
STATE_BYTES_FLAG = 16384
PROJECT_BYTES_FLAG = 6144
LOCAL_LINES_FLAG = 150
UNMANAGED_LINES_FLAG = 200
WORKTREE_COUNT_FLAG = 3
HYGIENE_SKIP_DIRS = frozenset({
    ".git", ".worktrees", ".projectstate-clones", ".venv", "venv",
    "node_modules", "__pycache__", "vendor", "dist", "build",
})
OBJECTIVE_CHARS = 120
NEXT_ACTION_CHARS = 160
DETAIL_CHARS = 160
BY_CHARS = 80
RAN_IN_CHARS = 40
AWAITING_STATUSES = {"validated", "ready_for_human"}
KINDS = ("v6", "v6-invalid", "v5", "other")
GATE_STATES = ("current", "draft", "behind", "unknown", "missing", "symlink", "unreadable")
# The journey-recording tool the managed contract names from 6.5.0 on; same states as the gate.
VERIFY_TOOL = "scripts/projectstate_verify.py"
VERIFY_BROKEN_STATES = ("unknown", "missing", "symlink", "unreadable")
# The line that tool writes under ## Primary journey when it ran the command itself.
RUN_VALUE = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z) by scripts/projectstate_verify\.py\b")
EVIDENCE_LIMIT = 5000  # evidence folders read per repository when looking for open decisions
CONTRACT_STATES = ("current", "draft", "behind", "edited", "unmanaged", "malformed", "missing", "unreadable")
VERDICTS = ("validated", "not validated", "invalid")
# The opt-in host hooks: a v6 instance without them is fine (absent), drift on them is reported.
HOOKS_TOOL = Path("scripts") / "projectstate_hooks.py"
CLAUDE_SETTINGS = Path(".claude") / "settings.json"
OPENCODE_PLUGIN = Path(".opencode") / "plugins" / "projectstate.js"
OPENCODE_PLUGIN_LEGACY = Path(".opencode") / "plugin" / "projectstate.js"
HOOKS_MARK = "projectstate_hooks.py"
OWNER_LOG_V1_MARK = "projectstate_owner_log.py"
HOOK_EVENTS = ("SessionStart", "UserPromptSubmit", "Stop")
HOOK_STATES = ("current", "current (no stop)", "behind", "edited", "draft", "v1", "partial", "absent", "unreadable")
OPENCODE_STATES = ("current", "behind", "edited", "draft", "absent", "unreadable")
HOOKS_REVIEW_STATES = ("behind", "edited", "v1", "partial")
PROOF_STATES = ("receipt-passed", "receipt-failed", "receipt-stale", "receipt-invalid", "record-only")

SLICE_ID = re.compile(r"[a-z0-9][a-z0-9-]*")
RECEIPT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")  # the names projectstate_verify.py accepts for a receipt
FULL_HASH = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
SHA256_HEX = re.compile(r"[0-9a-f]{64}")
DATE_TEXT = re.compile(r"\d{4}-\d{2}-\d{2}")
COMMIT_TIME = re.compile(r"(\d{4}-\d{2}-\d{2})T\d{2}:\d{2}:\d{2}(Z|[+-]\d{2}:\d{2})")
FENCE = re.compile(r"^[ \t]{0,3}(```|~~~)")
ATX_HEADING = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$")
CLOSING_HASHES = re.compile(r"[ \t]+#+[ \t]*$")
NOTICE_MARKER = re.compile(r"<!--\s*projectstate-[A-Za-z0-9][A-Za-z0-9._-]*:start\s*-->")
NOTICE_PREFIXES = ("required first action", "latest required refresh")
NOTICE_MENTION = "projectstate"
DIRECTIVES_HEADING = re.compile(r"^##[ \t]+Owner directives[ \t]*$", re.IGNORECASE)
DIRECTIVE_LINE = re.compile(r"^-[ \t]+(\d{4}-\d{2}-\d{2})\b(.*)$")
DIRECTIVE_UNTIL = re.compile(r"\buntil[ \t]+(\d{4}-\d{2}-\d{2})\b", re.IGNORECASE)
OWNER_DECISION = re.compile(r"^##[ \t]+Owner decision[ \t]*$", re.IGNORECASE)
SECTION_HEADING = re.compile(r"^#{1,2}[ \t]+\S")
CONTROL_CHARS = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]")

# Variables that would redirect git at a different repository than the one being inspected.
GIT_REDIRECT_VARS = frozenset({
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX", "GIT_QUARANTINE_PATH",
})


class Context(NamedTuple):
    """Template facts shared by every repository scan."""

    template: Path
    index: dict[str, Any]
    schema: str
    current: str | None
    today: dt.date
    # When the index's latest entry is a draft: its release and the hashes of the template's own
    # gate and managed block, so a repository carrying the candidate reads "draft", not "edited".
    draft: dict[str, str] | None = None
    # Where journey receipts are read from; None reads none.
    journeys: Path | None = None


class Doc(NamedTuple):
    """A repository file read once, without following symlinks."""

    data: bytes | None
    problem: str | None

    @property
    def text(self) -> str:
        return (self.data or b"").decode("utf-8", errors="replace")

    @property
    def size(self) -> int | None:
        return None if self.data is None else len(self.data)

    @property
    def lines(self) -> int | None:
        if self.data is None:
            return None
        return self.data.count(b"\n") + (1 if self.data and not self.data.endswith(b"\n") else 0)


# --- small helpers ---------------------------------------------------------------------------


def clip(value: Any, limit: int) -> str:
    """One-line text of at most ``limit`` characters."""
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def text_value(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def parse_date(value: Any) -> dt.date | None:
    if not isinstance(value, str) or not DATE_TEXT.fullmatch(value.strip()):
        return None
    try:
        return dt.date.fromisoformat(value.strip())
    except ValueError:
        return None


def load_doc(root: Path, relative: str) -> Doc:
    """Read ``root/relative`` without following a symlink at any component."""
    current = root
    try:
        for part in relative.split("/"):
            current = current / part
            if current.is_symlink():
                return Doc(None, "symlink")
        if not current.exists():
            return Doc(None, "missing")
        if not current.is_file():
            return Doc(None, "not a regular file")
        size = current.stat().st_size
        if size > MAX_READ_BYTES:
            return Doc(None, f"too large ({size} bytes)")
        return Doc(current.read_bytes(), None)
    except OSError as exc:
        return Doc(None, f"unreadable: {exc.strerror or exc}")


def fence_mask(text: str) -> list[bool]:
    """True for every line of a Markdown text that a fence covers, the fence lines themselves included."""
    mask: list[bool] = []
    fence: str | None = None
    for line in release_mod.normalize_newlines(text).split("\n"):
        match = FENCE.match(line)
        if match is None:
            mask.append(fence is not None)
        elif fence is None:
            fence = match.group(1)
            mask.append(True)
        elif match.group(1) == fence:
            fence = None
            mask.append(True)
        else:
            mask.append(True)
    return mask


def outside_fences(text: str) -> Iterator[str]:
    """Yield the lines of a Markdown text that are not inside a fenced code block."""
    for line, inside in zip(release_mod.normalize_newlines(text).split("\n"), fence_mask(text)):
        if not inside:
            yield line


def parse_payload(text: str | None) -> dict[str, Any] | None:
    """Parse STATE.yaml text with the template gate; None when it is not usable."""
    if text is None:
        return None
    try:
        payload = gate_mod.parse_state(text)
    except Exception:  # a malformed instance or historical file must never stop the scan
        return None
    return payload if isinstance(payload, dict) else None


# --- git (read-only, no network) -------------------------------------------------------------


def git_environment(repo: Path) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in GIT_REDIRECT_VARS}
    env.update(
        GIT_OPTIONAL_LOCKS="0",
        GIT_TERMINAL_PROMPT="0",
        GIT_PAGER="cat",
        LC_ALL="C",
        # Never climb out of the child directory into an enclosing repository.
        GIT_CEILING_DIRECTORIES=str(repo.parent),
    )
    return env


def run_git(repo: Path, *args: str) -> tuple[int, bytes]:
    """Run one read-only git command; (-1, b'') when git is missing or the command times out."""
    command = ["git", "--no-pager", "-C", str(repo), "-c", "core.fsmonitor=false", *args]
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            env=git_environment(repo),
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return -1, b""
    return done.returncode, done.stdout


def git_out(repo: Path, *args: str) -> str | None:
    code, out = run_git(repo, *args)
    return out.decode("utf-8", errors="replace") if code == 0 else None


def git_line(repo: Path, *args: str) -> str | None:
    out = git_out(repo, *args)
    return out.strip() if out is not None else None


def git_count(repo: Path, *args: str) -> int | None:
    value = git_line(repo, *args)
    return int(value) if value is not None and value.isdigit() else None


def git_blob(repo: Path, spec: str) -> str | None:
    """Content of ``<rev>:<path>``; cat-file never applies filters or textconv."""
    code, out = run_git(repo, "cat-file", "blob", spec)
    if code != 0:
        return None
    try:
        return out.decode("utf-8")
    except UnicodeDecodeError:
        return None


def count_status(porcelain: str) -> tuple[int, int, int]:
    """Staged, unstaged and untracked entry counts from ``git status --porcelain=v1`` output."""
    staged = unstaged = untracked = 0
    for line in porcelain.splitlines():
        if len(line) < 3 or line.startswith("!!"):
            continue
        if line.startswith("??"):
            untracked += 1
            continue
        staged += line[0] != " "
        unstaged += line[1] != " "
    return staged, unstaged, untracked


def git_facts(path: Path) -> dict[str, Any] | None:
    """Branch, HEAD, last commit date, upstream and working-tree counts; None without a .git entry."""
    if not os.path.lexists(path / ".git"):
        return None
    facts: dict[str, Any] = {
        "branch": None, "head": None, "last_commit": None, "upstream": None,
        "staged": None, "unstaged": None, "untracked": None, "error": None,
    }
    code, out = run_git(path, "symbolic-ref", "--short", "-q", "HEAD")
    if code == 0:
        facts["branch"] = out.decode("utf-8", errors="replace").strip()
    elif code == 1:
        facts["branch"] = "(detached)"
    else:
        facts["error"] = "not a usable git repository"
        return facts
    last = git_line(path, "log", "-1", "--abbrev=7", "--format=%h %cs")
    if last and " " in last:
        facts["head"], facts["last_commit"] = last.split(" ", 1)
    facts["upstream"] = git_line(path, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}") or None
    status = git_out(path, "status", "--porcelain=v1", "--untracked-files=normal")
    if status is None:
        facts["error"] = "git status failed or timed out"
    else:
        facts["staged"], facts["unstaged"], facts["untracked"] = count_status(status)
    return facts


def git_usable(facts: dict[str, Any] | None) -> bool:
    return facts is not None and facts["branch"] is not None


def hygiene_report(path: Path, git_info: dict[str, Any] | None) -> dict[str, Any]:
    """Read-only hygiene signals: worktree count (>3), nested .git dirs, and root scratch debris."""
    worktrees: int | None = None
    if git_usable(git_info):
        common_raw = git_line(path, "rev-parse", "--git-common-dir")
        if common_raw:
            common = Path(common_raw)
            if not common.is_absolute():
                common = (path / common).resolve()
            wt_dir = common / "worktrees"
            linked = 0
            if wt_dir.is_dir() and not wt_dir.is_symlink():
                with contextlib.suppress(OSError):
                    linked = sum(1 for item in wt_dir.iterdir() if item.is_dir() and not item.is_symlink())
            worktrees = 1 + linked

    nested_git: list[str] = []
    for dirpath, dirnames, filenames in os.walk(path, topdown=True, followlinks=False):
        current = Path(dirpath)
        rel_dir = current.relative_to(path)
        depth = len(rel_dir.parts)
        if depth > 0 and (".git" in dirnames or ".git" in filenames):
            nested_git.append((rel_dir / ".git").as_posix())
            dirnames[:] = [d for d in dirnames if d != ".git"]
        if depth >= 5:
            dirnames[:] = []
            continue
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in HYGIENE_SKIP_DIRS and not (current / d).is_symlink()
        )
    nested_git.sort()

    root_debris: list[str] = []
    with contextlib.suppress(OSError):
        for entry in sorted(path.iterdir(), key=lambda p: p.name):
            if entry.is_symlink() or not entry.is_file():
                continue
            name = entry.name
            if ".gateout." in name or name.endswith(".err"):
                root_debris.append(name)
                continue
            if name.endswith((".log", ".out", ".tmp")):
                with contextlib.suppress(OSError):
                    if entry.stat().st_size == 0:
                        root_debris.append(name)

    flags: list[str] = []
    if worktrees is not None and worktrees > WORKTREE_COUNT_FLAG:
        flags.append(f"{worktrees} git worktrees (above {WORKTREE_COUNT_FLAG})")
    if nested_git:
        flags.append(f"{len(nested_git)} nested .git dir(s): {', '.join(nested_git[:3])}")
    if root_debris:
        flags.append(f"{len(root_debris)} root debris file(s): {', '.join(root_debris[:3])}")

    return {
        "worktrees": worktrees,
        "worktree_warning": worktrees is not None and worktrees > WORKTREE_COUNT_FLAG,
        "nested_git_dirs": nested_git,
        "root_debris": root_debris,
        "flags": flags,
    }


def slice_history(repo: Path, slice_id: str | None, today: dt.date) -> dict[str, Any]:
    """Age of the current slice and STATE.yaml churn since the commit that introduced its id."""
    unknown: dict[str, Any] = {"first_commit": None, "age_days": None, "state_commits": None, "all_commits": None}
    if not slice_id or not SLICE_ID.fullmatch(slice_id):
        return unknown
    out = git_out(repo, "log", "--reverse", "--format=%cI", f"-S{slice_id}", "--no-textconv", "--no-ext-diff",
                  "--", "STATE.yaml")
    match = COMMIT_TIME.fullmatch(out.splitlines()[0].strip()) if out and out.strip() else None
    if not match:
        return unknown  # an uncommitted slice has no recorded age
    day, zone = match.groups()
    since = f"--since={day}T00:00:00{zone}"
    return {
        "first_commit": day,
        "age_days": max(0, (today - dt.date.fromisoformat(day)).days),
        "state_commits": git_count(repo, "rev-list", "--count", since, "HEAD", "--", "STATE.yaml"),
        "all_commits": git_count(repo, "rev-list", "--count", since, "HEAD"),
    }


def slice_fields(payload: dict[str, Any] | None) -> tuple[str | None, str | None, str | None]:
    current = mapping(mapping(payload).get("current_slice"))
    human = mapping(mapping(payload).get("validation")).get("human_acceptance")
    return text_value(current.get("id")), text_value(current.get("status")), text_value(human)


def summary_text(repo: Path, slice_id: str) -> str | None:
    """evidence/<id>/summary.md from the working tree, else from HEAD; None when the id or the file is unusable."""
    if not SLICE_ID.fullmatch(slice_id):
        return None
    relative = f"evidence/{slice_id}/summary.md"
    doc = load_doc(repo, relative)
    return doc.text if doc.data is not None else git_blob(repo, f"HEAD:{relative}")


def has_owner_decision(repo: Path, slice_id: str) -> bool:
    """Whether evidence/<id>/summary.md (working tree, else HEAD) has an '## Owner decision' heading."""
    text = summary_text(repo, slice_id)
    return text is not None and any(OWNER_DECISION.match(line) for line in outside_fences(text))


def run_in_summary(text: str | None) -> str | None:
    """UTC time of the passed journey run recorded in a slice summary, by the gate's own rule, else None.

    The same reading as the gate's ``journey_run``: the line the journey tool writes, inside ``## Primary journey``,
    beside ``Result: passed`` and ``Exit code: 0``. A line under another heading is not the journey's record. A
    record only, like everything the gate reads: a typed line in the tool's format reads as a run."""
    if text is None:
        return None
    problems: list[str] = []
    primary = gate_mod._markdown_sections(text, "evidence summary", problems).get("primary journey", "")
    if problems:  # duplicate sections: the gate calls such a summary invalid, so it proves nothing here either
        return None
    if (gate_mod._summary_value(primary, "Result") or "").lower() != "passed":
        return None
    if gate_mod._summary_value(primary, "Exit code") != "0":
        return None
    match = RUN_VALUE.match(gate_mod._summary_value(primary, "Verified") or "")
    return match.group(1) if match else None


def run_recorded(repo: Path, slice_id: str | None) -> str | None:
    """``run_in_summary`` for evidence/<id>/summary.md (working tree, else HEAD)."""
    return run_in_summary(summary_text(repo, slice_id)) if slice_id else None


def open_earlier_slices(repo: Path, current_id: str | None) -> list[dict[str, Any]]:
    """Slices other than the current one whose journey a run recorded as passed and that carry no owner decision.

    Read from the evidence folders in the working tree, not from git history: a slice that was validated and
    followed by the next one within a single commit, or in a directory without git, is found all the same."""
    evidence = repo / "evidence"
    try:
        if evidence.is_symlink() or not evidence.is_dir():
            return []
        names = sorted(entry.name for entry in evidence.iterdir())
    except OSError:
        return []
    found: list[dict[str, Any]] = []
    if len(names) > EVIDENCE_LIMIT:  # said out loud, never cut silently: the caller lists it for review
        found.append({"slice": None, "run": None, "unread": len(names) - EVIDENCE_LIMIT})
    for name in names[:EVIDENCE_LIMIT]:
        if name == current_id or not SLICE_ID.fullmatch(name):
            continue
        doc = load_doc(repo, f"evidence/{name}/summary.md")
        if doc.data is None:
            continue
        run = run_in_summary(doc.text)
        # Decided by the same rule the gate and the decide command use (comments removed, headings matched): a
        # commented-out heading does not hide an open decision, and what decide would refuse is not listed.
        if run and "owner decision" not in gate_mod._markdown_sections(doc.text, "evidence summary", []):
            found.append({"slice": name, "run": run})
    return found


def silent_replacement(
    repo: Path, old: dict[str, Any] | None, new: dict[str, Any] | None, when: str | None, commit: str | None,
    cache: dict[str, bool],
) -> dict[str, Any] | None:
    """A record when ``old`` was validated, awaiting the owner, and replaced by another slice without a decision."""
    old_id, old_status, old_human = slice_fields(old)
    new_id, _, _ = slice_fields(new)
    if not old_id or not new_id or old_id == new_id:
        return None
    if old_status not in AWAITING_STATUSES or old_human != "pending":
        return None
    if old_id not in cache:
        cache[old_id] = has_owner_decision(repo, old_id)
    if cache[old_id]:
        return None
    return {"from": old_id, "to": new_id, "date": when, "commit": commit, "uncommitted": commit is None,
            "run": run_recorded(repo, old_id)}


def silent_replacements(repo: Path, working: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Slice replacements without an owner decision: the newest commits that changed the id, then the worktree."""
    found: list[dict[str, Any]] = []
    cache: dict[str, bool] = {}
    log = git_out(repo, "log", "--format=%H %cs", "-G^  id:", "-n", str(HISTORY_LIMIT), "--no-textconv",
                  "--no-ext-diff", "--", "STATE.yaml")
    for line in (log or "").splitlines():
        sha, _, day = line.partition(" ")
        if not sha:
            continue
        old = parse_payload(git_blob(repo, f"{sha}^:STATE.yaml"))
        new = parse_payload(git_blob(repo, f"{sha}:STATE.yaml"))
        record = silent_replacement(repo, old, new, day or None, sha[:7], cache)
        if record:
            found.append(record)
    record = silent_replacement(repo, parse_payload(git_blob(repo, "HEAD:STATE.yaml")), working, None, None, cache)
    if record:
        found.append(record)
    return found


def update_branch(repo: Path, release: str | None) -> dict[str, Any] | None:
    """A local projectstate/release-<current> branch whose commits are not yet in HEAD."""
    if not release:
        return None
    branch = f"projectstate/release-{release}"
    tip = git_line(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
    if not tip:
        return None
    merged, _ = run_git(repo, "merge-base", "--is-ancestor", tip, "HEAD")
    if merged != 1:
        return None  # 0: already merged; anything else: HEAD unreadable
    ahead, _ = run_git(repo, "merge-base", "--is-ancestor", "HEAD", tip)
    common = git_line(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return {"branch": branch, "commit": tip[:7], "fast_forward": ahead == 0, "git_common_dir": common}


# --- per-repository analysis -----------------------------------------------------------------


def classify(path: Path, schema: str) -> tuple[str, dict[str, Any] | None, str | None]:
    """Kind of a child directory, its parsed STATE.yaml for v6, and a short problem text."""
    if os.path.lexists(path / "STATE.yaml"):
        doc = load_doc(path, "STATE.yaml")
        if doc.data is None:
            return "v6-invalid", None, f"STATE.yaml: {doc.problem}"
        try:
            payload = gate_mod.parse_state(doc.data.decode("utf-8"))
        except Exception as exc:  # any parser failure marks the file unusable, never the scan
            return "v6-invalid", None, f"STATE.yaml: {clip(exc, DETAIL_CHARS)}"
        if not isinstance(payload, dict) or payload.get("version") != schema:
            return "v6-invalid", None, f"STATE.yaml version is not {schema}"
        return "v6", payload, None
    if os.path.lexists(path / "PROJECT_STATE.yaml"):
        return "v5", None, None
    return "other", None, None


def draft_candidate(template: Path, index: dict[str, Any]) -> dict[str, str] | None:
    """The template's own gate, block and hooks-asset hashes when the latest index entry is still a draft."""
    entries = [entry for entry in index.get("releases", []) if isinstance(entry, dict)]
    latest = entries[-1] if entries else None
    if latest is None or latest.get("status") != "draft":
        return None
    try:
        candidate = {
            "release": str(latest["release"]),
            "gate_sha256": release_mod.sha256_file(template / release_mod.GATE_PATH),
            "contract_sha256": release_mod.contract_sha256(release_mod.managed_block_text(template)),
        }
        for field, path in release_mod.HOOKS_ASSET_FILES:
            with contextlib.suppress(OSError):
                candidate[field] = release_mod.sha256_file(template / path)
        return candidate
    except (OSError, UnicodeDecodeError, KeyError):
        return None


def hash_status(sha: str, field: str, ctx: Context, stale: str, unmatched: str) -> tuple[str, str | None]:
    """Compare a hash with the released hashes: current, ``stale`` (name the newest match) or ``unmatched``."""
    matches = release_mod.releases_matching(ctx.index, field, sha)
    if ctx.current is not None and ctx.current in matches:
        return "current", ctx.current
    if matches:
        return stale, matches[-1]
    if ctx.draft is not None and ctx.draft.get(field) == sha:
        return "draft", ctx.draft["release"]
    return unmatched, None


def gate_status(path: Path, ctx: Context) -> dict[str, Any]:
    doc = load_doc(path, "scripts/projectstate_gate.py")
    if doc.data is None:
        state = doc.problem if doc.problem in {"missing", "symlink"} else "unreadable"
        return {"status": state, "sha256": None, "release": None, "problem": doc.problem}
    sha = release_mod.sha256_bytes(doc.data)
    state, name = hash_status(sha, "gate_sha256", ctx, "behind", "unknown")
    return {"status": state, "sha256": sha, "release": name, "problem": None}


def verify_status(path: Path, ctx: Context) -> dict[str, Any]:
    """The vendored journey-recording tool, compared with the released hashes like the gate."""
    doc = load_doc(path, VERIFY_TOOL)
    if doc.data is None:
        state = doc.problem if doc.problem in {"missing", "symlink"} else "unreadable"
        return {"status": state, "sha256": None, "release": None, "problem": doc.problem}
    sha = release_mod.sha256_bytes(doc.data)
    state, name = hash_status(sha, "verify_sha256", ctx, "behind", "unknown")
    return {"status": state, "sha256": sha, "release": name, "problem": None}


def contract_status(agents: Doc, ctx: Context) -> tuple[dict[str, Any], bool]:
    """Status of the managed AGENTS.md block, and whether a well-formed block exists."""
    result: dict[str, Any] = {"status": "missing", "sha256": None, "release": None, "declared": None,
                              "names_verify": False}
    if agents.data is None:
        if agents.problem != "missing":
            result["status"] = "unreadable"
        return result, False
    block, problem = release_mod.extract_managed_block(agents.text)
    if problem:
        result["status"] = "malformed"
        return result, False
    if block is None:
        result["status"] = "unmanaged"
        return result, False
    sha = release_mod.contract_sha256(block.content)
    result["status"], result["release"] = hash_status(sha, "contract_sha256", ctx, "behind", "edited")
    result["sha256"], result["declared"] = sha, block.release
    # From 6.5.0 the block tells agents to record journeys with the vendored tool, and lets a slice whose
    # journey a run recorded be followed by the next one while the owner's decision is open.
    result["names_verify"] = VERIFY_TOOL in block.content
    return result, True


def claude_hook_events(settings: Doc) -> tuple[set[str], bool]:
    """(events with a projectstate_hooks.py command, v1 owner-log hooks present) from .claude/settings.json.

    Anything unreadable or unexpected counts as absent: the host hooks are opt-in and must never turn
    into a scan failure.
    """
    if settings.data is None:
        return set(), False
    try:
        payload = json.loads(settings.text)
    except ValueError:
        return set(), False
    hooks = payload.get("hooks") if isinstance(payload, dict) else None
    if not isinstance(hooks, dict):
        return set(), False
    events: set[str] = set()
    v1 = False
    for event, groups in hooks.items():
        if not isinstance(groups, list):
            continue
        for group in groups:
            inner = group.get("hooks") if isinstance(group, dict) else None
            for hook in inner if isinstance(inner, list) else []:
                command = str(hook.get("command", "")) if isinstance(hook, dict) else ""
                if event in HOOK_EVENTS and HOOKS_MARK in command:
                    events.add(str(event))
                v1 = v1 or OWNER_LOG_V1_MARK in command
    return events, v1


def hooks_status(path: Path, ctx: Context) -> dict[str, Any]:
    """Status of the host hooks: the vendored tool's hash plus the Claude Code hook entries.

    ``current`` needs the tool to match the latest released ``hooks_sha256`` and all three hook
    events; without the Stop hook the status reads ``current (no stop)``. A tool that matches an
    older release is ``behind``, one matching no release is ``edited``, a tool without hook entries
    or hook entries without the tool is ``partial``, only v1 owner-log hooks is ``v1``, and neither
    is ``absent`` (the asset is opt-in, so that is not a problem).
    """
    result: dict[str, Any] = {"status": "absent", "sha256": None, "release": None, "stop": None}
    tool = load_doc(path, HOOKS_TOOL.as_posix())
    events, v1 = claude_hook_events(load_doc(path, CLAUDE_SETTINGS.as_posix()))
    if tool.data is None:
        if tool.problem != "missing":
            result["status"] = "unreadable"
            return result
        if events:  # hook entries configured, but the tool they call is gone
            result["status"] = "partial"
            result["stop"] = "Stop" in events
        else:
            result["status"] = "v1" if v1 else "absent"
        return result
    result["sha256"] = release_mod.sha256_bytes(tool.data)
    if not events:
        result["status"] = "partial"  # the tool is vendored but no hook entry calls it
        return result
    result["stop"] = "Stop" in events
    state, name = hash_status(result["sha256"], "hooks_sha256", ctx, "behind", "edited")
    if state == "current" and not result["stop"]:
        state = "current (no stop)"
    result["status"], result["release"] = state, name
    return result


def opencode_status(path: Path, ctx: Context) -> dict[str, Any]:
    """Status of the optional opencode plugin copy (a copy in the singular legacy directory counts too)."""
    result: dict[str, Any] = {"status": "absent", "sha256": None, "release": None, "legacy": False}
    doc = load_doc(path, OPENCODE_PLUGIN.as_posix())
    if doc.problem == "missing":
        legacy = load_doc(path, OPENCODE_PLUGIN_LEGACY.as_posix())
        if legacy.problem != "missing":
            doc, result["legacy"] = legacy, True
    if doc.data is None:
        result["status"] = "absent" if doc.problem == "missing" else "unreadable"
        return result
    result["sha256"] = release_mod.sha256_bytes(doc.data)
    state, name = hash_status(result["sha256"], "opencode_plugin_sha256", ctx, "behind", "edited")
    result["status"], result["release"] = state, name
    return result


def hooks_install_command(template: Path, repo: Path, host_all: bool) -> str:
    script = shlex.quote(str(template / "scripts" / "projectstate_hooks.py"))
    return f"python3 {script} install --root {shlex.quote(str(repo))}" + (" --host all" if host_all else "")


def local_line_count(text: str) -> int:
    """Lines of AGENTS.md outside the leading frontmatter and the managed block."""
    lines = release_mod.normalize_newlines(text).split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if lines and lines[0].strip() == "---":
        for position in range(1, len(lines)):
            if lines[position].strip() == "---":
                lines = lines[position + 1:]
                break
    kept: list[str] = []
    inside = False
    for line in lines:
        if release_mod.START_MARKER.fullmatch(line):
            inside = True
        elif inside:
            inside = line != release_mod.END_LINE
        else:
            kept.append(line)
    return len(kept)


def size_report(agents: Doc, project: Doc, state: Doc, managed: bool) -> dict[str, Any]:
    sizes = {
        name: {"bytes": doc.size, "lines": doc.lines}
        for name, doc in (("agents", agents), ("project", project), ("state", state))
    }
    flags: list[str] = []
    if (state.size or 0) > STATE_BYTES_FLAG:
        flags.append(f"STATE.yaml is {state.size} bytes (limit {STATE_BYTES_FLAG})")
    if (project.size or 0) > PROJECT_BYTES_FLAG:
        flags.append(f"PROJECT.md is {project.size} bytes (limit {PROJECT_BYTES_FLAG})")
    local: int | None = None
    if agents.data is not None and managed:
        local = local_line_count(agents.text)
        if local > LOCAL_LINES_FLAG:
            flags.append(f"AGENTS.md has {local} local lines (limit {LOCAL_LINES_FLAG})")
    elif (agents.lines or 0) > UNMANAGED_LINES_FLAG:
        flags.append(f"AGENTS.md has {agents.lines} lines (limit {UNMANAGED_LINES_FLAG})")
    total = sum(doc.size or 0 for doc in (agents, project, state))
    return {**sizes, "startup_tokens": total // 4, "local_lines": local, "flags": flags}


def notice_headings(text: str) -> int:
    """How many sections of a text are headed like a ProjectState refresh notice.

    The rule is the update tool's (``projectstate_update.remove_refresh_sections``): a heading counts
    when it starts with a refresh prefix and its section (the heading through the line before the next
    heading of equal or higher rank) mentions ProjectState. A project's own "Required first action"
    checklist never does, and a heading inside a section that already counts is counted with it, as
    the one removal the update tool would report.
    """
    lines = release_mod.normalize_newlines(text).split("\n")
    mask = fence_mask(text)
    found: list[tuple[int, int, str]] = []
    for index, line in enumerate(lines):
        match = None if mask[index] else ATX_HEADING.match(line)
        if match is not None:
            found.append((index, len(match.group(1)), CLOSING_HASHES.sub("", match.group(2) or "").strip()))
    dropped = [False] * len(lines)
    count = 0
    for position, (index, level, title) in enumerate(found):
        if dropped[index] or not title.lower().startswith(NOTICE_PREFIXES):
            continue
        end = next((later for later, depth, _ in found[position + 1:] if depth <= level), len(lines))
        if not any(NOTICE_MENTION in line.lower() for line in lines[index:end]):
            continue
        for covered in range(index, end):
            dropped[covered] = True
        count += 1
    return count


def notice_report(agents: Doc) -> dict[str, int]:
    """Refresh notices: marker blocks plus sections headed like one, as the update tool would remove them."""
    blocks = sum(len(NOTICE_MARKER.findall(line)) for line in outside_fences(agents.text))
    headings = notice_headings(agents.text)
    return {"blocks": blocks, "headings": headings, "total": blocks + headings}


def directive_report(docs: dict[str, Doc], today: dt.date) -> dict[str, Any]:
    """Dated owner directives under '## Owner directives' and which of them have expired."""
    total = 0
    expired: list[dict[str, str]] = []
    for name, doc in docs.items():
        inside = False
        for line in outside_fences(doc.text):
            if SECTION_HEADING.match(line):
                inside = bool(DIRECTIVES_HEADING.match(line))
                continue
            match = DIRECTIVE_LINE.match(line) if inside else None
            until = DIRECTIVE_UNTIL.search(match.group(2)) if match else None
            limit = parse_date(until.group(1)) if until else None
            if limit is None:
                continue
            total += 1
            if limit < today:
                expired.append({"file": name, "until": limit.isoformat(), "text": clip(line, DETAIL_CHARS)})
    return {"total": total, "expired": len(expired), "expired_items": expired}


def verdict_report(path: Path) -> dict[str, Any]:
    """The template gate's verdict on the repository's recorded state (never the instance's own gate)."""
    try:
        result = gate_mod.validate(path)
        errors, blockers = list(result[0]), list(result[1])
    except Exception as exc:  # the gate must never stop the scan
        return {"verdict": "invalid", "detail": clip(f"gate failed: {exc!r}", DETAIL_CHARS)}
    if errors:
        return {"verdict": "invalid", "detail": clip(errors[0], DETAIL_CHARS)}
    if blockers:
        return {"verdict": "not validated", "detail": clip(blockers[0], DETAIL_CHARS)}
    return {"verdict": "validated", "detail": None}


def slice_report(payload: dict[str, Any], today: dt.date) -> dict[str, Any]:
    state = mapping(payload)
    current = mapping(state.get("current_slice"))
    journey = mapping(current.get("primary_journey"))
    slice_id, status, human = slice_fields(state)
    blockers = state.get("blockers") if isinstance(state.get("blockers"), list) else []
    first = next((clip(item, DETAIL_CHARS) for item in blockers if text_value(item)), None)
    due: list[dict[str, Any]] = []
    for item in state.get("risks") if isinstance(state.get("risks"), list) else []:
        risk = mapping(item)
        expires = parse_date(risk.get("expires"))
        if expires is None or risk.get("decision") != "accept_temporarily":
            continue
        days = (expires - today).days
        if days <= EXPIRY_WINDOW_DAYS:
            due.append({"id": text_value(risk.get("id")) or "?", "expires": expires.isoformat(), "days_left": days})
    objective = text_value(current.get("objective"))
    next_action = text_value(state.get("next_action"))
    return {
        "id": slice_id,
        "status": status,
        "journey": text_value(journey.get("status")),
        "human_acceptance": human,
        "objective": clip(objective, OBJECTIVE_CHARS) if objective else None,
        "next_action": clip(next_action, NEXT_ACTION_CHARS) if next_action else None,
        "first_blocker": first,
        "risks_due": due,
    }


def untrusted_text(value: Any, limit: int) -> str | None:
    """A receipt string made safe to show: control characters replaced, one line, clipped; None if not text."""
    if not isinstance(value, str) or not value.strip():
        return None
    return clip(CONTROL_CHARS.sub("?", value), limit)


def untrusted_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def read_receipt(journeys: Path, name: str, slice_id: str) -> tuple[bytes | None, str | None]:
    """Bytes of ``<journeys>/<name>/<slice_id>.json``; problem "missing" when there is none.

    No symlink is followed below ``journeys``: the folder and the file are checked with lstat and the
    file is opened with O_NOFOLLOW, then read up to the size limit.
    """
    folder = journeys / name
    target = folder / f"{slice_id}.json"
    try:
        info = os.lstat(folder)
        if stat.S_ISLNK(info.st_mode):
            return None, "the repository folder in the journeys directory is a symlink"
        if not stat.S_ISDIR(info.st_mode):
            return None, "the repository entry in the journeys directory is not a folder"
        info = os.lstat(target)
    except (FileNotFoundError, NotADirectoryError):
        return None, "missing"
    except OSError as exc:
        return None, f"unreadable: {exc.strerror or exc}"
    if stat.S_ISLNK(info.st_mode):
        return None, "the receipt is a symlink"
    if not stat.S_ISREG(info.st_mode):
        return None, "the receipt is not a regular file"
    if info.st_size > RECEIPT_MAX_BYTES:
        return None, "the receipt is larger than 64 KiB"
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        with os.fdopen(os.open(target, flags), "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                return None, "the receipt is not a regular file"
            data = handle.read(RECEIPT_MAX_BYTES + 1)
    except OSError as exc:  # also a symlink swapped in after the lstat (ELOOP)
        return None, f"unreadable: {exc.strerror or exc}"
    if len(data) > RECEIPT_MAX_BYTES:
        return None, "the receipt is larger than 64 KiB"
    return data, None


def receipt_problem(document: Any, path: Path, slice_id: str) -> str | None:
    """Why a parsed receipt does not belong to this repository and slice; None when it does."""
    if not isinstance(document, dict):
        return "the receipt is not a JSON object"
    if document.get("format") != RECEIPT_FORMAT:
        return f"the receipt format is not {RECEIPT_FORMAT}"
    if document.get("repository") != path.name:
        return "the receipt names another repository"
    if document.get("path") != str(path.resolve()):
        return "the receipt names another repository path"
    if document.get("slice") != slice_id:
        return "the receipt names another slice"
    if document.get("result") not in ("passed", "failed"):
        return "the receipt result is neither passed nor failed"
    if not isinstance(document.get("command_sha256"), str) or not SHA256_HEX.fullmatch(document["command_sha256"]):
        return "the receipt has no usable command_sha256"
    exit_code = untrusted_int(document.get("exit_code"))
    if exit_code is None:
        return "the receipt has no exit code"
    if (document["result"] == "passed") != (exit_code == 0 and document.get("timed_out") is not True):
        return "the receipt's result and exit code disagree"
    return None


def proof_report(path: Path, payload: dict[str, Any], slice_id: str, facts: dict[str, Any] | None,
                 ctx: Context) -> dict[str, Any]:
    """Whether the current slice's journey has an independent run behind it (a receipt outside the repository)."""
    proof: dict[str, Any] = {
        "status": "record-only", "detail": None, "date": None, "ran_in": None, "head": None,
        "commits_since": None, "uncommitted_paths": None, "exit_code": None, "by": None,
    }
    if ctx.journeys is None or not RECEIPT_NAME.fullmatch(path.name) or not RECEIPT_NAME.fullmatch(slice_id):
        return proof  # projectstate_verify.py cannot write a receipt under such a name
    data, problem = read_receipt(ctx.journeys, path.name, slice_id)
    if problem == "missing":
        return proof
    document: Any = None
    if data is not None:
        try:
            document = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            problem = "the receipt is not JSON"
        else:
            problem = receipt_problem(document, path, slice_id)
    if problem:
        proof.update(status="receipt-invalid", detail=clip(problem, DETAIL_CHARS))
        return proof
    started = document.get("started")
    head = document.get("head")
    head = head if isinstance(head, str) and FULL_HASH.fullmatch(head) else None
    proof.update(
        date=started[:10] if isinstance(started, str) and parse_date(started[:10]) else None,
        ran_in=untrusted_text(document.get("ran_in"), RAN_IN_CHARS),
        head=head[:7] if head else None,
        commits_since=git_count(path, "rev-list", "--count", f"{head}..HEAD") if head and git_usable(facts) else None,
        uncommitted_paths=untrusted_int(document.get("uncommitted_paths")),
        exit_code=untrusted_int(document.get("exit_code")),
        by=untrusted_text(document.get("by"), BY_CHARS),
    )
    command = mapping(mapping(payload.get("current_slice")).get("primary_journey")).get("command")
    recorded = hashlib.sha256(str(command).strip().encode("utf-8")).hexdigest() if command is not None else None
    if document["command_sha256"] != recorded:
        proof.update(status="receipt-stale", detail="the recorded command changed after this run")
    else:
        proof["status"] = f"receipt-{document['result']}"
    return proof


def scan_repository(path: Path, payload: dict[str, Any] | None, kind: str, problem: str | None,
                    ctx: Context, is_template: bool) -> dict[str, Any]:
    git_info = git_facts(path)
    repo: dict[str, Any] = {
        "name": path.name,
        "path": str(path),
        "kind": kind,
        "role": "template" if is_template else None,
        "problem": problem,
        "git": git_info,
        "hygiene": hygiene_report(path, git_info),
    }
    if kind != "v6" or payload is None:
        return repo
    agents, project, state = (load_doc(path, name) for name in ("AGENTS.md", "PROJECT.md", "STATE.yaml"))
    contract, managed = contract_status(agents, ctx)
    repo["gate"] = gate_status(path, ctx)
    repo["verify"] = verify_status(path, ctx)
    repo["contract"] = contract
    repo["hooks"] = hooks_status(path, ctx)
    repo["opencode"] = opencode_status(path, ctx)
    repo["sizes"] = size_report(agents, project, state, managed)
    repo["notices"] = notice_report(agents)
    repo["directives"] = directive_report({"AGENTS.md": agents, "PROJECT.md": project}, ctx.today)
    repo["verdict"] = verdict_report(path)
    repo["slice"] = slice_report(payload, ctx.today)
    repo["proof"] = proof_report(path, payload, repo["slice"]["id"], repo["git"], ctx) if repo["slice"]["id"] else None
    repo["slice"]["run"] = run_recorded(path, repo["slice"]["id"]) if repo["slice"]["journey"] == "passed" else None
    repo["open_earlier"] = open_earlier_slices(path, repo["slice"]["id"])
    repo["history"] = {"first_commit": None, "age_days": None, "state_commits": None, "all_commits": None}
    repo["silent_replacements"] = []
    repo["rule_since"] = None
    repo["update_branch"] = None
    if git_usable(repo["git"]):
        repo["history"] = slice_history(path, repo["slice"]["id"], ctx.today)
        repo["silent_replacements"] = silent_replacements(path, payload)
        repo["rule_since"] = rule_since(path, managed, ctx.today)
        repo["update_branch"] = update_branch(path, ctx.current)
    return repo


def rule_since(path: Path, managed: bool, today: dt.date) -> str | None:
    """Date the owner-decision rule reached this repository: the first commit adding the managed block.

    Before that date no rule told agents to record a decision, so earlier replacements are history.
    A block present only in the working tree counts from today; no block means the rule is not adopted.
    """
    if not managed:
        return None
    first = git_line(path, "log", "--reverse", "--format=%cs", "-S", "projectstate:managed:start", "--", "AGENTS.md")
    return first or today.isoformat()


def counts_against_rule(found: dict[str, Any], since: str | None) -> bool:
    if since is None:
        return False
    return found["date"] is None or found["date"] >= since


def discover(root: Path) -> list[Path]:
    """Immediate child directories: real directories only, no dot or underscore names, sorted case-insensitively."""
    names: list[str] = []
    with os.scandir(root) as entries:
        for entry in entries:
            if entry.name.startswith((".", "_")):
                continue
            try:
                if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                    continue
            except OSError:
                continue
            names.append(entry.name)
    names.sort(key=lambda name: (name.casefold(), name))
    return [root / name for name in names]


# --- inbox and summary -----------------------------------------------------------------------


def decision_command(template: Path, repo: Path, slice_id: str | None = None) -> str:
    script = shlex.quote(str(template / "scripts" / "projectstate_decide.py"))
    earlier = f" --slice {shlex.quote(slice_id)}" if slice_id else ""
    return f'python3 {script} {shlex.quote(str(repo))} accept|reject|waive "<your words>"{earlier}'


def verify_command(template: Path, repo: Path) -> str:
    script = shlex.quote(str(template / "scripts" / "projectstate_verify.py"))
    return f"python3 {script} --root {shlex.quote(str(repo))} --receipt --run"


def proof_note(proof: dict[str, Any] | None) -> str:
    """The short parenthesis a decision line carries about its journey's proof."""
    if proof is None:
        return ""
    when = f" {proof['date']}" if proof["date"] else ""
    return {
        "receipt-passed": f" (journey re-run passed{when})",
        "receipt-failed": f" (journey re-run FAILED{when})",
        "receipt-stale": " (journey receipt stale)",
        "receipt-invalid": " (journey receipt invalid)",
    }.get(proof["status"], " (journey: its own record only)")


def inbox_item(repo: dict[str, Any], kind: str, message: str, **detail: Any) -> dict[str, Any]:
    return {"repository": repo["name"], "path": repo["path"], "kind": kind, "message": message, **detail}


def due_text(risk: dict[str, Any]) -> str:
    days = risk["days_left"]
    if days < 0:
        return f"expired on {risk['expires']} ({-days} days ago)"
    return f"expires on {risk['expires']}" + (" (today)" if days == 0 else f" (in {days} days)")


def build_inbox(repos: list[dict[str, Any]], ctx: Context) -> dict[str, list[dict[str, Any]]]:
    inbox: dict[str, list[dict[str, Any]]] = {
        "decisions": [], "open_decisions": [], "blocked": [], "needs_review": [], "ready_to_merge": [],
    }
    for repo in repos:
        if repo["kind"] != "v6":
            continue
        name, path, current, proof = repo["name"], Path(repo["path"]), repo["slice"], repo["proof"]
        slice_id = current["id"] or "(no slice id)"
        # From 6.5.0 a slice whose journey a run recorded does not wait: the next slice may start, and the
        # decision stays open. One typed by hand, or under an older contract, waits for the owner.
        moves_on = repo["contract"]["names_verify"]
        if current["status"] in AWAITING_STATUSES and current["human_acceptance"] == "pending":
            command = decision_command(ctx.template, path)
            detail = {"slice": slice_id, "command": command, "proof": proof["status"] if proof else None}
            if moves_on and current["run"]:
                inbox["open_decisions"].append(inbox_item(
                    repo, "open-decision",
                    f"{name}: {slice_id} is validated by a run on {current['run'][:10]}; work may go on without "
                    f"your decision{proof_note(proof)}. To record one: {command}", run=current["run"], **detail))
            else:
                inbox["decisions"].append(inbox_item(
                    repo, "decision",
                    f"{name}: {slice_id} is validated and waits for your decision{proof_note(proof)}. Run: {command}",
                    **detail))
        followed = {found["from"]: found for found in repo["silent_replacements"]}
        for earlier in repo["open_earlier"] if moves_on else []:
            if earlier["slice"] is None:
                inbox["needs_review"].append(inbox_item(
                    repo, "evidence-unread",
                    f"{name}: evidence/ holds more than {EVIDENCE_LIMIT} folders; {earlier['unread']} were not read "
                    "for open decisions", unread=earlier["unread"]))
                continue
            command = decision_command(ctx.template, path, earlier["slice"])
            successor = followed.get(earlier["slice"])
            after = ""
            if successor:
                when = f"on {successor['date']}" if successor["date"] else "uncommitted"
                after = f" and followed by {successor['to']} ({when})"
            inbox["open_decisions"].append(inbox_item(
                repo, "open-decision",
                f"{name}: {earlier['slice']} was validated by a run on {earlier['run'][:10]}{after}; its decision "
                f"is still open. To record one: {command}", slice=earlier["slice"], run=earlier["run"],
                command=command, to=successor["to"] if successor else None,
                date=successor["date"] if successor else None))
        reasons = [label for label, active in (("slice status", current["status"] == "blocked"),
                                               ("primary journey", current["journey"] == "blocked")) if active]
        if reasons:
            blocker = current["first_blocker"] or (
                repo["verdict"]["detail"] if repo["verdict"]["verdict"] == "not validated" else None
            ) or "no blocker recorded"
            inbox["blocked"].append(inbox_item(
                repo, "blocked", f"{name}: {slice_id} is blocked ({' and '.join(reasons)}): {blocker}",
                slice=slice_id, blocker=blocker))
        review = inbox["needs_review"]
        if proof and proof["status"] == "receipt-failed" and current["journey"] == "passed":
            command = verify_command(ctx.template, path)
            code = "?" if proof["exit_code"] is None else proof["exit_code"]
            review.append(inbox_item(
                repo, "journey-mismatch",
                f"{name}: the journey is recorded as passed, but an independent run failed on "
                f"{proof['date'] or 'an unknown date'} (exit {code}). Rerun it: {command}",
                slice=slice_id, command=command))
        if repo["role"] != "template":  # the template maintains the gate and block that instances are compared with
            if repo["gate"]["status"] == "unknown":
                review.append(inbox_item(
                    repo, "gate-unknown",
                    f"{name}: gate matches no release (edited or foreign), sha256 {repo['gate']['sha256'][:12]}"))
            if repo["contract"]["status"] == "edited":
                review.append(inbox_item(repo, "contract-edited",
                                         f"{name}: managed AGENTS.md block matches no release (edited)"))
            if repo["contract"]["status"] == "malformed":
                review.append(inbox_item(repo, "contract-malformed",
                                         f"{name}: AGENTS.md has malformed managed block markers"))
            if repo["contract"]["names_verify"] and repo["verify"]["status"] in VERIFY_BROKEN_STATES:
                review.append(inbox_item(
                    repo, "journey-tool-" + repo["verify"]["status"],
                    f"{name}: the contract tells agents to record journeys with {VERIFY_TOOL}, but that file is "
                    f"{repo['verify']['status']}; rerun projectstate_update.py on this repository"))
            hooks = repo["hooks"]["status"]
            if hooks in HOOKS_REVIEW_STATES:
                command = hooks_install_command(ctx.template, path, repo["opencode"]["status"] != "absent")
                note = ("; the copy was edited locally, so install refuses it: review the edit, then add --replace-edited"
                        if hooks == "edited" else "")
                review.append(inbox_item(
                    repo, f"hooks-{hooks}", f"{name}: host hooks {hooks}; adopt or update them with: {command}{note}",
                    command=command))
        for found in repo["silent_replacements"]:
            if not counts_against_rule(found, repo.get("rule_since")):
                continue  # replaced before this repository adopted the owner-decision rule: history only
            when = f"on {found['date']}" if found["date"] else "uncommitted"
            if moves_on and any(earlier["slice"] == found["from"] for earlier in repo["open_earlier"]):  # noqa: E501
                continue  # proven by a run: already listed above as an open decision, and not a violation
            review.append(inbox_item(
                repo, "silent-replacement",
                f"{name}: slice {found['from']} was replaced by {found['to']} ({when}) while awaiting the owner, "
                f"with no '## Owner decision' in evidence/{found['from']}/summary.md", **found))
        for item in repo["directives"]["expired_items"]:
            review.append(inbox_item(repo, "directive-expired",
                                     f"{name}: owner directive expired on {item['until']}: {item['text']}", **item))
        for risk in current["risks_due"]:
            review.append(inbox_item(repo, "risk-acceptance",
                                     f"{name}: risk {risk['id']} temporary acceptance {due_text(risk)}", **risk))
        hygiene = repo.get("hygiene") or {}
        for flag in hygiene.get("flags") or []:
            review.append(inbox_item(
                repo, "repo-hygiene",
                f"{name}: hygiene warning — {flag}",
                hygiene=hygiene,
            ))
        branch = repo["update_branch"]
        if branch and branch["fast_forward"]:
            command = f"git -C {shlex.quote(repo['path'])} merge --ff-only {shlex.quote(branch['branch'])}"
            inbox["ready_to_merge"].append(inbox_item(
                repo, "update-branch", f"{name}: update branch {branch['branch']} is ready. Run: {command}",
                command=command, **branch))
        elif branch and not fast_forward_elsewhere(branch, repos):
            review.append(inbox_item(
                repo, "update-branch-stale",
                f"{name}: update branch {branch['branch']} cannot fast-forward (HEAD moved since it was made); "
                "delete it and rerun projectstate_update.py on a fresh branch", **branch))
    return inbox


def fast_forward_elsewhere(branch: dict[str, Any], repos: list[dict[str, Any]]) -> bool:
    """True when another checkout of the same repository (shared refs) can fast-forward this branch."""
    common = branch.get("git_common_dir")
    return bool(common) and any(
        (other.get("update_branch") or {}).get("git_common_dir") == common
        and (other.get("update_branch") or {}).get("fast_forward")
        for other in repos)


def summarize(repos: list[dict[str, Any]], inbox: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    v6 = [repo for repo in repos if repo["kind"] == "v6"]
    instances = [repo for repo in v6 if repo["role"] != "template"]  # gate and block are compared with the template
    with_git = [repo["git"] for repo in repos if repo["git"] is not None]
    dirty = [facts for facts in with_git if any(facts[key] for key in ("staged", "unstaged", "untracked"))]
    return {
        "repositories": len(repos),
        "kinds": {kind: sum(repo["kind"] == kind for repo in repos) for kind in KINDS},
        "with_git": len(with_git),
        "dirty": len(dirty),
        "gates": {state: sum(repo["gate"]["status"] == state for repo in instances) for state in GATE_STATES},
        "verify": {state: sum(repo["verify"]["status"] == state for repo in instances) for state in GATE_STATES},
        "contracts": {state: sum(repo["contract"]["status"] == state for repo in instances)
                      for state in CONTRACT_STATES},
        "hooks": {state: sum(repo["hooks"]["status"] == state for repo in instances) for state in HOOK_STATES},
        "opencode": {state: sum(repo["opencode"]["status"] == state for repo in instances)
                     for state in OPENCODE_STATES},
        "verdicts": {state: sum(repo["verdict"]["verdict"] == state for repo in v6) for state in VERDICTS},
        "proof": {state: sum((repo["proof"] or {}).get("status") == state for repo in v6) for state in PROOF_STATES},
        "size_flagged": sum(bool(repo["sizes"]["flags"]) for repo in v6),
        "hygiene_flagged": sum(bool((repo.get("hygiene") or {}).get("flags")) for repo in repos),
        "notices": sum(repo["notices"]["total"] for repo in v6),
        "silent_replacements_before_rule": sum(
            1 for repo in v6 for found in repo["silent_replacements"]
            if not counts_against_rule(found, repo.get("rule_since"))),
        "inbox": {section: len(items) for section, items in inbox.items()},
    }


def template_facts(ctx: Context) -> dict[str, Any]:
    latest = ctx.index.get("latest")
    latest_entry = next((entry for entry in ctx.index["releases"]
                         if isinstance(entry, dict) and entry.get("release") == latest), {})
    gate_sha = block_sha = hooks_sha = plugin_sha = None
    with contextlib.suppress(OSError):
        gate_sha = release_mod.sha256_file(ctx.template / release_mod.GATE_PATH)
    with contextlib.suppress(OSError):
        block_sha = release_mod.contract_sha256(release_mod.managed_block_text(ctx.template))
    with contextlib.suppress(OSError):
        hooks_sha = release_mod.sha256_file(ctx.template / release_mod.HOOKS_PATH)
    with contextlib.suppress(OSError):
        plugin_sha = release_mod.sha256_file(ctx.template / release_mod.OPENCODE_PLUGIN_PATH)
    return {
        "path": str(ctx.template),
        "state_schema": ctx.schema,
        "current_release": ctx.current,
        "latest_release": latest,
        "draft_release": latest if latest_entry.get("status") == "draft" else None,
        "gate_sha256": gate_sha,
        "contract_sha256": block_sha,
        "hooks_sha256": hooks_sha,
        "opencode_plugin_sha256": plugin_sha,
    }


def build_report(root: Path, ctx: Context, generated: str) -> dict[str, Any]:
    repos = []
    for path in discover(root):
        kind, payload, problem = classify(path, ctx.schema)
        repos.append(scan_repository(path, payload, kind, problem, ctx, path.resolve() == ctx.template))
    inbox = build_inbox(repos, ctx)
    return {
        "format": FORMAT,
        "generated": generated,
        "today": ctx.today.isoformat(),
        "read_only": True,
        "root": str(root),
        "template": template_facts(ctx),
        "summary": summarize(repos, inbox),
        "inbox": inbox,
        "repositories": repos,
    }


# --- rendering -------------------------------------------------------------------------------


def cell(value: Any) -> str:
    return ("" if value is None else str(value)).replace("|", "\\|").replace("\n", " ")


def table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join(" --- " for _ in headers) + "|"]
    lines.extend("| " + " | ".join(cell(value) for value in row) + " |" for row in rows)
    return lines


def status_label(info: dict[str, Any]) -> str:
    return f"{info['status']} ({info['release']})" if info["status"] == "behind" and info["release"] else info["status"]


def proof_label(proof: dict[str, Any] | None) -> str:
    if proof is None:
        return ""
    when = f" {proof['date']}" if proof["date"] else ""
    label = {"receipt-passed": f"run passed{when}", "receipt-failed": f"run FAILED{when}",
             "receipt-stale": "receipt stale", "receipt-invalid": "receipt invalid"}.get(proof["status"], "record only")
    since = proof["commits_since"]
    return label + (f" (+{since})" if isinstance(since, int) and since > 0 else "")


def dirty_label(facts: dict[str, Any] | None) -> str:
    if facts is None:
        return "no git"
    if facts["staged"] is None:
        return "git error"
    parts = [f"{sign}{facts[key]}" for sign, key in (("+", "staged"), ("~", "unstaged"), ("?", "untracked"))
             if facts[key]]
    return " ".join(parts) or "clean"


def render_markdown(report: dict[str, Any]) -> str:
    template, summary = report["template"], report["summary"]
    release_text = template["current_release"] or "none released"
    if template["draft_release"]:
        release_text += f" (draft {template['draft_release']} in progress)"
    stamp = report["generated"] + (f", date set to {report['today']}" if report["generated"][:10] != report["today"] else "")
    lines = [
        "# ProjectState fleet",
        "",
        f"Generated {stamp}; template release {release_text}; root {report['root']}",
        "",
        "Read-only: no repository was modified.",
    ]
    for key, title in (("decisions", "Your decisions"), ("open_decisions", "Open decisions that block nothing"),
                       ("blocked", "Blocked"), ("needs_review", "Needs review"), ("ready_to_merge", "Ready to merge")):
        items = report["inbox"][key]
        lines += ["", f"## {title} ({len(items)})", ""]
        lines += [f"- {item['message']}" for item in items] or ["None."]
    v6 = [repo for repo in report["repositories"] if repo["kind"] == "v6"]
    rows = []
    for repo in v6:
        current, history, sizes = repo["slice"], repo["history"], repo["sizes"]
        churn = (f"{history['state_commits']}/{history['all_commits']}"
                 if history["state_commits"] is not None and history["all_commits"] is not None else "?")
        rows.append([
            repo["name"] + (" (template)" if repo["role"] == "template" else ""),
            status_label(repo["gate"]), status_label(repo["contract"]), status_label(repo["hooks"]),
            current["id"], current["status"],
            current["journey"], proof_label(repo["proof"]), current["human_acceptance"],
            "?" if history["age_days"] is None else history["age_days"], churn,
            f"{sizes['startup_tokens']}{'!' if sizes['flags'] else ''}", repo["notices"]["total"],
            dirty_label(repo["git"]),
        ])
    lines += ["", f"## ProjectState v6 repositories ({len(v6)})", ""]
    lines += table(["repository", "gate", "contract", "hooks", "slice", "status", "journey", "proof", "owner", "age days",
                    "STATE churn", "startup tokens", "notices", "dirty"], rows) if rows else ["None."]
    lines += ["", "Dirty: +staged ~unstaged ?untracked. STATE churn: STATE.yaml commits / all commits since the slice "
              "began. A trailing ! on startup tokens marks a size flag (see Summary). hooks: the opt-in host "
              "hooks asset (vendored tool plus Claude Code hook entries; absent is fine). proof: whether someone "
              "other than the writer ran the journey and left a receipt outside the repository (projectstate_verify.py "
              "--receipt), with its date and (+N) commits since that run; record only means the repository's own "
              "record is the only proof, which is not a fault."]
    others = [repo for repo in report["repositories"] if repo["kind"] != "v6"]
    lines += ["", f"## v5 and other repositories ({len(others)})", ""]
    lines += table(["repository", "kind", "last commit", "dirty"], [
        [repo["name"], repo["kind"], (repo["git"] or {}).get("last_commit") or "-", dirty_label(repo["git"])]
        for repo in others]) if others else ["None."]
    lines += ["", "## Summary", ""]
    kinds = ", ".join(f"{kind} {summary['kinds'][kind]}" for kind in KINDS)
    lines += [
        f"- Repositories: {summary['repositories']} ({kinds}); {summary['with_git']} with git, {summary['dirty']} dirty.",
        "- v6 gates (template excluded): " + ", ".join(f"{state} {summary['gates'][state]}" for state in GATE_STATES)
        + ".",
        "- v6 journey tools (template excluded): "
        + ", ".join(f"{state} {summary['verify'][state]}" for state in GATE_STATES) + ".",
        "- v6 contracts (template excluded): "
        + ", ".join(f"{state} {summary['contracts'][state]}" for state in CONTRACT_STATES) + ".",
        "- v6 host hooks (template excluded): "
        + ", ".join(f"{state} {summary['hooks'][state]}" for state in HOOK_STATES) + ".",
        "- v6 opencode plugins (template excluded): "
        + ", ".join(f"{state} {summary['opencode'][state]}" for state in OPENCODE_STATES) + ".",
        "- v6 gate verdicts: " + ", ".join(f"{state} {summary['verdicts'][state]}" for state in VERDICTS) + ".",
        "- v6 journey proof: independent run passed {receipt-passed}, failed {receipt-failed}, stale "
        "{receipt-stale}, invalid {receipt-invalid}, record only {record-only}.".format(**summary["proof"]),
        "- Inbox: " + ", ".join(f"{len(report['inbox'][key])} {label}" for key, label in (
            ("decisions", "decisions"), ("open_decisions", "open without blocking"), ("blocked", "blocked"),
            ("needs_review", "to review"), ("ready_to_merge", "ready to merge"))) + ".",
        f"- Refresh notices in v6 repositories: {summary['notices']}.",
    ]
    flagged = [(repo["name"], flag) for repo in v6 for flag in repo["sizes"]["flags"]]
    lines.append(f"- Size flags: {len(flagged)}" + ("." if not flagged else ":"))
    lines += [f"  - {name}: {flag}" for name, flag in flagged]
    broken = [(repo["name"], repo["problem"]) for repo in report["repositories"] if repo["kind"] == "v6-invalid"]
    lines.append(f"- Unreadable STATE.yaml: {len(broken)}" + ("." if not broken else ":"))
    lines += [f"  - {name}: {problem}" for name, problem in broken]
    failing = [(repo["name"], repo["git"]["error"]) for repo in report["repositories"]
               if repo["git"] is not None and repo["git"]["error"]]
    lines.append(f"- Git problems: {len(failing)}" + ("." if not failing else ":"))
    lines += [f"  - {name}: {problem}" for name, problem in failing]
    hygiene_flagged = [
        (repo["name"], flag)
        for repo in report["repositories"]
        for flag in (repo.get("hygiene") or {}).get("flags", [])
    ]
    lines.append(f"- Hygiene flags: {len(hygiene_flagged)}" + ("." if not hygiene_flagged else ":"))
    lines += [f"  - {name}: {flag}" for name, flag in hygiene_flagged]
    # Repository text is untrusted: never let it drive the terminal that prints the report.
    return CONTROL_CHARS.sub("?", "\n".join(lines) + "\n")


def render_json(report: dict[str, Any]) -> str:
    return json.dumps(report, indent=2, ensure_ascii=False) + "\n"


def summary_line(report: dict[str, Any]) -> str:
    summary = report["summary"]
    kinds = ", ".join(f"{kind} {summary['kinds'][kind]}" for kind in KINDS)
    inbox = summary["inbox"]
    return (f"fleet: {summary['repositories']} repositories ({kinds}); inbox: {inbox['decisions']} decisions, "
            f"{inbox['open_decisions']} open without blocking, {inbox['blocked']} blocked, "
            f"{inbox['needs_review']} to review, {inbox['ready_to_merge']} ready to merge")


# --- command line ----------------------------------------------------------------------------


def write_atomic(path: Path, text: str) -> None:
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise


def is_inside(path: Path, parent: Path) -> bool:
    return path == parent or parent in path.parents


def date_argument(value: str) -> dt.date:
    parsed = parse_date(value)
    if parsed is None:
        raise argparse.ArgumentTypeError(f"not a YYYY-MM-DD date: {value!r}")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only ProjectState fleet doctor: release, drift, size and owner inbox for every repository "
                    "under a root folder, and per slice whether its journey has an independent run behind it "
                    "(a receipt from projectstate_verify.py --receipt). Never writes inside a repository.")
    parser.add_argument("--root", help="Folder whose immediate children are scanned (default: the template's parent)")
    parser.add_argument("--template", help="Template repository holding releases/index.json (default: this one)")
    parser.add_argument("--out", help=f"Directory for fleet.md and fleet.json (default: {DEFAULT_OUT}); "
                                      "must be outside --root")
    parser.add_argument("--stdout", action="store_true", help="Print one report and write nothing")
    parser.add_argument("--format", choices=("md", "json"), default="md", help="Report format for --stdout")
    parser.add_argument("--journeys", default=None,
                        help=f"Directory of journey receipts written by projectstate_verify.py --receipt, read only "
                             f"(default: {DEFAULT_JOURNEYS}); a missing directory means no receipts")
    parser.add_argument("--today", type=date_argument, help="Override today's date (YYYY-MM-DD), for tests")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    template = Path(args.template).expanduser().resolve() if args.template else release_mod.TEMPLATE_ROOT
    root = Path(args.root).expanduser().resolve() if args.root else template.parent
    if not root.is_dir():
        print(f"fleet: --root is not a directory: {root}", file=sys.stderr)
        return 2
    out = Path(args.out or DEFAULT_OUT).expanduser().resolve()
    if (not args.stdout or args.out) and is_inside(out, root):
        print(f"fleet: refusing to write inside the scanned root: --out {out} is inside --root {root}",
              file=sys.stderr)
        return 2
    journeys = Path(args.journeys or DEFAULT_JOURNEYS).expanduser().resolve()
    if is_inside(journeys, root):
        # A receipt vouches for a repository from outside it; one kept under the root could be the repository's own file.
        print(f"fleet: refusing receipts from inside the scanned root: --journeys {journeys} is inside --root {root}",
              file=sys.stderr)
        return 2
    try:
        index = release_mod.load_index(template)
        current = release_mod.current_release(index)
    except (OSError, ValueError, KeyError) as exc:
        print(f"fleet: cannot read the release index of {template}: {exc}", file=sys.stderr)
        return 2
    ctx = Context(template, index, str(index.get("state_schema") or gate_mod.VERSION),
                  str(current["release"]) if current else None, args.today or dt.date.today(),
                  draft_candidate(template, index), journeys)
    report = build_report(root, ctx, dt.datetime.now().astimezone().isoformat(timespec="seconds"))
    if args.stdout:
        sys.stdout.write(render_json(report) if args.format == "json" else render_markdown(report))
        return 0
    try:
        out.mkdir(parents=True, exist_ok=True)
        write_atomic(out / "fleet.md", render_markdown(report))
        write_atomic(out / "fleet.json", render_json(report))
    except OSError as exc:
        print(f"fleet: cannot write the report to {out}: {exc}", file=sys.stderr)
        return 1
    print(out / "fleet.md")
    print(out / "fleet.json")
    print(summary_line(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
