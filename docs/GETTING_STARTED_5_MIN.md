# ProjectState in five minutes

## 1. Generate or adopt

Use Git and Python 3.11 through 3.14. In Bash, clone the template and choose a project directory next to it.

```bash
git clone https://github.com/lennertvhoy/ProjectState_Template.git
cd ProjectState_Template
project="$(dirname "$PWD")/your-project"
```

For a new project, run this command.

```bash
python3 scripts/init_template.py new --name "Your Project" --target "$project"
```

If you already have a project in that directory, use these commands instead.

```bash
python3 scripts/init_template.py adopt --name "Your Project" --target "$project" --dry-run
python3 scripts/init_template.py adopt --name "Your Project" --target "$project"
```

The default profile is `core`. Adoption preserves the existing product README.
The generator rejects any `--target` path containing a `..` component.

## 2. Confirm the project contract

Run `cd "$project"` and open `PROJECT.md`. Replace the placeholders with the
primary user, one observable outcome, the scope, any exclusions and the
constraints that apply throughout the project.

The human owns these choices. An agent can draft them, but cannot approve them.

## 3. Define one slice

Open `STATE.yaml`. Keep one current slice. Its primary journey should be the
smallest representative path that would convince the user the slice works.

For a notes app, start from a clean checkout, launch the app, save a note,
restart and check that the note is still there.

If users install a package, start from that package in the intended clean
environment. Record its identity and setup in the evidence summary. A source
checkout or a preconfigured development machine can hide missing package files.

Do not begin with the broad test suite. Try this journey early enough that a bad
packaging or architecture assumption is cheap to change.

## 4. Record bounded evidence

Review the command and environment in `STATE.yaml`. Run the journey tool from the project directory to record what happens.

```bash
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

A successful gate prints `RECORDED OUTCOME VALIDATED`. The gate reads the
records. It cannot run the journey or authenticate the owner’s acceptance.

If the same step fails twice, record a simplification review in `STATE.yaml`.
Reconsider the assumption, remove a moving part and name the smallest rerun.

Select `--profile hardened` only when a real security, compliance, or delivery
obligation justifies the overlay.

For a runnable failure-and-recovery lesson, use the [worked example](WORKED_EXAMPLE.md).
