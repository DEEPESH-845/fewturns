# Contributing

Bug reports and pull requests are welcome.

## Set up

```bash
git clone https://github.com/DEEPESH-845/fewturns && cd fewturns
uv venv && uv pip install -e . pytest ruff
.venv/bin/pytest -q
```

Tests that need LaTeX, poppler or Chrome are skipped when those are missing. CI runs on Linux and macOS.

## Add a checker

Checkers live in `find_checks` in `fewturns.py`. A good one:

1. Is found from a file the project already has, such as `go.mod`. There is no fewturns config file.
2. Never edits the project, and never watches.
3. Passes or fails by exit status only.
4. Reports `configured but not installed` when its program is missing.
5. Is safe to run beside the others. If its commands disturb each other, make them one check, as Blood does.

Add its file extension to `excerpts` so failures come with source lines, add a test, and add it to the table in the README.

## Pull requests

- Keep each one to a single change, with a test for new behaviour.
- The only Python dependency is Pillow. Please open an issue before adding another.
- For a claim about saved turns or cost, include the `bench/bench.py` results, also when they are bad.
