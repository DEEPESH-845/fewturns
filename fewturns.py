"""fewturns: finish the edit -> build -> check -> look loop in one agent turn.

Every agent turn re-sends the whole conversation, so the cheapest token is the
turn you never take. Two operations:

  look   check a PDF, LaTeX or PPTX file and see only the pages that changed
  code   run a project's type checks, linters and tests together
"""
from __future__ import annotations

import argparse, base64, hashlib, io, json, math, os, re, shutil, signal, subprocess, sys, tempfile, time, zipfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

__version__ = "0.1.0"
SHEET = 1960          # API rejects >2000px images once a request holds more than 20
MAX_FULL, MAX_THUMB = 12, 40     # most pages per look at reading size, and as thumbnails
LOG_CHARS = 5000
KEEP = 86400           # seconds before logs and built files are deleted
LIVE = set()           # process groups to kill if we are killed
CACHE = Path(tempfile.gettempdir()) / f"fewturns-{os.getuid() if hasattr(os, 'getuid') else 'user'}"


class Problem(Exception):
    """An error worth showing to the agent as is."""


def workdir(prefix):
    CACHE.mkdir(mode=0o700, exist_ok=True)
    if CACHE.is_symlink() or (hasattr(os, "getuid") and CACHE.stat().st_uid != os.getuid()):
        raise Problem(f"refusing to use {CACHE}: it belongs to another user")
    for old in CACHE.iterdir():        # renders of private documents should not pile up
        try:
            if time.time() - old.stat().st_mtime > KEEP: shutil.rmtree(old, ignore_errors=True)
        except FileNotFoundError: pass
    return Path(tempfile.mkdtemp(prefix=prefix, dir=CACHE))


def run(cmd, timeout=120, **kw):
    if not shutil.which(cmd[0]):
        raise Problem(f"{cmd[0]} is not installed (poppler provides the pdf* tools)")
    try:
        return subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout,
                              stdin=subprocess.DEVNULL, **kw)
    except subprocess.TimeoutExpired:
        raise Problem(f"{cmd[0]} timed out after {timeout}s")


# ---------------------------------------------------------------- documents

def compile_tex(src):
    """Compile into a private directory; the PDF beside the source is untouched."""
    text = src.read_text(errors="replace")
    magic = re.search(r"%\s*!TEX\s+(?:TS-)?program\s*=\s*(pdflatex|xelatex|lualatex)", text, re.I)
    engine = magic.group(1).lower() if magic else "xelatex" if re.search(r"\{(fontspec|unicode-math)\}", text) else "pdflatex"
    out = workdir("tex-")
    if shutil.which(engine):
        cmd = [engine, "-no-shell-escape", "-interaction=nonstopmode", "-file-line-error", f"-output-directory={out}", src.name]
    elif shutil.which("tectonic"):
        cmd = ["tectonic", "--untrusted", "--keep-logs", "-o", str(out), src.name]
    else:
        raise Problem(f"no LaTeX engine found (wanted {engine} or tectonic)")
    for d in re.findall(r"\\include\s*\{([^}]+)/[^/}]+\}", text):
        if (out / d).resolve().is_relative_to(out.resolve()): (out / d).mkdir(parents=True, exist_ok=True)
    # unwrapped log lines, and permission for bibtex to write into the private directory
    env = {**os.environ, "max_print_line": "10000", "TEXMFOUTPUT": str(out)}
    log, bib = "", []
    for turn in range(4 if cmd[0] != "tectonic" else 1):
        p = run(cmd, cwd=src.parent, env=env)
        f = out / (src.stem + ".log")
        log = f.read_text(errors="replace") if f.exists() else p.stdout + p.stderr
        cited = turn == 0 and cmd[0] != "tectonic" and not p.returncode and bibliography(src, out, env, bib)
        if p.returncode or not (cited or re.search(r"Rerun to get|Rerun LaTeX|No file .*\.(toc|aux|out|nav)", log)):
            break
    pdf = out / (src.stem + ".pdf")
    if p.returncode or not pdf.exists():
        errs = re.findall(r"^(?:.+?:\d+: .*|! .*|l\.\d+ .*|error: .*)$", log + "\n" + p.stderr, re.M)
        raise Problem("LaTeX failed:\n" + "\n".join(list(dict.fromkeys(errs))[:15] or [log[-1500:]]))
    notes = bib + [f"overfull line, {float(a):.0f}pt too wide, source line {b}"
             for a, b in re.findall(r"Overfull \\hbox \(([\d.]+)pt too wide\).*?lines? (\d+)", log) if float(a) > 3]
    notes += sorted(set(re.findall(r"LaTeX Warning: ((?:Reference|Citation) .*?undefined)", log)))
    notes += sorted(set(re.findall(r"Missing character: (There is no .*?)!", log)))
    return pdf, notes


def bibliography(src, out, env, notes):
    """Run biber or bibtex if the first pass asked for one; true if LaTeX must run again."""
    aux = out / (src.stem + ".aux")
    if (out / (src.stem + ".bcf")).exists():
        cmd = ["biber", "--output-directory", str(out), src.stem]
    elif aux.exists() and "\\bibdata" in aux.read_text(errors="replace"):
        cmd = ["bibtex", str(out / src.stem)]
    else:
        return False
    if not shutil.which(cmd[0]):
        notes.append(f"bibliography not built: {cmd[0]} is not installed"); return False
    p = run(cmd, cwd=src.parent, env=env)
    if p.returncode:
        errs = re.findall(r"^(?:I couldn't|I found no|ERROR|.*---line \d+).*$", p.stdout + p.stderr, re.M)
        notes.append(f"{cmd[0]} reported errors: " + "; ".join(errs[:4] or [(p.stdout + p.stderr).strip()[-300:]]))
        if p.returncode > 1 and (src.parent / (src.stem + ".bbl")).exists():
            (out / (src.stem + ".bbl")).unlink(missing_ok=True)      # it would hide the one shipped beside the source
    return True


def pdf_words(pdf):
    """[(width, height, [(x0, y0, x1, y1, word)])] for every page."""
    p = run(["pdftotext", "-bbox", str(pdf), "-"])
    if p.returncode:
        raise Problem(f"cannot read {pdf.name}: {p.stderr.strip()[:300]}")
    import html
    pages = []
    for m in re.finditer(r'<page width="([\d.]+)" height="([\d.]+)">(.*?)</page>', p.stdout, re.S):
        ws = [(*map(float, w[:4]), html.unescape(w[4])) for w in re.findall(
            r'<word xMin="(-?[\d.]+)" yMin="(-?[\d.]+)" xMax="(-?[\d.]+)" yMax="(-?[\d.]+)">(.*?)</word>', m[3], re.S)]
        pages.append((float(m[1]), float(m[2]), ws))
    return pages


def page_flags(w, h, words):
    flags = []
    off = [t for x0, y0, x1, y1, t in words if x1 > w + 1 or x0 < -1 or y1 > h + 1 or y0 < -1]
    if off:
        flags.append(f"text runs off the page: {' '.join(off[:6])!r}")
    # font boxes include ascender and descender space, so compare only the middle half
    core = [(x0, y0 + (y1 - y0) / 4, x1, y1 - (y1 - y0) / 4, t) for x0, y0, x1, y1, t in words if len(t) > 2]
    hits, ws = [], sorted(core, key=lambda a: a[1])
    for i, a in enumerate(ws):
        for b in ws[i + 1:]:
            if b[1] >= a[3]:
                break
            ox, oy = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
            small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
            # same word twice in one place is a fake-bold effect, not a collision
            if ox > 0 and oy > 0 and small > 0 and ox * oy > .4 * small and a[4] != b[4]:
                hits.append(f"{a[4]}/{b[4]}")
    if hits:
        flags.append(f"overlapping text: {', '.join(hits[:4])}")
    return flags


def render(pdf, count):
    """Render every page, splitting the range over a few processes."""
    out = workdir("pages-")
    jobs = min(4, os.cpu_count() or 1, count)
    size = math.ceil(count / jobs)
    def part(first):
        p = run(["pdftoppm", "-r", "80", "-png", "-f", str(first), "-l", str(min(first + size - 1, count)), str(pdf), str(out / "p")], 300)
        if p.returncode:
            raise Problem(f"render failed: {p.stderr.strip()[:300]}")
    with ThreadPoolExecutor(jobs) as ex:
        list(ex.map(part, range(1, count + 1, size)))
    return {int(re.search(r"-(\d+)\.png$", f.name)[1]): f for f in out.glob("p-*.png")}


def columns(ratio, thumb):
    wide = ratio > 1.15                            # landscape slides, else portrait pages
    return (4 if wide else 5) if thumb else (2 if wide else 3)


def tokens(w, h):
    return math.ceil(w / 28) * math.ceil(h / 28)


def sheets(pdf, sizes, pages, thumb=False):
    """Pack pages into numbered contact sheets, at reading size or as thumbnails."""
    from PIL import Image, ImageDraw
    cols = columns(sizes[pages[0]][0] / sizes[pages[0]][1], thumb)
    cell = (SHEET - 8 * (cols + 1)) // cols
    if not thumb:
        cell = min(cell, 760)
    tmp, result = workdir("sheet-"), []
    def one(n):
        run(["pdftoppm", "-png", "-scale-to-x", str(cell), "-scale-to-y", "-1", "-f", str(n), "-l", str(n), "-singlefile", str(pdf), str(tmp / str(n))])
        with Image.open(tmp / f"{n}.png") as im:
            im = im.convert("RGB")
        if im.height > SHEET - 40:
            im.thumbnail((cell, SHEET - 40))
        return n, im
    with ThreadPoolExecutor(4) as ex:
        ims = list(ex.map(one, pages))
    shutil.rmtree(tmp, ignore_errors=True)
    while ims:
        lines, y = [], 8
        while ims:
            line = ims[:cols]
            tall = max(i.height for _, i in line) + 18
            if lines and y + tall > SHEET:
                break
            lines.append((y, line)); y += tall + 6; ims = ims[cols:]
        used = max(sum(i.width + 8 for _, i in line) + 8 for _, line in lines)
        sheet = Image.new("RGB", (used, min(y, SHEET)), "#777777")
        draw = ImageDraw.Draw(sheet)
        for y0, line in lines:
            x = 8
            for n, i in line:
                draw.text((x, y0), f"page {n}", fill="white"); sheet.paste(i, (x, y0 + 15)); x += i.width + 8
        buf = io.BytesIO(); sheet.save(buf, "PNG", optimize=True)
        if buf.tell() > 3_500_000:
            buf = io.BytesIO(); sheet.save(buf, "JPEG", quality=88)
        result.append((buf.getvalue(), sheet.size))
    return result


NS = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main", "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}


def pptx_slides(path):
    """[(text, flags)] per slide in presentation order, read straight from the XML."""
    out = []
    try:
        with zipfile.ZipFile(path) as z:
            if sum(i.file_size for i in z.infolist() if i.filename.endswith((".xml", ".rels"))) > 200_000_000:
                raise Problem("presentation XML is unreasonably large")
            pres = ET.fromstring(z.read("ppt/presentation.xml"))
            size = pres.find("p:sldSz", NS); W, H = int(size.get("cx")), int(size.get("cy"))
            rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("ppt/_rels/presentation.xml.rels"))}
            for s in pres.iterfind("p:sldIdLst/p:sldId", NS):
                target = rels[s.get(f"{{{NS['r']}}}id")]
                root = ET.fromstring(z.read(target.lstrip("/") if target.startswith("/") else "ppt/" + target))
                text, flags = [], []
                for sp in root.iterfind(".//p:sp", NS):
                    paras = ["".join(t.text or "" for t in p.iterfind(".//a:t", NS)) for p in sp.iterfind(".//a:p", NS)]
                    body = "\n".join(filter(None, paras)); text.append(body)
                    if sp.find("p:nvSpPr/p:nvPr/p:ph", NS) is not None and not body.strip():
                        flags.append(f"empty placeholder {sp.find('p:nvSpPr/p:cNvPr', NS).get('name')!r}")
                    if re.search(r"lorem ipsum|click to add|xxxx|\badd (?:photo|image|text|title)\b", body, re.I):
                        flags.append(f"placeholder text {body[:40]!r}")
                    small = [int(r.get("sz")) for r in sp.iterfind(".//a:rPr[@sz]", NS) if int(r.get("sz")) < 900]
                    if small and body.strip():
                        flags.append(f"{min(small) / 100:g}pt text: {body[:30]!r}")
                for tr in root.iterfind(".//a:tbl/a:tr", NS):
                    text.append(" | ".join("".join(t.text or "" for t in tc.iterfind(".//a:t", NS)) for tc in tr.iterfind("a:tc", NS)))
                # direct children only: shapes in groups use the group's own coordinates
                for sp in root.iterfind("p:cSld/p:spTree/*", NS):
                    x = sp.find("p:spPr/a:xfrm", NS)
                    if x is None or x.find("a:off", NS) is None or x.get("rot") or not (sp.findall(".//a:t", NS) or sp.tag.endswith("}pic")):
                        continue
                    o, e = x.find("a:off", NS), x.find("a:ext", NS)
                    l, t = int(o.get("x")), int(o.get("y")); r, b = l + int(e.get("cx")), t + int(e.get("cy"))
                    if l < -W * .01 or t < -H * .01 or r > W * 1.01 or b > H * 1.01:
                        name = next((c.get("name") for c in sp.iter() if c.tag.endswith("}cNvPr")), "shape")
                        flags.append(f"box {name!r} extends off the slide")
                out.append(("\n".join(filter(None, text)), flags))
    except (zipfile.BadZipFile, KeyError, ET.ParseError, AttributeError) as e:
        raise Problem(f"cannot read {path.name} as a PPTX file: {e!r}")
    return out


def parse_pages(spec, count):
    pages = []
    for part in str(spec).split(","):
        m = re.fullmatch(r"\s*(\d+)(?:\s*-\s*(\d+))?\s*", part)
        if not m:
            raise Problem(f"bad page range {spec!r}; use for example 3,7-9")
        pages += range(int(m[1]), min(int(m[2] or m[1]), count) + 1)
    pages = [p for p in dict.fromkeys(pages) if 1 <= p <= count]
    if not pages:
        raise Problem(f"no such page; the document has {count}")
    return pages


def ranges(ns):
    out = []
    for n in ns:
        if out and out[-1][1] == n - 1: out[-1][1] = n
        else: out.append([n, n])
    return ",".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


def look(path, pages=None, seen=None):
    """Return (report, [(image bytes, size)]). `seen` maps a path to page hashes already shown."""
    src = Path(path).expanduser().resolve()
    if not src.is_file():
        raise Problem(f"no such file: {src}")
    kind, notes, flags, pdf = src.suffix.lower(), [], {}, src
    if kind == ".tex":
        pdf, notes = compile_tex(src)
    elif kind == ".pptx":
        slides = pptx_slides(src)
        flags = {n: list(f) for n, (_, f) in enumerate(slides, 1) if f}
        office = shutil.which("soffice") or next((p for p in ["/Applications/LibreOffice.app/Contents/MacOS/soffice"] if os.path.exists(p)), None)
        if not office:
            want = parse_pages(pages, len(slides)) if pages else list(range(1, len(slides) + 1))
            head = [f"{src.name}: {len(slides)} slides. NOT RENDERED: LibreOffice is missing, so layout is unverified.",
                    *(f"slide {n}: {x}" for n in flags for x in flags[n] if not x.startswith("box "))]
            boxes = [n for n in flags if any(x.startswith("box ") for x in flags[n])]
            if boxes: head.append(f"boxes extend past the edge on slides {ranges(boxes)} (their text may still fit)")
            return "\n".join(head + [f"--- slide {n}\n{slides[n - 1][0]}" for n in want])[:20000], []
        out = workdir("pptx-")
        # hidden slides are dropped by default, which would shift every later page number
        to = 'pdf:impress_pdf_Export:{"ExportHiddenSlides":{"type":"boolean","value":"true"}}'
        run([office, "--headless", f"-env:UserInstallation=file://{out}/profile", "--convert-to", to, "--outdir", str(out), str(src)], 180)
        pdf = out / (src.stem + ".pdf")
        # the rendered text positions checked below are better evidence than box sizes
        flags = {n: k for n, f in flags.items() if (k := [x for x in f if not x.startswith("box ")])}
        if not pdf.exists():
            raise Problem("LibreOffice could not convert the presentation")
    elif kind != ".pdf":
        raise Problem(f"unsupported file type {kind}; use .pdf, .tex or .pptx")
    words = pdf_words(pdf)
    count = len(words)
    if not count:
        raise Problem("the document has no pages")
    for n, (w, h, ws) in enumerate(words, 1):
        found = page_flags(w, h, ws)
        if found: flags.setdefault(n, []).extend(found)
    files = render(pdf, count)
    digest = {n: hashlib.sha256(f.read_bytes()).hexdigest() for n, f in files.items()}
    shutil.rmtree(files[1].parent, ignore_errors=True)
    known = (seen or {}).get(str(src), set())
    changed = [n for n in range(1, count + 1) if digest[n] not in known]
    want = parse_pages(pages, count) if pages else changed
    # reading size where it matters: requested pages, a few changed pages, or flagged ones
    full = want[:MAX_FULL] if pages or len(want) <= 3 else [n for n in want if n in flags][:MAX_FULL]
    small = [] if pages else [n for n in want if n not in full][:MAX_THUMB]
    show = full + small
    head = f"{src.name}: {count} page{'s' * (count > 1)}"
    if pdf != src: head += f", rendered to {pdf}"
    lines = [head] + notes[:12] + [f"page {n}: {x}" for n in sorted(flags) for x in flags[n]][:30]
    if not notes and not flags: lines.append("No overflow, overlap or build warnings found (automatic checks only).")
    if known and not pages:
        lines.append(f"Changed since your last look: {ranges(changed) or 'nothing. No images sent; pass pages to see any again'}.")
    sizes = [None] + [(w, h) for w, h, _ in words]
    images = (sheets(pdf, sizes, full) if full else []) + (sheets(pdf, sizes, small, True) if small else [])
    if full: lines.append(f"Showing {ranges(full)} at reading size.")
    if small: lines.append(f"Showing {ranges(small)} as thumbnails for layout only. Pass pages to read any of them.")
    if show: lines.append(f"About {sum(tokens(*s) for _, s in images)} image tokens.")
    rest = [n for n in want if n not in show]
    if rest: lines.append(f"NOT shown: {ranges(rest)}. Pass pages to see them.")
    if seen is not None:
        seen[str(src)] = (known & set(digest.values())) | {digest[n] for n in show}
    return "\n".join(lines), images


# ---------------------------------------------------------------- code

def find_checks(root):
    """[(label, argv, cwd)] for root and its direct children."""
    found, skipped = [], []
    def has(p): return p.exists()
    kids = [d for d in sorted(root.iterdir()) if d.is_dir() and not d.name.startswith(".") and d.name not in ("node_modules", "venv", "dist", "build", "vendor")]
    for d in [root, *kids]:
        tag = "" if d == root else d.name + "/"
        pkg = d / "package.json"
        if has(pkg):
            try: scripts = json.loads(pkg.read_text()).get("scripts") or {}
            except (ValueError, AttributeError): scripts = {}; skipped.append(f"{tag}package.json is not valid JSON")
            pm = "pnpm" if has(d / "pnpm-lock.yaml") else "yarn" if has(d / "yarn.lock") else "bun" if has(d / "bun.lock") or has(d / "bun.lockb") else "npm"
            for group in (("typecheck", "type-check", "tsc"), ("lint",), ("test",)):
                name = next((s for s in group if s in scripts), None)
                if not name: continue
                if re.search(r"--(fix|write|watch|update)\b|no test specified", str(scripts[name])):
                    skipped.append(f"{tag}{name} (`{scripts[name]}` edits files, watches or is a stub)"); continue
                found.append((f"{tag}{name}", [pm, "run", name], d))
            if not any(s in scripts for s in ("typecheck", "type-check", "tsc")) and has(d / "tsconfig.json") and has(d / "node_modules/.bin/tsc"):
                found.append((f"{tag}tsc", ["node_modules/.bin/tsc", "--noEmit", "--pretty", "false"], d))
        conf = "".join((d / f).read_text(errors="replace") for f in ("pyproject.toml", "setup.cfg", "tox.ini", "mypy.ini") if has(d / f))
        exe = next((str(b / "bin") for b in (d / ".venv", d / "venv", root / ".venv", root / "venv") if has(b / "bin")), "")
        def tool(t): return shutil.which(t, path=exe) or shutil.which(t)
        # pytest at the root already collects child folders that have no pytest setup of their own
        loose = not any(c[0] == "pytest" for c in found) and (list(d.glob("tests/test_*.py")) or list(d.glob("test_*.py")))
        if has(d / "pytest.ini") or "pytest" in conf or loose:
            # without a project venv, use whichever interpreter actually has pytest
            pys = [p for p in ([shutil.which("python", path=exe)] if exe else [tool("python"), tool("python3"), sys.executable]) if p] or [sys.executable]
            py = next((p for p in pys if len(pys) == 1 or not run([p, "-c", "import pytest"]).returncode), pys[0])
            found.append((f"{tag}pytest", [py, "-m", "pytest", "-q", "--tb=short", "--no-header"], d))
        # "." would override the files a mypy section names itself
        named = re.search(r"^\[(?:tool\.)?mypy\](?:(?!^\[).)*?^(?:files|packages|modules)\s*=", conf, re.M | re.S)
        for name, wanted, args in (("ruff", has(d / "ruff.toml") or "tool.ruff" in conf, ["check", "--output-format=concise", "."]),
                                   ("mypy", has(d / "mypy.ini") or re.search(r"^\[(tool\.)?mypy\]", conf, re.M), [] if named else ["."]),
                                   ("pyright", has(d / "pyrightconfig.json") or "tool.pyright" in conf, [])):
            if wanted and tool(name): found.append((f"{tag}{name}", [tool(name), *args], d))
            elif wanted: skipped.append(f"{tag}{name} (configured but not installed)")
        if has(d / "go.mod"): found.append((f"{tag}go test", ["go", "test", "./..."], d))
        if has(d / "Cargo.toml"): found.append((f"{tag}cargo test", ["cargo", "test", "--quiet"], d))
    return found, skipped


def trim(text):
    """Keep output whole when it fits; otherwise lines near errors, plus the end."""
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text).strip()
    if len(text) <= LOG_CHARS: return text
    lines, keep = text.splitlines(), set()
    for i, l in enumerate(lines):
        if re.search(r"error|fail|assert|exception|panic|✗|×|:\d+:\d+", l, re.I): keep |= {i - 1, i, i + 1, i + 2}
    tail, size = set(), 0
    for i in reversed(range(max(0, len(lines) - 20), len(lines))):
        size += len(lines[i][:300]) + 1
        if size > LOG_CHARS // 2: break      # leave room for the errors
        tail.add(i)
    out, last, size = [], -1, 0
    budget = LOG_CHARS - sum(len(lines[i][:300]) + 1 for i in tail)
    for i in sorted(k for k in keep | tail if 0 <= k < len(lines)):
        l = lines[i][:300]
        if i not in tail:
            if size + len(l) > budget: continue
            size += len(l) + 1
        if i > last + 1: out.append(f"  ... {i - last - 1} lines omitted")
        out.append(l); last = i
    return "\n".join(out)


def excerpts(text, cwd, root, limit=5):
    """Source around each project file:line the output names."""
    spots = {}
    for f, n in re.findall(r"([\w@./\\-]+\.(?:py|tsx?|jsx?|mjs|go|rs|vue|svelte))(?::|\(|\", line )(\d+)", text):
        p = (cwd / f).resolve()
        if p.is_file() and p.is_relative_to(root) and "node_modules" not in p.parts and "site-packages" not in p.parts:
            near = spots.setdefault(p, [])
            if all(abs(int(n) - m) > 6 for m in near): near.append(int(n))
    out = []
    for p, n in [(p, n) for p in spots for n in spots[p]][:limit]:
        src = p.read_text(errors="replace").splitlines()
        if not 0 < n <= len(src) or (len(src[n - 1].strip()) > 8 and src[n - 1].strip() in text):
            continue      # the tool already printed this line
        lo, hi = max(0, n - 5), min(len(src), n + 4)
        out.append(f"--- {p.relative_to(root)}\n" + "\n".join(f"{i + 1:5}{'>' if i + 1 == n else ' '} {src[i][:200]}" for i in range(lo, hi)))
    return "\n".join(out)


def code(path=".", only=None, timeout=600):
    root = Path(path).expanduser().resolve()
    if not root.is_dir(): raise Problem(f"not a directory: {root}")
    checks, skipped = find_checks(root)
    if only:
        checks = [c for c in checks if any(o in c[0] for o in only)]
    if not checks:
        raise Problem("no checks found" + (f" matching {', '.join(only)}" if only else "") + "".join(f"\nskipped {s}" for s in skipped))
    logs = workdir("logs-")
    def one(i, c):
        label, cmd, cwd = c
        log = logs / (f"{i}-" + re.sub(r"\W+", "-", label) + ".log"); t = time.time()
        try:
            with open(log, "w") as f:
                p = subprocess.Popen(cmd, cwd=cwd, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     env={**os.environ, "CI": "1", "NO_COLOR": "1"}, start_new_session=True)
                LIVE.add(p.pid)
                try: status = p.wait(timeout)
                except BaseException as e:
                    os.killpg(p.pid, signal.SIGKILL); p.wait()
                    if not isinstance(e, subprocess.TimeoutExpired): raise
                    status = f"timed out after {timeout}s"
                finally: LIVE.discard(p.pid)
        except OSError as e: status = f"could not start: {e}"
        return label, status, time.time() - t, log, cwd
    with ThreadPoolExecutor(min(3, len(checks))) as ex:
        done = list(ex.map(one, range(len(checks)), checks))
    out, failed = [], [d for d in done if d[1] != 0]
    for label, status, secs, log, _ in done:
        text = log.read_text(errors="replace")
        if status == 0:
            tally = [l.strip() for l in re.sub(r"\x1b\[[0-9;]*m", "", text).splitlines() if re.search(r"\b\d+ (passed|warnings?|problems?)\b", l)]
            out.append(f"PASS {label} ({secs:.1f}s){'  ' + tally[-1][:160] if tally else ''}")
        else:
            out.append(f"FAIL {label} ({secs:.1f}s, {'exit ' + str(status) if isinstance(status, int) else status})  full log: {log}")
    out += [f"SKIP {s}" for s in skipped]
    for label, _, _, log, cwd in failed:
        text = log.read_text(errors="replace")
        out.append(f"\n=== {label}\n{trim(text)}")
        src = excerpts(re.sub(r"\x1b\[[0-9;]*m", "", text), cwd, root)
        if src: out.append(src)
    return "\n".join(out), not failed


# ---------------------------------------------------------------- MCP server

TOOL = {
    "name": "look",
    "description": "Check and view a .pdf, .tex or .pptx in ONE call. Compiles LaTeX (into a temp folder, never over your PDF), checks "
                   "every page for overflow and overlapping text, and returns images of only the pages that changed since your last "
                   "look (flagged pages large, others as thumbnails). Use instead of separate compile, pdfinfo, pdftoppm and image Read calls. Pass pages to see specific ones again.",
    "inputSchema": {"type": "object", "required": ["path"], "properties": {
        "path": {"type": "string", "description": "Absolute path"}, "pages": {"type": "string", "description": "e.g. 3,7-9"}}},
    "annotations": {"readOnlyHint": True},
    "_meta": {"anthropic/alwaysLoad": True},
}


def serve(stdin=None, stdout=None):
    seen = {}      # lives as long as the session, so "changed" always means "since this agent looked"
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    for line in stdin:
        try: msg = json.loads(line)
        except ValueError: continue
        if not isinstance(msg, dict) or "id" not in msg or "method" not in msg: continue
        method, params, reply = msg["method"], msg.get("params"), {}
        if not isinstance(params, dict): params = {}
        if method == "initialize":
            reply["result"] = {"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                               "serverInfo": {"name": "fewturns", "version": __version__}}
        elif method == "tools/list": reply["result"] = {"tools": [TOOL]}
        elif method == "ping": reply["result"] = {}
        elif method == "tools/call" and params.get("name") == "look":
            args = params.get("arguments") or {}
            try:
                text, images = look(args["path"], args.get("pages"), seen)
                content = [{"type": "text", "text": text}] + [
                    {"type": "image", "data": base64.b64encode(b).decode(), "mimeType": "image/png" if b[:4] == b"\x89PNG" else "image/jpeg"} for b, _ in images]
                reply["result"] = {"content": content}
            except Exception as e:
                reply["result"] = {"isError": True, "content": [{"type": "text", "text": str(e) if isinstance(e, Problem) else f"{type(e).__name__}: {e}"}]}
        else: reply["error"] = {"code": -32601, "message": f"unknown method {method}"}
        stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg["id"], **reply}) + "\n"); stdout.flush()


def stop(sig, _):
    """Checks run in their own process groups, so they outlive us unless we kill them."""
    for pid in list(LIVE):
        try: os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError: pass
    os._exit(128 + sig)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="fewturns", description="Finish the edit, build, check, look loop in one agent turn.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("look", help="check a PDF, LaTeX or PPTX file and write contact sheets"); a.add_argument("path"); a.add_argument("--pages")
    a = sub.add_parser("code", help="run type checks, linters and tests together"); a.add_argument("path", nargs="?", default=".")
    a.add_argument("--only", action="append", help="run checks whose name contains this; repeatable"); a.add_argument("--timeout", type=int, default=600)
    sub.add_parser("mcp", help="serve the look tool over stdio")
    o = ap.parse_args(argv)
    try:
        if o.cmd == "mcp": serve(); return 0
        if o.cmd == "code":
            for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP): signal.signal(s, stop)
            text, ok = code(o.path, o.only, o.timeout); print(text); return 0 if ok else 1
        text, images = look(o.path, o.pages); print(text)
        out = workdir("look-") if images else None
        for i, (b, _) in enumerate(images, 1):
            f = out / f"sheet{i}.{'png' if b[:4] == bytes([137, 80, 78, 71]) else 'jpg'}"; f.write_bytes(b); print(f)
        return 0
    except Problem as e:
        print(f"fewturns: {e}", file=sys.stderr); return 2


if __name__ == "__main__":
    sys.exit(main())
