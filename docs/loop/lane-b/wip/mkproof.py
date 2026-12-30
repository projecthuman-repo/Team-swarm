P="/home/user/team-swarm/docs/loop/lane-b/proofs/"
def prompt(n, title, context, objective, steps, tests, out, idem):
    s = "\n".join(f"{i}. {x}" for i, x in enumerate(steps, 1))
    return f"""## Prompt {n} — {title}

### Context

{context}

### Objective

{objective}

### Constraints

None.

### Steps

{s}

### Acceptance

- Tests: {tests}
- Gates: none

### Out of scope

{out}

### Idempotency note

{idem}

"""
def pack(name, title, extra, prompts, items, stop):
    return f"""---
pack: {name}
title: {title}
{extra}repository: swarm/sandbox-repo
engine: local
role: backend
---

# {title}

{"".join(prompts)}## Completion checklist

""" + "".join(f"- [ ] {i}\n" for i in items) + f"\n## STOP gate\n\n{stop}\n"
open(P+"sample-1.md","w").write(pack("sample-1","Three small steps on the sample repository","program: sample\nnumber: 1\n",[
 prompt(1,"A full page holds per_page items","`paginate` in `tracker/pages.py` returns one item too many whenever a further page follows: its slice\nends at `start + per_page + 1`.",
  "A full page has exactly `per_page` items.",
  ["In `tracker/pages.py`, let the slice in `paginate` end at `start + per_page`.",
   "Write the new file `tests/test_full_page.py` with one test, `test_a_full_page_holds_per_page_items`:\n   `paginate(list(range(25)), 1)` equals `list(range(10))`."],
  "`tests/test_full_page.py::test_a_full_page_holds_per_page_items`","`page_count`, and every other file.","Where the slice ends at `start + per_page` already, only the test is added."),
 prompt(2,"Whether a further page follows","`tracker/pages.py` has `paginate` and `page_count`. A reader of a page cannot ask whether another follows.",
  "A function `has_next(total: int, page: int, per_page: int = 10) -> bool`.",
  ["Add `has_next` to `tracker/pages.py`. It returns `page < page_count(total, per_page)`.",
   "Write the new file `tests/test_has_next.py` with one test, `test_has_next`: `has_next(11, 1)` is true,\n   `has_next(11, 2)` is false and `has_next(0, 1)` is false."],
  "`tests/test_has_next.py::test_has_next`","`paginate` and `page_count` stay as they are.","Where `has_next` is there already, it is not added twice."),
 prompt(3,"How many tasks are open","`Store` in `tracker/store.py` lists the open tasks and does not count them.",
  "A method `Store.count_open(self) -> int`.",
  ["Add `count_open` to the class `Store` in `tracker/store.py`. It returns `len(self.open_tasks())`.",
   "Write the new file `tests/test_count_open.py` with one test, `test_count_open`: a `Store` with two added\n   tasks counts 2, and 1 after `finish(1)`."],
  "`tests/test_count_open.py::test_count_open`","The other methods of `Store`.","Where `count_open` is there already, it is not added twice."),
],["`tests/test_full_page.py::test_a_full_page_holds_per_page_items` passes","`tests/test_has_next.py::test_has_next` passes","`tests/test_count_open.py::test_count_open` passes","`tracker/pages.py` is there"],"A person reads the three pull requests."))
open(P+"sample-red.md","w").write(pack("sample-red","The second of three prompts cannot be met","",[
 prompt(1,"A title in capitals","`tracker/utils.py` has the text helpers `slug` and `shorten`.","A function `shout(text: str) -> str`.",
  ["Add `shout` to `tracker/utils.py`. It returns `text.upper()`.","Write the new file `tests/test_shout.py` with one test, `test_shout`: `shout(\"a b\")` equals `\"A B\"`."],
  "`tests/test_shout.py::test_shout`","`slug` and `shorten`.","Where `shout` is there already, it is not added twice."),
 prompt(2,"A test nobody writes","`tracker/utils.py` has the text helper `shout`. The test that is named below is left out on purpose, so\nthat this prompt cannot be accepted.","A function `whisper(text: str) -> str`.",
  ["Add `whisper` to `tracker/utils.py`. It returns `text.lower()`.","Write no test."],
  "`tests/test_nobody_writes_this.py::test_nobody_writes_this`","Every test file.","Where `whisper` is there already, it is not added twice."),
 prompt(3,"Never released","`tracker/utils.py` has the text helpers of the prompts before.","A function `quiet(text: str) -> str`.",
  ["Add `quiet` to `tracker/utils.py`. It returns `text.strip()`."],"none","Every other file.","Where `quiet` is there already, it is not added twice."),
],["`tests/test_shout.py::test_shout` passes"],"A person looks at why the pack stands."))
