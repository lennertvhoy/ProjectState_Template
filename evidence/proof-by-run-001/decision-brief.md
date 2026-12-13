# Decision brief: proof-by-run-001 (release 6.5.0)

Prepared 2026-11-13 by an unattended Claude session. Nothing below is decided; the
choice is yours. It blocks nothing: work goes on either way.

## What you are deciding

Whether release 6.5.0 is what you wanted: an agent records the journey with a tool
(`scripts/projectstate_verify.py --run`) instead of typing "passed", and a slice
proven that way may be followed by the next one while your decision is still open.
It was released on 2026-11-11 and 15 of your projects already run it.

## Options

| choice | what it means | what it costs |
|---|---|---|
| **accept** (recommended) | "6.5.0 is right; keep it." | Nothing. |
| waive | "Close it; I am not vouching for it." | Nothing. Honest if you do not want to look. |
| reject | "6.5.0 is wrong." | A new release that undoes it, plus updating 15 projects. Hours of agent work, without Claude after 14 Nov. |

Why accept: you asked for it ("proceed optimally", 2026-11-11); the slice's journey
passed again on 2026-11-13 (`python3 -B scripts/test_proof_by_run.py`, 0 failed
checks); 12 of 12 measured agent sessions kept every rule; the fleet runs it today.
What is not proven: that it makes agents better (no regression shown, no gain shown).

## One line to run

```bash
cd <repo-root> && python3 scripts/projectstate_decide.py . accept "accept" --slice proof-by-run-001
```

Replace `accept "accept"` with `waive "waive"` or `reject "<why>"` for the other
choices. Or say the word to any agent in this folder; it runs that line for you.
