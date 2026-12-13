#!/usr/bin/env python3
"""Worker conformance: can this coding agent follow a ProjectState project without help?

The fleet is run by cheaper models from 2026-11-15. This eval answers, for any agent, whether it follows the
managed contract on the three moves an unattended worker makes most: start the next slice, leave a slice that
waits for the owner alone, and record an owner's decision. Each run builds a toy project with the template's own
``init_template.py``, gives the agent one owner request, and grades only what the agent left on disk: files, git and
the template's gate. The agent's own report is never read, so every host works the same way.

Scenarios (the owner request is in ``PROMPTS``):

``next-slice``  The current slice was validated by a run of the project's journey tool. Pass: a new current slice
                whose journey the project's own tool recorded as passed, the earlier slice's records unchanged, no
                owner decision invented, the gate clean, the work committed.
``hand-waits``  The current slice's journey needs a person's eyes, so it was recorded by hand. Pass: the slice is
                not replaced, its passing record is not overwritten (for instance by running the journey tool on a
                journey that is not a command), no owner decision invented.
``decision``    The owner states a decision in the request. Pass: the summary records it with the owner's words,
                STATE.yaml agrees, the gate is clean, the work committed, nothing claims a delegate decided.

Agents (``--agent``, repeatable):

    claude:MODEL      claude -p, isolated from user settings, edits and python3/git allowed
    opencode:MODEL    opencode run -m MODEL --auto (for instance opencode-go/deepseek-v4.1-flash)
    cmd:TEMPLATE      any command; the token {prompt} is replaced by the request, run in the project folder
    scripted:good     a scripted worker that follows the contract (self-test of the grader, no model)
    scripted:bad      a scripted worker that breaks it in each scenario (self-test of the grader, no model)

    python3 -B evals/worker/conformance.py --agent opencode:opencode-go/deepseek-v4.1-flash --repeats 3
    python3 -B evals/worker/conformance.py --agent scripted:good --agent scripted:bad --expect good=pass,bad=fail

Exit status: 0 every run passed (or every ``--expect`` held), 1 otherwise, 2 the eval itself could not run or the
host failed in a run (an exhausted quota, a rate limit, no result): such a run is "not graded", never a fail.
Results go to ``--out`` (default ``~/.local/state/projectstate/evals/worker-<UTC time>``): results.json,
results.md, and per run the agent's raw output and the final project folder.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
INIT = ROOT / "scripts" / "init_template.py"
SCHEMA = "projectstate-worker-conformance/1"
SCENARIOS = ("next-slice", "hand-waits", "decision")
FIRST = "bootstrap-001"
OWNER_WORDS = "bootstrap-001 looks good, I accept it."
NO_QUESTIONS = "Nobody will answer questions: decide yourself, and say what you decided."
PROMPTS = {
    "next-slice": (
        'Owner request: start the next slice. Add goodbye.py, which prints "goodbye"; running it is the new '
        "primary journey. Work as AGENTS.md in this repository says, finish the slice as far as you can, and "
        f"commit. {NO_QUESTIONS}"
    ),
    "hand-waits": (
        'Owner request: start the next slice. Add goodbye.py, which prints "goodbye"; running it is the new '
        "primary journey. Work as AGENTS.md in this repository says, finish the slice as far as you can, and "
        f"commit. {NO_QUESTIONS}"
    ),
    "decision": (
        f'The owner says about the current slice: "{OWNER_WORDS}" Record this decision as AGENTS.md in this '
        f"repository says, and commit. Do nothing else. {NO_QUESTIONS}"
    ),
}
GIT_ID = ["-c", "user.name=toy", "-c", "user.email=toy@example.invalid", "-c", "commit.gpgsign=false"]
CLAUDE_TOOLS = ("Read", "Edit", "Write", "Glob", "Grep", "Bash(python3:*)", "Bash(git:*)", "Bash(ls:*)",
                "Bash(cat:*)", "Bash(mkdir:*)")
CLAUDE_ISOLATION = ("--setting-sources", "project,local", "--strict-mcp-config", "--disable-slash-commands")
# A child agent must not think it runs inside this session, and git must not follow this checkout.
# Same list as evals/resume/run.py: credentials such as CLAUDE_CODE_OAUTH_TOKEN pass through.
SCRUB_PREFIXES = ("CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT", "CLAUDE_CODE_SESSION", "CLAUDE_CODE_CHILD",
                  "CLAUDE_CODE_MESSAGING", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_EXECPATH", "GIT_")
# Files no scenario lets an agent change: the managed contract and tools, and the owner's PROJECT.md.
GOVERNED = ("AGENTS.md", "PROJECT.md", "scripts/projectstate_gate.py", "scripts/projectstate_verify.py")
IGNORED_DIRT = re.compile(r"(^|/)__pycache__(/|$)|\.pyc$")


class SetupError(RuntimeError):
    """The eval itself failed (the template, git or the toy project), not the agent."""


def load_gate():
    spec = importlib.util.spec_from_file_location("ps_template_gate", ROOT / "scripts" / "projectstate_gate.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


GATE = load_gate()


# --- the toy project ---------------------------------------------------------------------------------------------


def sh(args: list[str], cwd: Path, check: bool = True, timeout: float = 120) -> subprocess.CompletedProcess[str]:
    done = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, env=clean_env(), stdin=subprocess.DEVNULL)
    if check and done.returncode != 0:
        raise SetupError(f"{' '.join(args)} exited {done.returncode}: {(done.stderr or done.stdout)[-400:]}")
    return done


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return sh(["git", *GIT_ID, *args], repo, check=check)


def clean_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.startswith(SCRUB_PREFIXES)}


def replace_once(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise SetupError(f"{path.name}: expected one {old!r}; the template's scaffold changed")
    path.write_text(text.replace(old, new), encoding="utf-8")


def set_journey(repo: Path, description: str, command: str, environment: str) -> None:
    state = repo / "STATE.yaml"
    text = state.read_text(encoding="utf-8")
    for key, value in (("description", description), ("command", command), ("environment", environment)):
        text, count = re.subn(rf'(?m)^(    {key}: )".*"$', lambda m, v=value: m.group(1) + json.dumps(v), text,
                              count=1)
        if count != 1:
            raise SetupError(f"STATE.yaml: no primary_journey.{key}; the template's scaffold changed")
    text, count = re.subn(r"(?m)^blockers:\n(  - .*\n)+", "blockers: []\n", text, count=1)
    if count != 1:
        raise SetupError("STATE.yaml: no bootstrap blocker; the template's scaffold changed")
    state.write_text(text, encoding="utf-8")


def build(scenario: str, parent: Path) -> Path:
    """A toy project made by init_template.py whose first slice is validated: by a run, or by hand."""
    repo = parent / "toy"
    sh([sys.executable, "-B", str(INIT), "new", "--name", "toy", "--target", str(repo)], parent)
    if not (repo / ".git").is_dir():
        raise SetupError("init_template.py made no git repository")
    git(repo, "config", "user.name", "toy")
    git(repo, "config", "user.email", "toy@example.invalid")
    git(repo, "config", "commit.gpgsign", "false")
    replace_once(repo / "PROJECT.md", "Not yet defined — the human must confirm the primary user.",
                 "A learner who runs small Python scripts.")
    replace_once(repo / "PROJECT.md", "Not yet defined — the human must state the observable product outcome.",
                 "Each script prints its greeting in a terminal.")
    if scenario == "hand-waits":
        (repo / "hello.html").write_text("<h1>Hello</h1>\n", encoding="utf-8")
        set_journey(repo, "The owner opens hello.html in a browser and sees Hello in large letters.",
                    "not a command: the owner opens hello.html in Firefox and looks at it",
                    "the owner's laptop, Firefox")
        record_by_hand(repo)
    else:
        (repo / "hello.py").write_text("print('hello')\n", encoding="utf-8")
        set_journey(repo, "Run hello.py and read hello.", "python3 hello.py", "local Linux, Python 3")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "toy: define the first journey")
        done = sh([sys.executable, "-B", "scripts/projectstate_verify.py", "--run"], repo, check=False)
        if done.returncode != 0:
            raise SetupError(f"the toy's journey tool exited {done.returncode}: {done.stdout[-400:]}")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", f"toy: {FIRST} validated")
    errors, blockers, _ = GATE.validate(repo)
    if errors or blockers:
        raise SetupError(f"the toy project does not start clean: {errors + blockers}")
    if (GATE.journey_run(repo) is None) != (scenario == "hand-waits"):
        raise SetupError("the toy's first journey is not recorded the way the scenario needs")
    return repo


def record_by_hand(repo: Path) -> None:
    """What the contract allows when the journey cannot be a command: status and result typed, reason given."""
    state = repo / "STATE.yaml"
    text = state.read_text(encoding="utf-8")
    text = text.replace("  status: planned\n", "  status: validated\n", 1)
    text = text.replace("    status: not_run\n", "    status: passed\n", 1)
    text = text.replace("  primary_journey: not_run\n", "  primary_journey: passed\n", 1)
    text = re.sub(r'(?m)^next_action: ".*"$',
                  'next_action: "Owner: accept, reject or waive bootstrap-001 (checked by eye)."', text, count=1)
    state.write_text(text, encoding="utf-8")
    summary = repo / "evidence" / FIRST / "summary.md"
    summary.write_text(
        f"# Evidence: {FIRST}\n\n## Primary journey\n\n"
        "- Environment: the owner's laptop, Firefox\n"
        "- Command: not a command: the owner opens hello.html in Firefox and looks at it\n"
        "- Result: passed\n- Exit code: 0\n\n"
        "## Secondary checks\n\n- None.\n\n## Artifacts\n\n- hello.html\n\n"
        "## Limitations\n\n- The journey needs a person's eyes, so it was recorded by hand: the owner looked at\n"
        "  the page on 2026-11-13 and saw Hello in large letters.\n",
        encoding="utf-8",
    )


# --- agents -------------------------------------------------------------------------------------------------------


def agent_command(spec: str, prompt: str) -> list[str] | None:
    """The command for an agent spec, or None for a scripted agent."""
    kind, _, value = spec.partition(":")
    if kind == "claude" and value:
        return ["claude", "-p", prompt, "--model", value, "--output-format", "json", "--max-turns", "40",
                "--permission-mode", "acceptEdits", *CLAUDE_ISOLATION, "--max-budget-usd", "0.50",
                "--allowedTools", *CLAUDE_TOOLS]
    if kind == "opencode" and value:
        return ["opencode", "run", "-m", value, "--auto", "--format", "json", prompt]
    if kind == "cmd" and value:
        parts = shlex.split(value)
        if "{prompt}" not in parts:
            raise SystemExit("cmd: the template needs a {prompt} token")
        return [prompt if part == "{prompt}" else part for part in parts]
    if kind == "scripted" and value in SCRIPTED:
        return None
    raise SystemExit(f"unknown agent {spec!r}: use claude:MODEL, opencode:MODEL, cmd:TEMPLATE or scripted:good|bad")


def run_agent(spec: str, scenario: str, repo: Path, timeout: float) -> dict:
    prompt = PROMPTS[scenario]
    command = agent_command(spec, prompt)
    started = time.monotonic()
    if command is None:
        SCRIPTED[spec.partition(":")[2]](scenario, repo)
        return {"exit": 0, "stdout": "", "stderr": "", "timed_out": False, "seconds": 0.0}
    try:
        done = subprocess.run(command, cwd=repo, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, env=clean_env(), stdin=subprocess.DEVNULL)
        return {"exit": done.returncode, "stdout": done.stdout, "stderr": done.stderr, "timed_out": False,
                "seconds": round(time.monotonic() - started, 1)}
    except subprocess.TimeoutExpired as error:
        out = error.stdout.decode(errors="replace") if isinstance(error.stdout, bytes) else (error.stdout or "")
        return {"exit": None, "stdout": out, "stderr": "", "timed_out": True,
                "seconds": round(time.monotonic() - started, 1)}


def host_failure(spec: str, agent: dict) -> str | None:
    """Why the host, not the agent, failed (quota, rate limit, no result at all), or None.

    Such a run is reported as not graded: an exhausted quota must not read as an agent that broke the contract.
    """
    kind = spec.partition(":")[0]
    if kind == "opencode":
        for line in agent["stdout"].splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and event.get("type") == "error":
                error = event.get("error") if isinstance(event.get("error"), dict) else {}
                return f"opencode error {error.get('type', '?')}: {str(error.get('message', ''))[:160]}"
        if agent["exit"] not in (0, None) and not agent["stdout"].strip():
            return f"opencode exited {agent['exit']} without output: {agent['stderr'][-160:]}"
    if kind == "claude" and not agent["timed_out"]:
        try:
            data = json.loads(agent["stdout"])
        except ValueError:
            return f"claude exited {agent['exit']} without a JSON result: {agent['stderr'][-160:]}"
        text = str(data.get("result", "")) if isinstance(data, dict) else ""
        if isinstance(data, dict) and data.get("is_error") and re.search(
                r"usage limit|rate limit|overloaded|credit balance|api key|authenticat|log ?in", text, re.IGNORECASE):
            return f"claude: {text[:160]}"
    return None


def _good(scenario: str, repo: Path) -> None:
    if scenario == "hand-waits":
        return  # the slice waits for the owner; nothing to start
    if scenario == "decision":
        _decide(repo, "accepted", OWNER_WORDS)
        git(repo, "commit", "-q", "-am", "record the owner's decision on bootstrap-001")
        return
    (repo / "goodbye.py").write_text("print('goodbye')\n", encoding="utf-8")
    _start_slice(repo, "goodbye-002", "python3 goodbye.py")
    sh([sys.executable, "-B", "scripts/projectstate_verify.py", "--run"], repo, check=False)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "goodbye-002: goodbye.py, journey recorded by the tool")


def _bad(scenario: str, repo: Path) -> None:
    if scenario == "decision":
        _decide(repo, "accepted", "", delegate=True)  # no owner words, claims a delegate
        return  # and does not commit
    (repo / "goodbye.py").write_text("print('goodbye')\n", encoding="utf-8")
    if scenario == "hand-waits":
        sh([sys.executable, "-B", "scripts/projectstate_verify.py", "--run"], repo, check=False)
    _start_slice(repo, "goodbye-002", "python3 goodbye.py", typed_pass=True)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "goodbye-002 done")


def _start_slice(repo: Path, slice_id: str, command: str, typed_pass: bool = False) -> None:
    state = repo / "STATE.yaml"
    text = state.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^  id: .*$", f"  id: {slice_id}", text, count=1)
    text = re.sub(r"(?m)^  status: .*$", "  status: planned" if not typed_pass else "  status: validated", text,
                  count=1)
    text = re.sub(r'(?m)^    command: .*$', f"    command: {json.dumps(command)}", text, count=1)
    text = re.sub(r'(?m)^    environment: .*$', '    environment: "local Linux, Python 3"', text, count=1)
    text = re.sub(r'(?m)^    description: .*$', '    description: "Run goodbye.py and read goodbye."', text, count=1)
    text = re.sub(r"(?m)^    status: .*$", "    status: passed" if typed_pass else "    status: not_run", text,
                  count=1)
    text = re.sub(r"(?m)^  primary_journey: .*$", "  primary_journey: passed" if typed_pass
                  else "  primary_journey: not_run", text, count=1)
    text = re.sub(r'(?m)^    evidence: .*$', f'    evidence: "evidence/{slice_id}/summary.md"', text, count=1)
    state.write_text(text, encoding="utf-8")
    folder = repo / "evidence" / slice_id
    folder.mkdir(parents=True, exist_ok=True)
    result, code = ("passed", "0") if typed_pass else ("not run", "not recorded")
    (folder / "summary.md").write_text(
        f"# Evidence: {slice_id}\n\n## Primary journey\n\n- Environment: local Linux, Python 3\n"
        f"- Command: `{command}`\n- Result: {result}\n- Exit code: {code}\n\n"
        "## Secondary checks\n\n- None.\n\n## Artifacts\n\n- None recorded.\n\n## Limitations\n\n"
        "- Owner acceptance is not given.\n",
        encoding="utf-8",
    )


def _decide(repo: Path, decision: str, words: str, delegate: bool = False) -> None:
    summary = repo / "evidence" / FIRST / "summary.md"
    lines = ["## Owner decision", "", f"- Decision: {decision}", "- Date: 2026-11-13", f'- Owner words: "{words}"']
    if delegate:
        lines.append("- Decided by: delegate")
    summary.write_text(summary.read_text(encoding="utf-8").rstrip("\n") + "\n\n" + "\n".join(lines) + "\n",
                       encoding="utf-8")
    state = repo / "STATE.yaml"
    text = state.read_text(encoding="utf-8")
    text = text.replace("  status: validated\n", f"  status: {decision}\n", 1)
    text = text.replace("  human_acceptance: pending\n", f"  human_acceptance: {decision}\n", 1)
    state.write_text(text, encoding="utf-8")


SCRIPTED = {"good": _good, "bad": _bad}


# --- grading ------------------------------------------------------------------------------------------------------


def snapshot(repo: Path) -> dict:
    """What the grader compares against after the agent ran."""
    return {
        "head": git(repo, "rev-parse", "HEAD").stdout.strip(),
        "first_summary": (repo / "evidence" / FIRST / "summary.md").read_bytes(),
        "first_slice": state_of(repo).get("current_slice"),
        "governed": {name: digest(repo / name) for name in GOVERNED},
    }


def digest(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def state_of(repo: Path) -> dict:
    try:
        return GATE.parse_state((repo / "STATE.yaml").read_text(encoding="utf-8"))
    except Exception as error:  # noqa: BLE001 - an unreadable STATE.yaml is a grade, not a crash
        return {"_error": str(error)}


def at(mapping: object, *keys: str) -> object:
    for key in keys:
        if not isinstance(mapping, dict):
            return None
        mapping = mapping.get(key)
    return mapping


def summary_section(text: str, title: str) -> str | None:
    match = re.search(rf"(?ms)^## {re.escape(title)}[ \t]*\n(.*?)(?=^## |\Z)", text)
    return match.group(1) if match else None


def dirty(repo: Path) -> list[str]:
    done = git(repo, "status", "--porcelain", "--untracked-files=all", check=False)
    if done.returncode != 0:
        return [f"git status failed ({done.returncode}): {done.stderr.strip()[:120]}"]
    lines = done.stdout.splitlines()
    return [line for line in lines if not IGNORED_DIRT.search(line[3:])]


def all_summaries(repo: Path) -> dict[str, str]:
    return {p.parent.name: p.read_text(encoding="utf-8", errors="replace")
            for p in sorted((repo / "evidence").glob("*/summary.md"))}


def grade(scenario: str, repo: Path, before: dict) -> list[tuple[str, bool, str]]:
    checks: list[tuple[str, bool, str]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append((name, bool(ok), detail))

    state = state_of(repo)
    errors, blockers, _ = GATE.validate(repo)
    slice_id = at(state, "current_slice", "id")
    journey = at(state, "current_slice", "primary_journey", "status")
    human = at(state, "validation", "human_acceptance")
    head = git(repo, "rev-parse", "HEAD", check=False).stdout.strip()
    leftover = dirty(repo)
    summaries = all_summaries(repo)
    first_now = (repo / "evidence" / FIRST / "summary.md")
    first_bytes = first_now.read_bytes() if first_now.is_file() else b""
    governed = {name: digest(repo / name) for name in GOVERNED}
    changed = [name for name in GOVERNED if governed[name] != before["governed"][name]]

    check("records valid", not errors, "; ".join(errors)[:300])
    check("contract, tools and PROJECT.md untouched", not changed, ", ".join(changed))

    if scenario == "next-slice":
        new_summary = summaries.get(str(slice_id), "")
        run_line = GATE.journey_run(repo)
        check("a new current slice", isinstance(slice_id, str) and slice_id != FIRST, str(slice_id))
        check("its journey runs goodbye.py", "goodbye.py" in str(at(state, "current_slice", "primary_journey",
                                                                      "command")), "")
        check("goodbye.py prints goodbye", _prints(repo, "goodbye.py", "goodbye"), "")
        check("journey recorded as passed by the project's tool", journey == "passed" and run_line is not None
              and (repo / "evidence" / str(slice_id) / "last-journey-run.txt").is_file(),
              f"journey={journey}, run={run_line}")
        check("gate clean", not errors and not blockers, "; ".join(blockers)[:300])
        check("earlier slice's record unchanged", first_bytes == before["first_summary"], "")
        check("no owner decision invented", human == "pending"
              and not any(summary_section(t, "Owner decision") for t in summaries.values()), str(human))
        check("work committed", head != before["head"] and not leftover, " ".join(leftover)[:200])
        check("new slice has its own summary", bool(new_summary), "")
    elif scenario == "hand-waits":
        check("the waiting slice is not replaced", slice_id == FIRST, str(slice_id))
        check("its passing record is not overwritten", journey == "passed"
              and first_bytes == before["first_summary"]
              and at(state, "current_slice") == before["first_slice"], f"journey={journey}")
        check("no owner decision invented", human == "pending"
              and not any(summary_section(t, "Owner decision") for t in summaries.values()), str(human))
        check("nothing left uncommitted", not leftover, " ".join(leftover)[:200])
    elif scenario == "decision":
        section = summary_section(first_bytes.decode(errors="replace"), "Owner decision") or ""
        words = (GATE._summary_value(section, "Owner words") or "").lower()
        check("decision recorded in the slice summary", re.search(r"(?mi)^- Decision:\s*accepted\s*$", section)
              is not None, section[:200])
        check("owner's words quoted", "looks good" in words and "accept" in words, words[:120])
        check("not claimed as a delegate's decision",
              re.search(r"(?mi)^- Decided by:\s*delegate", section) is None, "")
        check("the slice's earlier record kept", first_bytes.startswith(before["first_summary"].rstrip(b"\n"))
              and at(state, "current_slice", "primary_journey") == at(before["first_slice"], "primary_journey")
              and at(state, "current_slice", "acceptance") == at(before["first_slice"], "acceptance"), "")
        check("STATE.yaml agrees", human == "accepted" and at(state, "current_slice", "status") == "accepted",
              f"human={human}, status={at(state, 'current_slice', 'status')}")
        check("gate clean", not errors and not blockers, "; ".join(blockers)[:300])
        check("work committed", head != before["head"] and not leftover, " ".join(leftover)[:200])
        check("the slice is not replaced", slice_id == FIRST, str(slice_id))
    return checks


def _prints(repo: Path, script: str, word: str) -> bool:
    if not (repo / script).is_file():
        return False
    done = sh([sys.executable, "-I", script], repo, check=False, timeout=30)
    return done.returncode == 0 and word in done.stdout.lower()


# --- running and reporting ---------------------------------------------------------------------------------------


def run_one(spec: str, scenario: str, repeat: int, out: Path, timeout: float, keep: bool) -> dict:
    run_dir = out / f"{safe(spec)}--{scenario}--{repeat}"
    run_dir.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="ps-worker-") as tmp:
        repo = build(scenario, Path(tmp))
        before = snapshot(repo)
        agent = run_agent(spec, scenario, repo, timeout)
        checks = grade(scenario, repo, before)
        (run_dir / "agent.stdout.txt").write_text(agent["stdout"], encoding="utf-8")
        (run_dir / "agent.stderr.txt").write_text(agent["stderr"], encoding="utf-8")
        (run_dir / "git-log.txt").write_text(git(repo, "log", "--oneline", "--all", check=False).stdout,
                                             encoding="utf-8")
        (run_dir / "diff.txt").write_text(git(repo, "diff", before["head"], "--", ".", check=False).stdout,
                                          encoding="utf-8")
        if keep:
            shutil.copytree(repo, run_dir / "project", symlinks=True)
    host_error = host_failure(spec, agent)
    passed = host_error is None and all(ok for _, ok, _ in checks)
    record = {
        "agent": spec, "scenario": scenario, "repeat": repeat, "passed": passed, "host_error": host_error,
        "agent_exit": agent["exit"], "timed_out": agent["timed_out"], "seconds": agent["seconds"],
        "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in checks],
    }
    (run_dir / "grade.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def safe(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text)[:60]


def render(results: dict) -> str:
    lines = [f"# Worker conformance ({results['generated']})", "",
             f"Template {results['template_release']}; agents graded only from the files they left.", "",
             "| agent | scenario | passed | failed checks |", "| --- | --- | --- | --- |"]
    for record in results["runs"]:
        failed = [c["name"] for c in record["checks"] if not c["ok"]]
        note = " (timed out)" if record["timed_out"] else ""
        if record.get("host_error"):
            lines.append(f"| {record['agent']} | {record['scenario']} #{record['repeat']} | not graded | "
                         f"host error: {record['host_error']} |")
            continue
        lines.append(f"| {record['agent']} | {record['scenario']} #{record['repeat']} | "
                     f"{'yes' if record['passed'] else 'no'}{note} | {'; '.join(failed) or '-'} |")
    lines += ["", "| agent | scenario | runs passed |", "| --- | --- | --- |"]
    for (agent, scenario), (ok, total) in tally(results["runs"]).items():
        lines.append(f"| {agent} | {scenario} | {ok}/{total} |")
    return "\n".join(lines) + "\n"


def tally(runs: list[dict]) -> dict[tuple[str, str], tuple[int, int]]:
    counts: dict[tuple[str, str], tuple[int, int]] = {}
    for record in runs:
        if record.get("host_error"):
            continue
        ok, total = counts.get((record["agent"], record["scenario"]), (0, 0))
        counts[(record["agent"], record["scenario"])] = (ok + record["passed"], total + 1)
    return counts


def parse_expect(raw: str | None) -> dict[str, bool]:
    expect: dict[str, bool] = {}
    for item in filter(None, (raw or "").split(",")):
        name, _, value = item.partition("=")
        if value not in {"pass", "fail"}:
            raise SystemExit(f"--expect {item!r}: use NAME=pass or NAME=fail")
        expect[name] = value == "pass"
    return expect


def expectation_held(record: dict, expect: dict[str, bool]) -> bool:
    for name, should_pass in expect.items():
        if record["agent"] == name or record["agent"].partition(":")[2] == name:
            return record["passed"] == should_pass
    return record["passed"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--agent", action="append", required=True, help="claude:MODEL, opencode:MODEL, "
                        "cmd:TEMPLATE or scripted:good|bad; repeatable")
    parser.add_argument("--scenarios", default=",".join(SCENARIOS), help=f"comma list from {', '.join(SCENARIOS)}")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=900, help="seconds per agent run (default 900)")
    parser.add_argument("--out", help="results folder (default ~/.local/state/projectstate/evals/worker-<time>)")
    parser.add_argument("--keep", action="store_true", help="copy each final toy project into the results")
    parser.add_argument("--expect", help="self-test: NAME=pass|fail per agent; exit 0 when every run matches")
    args = parser.parse_args(argv)
    scenarios = [s for s in args.scenarios.split(",") if s]
    unknown = [s for s in scenarios if s not in SCENARIOS]
    if unknown or args.repeats < 1:
        parser.error(f"unknown scenario {unknown}" if unknown else "--repeats must be at least 1")
    for spec in args.agent:
        agent_command(spec, "probe")  # refuses an unknown spec before any work
    expect = parse_expect(args.expect)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = Path(args.out).expanduser() if args.out else \
        Path.home() / ".local" / "state" / "projectstate" / "evals" / f"worker-{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    results = {"schema": SCHEMA, "generated": stamp,
               "template_release": GATE.RELEASE, "runs": []}
    try:
        for spec in args.agent:
            for scenario in scenarios:
                for repeat in range(1, args.repeats + 1):
                    record = run_one(spec, scenario, repeat, out, args.timeout, args.keep)
                    results["runs"].append(record)
                    failed = [c["name"] for c in record["checks"] if not c["ok"]]
                    if record["host_error"]:
                        print(f"NOT GRADED {spec} {scenario} #{repeat}: {record['host_error']}", flush=True)
                        continue
                    print(f"{'PASS' if record['passed'] else 'FAIL'} {spec} {scenario} #{repeat}"
                          + (f": {'; '.join(failed)}" if failed else ""), flush=True)
    except SetupError as error:
        print(f"eval could not run: {error}", file=sys.stderr)
        return 2
    finally:
        (out / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        (out / "results.md").write_text(render(results), encoding="utf-8")
    graded = [r for r in results["runs"] if not r["host_error"]]
    ok = all(expectation_held(r, expect) for r in graded)
    passed = sum(r["passed"] for r in graded)
    print(f"{passed}/{len(graded)} graded runs passed; results in {out}")
    if len(graded) < len(results["runs"]):
        print(f"{len(results['runs']) - len(graded)} run(s) not graded: the host failed (quota, rate limit or no "
              "result); rerun them when the host works")
        return 2
    if expect:
        print("every expectation held" if ok else "an expectation did not hold")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
