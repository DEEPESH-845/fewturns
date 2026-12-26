import io, json, os, shutil, signal, subprocess, sys, time, zipfile
import pytest
import fewturns as ft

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
    assert [m["id"] for m in r] == [1, 2, 3, 4] and r[1]["result"]["tools"][0]["name"] == "look"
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
