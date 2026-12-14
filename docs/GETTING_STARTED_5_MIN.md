# ProjectState in five minutes

## 1. Generate or adopt

Clone the template repository first (requires Python 3.11+ and Git):

```bash
git clone https://github.com/lennertvhoy/ProjectState_Template.git
cd ProjectState_Template
```

New project:

```bash
python3 scripts/init_template.py new --name "Your Project" --target /path/to/your-project
```

Existing project:

```bash
python3 scripts/init_template.py adopt --name "Your Project" --target /path/to/your-project --dry-run
python3 scripts/init_template.py adopt --name "Your Project" --target /path/to/your-project
```

The default profile is `core`. Adoption preserves the existing product README.
`--target` must not contain `..`; the generator refuses such a path.

## 2. Confirm the project contract

Switch into your generated or adopted project directory (`cd /path/to/your-project`) and open `PROJECT.md`. Replace the honest placeholders with:

- the primary user;
- one observable outcome;
- current scope and non-goals;
- durable product constraints.

The human owns these choices. An agent can draft them, but cannot approve them.

## 3. Define one slice

Open `STATE.yaml`. Keep one current slice. Its primary journey should be the
smallest representative path that would convince the user the slice works.

For example:

> Clean checkout → documented start command → browser opens → user completes one
> real operation → result survives restart.

If users install a package, start from that package in the intended clean
environment. Record its identity and setup in the evidence summary. A source
checkout or a preconfigured development machine can hide missing package files.

Do not begin with the broad test suite. Try this journey early enough that a bad
packaging or architecture assumption is cheap to change.

## 4. Record bounded evidence

Put the exact command and environment in `STATE.yaml`, then run the journey tool from inside your project directory so it executes the command and records what happened:

```bash
cd /path/to/your-project
python3 scripts/projectstate_verify.py --run
```

It writes the result and exit code into `STATE.yaml` and
`evidence/bootstrap-001/summary.md` (`bootstrap-001` is the default starter task ID created by `init_template.py`), and marks the slice `validated` when the
journey passes. Do not type a result by hand. Only a journey that cannot be a
command (it needs a person's eyes) is recorded by hand, with the reason under
`## Limitations`. Artifacts and limitations are yours to fill in.

## 5. Run the outcome gate

```bash
python3 scripts/projectstate_gate.py
```

A new scaffold initially returns `OUTCOME NOT VALIDATED`. That is correct until
the real journey passes. Passing tests cannot overrule it.

A successful gate prints `RECORDED OUTCOME VALIDATED`. It checks the records;
it does not run the journey or authenticate the human's acceptance.

If the same delivery boundary fails twice, fill the simplification review in
`STATE.yaml`: reconsider the assumption, remove a moving part, and name the
smallest rerun.

Select `--profile hardened` only when a real security, compliance, or delivery
obligation justifies the overlay.

For a runnable failure-and-recovery lesson, use the [worked example](WORKED_EXAMPLE.md).
