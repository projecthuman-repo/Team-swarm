# ruff: noqa: E501 - the pages are read across
"""Lane B, row B13: a PDF becomes a Markdown pack (agent/packs/from_pdf.py, make pack-import).

The PDFs in tests/fixtures/packs/pdf are the packs of tests/fixtures/packs/written with the same
names, printed by Chromium, WeasyPrint and LibreOffice (`-word`: as a document of a word
processor). The others are written here, letter by letter.
"""

import os
import random
import re
import subprocess
import sys
import zlib
from pathlib import Path

import pytest

from agent.packs import check, forms, from_pdf, known, pdf_page, program, release
from agent.packs.pdf_file import NoPdf
from agent.packs.registry import Repository

ROOT = Path(__file__).resolve().parent.parent
PDFS = ROOT / "tests/fixtures/packs/pdf"
PRINTED = sorted(p.name for p in PDFS.glob("*.pdf"))


def normal(text):
    """Without what a page cannot show: how emphasis, a dot and a fence are written."""
    text = re.sub(r"(?m)^(\s*(?:`{3,}|~{3,}))\w*$", r"\1", text)
    text = re.sub(r"(?m)^(\s*)[-*+] ", r"\1- ", re.sub(r"<!--.*?-->", "", text, flags=re.S))
    return re.sub(r"[*_`]", "", text).replace("’", "'").split()


# --- printed packs are read back ------------------------------------------------------------


@pytest.mark.parametrize("name", PRINTED)
def test_a_printed_pack_is_read_back_to_the_same_prompts(name):
    source = (ROOT / f"tests/fixtures/packs/written/{name.rpartition('-')[0]}.md").read_text()
    found = from_pdf.read((PDFS / name).read_bytes())
    ours, theirs = (forms.read("p.md", text, strict=False)
                    for text in (source, from_pdf.marked(name, found)))  # fmt: skip
    assert [p.number for p in theirs.prompts] == [p.number for p in ours.prompts] != []
    for a, b in zip(ours.prompts, theirs.prompts, strict=True):
        assert normal(b.title) == normal(a.title) and normal(b.text) == normal(a.text)
        assert [t.name for t in b.tests] == [t.name for t in a.tests]
        assert [g.name for g in b.gates] == [g.name for g in a.gates]
    for fact in ("program", "number", "title", "repository", "depends_on"):
        assert getattr(theirs, fact) == getattr(ours, fact), fact
    assert set(theirs.scope) == set(ours.scope) and set(theirs.adrs) == set(ours.adrs)
    assert [g.name for g in theirs.gates] == [g.name for g in ours.gates]


def test_there_are_prints_of_both_layouts():
    assert {n.rpartition("-")[0] for n in PRINTED} == {"08-tide-table", "fenced-capitals", "fenced-prose"}
    assert len(PRINTED) >= 8


def test_what_a_person_should_compare_is_in_the_text_and_not_in_the_task():
    found = from_pdf.read((PDFS / "08-tide-table-serif.pdf").read_bytes())
    text = from_pdf.marked("tides.pdf", found)
    assert text.startswith("<!-- read from tides.pdf by `make pack-import`.")
    assert "<!-- compare with page 1: lines of this code were too long for the page" in text
    pack = forms.read("p.md", text, strict=False)
    repository = Repository("a/tern", {}, {}.__getitem__)
    program.check([pack], repository, every=True)
    known.bind(pack, repository)
    task = release.body(pack, pack.prompts[0], [], [], "")
    assert "compare with" not in task and "read from" not in task


# --- pages written here ---------------------------------------------------------------------


def pdf(*pages, fonts=("Helvetica", "Helvetica-Bold", "Courier"), extra=b""):
    """A PDF of pages, each a list of (x, y from the top, size, font's number, text) or of
    bytes that are drawn as they are."""
    objects = [b"", b""]  # the catalogue and the tree of pages
    for name in fonts:
        objects.append(b"<</Type/Font/Subtype/Type1/Encoding/WinAnsiEncoding/BaseFont/%s>>" % name.encode())
    named = b"".join(b"/F%d %d 0 R" % (i, i + 3) for i in range(len(fonts)))
    kids = []
    for page in pages:
        drawn = []
        for one in page:
            if isinstance(one, bytes):
                drawn.append(one)
                continue
            x, y, size, font, text = one
            said = text.encode("cp1252").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
            drawn.append(b"BT /F%d %g Tf 1 0 0 1 %g %g Tm (%s) Tj ET" % (font, size, x, 800 - y, said))
        stream = zlib.compress(b"\n".join(drawn))
        objects.append(b"<</Length %d/Filter/FlateDecode>>stream\n%s\nendstream" % (len(stream), stream))
        objects.append(b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]/Contents %d 0 R/Resources<</Font<<%s>>>>>>"
                       % (len(objects), named))  # fmt: skip
        kids.append(b"%d 0 R" % len(objects))
    objects[0] = b"<</Type/Catalog/Pages 2 0 R>>"
    objects[1] = b"<</Type/Pages/Count %d/Kids[%s]>>" % (len(kids), b" ".join(kids))
    out, places = b"%PDF-1.4\n", []
    for i, one in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, one)
    at = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % place for place in places)
    return out + b"trailer<</Size %d/Root 1 0 R%s>>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, extra, at)


TEXT, BOLD, CODE = 0, 1, 2
HEAD = [(50, 60, 20, BOLD, "Tern pack 3"), (50, 100, 14, BOLD, "Prompt 1 \u2014 Berths")]


def body(y, *lines, size=11, font=TEXT, x=50, step=14):
    return [(x, y + i * step, size, font, line) for i, line in enumerate(lines)]


LONG = "The pier has berths and each berth has a number that nobody else may have at all,"


def test_sizes_make_headings_and_lines_make_paragraphs():
    found = from_pdf.read(pdf([*HEAD, *body(130, LONG, "so a boat finds it."), *body(190, "A second one.")]))
    assert found.text == ("# Tern pack 3\n\n## Prompt 1 \u2014 Berths\n\n" + LONG + " so a boat finds it.\n\nA second one.\n")
    assert found.notes == [] and found.pages == 1


def test_items_code_and_bold_words():
    page = [*HEAD, (50, 130, 11, BOLD, "Steps."), (92, 130, 11, TEXT, "Do these:"),
            *body(160, "\u2022 write the table", "\u2022 read it", x=60), *body(210, "1. one", "2. two", x=60),
            *body(250, "def berth(n):", "    return n", font=CODE, size=10)]  # fmt: skip
    text = from_pdf.read(pdf(page)).text
    assert "**Steps.** Do these:" in text and "- write the table\n- read it\n" in text
    assert "1. one\n2. two\n" in text and "```\ndef berth(n):\n    return n\n```" in text


def test_the_numbers_and_heads_of_pages_are_left_out_and_said():
    pages = [[(50, 20, 8, TEXT, "Tern, internal"), (290, 785, 8, TEXT, f"{n} / 3"),
              *(HEAD if n == 1 else []), *body(140, f"{LONG} {n}")] for n in (1, 2, 3)]  # fmt: skip
    found = from_pdf.read(pdf(*pages))
    assert "internal" not in found.text and "/ 3" not in found.text and found.text.count("nobody else") == 3
    assert found.dropped == ["Tern, internal", "the number of the page"]


def test_code_over_the_end_of_a_page_is_one_block_with_a_note():
    first = [*HEAD, *body(700, "make lint", "make unit", font=CODE, size=10)]
    found = from_pdf.read(pdf(first, body(50, "make close", "make all", font=CODE, size=10)))
    assert "```bash\nmake lint\nmake unit\nmake close\nmake all\n```" in found.text
    assert found.notes[0][1] == "page 1 to 2: this code goes over the end of a page"
    assert found.text.splitlines()[found.notes[0][0] - 1].startswith("<!-- compare with page 1 to 2:")


def test_a_table_is_a_table_with_a_note():
    rows = [("Berth", "Boat"), ("1", "Tern"), ("2", "Gull")]
    page = [*HEAD, *((x, 140 + 20 * i, 11, TEXT, cell) for i, row in enumerate(rows) for x, cell in zip((50, 250), row, strict=True))]
    found = from_pdf.read(pdf(page))
    assert "| Berth | Boat |\n|---|---|\n| 1 | Tern |\n| 2 | Gull |" in found.text
    assert found.notes[0][1] == "page 1: a table"


def test_letters_that_are_turned_and_pictures_are_said():
    aside = b"BT /F0 11 Tf 0 1 -1 0 30 300 Tm (Draft) Tj ET"
    found = from_pdf.read(pdf([*HEAD, *body(130, LONG), aside]))
    assert "Draft" not in found.text
    assert found.notes[0][1] == "page 1: text that does not stand upright and is left out"


def test_a_line_of_text_that_looks_like_markdown_stays_text():
    text = from_pdf.read(pdf([*HEAD, *body(130, LONG, "ends."), *body(190, "# is the sign for a berth")])).text
    assert "\\# is the sign for a berth" in text


def test_a_header_that_a_printer_ran_together_is_one_again():
    line = "pack: tern-3 program: tern number: 3 title: Berths gates: [lint, unit]"
    found = from_pdf.read(pdf([*body(60, line), *[(x, y + 40, s, f, t) for x, y, s, f, t in HEAD], *body(180, LONG, "ends.")]))
    text = from_pdf.marked("x.pdf", found)
    assert text.startswith("---\npack: tern-3\nprogram: tern\nnumber: 3\ntitle: Berths\ngates: [lint, unit]\n---\n")
    pack = forms.read("x.md", text, strict=False)
    assert (pack.name, pack.number, [g.name for g in pack.gates]) == ("tern-3", 3, ["lint", "unit"])


@pytest.mark.parametrize("data, why", [
    (b"", "no PDF|damaged|no page"), (b"%PDF-1.7\nnothing", "no page|damaged"),
    (pdf([b""]), "pictures and no text"), (pdf(HEAD, extra=b"/Encrypt<</Filter/Standard/V 2>>"), "locked"),
])  # fmt: skip
def test_what_cannot_be_read_says_why(data, why):
    with pytest.raises(NoPdf, match=why):
        from_pdf.read(data)


def test_a_damaged_file_is_read_or_refused_and_never_breaks():
    whole = pdf([*HEAD, *body(130, LONG, "so a boat finds it.")], body(60, LONG))
    dice, read = random.Random(7), 0
    for n in range(300):
        data = bytearray(whole)
        for _ in range(1 + n % 20):
            data[dice.randrange(len(data))] = dice.randrange(256)
        try:
            read += bool(from_pdf.read(bytes(data[: dice.randrange(len(data))] if n % 5 == 0 else data)))
        except NoPdf as err:
            assert str(err)
    assert read > 30
    assert from_pdf.read(whole.replace(b"startxref", b"startxxxx")).text == from_pdf.read(whole).text


def test_the_limits_hold(monkeypatch):
    monkeypatch.setattr(pdf_page, "MAX_LETTERS", 50)
    with pytest.raises(NoPdf, match="more than 50 letters"):
        from_pdf.read(pdf([*HEAD, *body(130, LONG)]))


# --- the command ----------------------------------------------------------------------------


@pytest.fixture
def make(tmp_path):
    """make with a runtime that runs the image's Python here."""
    runtime = tmp_path / "docker"
    runtime.write_text(f"""#!/bin/bash
echo "$*" >> {tmp_path}/calls
case "$1" in
  run) while [ "$1" != python ]; do shift; done; shift; cd {ROOT} && exec {sys.executable} "$@" ;;
esac
""")
    runtime.chmod(0o755)

    def run(target, **env):
        done = subprocess.run(["make", "--no-print-directory", f"RUNTIME={runtime}", target, *[f"{k}={v}" for k, v in env.items()]],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)  # fmt: skip
        return done.returncode, done.stdout, done.stderr

    return run


@pytest.fixture
def folder(tmp_path):
    there = tmp_path / "the packs"
    there.mkdir()
    for name, to in (("08-tide-table-weasy.pdf", "08 tides.pdf"), ("fenced-prose-weasy.pdf", "09.PDF")):
        (there / to).write_bytes((PDFS / name).read_bytes())
    return there


def test_make_pack_import_writes_the_pack_beside_the_pdf(make, folder, tmp_path):
    rc, out, err = make("pack-import", FILE=folder / "08 tides.pdf")
    assert rc == 0 and out == f"{folder}/08 tides.md\n"
    assert "3 pages, 3 prompts (P08-A, P08-B, P08-C)" in err and "make pack-check FILE=" in err
    assert "--network none" in (tmp_path / "calls").read_text()
    first = (folder / "08 tides.md").read_text()
    assert len(forms.read("x.md", first, strict=False).prompts) == 3
    (folder / "08 tides.md").write_text("mine")
    rc, out, err = make("pack-import", FILE=folder / "08 tides.pdf")
    assert rc != 0 and out == "" and "is there already, and nothing is written over" in err
    assert (folder / "08 tides.md").read_text() == "mine"
    rc, out, _ = make("pack-import", FILE=folder / "08 tides.pdf", OUT=tmp_path / "other.md")
    assert rc == 0 and (tmp_path / "other.md").read_text() == first


def test_a_directory_of_pdfs(make, folder):
    rc, out, err = make("pack-import", FILE=folder)
    assert rc == 0 and out.splitlines() == [f"{folder}/08 tides.md", f"{folder}/09.md"]
    rc, out, err = make("pack-check", FILE=folder)
    assert "08 tides.pdf is left out" in err and "pack-check: 2 packs, 6 prompts" in out.splitlines()[-1]


@pytest.mark.parametrize("what", ["pack", "nothing", "scan"])
def test_what_is_no_pack_is_said_and_nothing_bad_is_left(make, tmp_path, what):
    data = {"pack": pdf([*body(60, LONG, "ends.")]), "nothing": b"no pdf", "scan": pdf([b""])}[what]
    (tmp_path / "x.pdf").write_bytes(data)
    rc, out, err = make("pack-import", FILE=tmp_path / "x.pdf")
    assert rc != 0
    assert (tmp_path / "x.md").exists() == (what == "pack") == bool(out)
    assert {"pack": "no prompt is found", "nothing": "it is no PDF", "scan": "a scan?"}[what] in err


def test_a_pdf_is_never_run_and_the_check_says_what_to_do(make, folder):
    for file in (folder, folder / "08 tides.pdf"):
        rc, out, err = make("pack-check", FILE=file)
        assert rc != 0 and f"make pack-import FILE={folder}/08 tides.pdf" in out + err
        assert "a PDF is never run as it is" in out + err
    for strict in (True, False):
        [pack] = check.read_all([("x.pdf", (folder / "09.PDF").read_bytes())], strict)
        assert pack.problems and not pack.prompts


def test_the_reader_needs_no_library():
    """What it imports is Python's own: nothing new passes the licence gate unseen."""
    code = ("import sys; before = set(sys.modules)\nimport agent.packs.from_pdf\n"
            "new = {n.partition('.')[0] for n in set(sys.modules) - before}\n"
            "print(*sorted(new - sys.stdlib_module_names))")  # fmt: skip
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True,
                          env={"PATH": os.environ["PATH"], "PYTHONPATH": str(ROOT)})  # fmt: skip
    assert set(done.stdout.split()) <= {"agent", "yaml", "_yaml"}, done.stderr
    assert "agent" in done.stdout
