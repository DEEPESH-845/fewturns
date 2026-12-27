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
| Web page (`.html` or a localhost address) | start a browser, screenshot desktop, screenshot phone, read each | `look`: every screen at both widths, script errors, and what is too wide; then changes only |
| Code (npm scripts, tsc, pytest, ruff, mypy, pyright, Go, Cargo) | typecheck, lint, test, open the failing file | `code`: all of them together, with the failing source lines |

- `look` checks every page for overfull lines, overlapping text and text off the page.
- Pages it does not show are always listed. Ask for any page with `pages`.
- For a web page, `look` shows a built file or a running dev server. It does not run your build.
- `code` decides pass or fail from exit status only, and links the full log of any failure.

## Install

Needs Python 3.10+ and [poppler](https://poppler.freedesktop.org/) (`brew install poppler`).
LaTeX needs a TeX engine, plus `bibtex` or `biber` if the document has a bibliography. Web pages need Chrome, Chromium or Edge.
Rendering PPTX needs LibreOffice; without it you get slide text and structural checks, clearly marked as not rendered.

As a Claude Code plugin, with [uv](https://docs.astral.sh/uv/) installed:

```bash
claude plugin marketplace add DEEPESH-845/fewturns
claude plugin install fewturns@fewturns
```

This adds the `look` and `code` tools and tells Claude when to use them.

For the command line, or another MCP client, install the program itself. The server command is `fewturns mcp`:

```bash
uv tool install git+https://github.com/DEEPESH-845/fewturns
fewturns doctor     # what is missing, and how to install it
```

Use one or the other in Claude Code. With both, it loads the same tools twice.

## See your own numbers

```bash
fewturns stats --days 30
```

It counts how many of your Claude Code requests made a single tool call, and how many tokens they
re-sent. It reads the history on your machine and sends nothing. Not every lone call could have been
combined, so treat it as an upper limit.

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
- Two runs per task is a small sample. One of the six tasks (`code-bugs`) still cost more: it took
  4 requests in every run with or without fewturns, so no turn was saved, and the tool description
  and instructions added about 1,700 tokens to the cache. Short tasks can cost more.
- These runs used an earlier setup: only `look` was a tool, `code` was a shell command, and the
  instructions sat in the system prompt. The current setup has not been measured.
- Savings should grow in long conversations, where each avoided request re-reads more.
  That is a calculation, not a measurement.
- PDF-only, PPTX and long-conversation tasks are in the benchmark but have not been run yet.
  Web pages have no task.

Reproduce it (this spends real usage; each session is capped at $1):

```bash
uv venv && uv pip install -e . pytest ruff python-pptx
.venv/bin/python bench/bench.py check
.venv/bin/python bench/bench.py run results 2
.venv/bin/python bench/bench.py run results-new 3 pdf-only,pptx,long-code-bugs,long-doc-slides
```

## Safety

- LaTeX is compiled with shell escape off, in a temp folder. Your PDF is never overwritten.
- `code` runs your project's own scripts, so use it only on projects you trust. It skips
  scripts containing `--fix`, `--write` or `--watch`.
- No telemetry, and fewturns itself makes no network calls. The tools it runs might: Tectonic
  downloads missing LaTeX packages, and a web page loads its own fonts and scripts.
- `look` opens local files and localhost addresses only, in a fresh browser profile without your logins.
- Built files and logs stay in a private temp folder and are deleted once they are a day old,
  the next time fewturns runs.

## Limits

- Overlap detection reads text positions. It cannot see clipped images or poor contrast.
- Web pages are not checked for overlapping text. A page that keeps moving looks changed every time.
  At most 12 screens are captured per width.
- `code` looks in the given folder and its direct children.
- macOS and Linux only.

MIT licensed.
