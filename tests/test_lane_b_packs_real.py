"""Packs as people have written them (lane B, second round, row B8): exactly their prompts are
found, on whatever level they stand, and every line of a file has one place."""

import re
from pathlib import Path

import pytest

from agent.packs import check, forms, layouts, program

REPO = Path(__file__).parents[1]
PACKS = REPO / "tests/fixtures/packs/written"

# file -> its prompts, (number, title) in the order of the file
EXPECTED = {
    "04-crossings.md": [("04-A", "The crossing table"), ("04-B", "Arrivals")],
    "05-timetables.md": [("P05-A", "The file of a day"), ("P05-B", "One boat, one line"),
                         ("P05-C", "The gate")],
    "dashes.md": [("06-A", "A ticket is a row"), ("06-B", "Refunds")],
    "08-tide-table.md": [("P08-A", "The table of a year"), ("P08-B", "The next tide"),
                         ("P08-C", "The gate")],
    "gate-at-the-end.md": [("1", "The buoy list"), ("2", "The closing gate")],
    "ids-of-the-header.md": [("09-A", "The lamps"), ("09-B", "The bell")],
    "prefixed.md": [("X-07-A", "The desk"), ("X-07-B", "The board")],
    "chapter-of-a-plan.md": [("T9-00", "Lane bootstrap"), ("T9-01", "Night crossings"),
                             ("T9-02", "The light on the board")],
    "lane-of-a-plan.md": [("F9-00", "Lane bootstrap"), ("F9-01", "The fog sensor"),
                          ("F9-02", "The bell"), ("F9-03", "The quiet hour")],
    "phases.md": [("T01", "Boat schema"), ("T02", "Berth service"), ("T03", "Booking page")],
    "constitution.md": [("0", "The constitution"), ("1", "The harbour"), ("2", "The boats")],
    "parts.md": [("A.1", "The ticket hall"), ("A.2", "The waiting room"), ("B.1", "The deck")],
    "several-packs.md": [("1/1", "Hall"), ("1/2", "Room"), ("2/1", "Deck"), ("2/2", "Bridge")],
    "fenced-prose.md": [("P1.1", "Berth repository"), ("P1.2", "Berth service"),
                        ("P1.3", "The guide")],
    "fenced-capitals.md": [("1", "The coin slot"), ("2", "The receipt")],
    "leads-context.md": [("P1.1", "Boat repository"), ("P1.2", "Boat service"),
                         ("P2.1", "The light")],
    "leads-objective.md": [("9.1", "The fare table"), ("9.2", "Discounts")],
    "leads-standing.md": [("0.1", "The page"), ("0.2", "The list"), ("1.1", "The clock")],
    "compact.md": [("P17.1", "The shelf of found things"), ("P17.2", "The search"),
                   ("P17.3", "The letter")],
}  # fmt: skip
# file -> how many of its lines went to: header, shared text, prompts, checklist, people
LINES = {
    "04-crossings.md": (15, 1, 38, 4, 0), "05-timetables.md": (20, 1, 25, 4, 0),
    "dashes.md": (6, 0, 10, 3, 0), "prefixed.md": (6, 0, 18, 3, 0),
    "chapter-of-a-plan.md": (1, 3, 51, 0, 27), "lane-of-a-plan.md": (1, 3, 52, 0, 15),
    "phases.md": (1, 5, 11, 0, 10),
    "constitution.md": (0, 0, 9, 0, 0), "parts.md": (0, 4, 9, 0, 0),
    "several-packs.md": (0, 4, 12, 5, 0), "fenced-prose.md": (1, 1, 39, 0, 0),
    "fenced-capitals.md": (1, 0, 46, 0, 2), "leads-context.md": (1, 2, 19, 0, 0),
    "leads-objective.md": (1, 1, 40, 0, 0), "leads-standing.md": (1, 6, 21, 0, 0),
    "compact.md": (1, 4, 9, 0, 0), "ids-of-the-header.md": (17, 2, 10, 3, 0),
    "08-tide-table.md": (15, 0, 36, 3, 0), "gate-at-the-end.md": (1, 1, 12, 0, 0),
}  # fmt: skip


def read(name, text=None):
    return forms.read(name, text if text is not None else (PACKS / name).read_text())


def listed(pack):
    return [(p.number, p.title) for p in pack.prompts]


def numbers(pack):
    return [p.number for p in pack.prompts]


def test_every_fixture_has_its_expected_list():
    assert {p.name for p in PACKS.glob("*.md")} == set(EXPECTED) == set(LINES)


@pytest.mark.parametrize("name", EXPECTED)
def test_exactly_the_prompts_are_found_in_the_order_of_the_file(name):
    pack = read(name)
    assert listed(pack) == EXPECTED[name]
    assert pack.form == layouts.FORM
    assert not [p for p in pack.problems if "prompt" in p.message], pack.problems


@pytest.mark.parametrize("name", EXPECTED)
def test_every_line_has_exactly_one_place(name):
    text = (PACKS / name).read_text().splitlines()
    pack = read(name)
    places = layouts.places_of(pack)
    assert len(places) == len(text)
    for line, place in zip(text, places, strict=True):
        assert (place in layouts.PLACES) == bool(line.strip()), line
    assert tuple(layouts.ledger(pack).values()) == LINES[name]
    assert sum(LINES[name]) == sum(1 for line in text if line.strip())


@pytest.mark.parametrize("name", EXPECTED)
def test_the_check_prints_where_the_lines_went(name):
    pack = read(name)
    line = next(x for x in check.report(pack, None) if x.startswith("  lines  "))
    header, shared, prompts, checklist, people = LINES[name]
    assert line == (
        f"  lines  {sum(LINES[name])}: header {header}, shared text {shared}, "
        f"prompts {prompts}, checklist {checklist}, notes for people {people}"
    )


@pytest.mark.parametrize("name", EXPECTED)
def test_the_text_of_a_prompt_is_what_stands_below_its_heading(name):
    lines = (PACKS / name).read_text().splitlines()
    pack = read(name)
    for prompt, after in zip(pack.prompts, [*pack.prompts[1:], None], strict=True):
        end = after.line - 1 if after else len(lines)
        below = "\n".join(lines[prompt.line : end])
        assert prompt.text and below.lstrip("\n").startswith(prompt.text)


def test_the_house_forms_are_counted_line_by_line_too():
    for path in sorted((REPO / "tests/fixtures/packs").glob("*.md")):
        pack = forms.read(path.name, path.read_text())
        lines = [x for x in path.read_text().splitlines() if x.strip()]
        assert sum(layouts.ledger(pack).values()) == len(lines), path.name


# --- what stands around the prompts ---------------------------------------------------------


def test_what_a_phase_says_first_belongs_to_its_prompts_and_to_no_other():
    first, second, third = read("phases.md").prompts
    assert "Everything in this phase goes into `services/harbour/`." in first.shared
    assert first.shared == second.shared
    assert "Pages stand in `web/`" in third.shared and "services/harbour" not in third.shared
    assert "Everything in this phase" not in read("phases.md").context


def test_what_people_read_is_in_no_task_and_named():
    pack = read("phases.md")
    told = pack.context + "".join(p.shared + p.text for p in pack.prompts)
    for words in ("nobody has written", "no table of boats", "no logo", "Open a session",
                  "Start the session again"):  # fmt: skip
        assert words not in told
    assert any("“Gap audit”, “Running this pack”" in n.message for n in pack.notes)


def test_standing_instructions_belong_to_every_prompt():
    pack = read("leads-standing.md")
    assert "Write tests first. Never add a dependency." in pack.context
    assert "Two spaces." in pack.context


def test_the_parts_of_a_prompt_one_level_above_it():
    pack = read("chapter-of-a-plan.md")
    for n, prompt in enumerate(pack.prompts):
        assert f"services/night/part_0{n}.py" in prompt.text
        assert prompt.text.count("## Context") == prompt.text.count("## Idempotency Note") == 1
        assert "Every pack below is one pull request." in prompt.shared
    assert "Fog." not in pack.context + pack.prompts[0].shared
    assert "The harbour master looks" not in pack.prompts[-1].text


def test_a_heading_in_a_fence_is_content():
    pack = read("fenced-prose.md")
    assert "## Notes on style" in pack.prompts[0].text
    assert "## P9.9 — how a berth is numbered" in pack.prompts[2].text
    assert "## Prompt 04-Z" in read("04-crossings.md").prompts[1].text


def test_the_checklist_and_the_stop_are_no_part_of_the_last_prompt():
    pack = read("04-crossings.md")
    assert len(pack.checklist) == 2 and "Timetables" in pack.stop.name
    assert "Checklist" not in pack.prompts[-1].text and "STOP" not in pack.prompts[-1].text


def test_a_stop_between_two_packs_of_a_file_is_a_point_where_a_person_is_asked():
    pack = read("several-packs.md")
    assert list(pack.holds) == [2] and "a person looks at the hall" in pack.holds[2].name
    assert pack.stop is None


# --- the wrong readings of the reviewer's table, with invented content --------------------------


def task(n):
    return (f"\n**Context.** The yard has {n} ropes.\n\n"
            f"**Your task.** Write `yard/rope_{n}.py`.\n\n"
            f"**Definition of done.** `tests/test_rope_{n}.py` passes.\n\n")  # fmt: skip


def ropes(sizes, prompt, group="## PHASE {0} — Yard {0}\n\nThe ropes of yard {0}.\n\n",
          title="# Tern yard — Claude Code Prompt Pack\n\nWe make ropes.\n\n", end=""):  # fmt: skip
    out, n = title, 0
    for g, size in enumerate(sizes, 1):
        out += group.format(g) if group else ""
        for k in range(1, size + 1):
            n += 1
            out += prompt.format(n=n, g=g, k=k) + task(n)
    return out + end


def test_22_prompts_that_were_read_as_4():
    text = ropes((6, 6, 5, 5), "### PROMPT-R{n:02d} — Rope {n}\n")
    pack = read("ropes.md", text)
    assert numbers(pack) == [f"R{n:02d}" for n in range(1, 23)]
    assert not pack.problems


def test_21_prompts_that_were_read_as_6():
    text = ropes((5, 5, 4, 7), "### Prompt {g}.{k} — Rope {n}\n",
                 title="# Tern yard — prompt pack\n\n## How to run this pack\n\nPaste them.\n\n",
                 end="## What comes next\n\nNets.\n")  # fmt: skip
    pack = read("ropes.md", text)
    assert numbers(pack) == [f"{g}.{k}" for g, size in enumerate((5, 5, 4, 7), 1)
                             for k in range(1, size + 1)]  # fmt: skip
    assert not pack.problems


def test_22_prompts_that_were_read_as_24():
    text = ropes((11, 11), "## P{g}.{k} — Rope {n}\n",
                 title="# Tern yard — build prompts\n\n## Gap audit\n\nNo ropes.\n\n",
                 group="", end="## Closing notes\n\nThat was all.\n")  # fmt: skip
    pack = read("ropes.md", text)
    assert len(pack.prompts) == 22 and not pack.problems
    assert pack.prompts[-1].text.endswith("passes.")


def test_a_chained_pack_in_which_no_prompt_was_found():
    for name in ("04-crossings.md", "prefixed.md", "dashes.md"):
        assert numbers(read(name)) == [n for n, _ in EXPECTED[name]]


def test_the_letters_of_a_number_are_kept():
    text = (PACKS / "04-crossings.md").read_text()
    pack = read("a.md", re.sub(r"04-A", "01-A", re.sub(r"04-B", "01-B", text)))
    assert numbers(pack) == ["01-A", "01-B"]
    assert not any("second time" in p.message for p in pack.problems)


def test_40_prompts_that_were_read_as_1():
    text = ("# Tern yard — Prompts\n\nPaste them.\n"
            + "".join(f"\n# Prompt {n} — Rope {n}\n{task(n)}" for n in range(1, 41)))  # fmt: skip
    pack = read("ropes.md", text)
    assert numbers(pack) == [str(n) for n in range(1, 41)] and not pack.problems


@pytest.mark.parametrize("prompts, people", [(15, 4), (18, 1)])
def test_19_where_15_and_18_stand(prompts, people):
    notes = ["Overview", "Sequencing", "Reviewer notes", "Changelog"][:people]
    text = "# Tern yard — swarm prompts\n\n"
    text += "".join(f"## {name}\n\nFor you.\n\n" for name in notes[: people // 2])
    text += "".join(f"## Prompt {n}: Rope {n}\n{task(n)}" for n in range(1, prompts + 1))
    text += "".join(f"## {name}\n\nFor you.\n\n" for name in notes[people // 2 :])
    pack = read("ropes.md", text)
    assert len(pack.prompts) == prompts and not pack.problems
    assert pack.prompts[-1].text.endswith("passes.")


def test_a_hundred_prompts_in_five_packs_of_one_file():
    text = ropes((20,) * 5, "## Prompt {k} — Rope {n}\n", title="",
                 group="# Pack {0} — Yard {0}\n\nThe ropes of yard {0}.\n\n")  # fmt: skip
    pack = read("ropes.md", text)
    assert numbers(pack) == [f"{g}/{k}" for g in range(1, 6) for k in range(1, 21)]
    assert not pack.problems


# --- counts that differ are refused ---------------------------------------------------------------


@pytest.mark.parametrize("line, said", [
    ("**Prompt 2 — Berth service**", "“Prompt 2 — Berth service” begins like prompt 2"),
    ("##Prompt 2 — Berth service", "“Prompt 2 — Berth service” begins like prompt 2"),
    ("```text\nleft open\n\n## Prompt 2 — Berth service", "missing outside"),
])  # fmt: skip
def test_a_prompt_that_is_no_heading_is_a_problem(line, said):
    text = f"# Tern prompts\n\n## Prompt 1 — Boats\n\nDo it.\n\n{line}\n\n" \
           "```text\nDo it.\n```\n\n## Prompt 3 — Tickets\n\nDo it.\n"  # fmt: skip
    pack = read("a.md", text)
    assert numbers(pack) == ["1", "3"]
    assert any(said in p.message for p in pack.problems), pack.problems


def test_the_header_says_how_many_prompts_there_are():
    text = (PACKS / "05-timetables.md").read_text()
    pack = read("a.md", text.replace("prompts: 3 (P05-A..P05-C)", "prompts: 4 (P05-A..P05-D)"))
    assert [(p.line, p.message) for p in pack.problems] == [
        (21, "the header says 4 prompts, 3 are here")]  # fmt: skip


def test_a_form_that_reads_another_number_of_prompts_than_headings_name_is_refused():
    text = "---\nform: plain\n---\n# Tern prompts\n\n## Prompt 1 — Boats\n\nDo it.\n\n" \
           "## Notes for you\n\nLook.\n\n## Prompt 2 — Berths\n\nDo it.\n"  # fmt: skip
    pack = read("a.md", text)
    said = [p.message for p in pack.problems]
    assert any("2 headings name a prompt (1, 2) and 3 prompts were read" in m for m in said)
    assert numbers(read("a.md", text.replace("form: plain\n", ""))) == ["1", "2"]


def test_the_same_number_twice():
    pack = read("a.md", "# Tern prompts\n\n## Prompt 1 — A\n\nDo a.\n\n## Prompt 1 — B\n\nDo b.\n")
    assert [p.message for p in pack.problems] == [
        "prompt 1 is here a second time, first in line 3"]  # fmt: skip


def test_phases_without_prompts_are_refused():
    pack = read("a.md", "# Tern\n\n## Phase 1 — Land\n\nDo it.\n\n## Phase 2 — Sea\n\nDo it.\n")
    assert len(pack.problems) == 2
    assert "reads like a phase or a part, and that is no prompt" in pack.problems[0].message


def test_a_gap_and_a_step_back_are_told():
    text = "# Tern prompts\n\n## Prompt 1 — A\n\nDo.\n\n## Prompt 4 — B\n\nDo.\n\n" \
           "## Prompt 3 — C\n\nDo.\n"  # fmt: skip
    pack = read("a.md", text)
    assert numbers(pack) == ["1", "4", "3"] and not pack.problems
    said = " ".join(n.message for n in pack.notes)
    assert "prompt 4 follows 1: nothing here is called 2" in said
    assert "prompt 3 stands below 4 and runs after it" in said


# --- other ways to write them ---------------------------------------------------------------


@pytest.mark.parametrize("heading, number, title", [
    ("## Prompt 3: The gate", "3", "The gate"), ("## PROMPT 3 – The gate", "3", "The gate"),
    ("### Prompt #3 The gate", "3", "The gate"), ("## 🚢 Prompt 3 — The gate", "3", "The gate"),
    ("## [ ] Prompt 3 — The gate", "3", "The gate"), ("## Prompt 03. The gate", "03", "The gate"),
    ("## 4. Prompt 3 — The gate", "3", "The gate"), ("## `Prompt 3` — The gate", "3", "The gate"),
    ("## Prompt III — The gate", "III", "The gate"), ("## Prompt C — The gate", "C", "The gate"),
    ("## Prompt Three — The gate", "3", "The gate"),
    ("## Prompt 3 of 9 — The gate", "3", "The gate"),
    ("## Prompt 3/9 — The gate", "3", "The gate"),
    ("## Prompt P11-C — The gate", "P11-C", "The gate"),
    ("## Prompt 2.3a — The gate", "2.3a", "The gate"),
    ("##### PROMPT_X3 — The gate", "X3", "The gate"),
    ("## Phase 2 / Prompt 3 — The gate", "3", "The gate"),
    ("## **Prompt 3 — The gate**", "3", "The gate"),
])  # fmt: skip
def test_the_word_and_a_number(heading, number, title):
    pack = read("a.md", f"# Tern\n\n{heading}\n\nBuild `gate.py`.\n")
    assert listed(pack) == [(number, title)]


def test_an_underlined_heading_is_one():
    pack = read("a.md", "Tern prompts\n============\n\nPrompt 1 — A\n-------------\n\nDo a.\n\n"
                        "Prompt 2 — B\n-------------\n\nDo b.\n")  # fmt: skip
    assert listed(pack) == [("1", "A"), ("2", "B")]
    assert [p.text for p in pack.prompts] == ["Do a.", "Do b."]


def test_a_prompt_that_is_commented_out_is_none():
    text = "# Tern prompts\n\n## Prompt 1 — A\n\nDo a.\n\n<!--\n## Prompt 2 — B\n\nDo b.\n-->\n"
    pack = read("a.md", text)
    assert listed(pack) == [("1", "A")] and pack.prompts[0].text == "Do a."
    assert sum(layouts.ledger(pack).values()) == 7


def test_a_block_that_holds_blocks_with_as_many_backticks():
    text = (
        "# Tern prompts\n\n## Prompt 1 — A\n\n```text\nDo a.\n```bash\nmake\n```\n"
        "## Prompt 9 — in the block\n```\n\n## Prompt 2 — B\n\n```text\nDo b.\n```\n"
    )
    pack = read("a.md", text)
    assert numbers(pack) == ["1", "2"] and "## Prompt 9 — in the block" in pack.prompts[0].text
    assert any("read as one, up to line 11" in n.message for n in pack.notes)


def test_a_directory_of_them_is_one_program():
    files = [(n, (PACKS / n).read_bytes()) for n in ("05-timetables.md", "04-crossings.md")]
    packs = check.read_all(files)
    assert [(p.program, p.number) for p in packs] == [("tern", 4), ("tern", 5)]
    program.check(packs, None)
    said = " ".join(p.message for pack in packs for p in (*pack.problems, *pack.notes))
    assert "is also" not in said and "comes later" not in said
