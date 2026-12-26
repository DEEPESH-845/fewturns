# fewturns

Finish the edit, build, check, look loop in **one** agent turn.

Coding agents re-send the whole conversation on every turn. In one developer's
30 days of Claude Code (4,456 requests), 76% of requests made a single tool call
and each re-sent about 238,000 tokens. Compressing a command's output leaves
that cost in place. Taking fewer turns removes it.

## What it does

| | Usual turns | With fewturns |
|---|---|---|
| PDF, LaTeX, PPTX | compile, `pdfinfo`, `pdftoppm`, read page, read page... | `look`: one report plus images of **changed pages only**, flagged ones large and the rest as thumbnails |
| Code (npm scripts, tsc, pytest, ruff, mypy, pyright, Go, Cargo) | typecheck, lint, test, open the failing file | `fewturns code`: all of them together, with the failing source lines |

- `look` checks every page for overfull lines, overlapping text and text off the page.
- Pages it does not show are always listed. Ask for any page with `pages`.
- `code` decides pass or fail from exit status only, and links the full log of any failure.

## Install

Needs Python 3.10+ and [poppler](https://poppler.freedesktop.org/) (`brew install poppler`).
LaTeX needs a TeX engine, plus `bibtex` or `biber` if the document has a bibliography. Rendering PPTX needs LibreOffice; without it you get
slide text and structural checks, clearly marked as not rendered.

```bash
uv tool install git+https://github.com/DEEPESH-845/fewturns
claude mcp add --scope user fewturns -- fewturns mcp
```

Then add to `CLAUDE.md`:

```
View PDF, LaTeX and PPTX files with the fewturns `look` tool.
After code edits run `fewturns code` once instead of separate typecheck, lint and test commands.
Make independent reads in one turn.
```

## Does it save money?

In a small test, yes: about 12% per task. Six tasks (3 LaTeX, 3 code), two runs each
with and without fewturns, Claude Code on Sonnet at medium effort, graded by scripts:

| Round | Tasks passed (without / with) | Requests | Median cost per task |
|---|---|---|---|
| 1. First version | 12/12, 12/12 | 63 to 47 | **22% higher** |
| 2. Thumbnails for unflagged pages, warm-up run per arm | 12/12, 12/12 | 62 to 47 | **12% lower** |

Read this with care:

- Round 1 failed because `look` sent every page at full size, and because some runs paid
  for a cold prompt cache. Both were fixed, and round 2 reused the same tasks, so it is
  not an independent confirmation.
- Two runs per task is a small sample. One of the six tasks (`code-bugs`) still cost more.
- Savings should grow in long conversations, where each avoided request re-reads more.
  That is a calculation, not a measurement.
- PDF-only and PPTX tasks were not benchmarked.

Reproduce it (this spends real usage; each session is capped at $1):

```bash
uv venv && uv pip install -e . pytest ruff
.venv/bin/python bench/bench.py check
.venv/bin/python bench/bench.py run results 2
```

## Safety

- LaTeX is compiled with shell escape off, in a temp folder. Your PDF is never overwritten.
- `code` runs your project's own scripts, so use it only on projects you trust. It skips
  scripts containing `--fix`, `--write` or `--watch`.
- No telemetry, and fewturns itself makes no network calls. The tools it runs might: Tectonic
  downloads missing LaTeX packages.
- Built files and logs stay in a private temp folder and are deleted once they are a day old,
  the next time fewturns runs.

## Limits

- Overlap detection reads text positions. It cannot see clipped images or poor contrast.
- `code` looks in the given folder and its direct children.
- macOS and Linux only.

MIT licensed.
