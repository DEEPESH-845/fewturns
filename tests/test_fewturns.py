import io, json, os, re, shutil, signal, subprocess, sys, time, zipfile
from concurrent.futures import ThreadPoolExecutor
import pytest
import fewturns as ft

needs_chrome = pytest.mark.skipif(not ft.chrome(), reason="needs Chrome")
needs_tex = pytest.mark.skipif(not (shutil.which("pdflatex") and shutil.which("pdftoppm")), reason="needs LaTeX and poppler")
DOC = r"\documentclass{article}\begin{document}%s\end{document}"


def tex(tmp_path, *pages):
    f = tmp_path / "d.tex"; f.write_text(DOC % r"\newpage ".join(pages)); return f


@needs_tex
def test_only_changed_pages_are_shown_again(tmp_path):
    seen, f = {}, tex(tmp_path, "one", "two", "three")
    assert "Showing 1-3" in ft.look(f, seen=seen)[0]
    text, images = ft.look(f, seen=seen)
    assert "nothing" in text and not images
    tex(tmp_path, "one", "CHANGED", "three")
    text, images = ft.look(f, seen=seen)
    assert "last look: 2." in text and "Showing 2 " in text and len(images) == 1
    assert "Showing 1 " in ft.look(f, "1", seen)[0]


@needs_tex
def test_pages_not_shown_stay_pending(tmp_path):
    seen, f = {}, tex(tmp_path, *map(str, range(43)))
    text, images = ft.look(f, seen=seen)
    assert "Showing 1-40 as thumbnails" in text and "NOT shown: 41-43" in text
    assert all(max(size) <= 2000 for _, size in images)
    assert "Showing 41-43 at reading size" in ft.look(f, seen=seen)[0]


@needs_tex
def test_each_page_is_rendered_once(tmp_path, monkeypatch):
    pdf, _ = ft.compile_tex(tex(tmp_path, *"abcde"))
    drawn, real = [], ft.run
    def spy(cmd, *a, **k):
        if cmd[0] == "pdftoppm": drawn.extend(range(int(cmd[cmd.index("-f") + 1]), int(cmd[cmd.index("-l") + 1]) + 1))
        return real(cmd, *a, **k)
    monkeypatch.setattr(ft, "run", spy)
    assert ft.look(pdf)[1] and sorted(drawn) == [1, 2, 3, 4, 5]


@needs_tex
def test_source_pdf_is_untouched(tmp_path):
    (tmp_path / "d.pdf").write_bytes(b"mine")
    ft.look(tex(tmp_path, "x"))
    assert (tmp_path / "d.pdf").read_bytes() == b"mine" and len(list(tmp_path.iterdir())) == 2


@needs_tex
def test_latex_problems_are_reported(tmp_path):
    assert "too wide" in ft.look(tex(tmp_path, r"\noindent\hbox to 600pt{wide\hfil line}"))[0]
    with pytest.raises(ft.Problem, match="Undefined control sequence"):
        ft.look(tex(tmp_path, r"\nosuchmacro"))


def test_page_flags():
    assert "off the page" in ft.page_flags(100, 100, [(90, 10, 130, 20, "wide")])[0]
    assert "overlapping" in ft.page_flags(100, 100, [(10, 10, 40, 20, "abc"), (12, 11, 42, 21, "xyz")])[0]
    assert not ft.page_flags(200, 100, [(10, 10, 90, 22, "LABEL"), (10, 16, 190, 60, "Headline")])
    assert not ft.page_flags(100, 100, [(10, 10, 40, 20, "abc"), (10, 10, 40, 20, "abc"), (10, 21, 40, 30, "next")])


def test_page_ranges():
    assert ft.parse_pages("3,1-2,2", 5) == [3, 1, 2] and ft.ranges([1, 2, 3, 7]) == "1-3,7"
    for bad in ("x", "9"):
        with pytest.raises(ft.Problem): ft.parse_pages(bad, 5)


def test_pptx_order_and_flags(tmp_path):
    ns = " ".join(f'xmlns:{k}="{v}"' for k, v in ft.NS.items())
    slide = lambda t, x: f'<p:sld {ns}><p:cSld><p:spTree><p:sp><p:nvSpPr><p:cNvPr id="1" name="Box"/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="{x}" y="0"/><a:ext cx="500" cy="100"/></a:xfrm></p:spPr><p:txBody><a:p><a:r><a:t>{t}</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>'
    f = tmp_path / "d.pptx"
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("ppt/presentation.xml", f'<p:presentation {ns}><p:sldIdLst><p:sldId id="1" r:id="b"/><p:sldId id="2" r:id="a"/></p:sldIdLst><p:sldSz cx="1000" cy="500"/></p:presentation>')
        z.writestr("ppt/_rels/presentation.xml.rels", '<R><r Id="a" Target="slides/slide1.xml"/><r Id="b" Target="slides/slide2.xml"/></R>')
        z.writestr("ppt/slides/slide1.xml", slide("second", 900)); z.writestr("ppt/slides/slide2.xml", slide("first", 0))
    s = ft.pptx_slides(f)
    assert [t for t, _ in s] == ["first", "second"] and s[0][1] == [] and "off the slide" in s[1][1][0]


def project(tmp_path, body):
    (tmp_path / "test_a.py").write_text(body); return tmp_path


def test_code_pass_and_fail_come_from_exit_status(tmp_path):
    text, ok = ft.code(project(tmp_path, "def test_a():\n    print('error: 3 failed')\n"))
    assert ok and text.startswith("PASS pytest") and "1 passed" in text
    text, ok = ft.code(project(tmp_path, "def test_a():\n    x = 41\n    assert x == 42\n"))
    assert not ok and "FAIL pytest" in text and text.count("assert x == 42") == 1


def test_excerpt_added_only_when_output_lacks_the_source(tmp_path):
    f = tmp_path / "a.ts"; f.write_text("one\ntwo\nconst wrong = 1\n")
    assert "3> const wrong" in ft.excerpts("a.ts(3,1): error", tmp_path, tmp_path)
    assert not ft.excerpts("a.ts:3:1 error\n const wrong = 1", tmp_path, tmp_path)


def test_code_skips_scripts_that_edit(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"scripts": {"lint": "eslint --fix .", "test": "vitest run"}}))
    found, skipped = ft.find_checks(tmp_path)
    assert [c[0] for c in found] == ["test"] and "lint" in skipped[0]


def test_timeout_is_a_failure(tmp_path):
    text, ok = ft.code(project(tmp_path, "import time\ndef test_a(): time.sleep(30)\n"), timeout=2)
    assert not ok and "timed out" in text


def test_checks_from_separate_runs_share_the_machine(tmp_path, monkeypatch):
    monkeypatch.delenv("FEWTURNS_SLOT", raising=False)
    monkeypatch.setattr(ft, "CACHE", tmp_path / "cache"); monkeypatch.setattr(ft, "SLOTS", 1)
    (tmp_path / "p").mkdir(); p = project(tmp_path / "p", "import os\ndef test_a(): assert os.environ['FEWTURNS_SLOT']\n")
    ft.workdir("x-")
    # another process holds the only slot, then dies without releasing it
    other = subprocess.Popen([sys.executable, "-c", "import fcntl, sys, time; f = open(sys.argv[1], 'a'); fcntl.flock(f, fcntl.LOCK_EX); print('held', flush=True); time.sleep(60)",
                              str(ft.CACHE / "slot-0.lock")], stdout=subprocess.PIPE, text=True)
    try:
        assert other.stdout.readline() == "held\n"
        with ThreadPoolExecutor(1) as ex:
            run = ex.submit(ft.code, p, None, 20)
            time.sleep(1); assert not run.done() and not list(ft.CACHE.glob("logs-*/*.log"))
            monkeypatch.setenv("FEWTURNS_SLOT", "1")
            with ft.slot() as waited: assert waited == 0      # nested runs never wait for their own parent
            monkeypatch.delenv("FEWTURNS_SLOT"); other.kill()
            assert run.result(30)[1]
    finally: other.kill(); other.wait()


def test_trim_keeps_errors_and_the_end():
    text = "\n".join(["noise line"] * 3000 + ["TypeError: boom"] + ["noise line"] * 3000 + ["the end"])
    out = ft.trim(text)
    assert "TypeError: boom" in out and "the end" in out and "omitted" in out and len(out) < 6000


def test_mcp_protocol(tmp_path):
    msgs = [{"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}, {"method": "notifications/initialized"},
            {"id": 2, "method": "tools/list"}, {"id": 3, "method": "tools/call", "params": {"name": "look", "arguments": {"path": str(tmp_path / "no.pdf")}}},
            {"id": 4, "method": "nope", "params": [1]}]
    out = io.StringIO(); ft.serve(io.StringIO("\n".join(map(json.dumps, msgs)) + "\nnot json\n"), out)
    r = [json.loads(l) for l in out.getvalue().splitlines()]
    assert [m["id"] for m in r] == [1, 2, 3, 4] and [t["name"] for t in r[1]["result"]["tools"]] == ["look", "code"]
    assert r[2]["result"]["isError"] and "no such file" in r[2]["result"]["content"][0]["text"] and "error" in r[3]


@needs_tex
def test_server_process_returns_images_then_only_changes(tmp_path):
    import base64
    f = tex(tmp_path, "one", "two")
    p = subprocess.Popen([sys.executable, "-m", "fewturns", "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    def call():
        p.stdin.write(json.dumps({"id": 1, "method": "tools/call", "params": {"name": "look", "arguments": {"path": str(f)}}}) + "\n"); p.stdin.flush()
        return json.loads(p.stdout.readline())["result"]["content"]
    try:
        first, second = call(), call()
        assert [c["type"] for c in first] == ["text", "image"] and base64.b64decode(first[1]["data"])[:4] == b"\x89PNG"
        assert [c["type"] for c in second] == ["text"]
    finally:
        p.stdin.close(); p.wait(10); p.stdout.close()


@needs_tex
def test_flagged_pages_are_large_and_the_rest_small(tmp_path):
    f = tex(tmp_path, "a", "b", r"\noindent\hspace*{420pt}\mbox{this runs off the page}", "d", "e")
    text, images = ft.look(f)
    assert "Showing 3 at reading size" in text and "Showing 1-2,4-5 as thumbnails" in text and len(images) == 2


@needs_tex
@pytest.mark.skipif(not shutil.which("bibtex"), reason="needs bibtex")
def test_bibliography_and_included_chapters(tmp_path):
    (tmp_path / "ch").mkdir(); (tmp_path / "ch/one.tex").write_text(r"See \cite{k}.")
    (tmp_path / "r.bib").write_text("@book{k,author={Ann Lee},title={T},year={2020},publisher={P}}")
    f = tex(tmp_path, r"\include{ch/one}\bibliographystyle{plain}\bibliography{r}")
    pdf, notes = ft.compile_tex(f)
    words = [w[4] for page in ft.pdf_words(pdf) for w in page[2]]
    assert not notes and "[1]." in words and "Lee." in words
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == ["d.tex", "one.tex", "r.bib"]
    (tmp_path / "r.bib").unlink()
    assert any("bibtex reported errors" in n and "r.bib" in n for n in ft.compile_tex(f)[1])


def test_old_work_files_are_deleted(tmp_path, monkeypatch):
    monkeypatch.setattr(ft, "CACHE", tmp_path / "c")
    old, new = ft.workdir("a-"), ft.workdir("b-")
    os.utime(old, (0, 0)); ft.workdir("c-")
    assert not old.exists() and new.exists()


def test_pptx_table_text(tmp_path):
    ns = " ".join(f'xmlns:{k}="{v}"' for k, v in ft.NS.items())
    cell = lambda t: f"<a:tc><a:txBody><a:p><a:r><a:t>{t}</a:t></a:r></a:p></a:txBody></a:tc>"
    f = tmp_path / "d.pptx"
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("ppt/presentation.xml", f'<p:presentation {ns}><p:sldIdLst><p:sldId id="1" r:id="a"/></p:sldIdLst><p:sldSz cx="1000" cy="500"/></p:presentation>')
        z.writestr("ppt/_rels/presentation.xml.rels", '<R><r Id="a" Target="slides/slide1.xml"/></R>')
        z.writestr("ppt/slides/slide1.xml", f'<p:sld {ns}><p:cSld><p:spTree><p:graphicFrame><a:graphic><a:graphicData><a:tbl><a:tr>{cell("Q1")}{cell("42")}</a:tr></a:tbl></a:graphicData></a:graphic></p:graphicFrame></p:spTree></p:cSld></p:sld>')
    assert ft.pptx_slides(f)[0][0] == "Q1 | 42"


def test_trim_keeps_errors_before_a_long_tail():
    assert "TypeError: boom" in ft.trim("\n".join(["noise"] * 2000 + ["TypeError: boom"] + ["noise"] * 2000 + ["x" * 400] * 20))


def test_type_checkers_are_found_or_reported(tmp_path, monkeypatch):
    b = tmp_path / ".venv/bin"; b.mkdir(parents=True)
    (b / "mypy").write_text("#!/bin/sh\n"); (b / "mypy").chmod(0o755)
    monkeypatch.setenv("PATH", "/nowhere")
    conf = tmp_path / "pyproject.toml"; conf.write_text("[tool.mypy]\nstrict = true\n[tool.ruff]\n[tool.x]\nfiles = 1\n")
    found, skipped = ft.find_checks(tmp_path)
    assert [(c[0], c[1][1:]) for c in found] == [("mypy", ["."])] and "ruff (configured but not installed)" in skipped
    conf.write_text('[tool.mypy]\nplugins = ["p"]\nfiles = ["src"]\n')
    assert ft.find_checks(tmp_path)[0][0][1][1:] == []


def test_null_scripts(tmp_path):
    (tmp_path / "package.json").write_text('{"scripts": null}')
    assert ft.find_checks(tmp_path) == ([], [])


def test_killing_fewturns_kills_its_checks(tmp_path):
    project(tmp_path, "import os, time\ndef test_a():\n    open('pid', 'w').write(str(os.getpid()))\n    time.sleep(60)\n")
    p = subprocess.Popen([sys.executable, "-m", "fewturns", "code", str(tmp_path)], stdout=subprocess.DEVNULL)
    pid = tmp_path / "pid"
    for _ in range(100):
        if pid.exists() and pid.read_text(): break
        time.sleep(.1)
    p.send_signal(signal.SIGTERM)
    assert p.wait(5) == 128 + signal.SIGTERM
    for _ in range(50):
        try: os.kill(int(pid.read_text()), 0)
        except ProcessLookupError: return
        time.sleep(.1)
    pytest.fail("the check is still running")


def test_a_tests_folder_is_run_once(tmp_path):
    for d in ("tests", "backend"): (tmp_path / d).mkdir(); (tmp_path / d / f"test_{d}.py").write_text("")
    assert [c[0] for c in ft.find_checks(tmp_path)[0]] == ["pytest"]
    (tmp_path / "backend/pytest.ini").write_text("[pytest]\n")
    assert [c[0] for c in ft.find_checks(tmp_path)[0]] == ["pytest", "backend/pytest"]


@needs_tex
def test_an_overfull_line_makes_its_page_large(tmp_path):
    wide = r"\noindent\mbox{This line is much too long to fit inside the text block of the page and therefore runs into the margin [3] beyond it}"
    text, images = ft.look(tex(tmp_path, "a", "b", wide, "d", "e"))
    assert "page 3: overfull line" in text and "Showing 3 at reading size" in text and len(images) == 2


@needs_tex
def test_an_overfull_line_after_a_page_break_inside_its_paragraph(tmp_path):
    long = "Some ordinary words that fill the page. " * 130 + r"\mbox{" + "unbreakable words " * 8 + "}" + " and a few more words." * 5
    text = ft.look(tex(tmp_path, long, "b", "c", "d"))[0]
    assert "page 2: overfull line" in text


def test_overfull_lines_without_a_page_are_still_reported():
    log = "Overfull \\hbox (50.0pt too wide) in paragraph at lines 7--9\n[]\\OT1/cmr/m/n/10 see [3] \n []\n\n[1] [2]"
    assert ft.overfull(log, [(600, 800, [])] * 2) == [(1, "overfull line, 50pt too wide, source line 7")]
    assert ft.overfull(log, [(600, 800, [])] * 5) == [(None, "overfull line, 50pt too wide, source line 7")]


@needs_chrome
def test_web_page_is_checked_and_only_changes_come_back(tmp_path):
    f, seen = tmp_path / "p.html", {}
    html = "<meta name=viewport content='width=device-width'><style>body{margin:0}div{height:1500px}</style><div>top</div><p id=wide style='width:%s'>%s</p><script>%s</script>"
    f.write_text(html % ("900px", "end", "throw Error('boom')"))
    text, images = ft.look(f, seen=seen)
    assert "<p#wide> is wider than the phone screen" in text and "desktop screen\n" not in text and "boom" in text and images
    assert "nothing" in ft.look(f, seen=seen)[0]
    f.write_text(html % ("90px", "END", ""))
    text = ft.look(f, seen=seen)[0]
    assert "wider than the phone" not in text and "boom" not in text and "last look: 2-4." in text      # a phone zooms out to fit the wide line, so its first screen changed too


def test_look_refuses_remote_addresses():
    for url in ("https://example.com", "http://localhost.example.com/", "http://localhost@example.com/"):
        with pytest.raises(ft.Problem, match="localhost"): ft.look(url)


def test_stats_counts_each_request_once(tmp_path):
    def line(i, tools, read, when="2999-01-01T00:00:00Z"):
        return json.dumps({"type": "assistant", "timestamp": when, "message": {"id": i, "usage": {"cache_read_input_tokens": read},
                           "content": [{"type": "tool_use", "id": t, "name": t[:-1]} for t in tools]}})
    # request "a" is split over two lines and copied into a resumed session
    a = [line("a", ["Read1"], 100), line("a", ["Read2"], 100)]
    (tmp_path / "s.jsonl").write_text("\n".join([*a, line("b", ["Bash1"], 300), line("c", [], 200), line("old", ["Bash9"], 9, "2000-01-01T00:00:00Z"), '{"assistant"']))
    (tmp_path / "t.jsonl").write_text("\n".join(a))
    text = ft.stats(root=tmp_path)
    assert "3 requests in 2 conversations" in text and text.count("1   33%") == 3 and "200 tokens on average" in text and "Bash 1." in text
    with pytest.raises(ft.Problem, match="no Claude Code history"): ft.stats(root=tmp_path / "none")


def test_doctor_names_what_is_missing(monkeypatch):
    monkeypatch.setattr(ft.shutil, "which", lambda *a, **k: None)
    text, ok = ft.doctor()
    assert not ok and text.count("MISSING") == 5 and "poppler" in text


def test_code_over_mcp(tmp_path):
    project(tmp_path, "def test_a(): assert 1 == 2\n"); out = io.StringIO()
    ft.serve(io.StringIO(json.dumps({"id": 1, "method": "tools/call", "params": {"name": "code", "arguments": {"path": str(tmp_path), "only": ["pytest"]}}})), out)
    r = json.loads(out.getvalue())["result"]
    assert "isError" not in r and r["content"][0]["text"].startswith("FAIL pytest")


def test_blood_runs_as_one_ordered_check(tmp_path, monkeypatch):
    b = tmp_path / "bin"; b.mkdir(); p = tmp_path / "p"; (p / "app").mkdir(parents=True)
    (b / "blood").write_text('#!/bin/sh\necho "ran $1"\n[ "$1" != "$BAD" ] || { echo "main.blood:2:5 bad"; exit 1; }\n'); (b / "blood").chmod(0o755)
    monkeypatch.setenv("PATH", f"{b}:/usr/bin:/bin")
    (p / "package.blood").write_text("Package {}"); src = p / "main.blood"; src.write_text("namespace p\n    let wrong = 1\n")
    def ran(bad=""):
        monkeypatch.setenv("BAD", bad); text, ok = ft.code(p); return re.findall(r"ran (\w+)", text), ok, text
    assert ran()[1] and ran("test")[1]                                    # no tests, so `blood test` is not run
    src.write_text(src.read_text() + 'test "a" {}\n')
    assert ran()[1] and ran("check")[:2] == (["check"], False)
    order, ok, text = ran("lint")
    assert order == ["check", "lint", "test"] and not ok and "2>     let wrong" in text
    assert ran("test")[:2] == (["check", "lint", "test"], False)
    (p / "app/package.blood").write_text("Package {}")
    assert [c[0] for c in ft.find_checks(p)[0]] == ["blood", "app/blood"]
    (p / "workspace.blood").write_text("Workspace {}")
    assert [c[0] for c in ft.find_checks(p)[0]] == ["blood"]
    (b / "blood").unlink()
    assert ft.find_checks(p) == ([], ["blood (configured but not installed)"])
