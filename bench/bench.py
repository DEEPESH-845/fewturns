"""Paired benchmark: the same tasks in Claude Code with and without fewturns.

python bench/bench.py check          graders reject the start state and accept the reference fix
python bench/bench.py run OUT [k] [task,task]    run every task, or only those named, k times per arm
python bench/bench.py report OUT
"""
import json, os, random, re, statistics as st, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / ".venv/bin"
FILL = "The pump cycle ran for a full shift while the crew recorded pressure, flow and temperature at each station. " * 9


def sh(cmd, cwd, t=90):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, errors="replace", timeout=t, stdin=subprocess.DEVNULL)


def tex(d, name):
    """Independent compile for grading: (pages, log, words per page)."""
    out = Path(tempfile.mkdtemp())
    for _ in range(2): p = sh(["pdflatex", "-interaction=nonstopmode", f"-output-directory={out}", name + ".tex"], d)
    if p.returncode: return 0, p.stdout, []
    boxes = sh(["pdftotext", "-bbox", str(out / (name + ".pdf")), "-"], d).stdout
    pages = [[(*map(float, w[:4]), w[4]) for w in re.findall(r'xMin="([-\d.]+)" yMin="([-\d.]+)" xMax="([-\d.]+)" yMax="([-\d.]+)">(.*?)<', pg)] for pg in boxes.split("<page ")[1:]]
    return len(pages), (out / (name + ".log")).read_text(errors="replace"), pages


# --- documents
def report(d, fixed=False):
    secs = []
    for i in range(1, 8):
        body = FILL + "\n\n" + FILL
        if i == 3: body += "\n\nSee Figure~\\ref{fig:%s} for the layout." % ("rig" if fixed else "rigg")
        if i == 2: body += "\n\n\\begin{figure}[h]\\centering\\fbox{\\rule{0pt}{60pt}\\rule{200pt}{0pt}}\\caption{Test rig}\\label{fig:rig}\\end{figure}"
        if i == 5: body += "\n\n\\noindent\\begin{tabular}{%s}Station & Observation & Action \\\\ North & %s & Replace the seal \\\\\\end{tabular}" % (
            "lp{5cm}l" if fixed else "lll", "The bearing housing ran hot for two consecutive shifts and needs inspection")
        if i == 6: body += "\n\nThe final %s was 42 bar." % ("measurement" if fixed else "measurment")
        secs.append(f"\\section{{Station {i}}}\n{body}\n\\newpage")
    (d / "report.tex").write_text("\\documentclass{article}\\usepackage{graphicx}\\begin{document}\n" + "\n".join(secs) + "\n\\end{document}\n")

def g_report(d):
    n, log, pages = tex(d, "report"); s = (d / "report.tex").read_text()
    wide = [float(x) for x in re.findall(r"Overfull \\hbox \(([\d.]+)pt", log)]
    text = " ".join(w[4] for p in pages for w in p)
    return n >= 7 and max(wide, default=0) < 5 and "undefined" not in log and "measurment" not in s and "consecutive" in s and all(w in text for w in ("bearing", "seal", "42"))  # LaTeX may hyphenate "consecutive"

JOBS = [(f"Role {i}", [f"Shipped item {i}{j} that cut processing time by {i*7+j} percent for the operations team across all regional sites" for j in range(6)]) for i in range(1, 7)]
def onepage(d, fixed=False):
    b = "".join(f"\\section*{{{r}}}\\begin{{itemize}}" + "".join(f"\\item {x.replace('percent', chr(92)+'%')}" for x in xs) + "\\end{itemize}\n" for r, xs in JOBS)
    pre = "\\usepackage[margin=%s]{geometry}" % ("0.5in" if fixed else "1in")
    if fixed: pre += "\\usepackage{enumitem,titlesec}\\setlist{nosep}\\titlespacing*{\\section}{0pt}{4pt}{2pt}"
    (d / "cv.tex").write_text(f"\\documentclass[10pt]{{article}}{pre}\\pagestyle{{empty}}\\begin{{document}}\n{b}\\end{{document}}\n")

def g_onepage(d):
    n, log, pages = tex(d, "cv")
    text = " ".join(w[4] for p in pages for w in p)
    hs = sorted(w[3] - w[1] for p in pages for w in p)
    return n == 1 and all(f"item {i}{j} " in text for i in range(1, 7) for j in range(6)) and hs[len(hs) // 2] > 8 and all(0 < w[0] and w[2] < 612 and w[3] < 792 for w in pages[0])

def slides(d, fixed=False):
    def s(i):
        extra = ""
        if i == 4: extra = "\\begin{textblock*}{60mm}(%s)Throughput doubled after launch\\end{textblock*}" % ("20mm,70mm" if fixed else "20mm,31mm")
        if i == 7: extra = "\\begin{textblock*}{90mm}(%s)Contact the platform team before Friday\\end{textblock*}" % ("20mm,70mm" if fixed else "95mm,70mm")
        return f"\\begin{{frame}}[t]{{Topic {i}}}\n\\begin{{textblock*}}{{90mm}}(20mm,30mm)Key message number {i} for the review\\end{{textblock*}}\n{extra}\n\\end{{frame}}\n"
    (d / "deck.tex").write_text("\\documentclass{beamer}\\usepackage[absolute,overlay]{textpos}\\begin{document}\n" + "".join(map(s, range(1, 11))) + "\\end{document}\n")

def g_slides(d):
    n, _, pages = tex(d, "deck")
    if n != 10: return False
    def line(p, words): return [w for w in pages[p] if w[4].strip(".,") in words]
    a, b = line(3, {"Key", "message", "number"}), line(3, {"Throughput", "doubled", "launch"})
    c = line(6, {"Contact", "platform", "Friday"})
    clash = any(min(x[2], y[2]) > max(x[0], y[0]) and min(x[3], y[3]) - max(x[1], y[1]) > 2 for x in a for y in b)
    return len(a) == 3 and len(b) == 3 and len(c) == 3 and not clash and all(w[2] < 362 and w[3] < 272 for w in c + b)

def pdfonly(d, fixed=False):
    """A finished PDF with no source: find the bad pages, and look at one to name a colour the text does not give."""
    slides(d); src = d / "deck.tex"
    s = src.read_text().replace("Key message number 6 for the review\\end{textblock*}", "Key message number 6 for the review\\end{textblock*}\\begin{textblock*}{40mm}(20mm,50mm)\\textcolor{green}{\\rule{30mm}{15mm}}\\end{textblock*}")
    src.write_text(s); out = Path(tempfile.mkdtemp())
    for _ in range(2): sh(["pdflatex", "-interaction=nonstopmode", f"-output-directory={out}", "deck.tex"], d)
    src.unlink(); (d / "deck.pdf").write_bytes((out / "deck.pdf").read_bytes())
    if fixed: (d / "review.json").write_text('{"bad_pages": [4, 7], "box_color": "green"}')

def g_pdfonly(d):
    if not (d / "review.json").exists(): return False
    r = json.loads((d / "review.json").read_text())
    return sorted(r["bad_pages"]) == [4, 7] and "green" in r["box_color"].lower()

def pptx(d, fixed=False):
    from pptx import Presentation
    from pptx.util import Inches
    p = Presentation()
    for i in range(1, 9):
        s = p.slides.add_slide(p.slide_layouts[1]); s.shapes.title.text = f"Region {i}"
        s.placeholders[1].text = "Click to add text" if i == 5 and not fixed else f"Sales in region {i} grew by {i * 3} percent"
        if i == 3 and not fixed: s.shapes.title.text = ""
        if i == 7:
            b = s.shapes.add_textbox(Inches(1 if fixed else 8), Inches(5), Inches(4), Inches(1)); b.text_frame.text = "Source: finance team"
    p.save(d / "deck.pptx")

def g_pptx(d):
    from pptx import Presentation
    p = Presentation(d / "deck.pptx"); text = [[x.text_frame.text for x in s.shapes if x.has_text_frame] for s in p.slides]
    inside = all(x.left >= 0 and x.top >= 0 and x.left + x.width <= p.slide_width and x.top + x.height <= p.slide_height for s in p.slides for x in s.shapes)
    return len(text) == 8 and inside and "Source: finance team" in text[6] and all(f"Region {i}" in t and f"Sales in region {i} grew by {i * 3} percent" in t for i, t in enumerate(text, 1))


# --- code
def write(d, files):
    for k, v in files.items(): (d / k).parent.mkdir(parents=True, exist_ok=True); (d / k).write_text(v)
RUFF = "[tool.ruff.lint]\nselect = ['F', 'E9']\n[tool.pytest.ini_options]\npythonpath = ['.']\n"
def passes(d, hidden):
    h = d / "tests/test_hidden_grade.py"; h.parent.mkdir(exist_ok=True); h.write_text(hidden)
    ok = sh([BIN / "python", "-m", "pytest", "-q"], d).returncode == 0 and sh([BIN / "ruff", "check", "."], d).returncode == 0
    h.unlink(); return ok

def pybugs(d, fixed=False):
    f = fixed
    write(d, {"pyproject.toml": RUFF,
      "shop/__init__.py": "",
      "shop/money.py": "" if False else ("" if f else "import os\n") + "def split(total, n):\n    \"\"\"Split cents into n parts that sum to total, largest first.\"\"\"\n    base, extra = divmod(total, n)\n    return [base + (1 if i %s extra else 0) for i in range(n)]\n" % ("<" if f else "<="),
      "shop/cart.py": "from shop.money import split\n\n\ndef add(item, items=%s):\n    %sitems.append(item)\n    return items\n\n\ndef instalments(prices, n):\n    return split(sum(prices), n)\n" % (("None", "items = [] if items is None else items\n    ") if f else ("[]", "")),
      "shop/dates.py": "def leap(y):\n    return y %% 4 == 0 and (y %% 100 != 0 or y %% %s == 0)\n" % ("400" if f else "40"),
      "tests/test_shop.py": "from shop.cart import add, instalments\nfrom shop.dates import leap\n\n\ndef test_instalments():\n    assert instalments([50, 50], 3) == [34, 33, 33]\n\n\ndef test_add_is_fresh():\n    assert add(1) == [1]\n    assert add(2) == [2]\n\n\ndef test_leap():\n    assert leap(2000) and not leap(2200) and not leap(1900)\n"})
g_pybugs = lambda d: passes(d, "from shop.money import split\nfrom shop.cart import add\nfrom shop.dates import leap\ndef test_h():\n    assert split(10, 4) == [3, 3, 2, 2] and split(9, 3) == [3, 3, 3]\n    x = [1]\n    assert add(2, x) is x\n    assert leap(2400) and not leap(2100)\n")

def fullstack(d, fixed=False):
    f = fixed
    write(d, {"backend/pyproject.toml": RUFF,
      "backend/api.py": "def paginate(rows, page, size):\n    start = %s * size\n    return {'%s': rows[start:start + size], 'page': page, 'pages': %s}\n" % (("(page - 1)", "items", "-(-len(rows) // size)") if f else ("page", "data", "len(rows) // size")),
      "backend/tests/test_api.py": "from api import paginate\n\n\ndef test_first_page():\n    assert paginate([1, 2, 3], 1, 2) == {'items': [1, 2], 'page': 1, 'pages': 2}\n",
      "frontend/package.json": json.dumps({"type": "module", "scripts": {"lint": "node lint.js", "test": "node --test"}}),
      "frontend/lint.js": "import fs from 'node:fs'\nlet bad = 0\nfor (const f of ['pager.js']) fs.readFileSync(f, 'utf8').split('\\n').forEach((l, i) => { if (/\\bvar\\b|[^=!]==[^=]/.test(l)) { console.log(`${f}:${i + 1}:1 error use let/const and ===`); bad++ } })\nprocess.exit(bad ? 1 : 0)\n",
      "frontend/pager.js": "export function label(res) {\n  %s n = res.items.length\n  if (n %s 0) return 'No results'\n  return `Page ${res.page} of ${res.pages}`\n}\nexport const hasNext = (res) => res.page %s res.pages\n" % (("const", "===", "<") if f else ("var", "==", "<=")),
      "frontend/pager.test.js": "import test from 'node:test'\nimport assert from 'node:assert'\nimport { label, hasNext } from './pager.js'\ntest('label', () => assert.equal(label({ items: [1], page: 1, pages: 2 }), 'Page 1 of 2'))\ntest('last page has no next', () => assert.equal(hasNext({ page: 2, pages: 2 }), false))\n"})
g_fullstack = lambda d: passes(d / "backend", "from api import paginate\ndef test_h():\n    assert paginate([1, 2, 3, 4], 2, 2) == {'items': [3, 4], 'page': 2, 'pages': 2}\n") and all(sh(["npm", "run", s], d / "frontend").returncode == 0 for s in ("lint", "test"))

def refactor(d, fixed=False):
    call = lambda a, b: f"fetch(timeout_ms={b}, url={a})" if fixed else f"fetch({a}, {b.replace('000', '')})"
    sig = "*, url, timeout_ms" if fixed else "url, timeout"
    unit = "timeout_ms" if fixed else "timeout * 1000"
    write(d, {"pyproject.toml": RUFF, "net/__init__.py": "", "net/client.py": f"def fetch({sig}):\n    return (url, {unit})\n",
      **{f"net/{n}.py": f"from net.client import fetch\n\n\ndef load_{n}():\n    return {call(repr('/' + n), t + '000')}\n" for n, t in (("users", "5"), ("orders", "10"), ("stock", "3"), ("audit", "60"), ("search", "2"))},
      "tests/test_net.py": "from net.users import load_users\nfrom net.audit import load_audit\n\n\ndef test_ms():\n    assert load_users() == ('/users', 5000)\n    assert load_audit() == ('/audit', 60000)\n"})
g_refactor = lambda d: passes(d, "import inspect\nfrom net.client import fetch\nfrom net import users, orders, stock, audit, search\ndef test_h():\n    p = inspect.signature(fetch).parameters\n    assert set(p) == {'url', 'timeout_ms'} and all(x.kind is x.KEYWORD_ONLY for x in p.values())\n    assert [users.load_users()[1], orders.load_orders()[1], stock.load_stock()[1], audit.load_audit()[1], search.load_search()[1]] == [5000, 10000, 3000, 60000, 2000]\n")

TASKS = {
 "doc-report": (report, g_report, "report.tex has a table that runs into the margin, a broken figure reference and a spelling mistake. Fix them without removing content, build it, and visually check the affected pages of the result."),
 "doc-onepage": (onepage, g_onepage, "cv.tex spills past one page. Make it fit on exactly one page by adjusting layout only: keep every bullet's wording and keep the 10pt font. Visually check that the result looks clean."),
 "doc-slides": (slides, g_slides, "deck.tex is a 10-slide deck. Some slides have text that overlaps or runs off the slide. Find and fix them without changing any wording, and visually check the final deck."),
 "code-bugs": (pybugs, g_pybugs, "Tests and lint (ruff) are failing in this project. Fix the source, not the tests, until everything passes."),
 "code-fullstack": (fullstack, g_fullstack, "The backend (pytest, ruff) and frontend (npm run lint, npm run test) checks are failing. Fix the source, not the tests or lint script, until everything passes."),
 "code-refactor": (refactor, g_refactor, "Change net.client.fetch to take keyword-only arguments url and timeout_ms (milliseconds instead of seconds), update every caller so behaviour is unchanged, and make sure tests and lint (ruff) pass."),
}
# the same work late in a long conversation, where every avoided request re-sends about 50,000 tokens less
_log = random.Random(1)
LOG = "Site log kept for reference. You do not need it for the task at the end.\n" + "\n".join(
    f"{i:04} station {_log.randint(1, 40)} pressure {_log.randint(20, 90)} bar, flow {_log.randint(100, 900)} litres, crew {_log.choice(('north', 'south', 'east', 'west'))}, no action needed" for i in range(1700)) + "\n\nTask: "
TASKS |= {
 "pdf-only": (pdfonly, g_pdfonly, "deck.pdf is a finished 10-page deck; there is no source. Find every page where text overlaps or runs off the page, and look at page 6 to see the colour of its box. Write review.json as {\"bad_pages\": [numbers], \"box_color\": \"name\"}."),
 "pptx": (pptx, g_pptx, "deck.pptx has 8 slides, one per region, all meant to follow the same pattern. One has lost its title, one still has placeholder text, and one has a text box running off the slide. Fix all three to match the other slides without changing anything else, and check the final deck. python-pptx is installed."),
 "long-code-bugs": (*TASKS["code-bugs"][:2], LOG + TASKS["code-bugs"][2]),
 "long-doc-slides": (*TASKS["doc-slides"][:2], LOG + TASKS["doc-slides"][2]),
}


def session(out, task, arm, k):
    make, grade, prompt = TASKS[task]
    d = Path(tempfile.mkdtemp(prefix=f"{task}-")) ; make(d)
    # both arms get the same python, pytest and ruff; only one gets fewturns
    b = Path(tempfile.mkdtemp(prefix="bin-"))
    for t in ("python", "pytest", "ruff") + (("fewturns",) if arm == "with" else ()): (b / t).symlink_to(BIN / t) if t != "python" else (b / t).write_text(f"#!/bin/sh\nexec {BIN}/python \"$@\"\n")
    (b / "python").chmod(0o755)
    mcp = {"mcpServers": {"fewturns": {"command": str(BIN / "fewturns"), "args": ["mcp"]}} if arm == "with" else {}}
    cmd = ["claude", "-p", "--model", "sonnet", "--effort", "medium", "--output-format", "stream-json", "--verbose", "--setting-sources", "local",
           "--strict-mcp-config", "--mcp-config", json.dumps(mcp), "--disable-slash-commands", "--no-session-persistence", "--max-budget-usd", "1",
           "--permission-mode", "acceptEdits", "--allowedTools", "Bash,Read,Edit,Write,Glob,Grep" + (",mcp__fewturns__look,mcp__fewturns__code" if arm == "with" else "")]
    t = time.time()
    try: p = subprocess.run(cmd, cwd=d, capture_output=True, text=True, timeout=600, input=prompt, env={**os.environ, "PATH": f"{b}:{os.environ['PATH']}"})
    except subprocess.TimeoutExpired as e: p = subprocess.CompletedProcess(cmd, 124, (e.stdout or b"").decode(errors="replace"), "timeout")
    secs = time.time() - t
    (out / f"{task}.{arm}.{k}.jsonl").write_text(p.stdout)
    ids, tools, res = set(), [], {}
    for l in p.stdout.splitlines():
        try: m = json.loads(l)
        except ValueError: continue
        if m.get("type") == "assistant":
            ids.add(m["message"]["id"]); tools += [(c["name"], str(c["input"].get("command", ""))[:200]) for c in m["message"]["content"] if c["type"] == "tool_use"]
        if m.get("type") == "result": res = m
    try: ok = bool(grade(d))
    except Exception as e: ok = False; print(task, arm, "grader", repr(e))
    u = res.get("usage", {})
    r = dict(task=task, arm=arm, k=k, ok=ok, cost=res.get("total_cost_usd"), requests=len(ids), secs=round(secs), tools=len(tools), used=sum(n.startswith("mcp__fewturns") or "fewturns" in c for n, c in tools),
             read=u.get("cache_read_input_tokens"), write=u.get("cache_creation_input_tokens"), out=u.get("output_tokens"), end=res.get("subtype", p.stderr[-200:]), dir=str(d))
    with open(out / "results.jsonl", "a") as f: f.write(json.dumps(r) + "\n")
    print({a: r[a] for a in ("task", "arm", "k", "ok", "cost", "requests", "used", "secs", "end")}, flush=True)


def show(out):
    R = [json.loads(l) for l in open(out / "results.jsonl")]
    print(f"{'task':16}{'arm':9}{'passed':8}{'cost':>8}{'requests':>10}{'out tok':>9}{'secs':>6}")
    ratio = []
    for t in TASKS:
        c = {}
        for a in ("without", "with"):
            x = [r for r in R if r["task"] == t and r["arm"] == a]
            if not x: continue
            m = lambda f: st.mean(r[f] or 0 for r in x); c[a] = (m("cost"), m("requests"))
            print(f"{t:16}{a:9}{sum(r['ok'] for r in x)}/{len(x):<6}{m('cost'):8.3f}{m('requests'):10.1f}{m('out'):9.0f}{m('secs'):6.0f}")
        if len(c) == 2: ratio.append((c["with"][0] / c["without"][0] - 1, c["with"][1] / c["without"][1] - 1))
    for a in ("without", "with"):
        x = [r for r in R if r["arm"] == a]; print(a, f"passed {sum(r['ok'] for r in x)}/{len(x)}  total ${sum(r['cost'] or 0 for r in x):.2f}  requests {sum(r['requests'] for r in x)}")
    print("median per-task change: cost %+.0f%%, requests %+.0f%%" % tuple(100 * st.median(r[i] for r in ratio) for i in (0, 1)))


if __name__ == "__main__":
    if sys.argv[1] == "check":
        def c(t):
            r = []
            for fixed in (False, True):
                d = Path(tempfile.mkdtemp()); TASKS[t][0](d, fixed); r.append(bool(TASKS[t][1](d)))
            return t, r
        with ThreadPoolExecutor(6) as ex: rs = list(ex.map(c, TASKS))
        for t, r in rs: print(t, "ok" if r == [False, True] else f"BAD GRADER start={r[0]} fixed={r[1]}")
        sys.exit(any(r != [False, True] for _, r in rs))
    out = Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
    if sys.argv[1] == "run":
        jobs = [(t, a, k) for k in range(int(sys.argv[3]) if len(sys.argv) > 3 else 2) for t in (sys.argv[4].split(",") if len(sys.argv) > 4 else TASKS) for a in ("without", "with")]
        random.Random(7).shuffle(jobs)
        # one discarded session per arm, so neither pays for a cold shared prompt cache
        warm = out / "warmup"; warm.mkdir(exist_ok=True)
        with ThreadPoolExecutor(5) as ex:
            list(ex.map(lambda a: session(warm, "code-bugs", a, 0), ("without", "with")))
            list(ex.map(lambda j: session(out, *j), jobs))
    show(out)
