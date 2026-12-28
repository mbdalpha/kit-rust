# Local check cache

## Behavior

`tools.CheckCache.RunChecks` runs the repository checks whose inputs changed since they last passed.
It uses the same commands as the pull request workflows.
It remembers only passes. A failed check runs again and shows its findings again.

Each check has one of these units:

- `Tree`: any changed input repeats the complete check. Examples: `Paths`, `Mypy`, `Zizmor`.
- `File`: only changed files run again. Examples: `Black`, `Bandit`, `Dlint`, `Steering`, `Rationale`.
- `Imports`: a file runs again when it or any file in its import closure changed. Example: `Pyright`.

Every key contains the check definition, the tool settings, `uv.lock`, the installed package versions, the Python version, and the settings in environment variables.
A `Tree` key contains the path, the index entry and the content of every input.
The runner reads the tree again after each check. It stores no result for a file that changed during the run.

`--tests PATH` runs test modules with the [recorded dependencies](../QueueTestReuse.md) that the merge queue uses.
A module is skipped only while every file and folder that it used is unchanged, for at most seven days.

## Usage

```sh
uv run python -m tools.CheckCache.RunChecks
uv run python -m tools.CheckCache.RunChecks Black Pyright
uv run python -m tools.CheckCache.RunChecks --tests tests/Policy
```

`--workers` sets the number of parallel tool processes. The default is two.
The results are in `KitChecks` inside the common git folder, so all worktrees share them. Delete that folder to start again.
Run `python -m tools.TestShards.Reuse.Child.InstallHook` once in the environment to also reuse tests that start Python programs.

## Limits

This cache is local. No workflow reads or writes it, and continuous integration still runs every check.
`actionlint`, Semgrep, Checkov and the scans that need other downloads are not in the table.
`Mypy` always checks the complete tree, with its own incremental cache.
A changed file under `src` repeats most tests, because the recorded import links of one process reach most of the converter.
