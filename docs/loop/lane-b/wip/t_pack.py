

async def test_a_packs_prompt_is_held_to_its_names(engine_lane):
    """Rows B3 and B5 together: the repository's own checks pass on the first change, the
    test the prompt names is not in it."""
    it = engine_lane
    pack = task_pb2.PackPrompt(pack="p", prompt="2", tests=["tests/test_slug.py::test_named"])
    named = "from slug import slugify\n\n\ndef test_named():\n    assert slugify('A B') == 'a-b'\n"
    it.tools.play("claude", {"write": SLUGIFY}, {"write": {"tests/test_slug.py": named}})
    task = new_task(pack=pack)
    assert (await it.run(task))[0] == "done"
    first, second = (c["stdin"] for c in it.tools.calls("claude"))
    missing = "Not there or not passing:\n- test `tests/test_slug.py::test_named`"
    assert missing in second and missing not in first
    (pull,) = it.forge.pulls
    assert "### Named tests and gates" in pull["body"] and "test_named" in pull["body"]


async def test_a_packs_prompt_without_its_test_is_never_pushed(engine_lane):
    it = engine_lane
    pack = task_pb2.PackPrompt(pack="p", prompt="2", tests=["tests/test_slug.py::test_named"])
    it.tools.play("claude", {"write": SLUGIFY}, {"write": {}}, {"write": {}}, {"write": {}})
    task = new_task(pack=pack)
    assert (await it.run(task))[0] == "failed"
    assert it.forge.pulls == [] and task.branch not in git(it.remote.path, "branch", "--list")
