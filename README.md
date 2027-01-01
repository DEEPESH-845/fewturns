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

**A little: about 4% per task in the latest test, with 24% fewer requests.** Ten tasks (documents, code and
long conversations), three runs each with and without fewturns, Claude Code on Sonnet at medium effort, graded by scripts:

| Round | Tasks passed (without / with) | Requests | Median cost per task |
|---|---|---|---|
| 1. First version, 6 tasks | 12/12, 12/12 | 63 to 47 | **22% higher** |
| 2. Thumbnails for unflagged pages, warm-up run per arm | 12/12, 12/12 | 62 to 47 | **12% lower** |
| 3. Version 0.1.0, 10 tasks, 3 runs each | 30/30, 30/30 | 157 to 119 | **4% lower** |

Round 3 by task, average cost per run:

| Task | Without | With | Requests |
|---|---|---|---|
| Review a PDF | $0.070 | $0.044 | 4.7 to 3.0 |
| Fix slides (LaTeX) | $0.072 | $0.061 | 6.3 to 3.0 |
| Fit a CV on one page (LaTeX) | $0.075 | $0.065 | 6.7 to 4.0 |
| Refactor code | $0.052 | $0.044 | 4.7 to 4.0 |
| Fix slides, long conversation | $0.315 | $0.296 | 5.7 to 3.0 |
| Fix a backend and frontend | $0.051 | $0.050 | 5.0 to 4.7 |
| Fix code bugs | $0.042 | $0.041 | 4.3 to 4.0 |
| Fix a report (LaTeX) | $0.076 | $0.076 | 4.7 to 3.7 |
| Fix code bugs, long conversation | $0.281 | $0.283 | 4.0 to 4.0 |
| Fix a PowerPoint deck | $0.085 | $0.090 | 6.3 to 6.3 |

It helps most when the agent has to look at pages. When it saves no turns, it can cost slightly more.

<details>
<summary><strong>Read these results with care</strong></summary>

- **Small sample.** Three runs per task is still few, and differences of a cent or less may be chance.
- **One run flatters the PDF result.** One PDF run without fewturns cost $0.096, against $0.056 and $0.059 for the
  other two. Leaving it out, fewturns was about 23% cheaper on that task instead of 37%.
- **Long conversations.** Each long task sends about 50,000 extra tokens once at the start, which makes up most of
  its cost. The slides task saved about 2 cents and the code task saved nothing.
- **Rounds differ.** Round 1 sent every page at full size, and some runs paid for a cold prompt cache. Round 2 fixed
  both and reused the same tasks. Both gave the instructions in the system prompt and ran `code` as a shell command.
  Round 3 used the MCP server, with both tools. On the six original tasks alone, it was 8% cheaper.
- **One grade was corrected.** The script first failed a round 3 run without fewturns, because LaTeX had hyphenated a word
  it searched for. The output was right, so the script was fixed and all six runs of that task were graded again.
- **Not measured.** Web pages have no task, and the plugin itself was not tested, only its MCP server.

</details>

<details>
<summary><strong>Reproduce it</strong></summary>

This spends real usage: round 3 cost about $6.60. Each session is capped at $1.

```bash
uv venv && uv pip install -e . pytest ruff python-pptx
.venv/bin/python bench/bench.py check
.venv/bin/python bench/bench.py run results 3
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
- `code` shares a limit on running checks with every other `code` on the machine (a third of the cores, at
  least 3), so parallel agents queue. `--timeout` starts when a check starts, not while it waits.
- Blood is pre-alpha and changes often. Support was tested with 0.0.25.
- macOS and Linux only.

## Contributing

Adding a checker for another language is a good first change. See [CONTRIBUTING.md](https://github.com/DEEPESH-845/fewturns/blob/main/CONTRIBUTING.md).

## License

[MIT](https://github.com/DEEPESH-845/fewturns/blob/main/LICENSE)
