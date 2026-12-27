<p align="center">
  <img src="https://raw.githubusercontent.com/DEEPESH-845/fewturns/main/docs/hero.jpg" alt="A yellow van climbs a mountain road with five numbered bends while a red cable car goes straight to the lodge at the top. Text: Your coding agent is taking the long road up." width="100%">
</p>

<h1 align="center">fewturns</h1>

<p align="center">Finish the edit, build, check, look loop in <strong>one</strong> agent turn.</p>

<p align="center">
  <a href="https://github.com/DEEPESH-845/fewturns/actions/workflows/test.yml"><img src="https://github.com/DEEPESH-845/fewturns/actions/workflows/test.yml/badge.svg?branch=main" alt="Test status"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-14203c" alt="Python 3.10 or later">
  <img src="https://img.shields.io/badge/macOS%20%7C%20Linux-14203c" alt="macOS and Linux">
  <a href="https://github.com/DEEPESH-845/fewturns/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-MIT-14203c" alt="MIT license"></a>
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#what-it-does">What it does</a> ·
  <a href="#does-it-save-money">Results</a> ·
  <a href="#safety">Safety</a> ·
  <a href="#limits">Limits</a>
</p>

Coding agents re-send the whole conversation on every turn. In one developer's 30 days of
Claude Code (4,456 requests), **76% of requests made a single tool call**, and each re-sent about
**238,000 tokens**. Compressing a command's output leaves that cost in place. Taking fewer turns removes it.

## What it does

fewturns gives your agent two tools.

| Tool | Checks | Instead of | You get |
|---|---|---|---|
| **`look`** | PDF, LaTeX, PPTX | compile, `pdfinfo`, `pdftoppm`, read page, read page... | One report, plus images of **changed pages only** |
| **`look`** | Web pages (`.html` or localhost) | start a browser, screenshot desktop, screenshot phone, read each | Every screen at both widths, script errors, and what is too wide; then changes only |
| **`code`** | npm scripts, tsc, pytest, ruff, mypy, pyright, Go, Cargo, [Blood](https://blood-lang.org) | typecheck, lint, test, open the failing file | All of them together, with the failing source lines |

A failing `fewturns code` run looks like this (trimmed):

```text
$ fewturns code
FAIL pytest (0.1s, exit 1)
FAIL ruff (0.0s, exit 1)

=== pytest
test_cart.py:5: in test_total
    assert total([2, 3]) == 5
E   assert 4 == 5

=== ruff
test_cart.py:1:8: F401 `os` imported but unused
--- test_cart.py
    1> import os
    2  from cart import total
```

**Good to know**

- `look` checks every page for overfull lines, overlapping text and text off the page. Flagged pages come back large, the rest as thumbnails.
- Pages it does not show are always listed. Ask for any page with `pages`.
- For a web page, `look` shows a built file or a running dev server. It does not run your build.
- `code` decides pass or fail from exit status only, and links the full log of any failure.

## Install

You need Python 3.10+, [uv](https://docs.astral.sh/uv/) and [poppler](https://poppler.freedesktop.org/) (`brew install poppler`).

### Claude Code plugin

```bash
claude plugin marketplace add DEEPESH-845/fewturns
claude plugin install fewturns@fewturns
```

This adds the `look` and `code` tools and tells Claude when to use them.

### Command line, or another MCP client

```bash
uv tool install git+https://github.com/DEEPESH-845/fewturns
fewturns doctor     # what is missing, and how to install it
```

The MCP server command is `fewturns mcp`.

In Claude Code, use the plugin or your own MCP setup, not both. With both, it loads the same tools twice.

### Extras for some file types

| To view | Also install |
|---|---|
| LaTeX | A TeX engine, plus `bibtex` or `biber` if the document has a bibliography |
| Web pages | Chrome, Chromium or Edge |
| PPTX | LibreOffice. Without it you get slide text and structural checks, clearly marked as not rendered |

## See your own numbers

```bash
fewturns stats --days 30
```

It counts how many of your Claude Code requests made a single tool call, and how many tokens they
re-sent. It reads the history on your machine and sends nothing. Not every lone call could have been
combined, so treat it as an upper limit.

## Does it save money?

**In a small test, yes: about 12% per task.** Six tasks (3 LaTeX, 3 code), two runs each
with and without fewturns, Claude Code on Sonnet at medium effort, graded by scripts:

| Round | Tasks passed (without / with) | Requests | Median cost per task |
|---|---|---|---|
| 1. First version | 12/12, 12/12 | 63 to 47 | **22% higher** |
| 2. Thumbnails for unflagged pages, warm-up run per arm | 12/12, 12/12 | 62 to 47 | **12% lower** |

The sample is small, one of the six tasks still cost more, and the current setup has not been measured.

<details>
<summary><strong>Read these results with care</strong></summary>

- **Not independent.** Round 1 failed because `look` sent every page at full size, and because some runs paid
  for a cold prompt cache. Both were fixed, and round 2 reused the same tasks, so it is
  not an independent confirmation.
- **Small sample.** Two runs per task is a small sample. One of the six tasks (`code-bugs`) still cost more: it took
  4 requests in every run with or without fewturns, so no turn was saved, and the tool description
  and instructions added about 1,700 tokens to the cache. Short tasks can cost more.
- **Earlier setup.** These runs used an earlier setup: only `look` was a tool, `code` was a shell command, and the
  instructions sat in the system prompt. The current setup has not been measured.
- **Long conversations.** Savings should grow in long conversations, where each avoided request re-reads more.
  That is a calculation, not a measurement.
- **Not run yet.** PDF-only, PPTX and long-conversation tasks are in the benchmark but have not been run yet.
  Web pages have no task.

</details>

<details>
<summary><strong>Reproduce it</strong></summary>

This spends real usage; each session is capped at $1.

```bash
uv venv && uv pip install -e . pytest ruff python-pptx
.venv/bin/python bench/bench.py check
.venv/bin/python bench/bench.py run results 2
.venv/bin/python bench/bench.py run results-new 3 pdf-only,pptx,long-code-bugs,long-doc-slides
```

</details>

## Safety

- **Your files:** LaTeX is compiled with shell escape off, in a temp folder. Your PDF is never overwritten.
- **Your scripts:** `code` runs your project's own scripts, so use it only on projects you trust. It skips
  scripts containing `--fix`, `--write` or `--watch`.
- **Network:** no telemetry, and fewturns itself makes no network calls. The tools it runs might: Tectonic
  downloads missing LaTeX packages, and a web page loads its own fonts and scripts.
- **Browser:** `look` opens local files and localhost addresses only, in a fresh browser profile without your logins.
- **Cleanup:** built files and logs stay in a private temp folder and are deleted once they are a day old,
  the next time fewturns runs.

## Limits

- Overlap detection reads text positions. It cannot see clipped images or poor contrast.
- Web pages are not checked for overlapping text. A page that keeps moving looks changed every time.
  At most 12 screens are captured per width.
- `code` looks in the given folder and its direct children.
- Blood is pre-alpha and changes often. Support was tested with 0.0.25.
- macOS and Linux only.

## Contributing

Adding a checker for another language is a good first change. See [CONTRIBUTING.md](https://github.com/DEEPESH-845/fewturns/blob/main/CONTRIBUTING.md).

## License

[MIT](https://github.com/DEEPESH-845/fewturns/blob/main/LICENSE)
