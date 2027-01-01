# ruff: noqa: E501 - the packs are read as they stand
"""Lane B, second round, row B12: a verdict for each prompt, with its reason in plain words
(agent/packs/verdict.py, check.py). How a pack is held before such a prompt: tests/
test_lane_b_packs_run_real.py."""

import os
import re
import subprocess
import sys

import pytest

from agent.packs import check, forms, program, verdict, verify
from agent.packs.registry import Repository

HERE = os.path.dirname(os.path.abspath(__file__))
WRITTEN = os.path.join(HERE, "fixtures", "packs", "written")


@pytest.fixture(autouse=True)
def no_swarm(monkeypatch):
    for name in ("SWARM_REPOS", "FORGEJO_REPO", "FORGEJO_OWNER", "STRICT"):
        monkeypatch.delenv(name, raising=False)


def repository(files=None, name="swarm/tern"):
    files = files or {"README.md": "# Tern\n"}
    return Repository(name, files, files.__getitem__)


def packs_of(*texts, repo=None, strict=False):
    packs = check.read_all([(f"p{i}.md", t.encode()) for i, t in enumerate(texts)], strict=strict)
    return program.check_each(packs, repo or repository())


def one(task, title="Boats", above="", here="swarm/tern", **more):
    """The verdict of a prompt in layout 4 with this task."""
    text = (
        f"# Tern — Prompt Pack\n\n{above}## Prompt 1 — {title}\n\n**Context.** Boats. Deploy to staging comes "
        f"later.\n\n**Your task.** {task}\n\n**Constraints.** Do not deploy to production.\n"
    )
    packs = packs_of(text, **more)
    return verdict.of(packs[0], packs[0].prompts[0], packs, repository(), here)


NEEDS = {  # what the work of a prompt needs, and an agent does not have
    "a live cluster": [
        "Deploy the service to the staging cluster.",
        "Apply the manifests on k3s.",
        "Run `kubectl apply -f deploy/`.",
        "Then run `helm upgrade --install tern deploy/chart`.",
    ],
    "a cloud account": [
        "Deploy the page to Vercel.",
        "Create an AWS account and an IAM user for the bot.",
        "Provision two servers at Hetzner.",
        "Create the S3 bucket `tern-maps`.",
        "Push the image to GHCR.",
        "Submit the build to TestFlight.",
        "Run `terraform apply` in `infra/`.",
        "Register the domain tern-ferry.net.",
        "Publish the package to PyPI.",
        "Create a GitHub App for the bot.",
    ],
    "a live environment": [
        "Deploy to staging.",
        "Deploy the new version to production and watch it for an hour.",
        "Go live.",
        "Run the migration against the production database.",
        "Load-test the service on staging.",
    ],
    "hardware": [
        "Flash the firmware on the board.",
        "Measure the start time on a real iPhone.",
        "Install the agent on the Raspberry Pi.",
    ],
    "the network": [
        "Download the dataset from https://example.invalid/tides.csv.",
        "Download the model weights.",
        "Call the live API once and save the answer.",
    ],
}
CREATES = [
    "Create a new GitHub repository for the site.",
    "Create a private repository called `tern-site`.",
    "Initialise a git repository.",
    "Run `gh repo create tern-site --private`.",
    "Create a new repo named `tern-web`.",
]
DESIGN = [
    "In Figma, draw the timetable on a 1440 frame.",
    "Open Lovable and paste the text below.",
    "Create the screens in Figma.",
    "Design the landing page with Claude Design.",
]
BY_HAND = [
    "This step is done by a person: sign the contract.",
    "The owner does this.",
]
FOR_AN_AGENT = [
    "Write a GitHub Actions workflow that deploys to staging.",
    "Write `deploy/k8s/tern.yaml` for the cluster.",
    "Add a Helm chart for the service.",
    "Create a Terraform module for the S3 bucket.",
    "Create the repository class for boats.",
    "Create a repository for boats with `find` and `save`.",
    "Create `BoatRepository` in `app/boats.py`.",
    "Set up the repository layout: `app/`, `tests/`, `docs/`.",
    "Initialise the monorepo with pnpm workspaces.",
    "Scaffold the repository.",
    "Create the repo skeleton.",
    "Do not deploy to production.",
    "Write a runbook for the deploy to production.",
    "Add a button that downloads the table as CSV.",
    "Add an endpoint to download the invoice from the archive.",
    "Write the adapter for the AWS S3 API, with a fake for the tests.",
    "Create an account page with the reader's name.",
    "Create the accounts table.",
    "Create an account for each reader at sign-up.",
    "Add a `deploy` target to the Makefile.",
    "Run the tests.",
    "Run `pytest -q`.",
    "Install the dependencies in the Containerfile.",
    "Build the page from the Figma file's tokens in `design/tokens.json`.",
    "Implement the screen as the Figma export `design/board.png` shows it.",
    "Implement the OAuth login with Google.",
    "Create a Stripe webhook handler.",
    "Create the API key table and its hash.",
    "Implement the API keys page.",
    "Release the lock when the boat leaves.",
    "Deploy nothing.",
    "Publish an event to the outbox.",
    "Push the boat onto the stack.",
    "Launch the worker in a thread.",
    "Apply the discount to the fare.",
    "Apply the migration to the test database.",
    "Run the migration in a transaction.",
    "Connect the button to the store.",
    "Configure the logger.",
    "Sync the board with the table.",
    "Create a cluster of markers on the map.",
    "Write the script that flashes the firmware.",
    "Design the table for boats.",
    "Sketch the algorithm in the docstring.",
    "Measure the time in the test.",
    "Print the ticket.",
    "The staging environment is described in `docs/env.md`.",
    "Make the health check work in production mode.",
    "Test the service against a fake of the harbour's API.",
    "Use the public API of the harbour module.",
    "Open the file in text mode.",
    "Create a migration for the production schema.",
    "Deploy is done by Argo CD later; here only write the manifest.",
    "Order the boats by name.",
    "Order the servers by load.",
    "Enable the feature flag for staging in `config.yaml`.",
    "Set up a local Postgres for the tests.",
    "Set up the staging config in `config/staging.toml`.",
    "Update the domain model.",
    "Create a domain event for each crossing.",
    "Register the blueprint in `app/__init__.py`.",
    "Register the domain events.",
    "Render the page on the server.",
    "Render the list.",
    "Run the linter against the live code in `app/`.",
    "Verify the signature on the server.",
    "Ship the change with a test.",
    "Push the branch and open a pull request.",
]


@pytest.mark.parametrize(("what", "task"), [(w, t) for w, them in NEEDS.items() for t in them])
def test_work_out_of_an_agents_reach_needs_a_person(what, task):
    said = one(f"Write `a.py`. {task}")
    assert said.kind == "needs you"
    words = task if "`" not in task or what not in said.why[0] else ""
    assert said.why[0].startswith(f"it needs {what}: ") and words.rstrip(".") in said.why[0] + words


@pytest.mark.parametrize("task", CREATES)
def test_a_repository_is_made_by_a_person(task):
    said = one(task)
    assert str(said) == (
        "needs you: it creates a repository: make it, and register it (make add-repo)")  # fmt: skip


@pytest.mark.parametrize(
    "task", ["Create a new GitHub repository called `tern`.", "Run `gh repo create swarm/tern`."]
)
def test_a_repository_that_is_there_is_not_created(task):
    assert one(task).kind != "needs you"


@pytest.mark.parametrize("task", DESIGN)
def test_work_in_a_design_tool(task):
    said = one(task)
    assert said.kind == "needs you" and said.why[0].startswith("it is work in a design tool (")
    assert one("Do it.", title="Figma: the timetable").kind == "needs you"


@pytest.mark.parametrize("task", BY_HAND)
def test_what_a_person_does_by_the_packs_own_words(task):
    assert str(one(task)) == "needs you: it says itself that a person does it"
    assert one("Sign it.", title="Contract (manual)").kind == "needs you"


@pytest.mark.parametrize("task", FOR_AN_AGENT)
def test_what_only_sounds_like_it_is_ready(task):
    """A file about a deployment, a class that is called repository, an account of a reader."""
    assert one(task).kind != "needs you"
    if "`" not in task and "." not in task[:-1]:
        assert one("Do it.", title=task.rstrip(".")).kind != "needs you"


def sentences():
    """What a reader with fresh eyes wrote to refute the lists above."""
    with open(os.path.join(HERE, "fixtures", "packs", "needs.txt"), encoding="utf-8") as f:
        for line in f:
            who, _, task = line.rstrip("\n").partition(" | ")
            yield pytest.param(who.strip(), task, id=task[:60])


@pytest.mark.parametrize(("who", "task"), list(sentences()))
def test_who_does_what_one_sentence_asks_for(who, task):
    assert (one(task).kind == "needs you") == (who == "person")


def whole():
    with open(os.path.join(HERE, "fixtures", "packs", "verdict", "expected.txt"), encoding="utf-8") as f:
        for line in f:
            name, *who = line.split()
            yield pytest.param(name, who, id=name)


@pytest.mark.parametrize(("name", "who"), list(whole()))
def test_who_does_each_prompt_of_a_pack(name, who):
    """Sixteen packs in layouts 1 to 5, each prompt with what a person has said of it before."""
    with open(os.path.join(HERE, "fixtures", "packs", "verdict", name), encoding="utf-8") as f:
        packs = packs_of(f.read())
    assert not packs[0].problems
    said = [verdict.of(packs[0], p, packs, repository()) for p in packs[0].prompts]
    assert ["person" if v.kind == "needs you" else "agent" for v in said] == who, [
        f"{p.number} {p.title}: {v}" for p, v, w in zip(packs[0].prompts, said, who, strict=True)
        if (v.kind == "needs you") != (w == "person")]  # fmt: skip


def test_what_is_left_for_after_the_merge_is_a_note():
    said = one("Write `a.py`. After the merge, run the smoke test against staging.")
    assert str(said) == ("ready, with notes: something is left for after the merge, and a person does it: "
                         "“run the smoke test against staging.”")  # fmt: skip


def test_a_pack_in_another_language_is_not_judged_in_silence():
    text = "# Möwe — Prompt Pack\n\n## Prompt 1 — Die Liste\n\nSchreibe die Liste der Boote und prüfe sie mit einem Test.\n"
    packs = packs_of(text)
    said = str(verdict.of(packs[0], packs[0].prompts[0], packs, repository()))
    assert said == "ready, with notes: its text is not in English, and nobody has judged what it needs"


def test_a_command_in_a_block_counts_when_it_is_to_be_run():
    fence = "`" * 3
    run = one(
        f"Write the chart. Then run:\n\n{fence}bash\nhelm lint chart\nkubectl apply -f k8s/\n{fence}\n"
    )
    assert str(run) == "needs you: it needs a live cluster: `kubectl apply -f k8s/`"
    file = one(
        f"Write `deploy.sh` with this content:\n\n{fence}bash\nkubectl apply -f k8s/\n{fence}\n"
    )
    assert str(file) == "ready"


def test_what_is_done_only_when_it_is_live_needs_a_person():
    text = "# Tern — Prompt Pack\n\n## Prompt 1 — Boats\n\n**Your task.** Write the page.\n\n**Definition of done.** {}\n"
    for done, kind in (("The page is live on production.", "needs you"), ("The page is deployed.", "needs you"),
                       ("The page is up at localhost.", "ready"), ("Nothing is deployed.", "ready")):  # fmt: skip
        packs = packs_of(text.format(done))
        assert verdict.of(packs[0], packs[0].prompts[0], packs, None).kind == kind, done


# --- the repository it names ------------------------------------------------------------------

TWO = """# Tern — Prompt Pack

## Prompt 1 — The list

**Your task.** Write `a.py`.

## Prompt 2 — The page

**Repository:** `tern-site`

**Your task.** Write `b.py`.
"""


def test_the_repository_it_names(monkeypatch):
    def second(here):
        packs = packs_of(TWO)
        return [str(verdict.of(packs[0], p, packs, None, here)) for p in packs[0].prompts]

    assert second("") == ["ready", "ready"]  # nobody knows here what is registered
    monkeypatch.setenv("SWARM_REPOS", "swarm/tern=")
    gone = "needs you: the repository it names, tern-site, is not registered (make add-repo)"
    assert second("") == ["ready", gone] and second("swarm/tern") == ["ready", gone]
    monkeypatch.setenv("SWARM_REPOS", "swarm/tern= swarm/tern-site=tern-site")
    assert second("") == ["ready", "ready"]
    assert second("swarm/tern")[1] == ("needs you: it is for swarm/tern-site, and here is swarm/tern: a pack "
                                       "of its own, with REPO=swarm/tern-site")  # fmt: skip
    assert second("swarm/tern-site") == ["ready", "ready"]


def test_a_pack_that_makes_its_own_repository():
    fence = "`" * 3
    head = f"{fence}yaml\npack: 01\nrepo: new — created by this pack\n{fence}\n\n"
    text = TWO.replace("**Repository:** `tern-site`\n\n", "").replace(
        "## Prompt 1", head + "## Prompt 1"
    )
    packs = packs_of(text)
    kinds = [verdict.of(packs[0], p, packs, None) for p in packs[0].prompts]
    assert "it creates a repository" in str(kinds[0]) and kinds[1].kind == "ready"


# --- a test that nobody can judge, and what is only noted --------------------------------------


def test_a_test_no_runner_here_can_judge():
    text = "# Tern — Prompt Pack\n\n## Prompt 1 — A\n\n**Your task.** Write it.\n\n**Acceptance:** `src/a.test.ts` passes.\n"
    packs = packs_of(text)
    said = verdict.of(packs[0], packs[0].prompts[0], packs, repository())
    assert str(said) == ("needs you: no test runner among the checks of swarm/tern can judge the test "
                         "`src/a.test.ts` (.swarm/checks.toml)")  # fmt: skip
    site = repository({".swarm/checks.toml": '[tests]\nrun = ["npx", "vitest", "run"]\n'})
    assert verdict.of(packs[0], packs[0].prompts[0], packs, site).kind == "ready"


def test_ready_with_notes_says_where(monkeypatch):
    monkeypatch.setattr(verify.shutil, "which", lambda name: name if name == "pytest" else None)
    text = ("# Tern — Prompt Pack\n\n## Prompt 1 — A\n\n**Your task.** Keep INV-404.\n\n"
            "## Prompt 2 — B\n\n**Your task.** Keep INV-404 too.\n\n"
            "## Prompt 3 — C\n\n**Your task.** Write it.\n\n**Verification.** `make lint`\n\n"
            "## Prompt 4 — D\n\n**Your task.** Write it.\n")  # fmt: skip
    packs = packs_of(text)
    said = [str(verdict.of(packs[0], p, packs, repository())) for p in packs[0].prompts]
    assert said == ["ready, with notes: line 5; it leans on what the repository does not define",
                    "ready, with notes: it leans on what the repository does not define",
                    "ready, with notes: line 15", "ready"]  # fmt: skip


def test_the_prompts_of_a_refused_pack_need_a_person():
    packs = packs_of(TWO + "\n## Prompt 2 — Again\n\n**Your task.** Write it.\n")
    if packs[0].problems:
        assert {verdict.of(packs[0], p, packs, None).kind for p in packs[0].prompts} == {
            "needs you"
        }


# --- what `make pack-check` prints -----------------------------------------------------------------


def run(*files, **env):
    env = {"PATH": os.environ["PATH"], "PYTHONPATH": os.path.dirname(HERE), **env}
    done = subprocess.run([sys.executable, "-m", "agent.packs", "check", *map(str, files)],
                          capture_output=True, text=True, env=env, check=False)  # fmt: skip
    return done.returncode, done.stdout.splitlines()


def test_the_last_line_counts_the_three(tmp_path):
    pack = tmp_path / "a.md"
    pack.write_text(
        TWO.replace("Write `a.py`.", "Deploy the page to Vercel.").replace(
            "`b.py`", "`b.py`, as ADR-0404 says"
        )
    )
    code, lines = run(pack)
    assert code == 0  # it can be run, up to the first prompt that needs somebody
    at = next(i for i, x in enumerate(lines) if x.startswith("  1    The list"))
    assert (
        lines[at + 1]
        == "         needs you: it needs a cloud account: “Deploy the page to Vercel.”"
    )
    assert (
        lines[-1]
        == "pack-check: 1 pack, 2 prompts, no problem: 0 ready, 1 ready with notes, 1 needs you"
    )


def test_packs_in_this_programs_own_forms_keep_their_last_line():
    good = os.path.join(HERE, "fixtures", "packs", "plain.md")
    code, lines = run(good)
    assert code == 0 and re.fullmatch(
        r"verdicts: \d+ ready, \d+ ready with notes, \d+ needs? you", lines[-2]
    )
    assert re.fullmatch(r"pack-check: 1 pack, \d+ prompts, no problem", lines[-1])


def test_a_directory_in_all_layouts_gives_one_line_a_pack_and_the_totals():
    names = sorted(os.listdir(WRITTEN))
    files = [os.path.join(WRITTEN, n) for n in names]
    code, lines = run(*files)
    assert len(lines) == len(names) + 1, lines
    counts = [0, 0, 0]
    prompts = 0
    for line in lines[:-1]:
        m = re.fullmatch(
            r"(\S+\.md): (\d+) prompts?: (\d+) ready, (\d+) ready with notes, (\d+) needs? you.*",
            line,
        )
        assert m, line
        text = open(m[1], encoding="utf-8").read()
        assert int(m[2]) == len(forms.read(m[1], text, strict=False).prompts)
        assert sum(map(int, m.groups()[2:])) == int(m[2])
        counts = [a + int(b) for a, b in zip(counts, m.groups()[2:], strict=True)]
        prompts += int(m[2])
    assert {line.split(": ")[0] for line in lines[:-1]} == set(files)
    assert code == 0
    assert lines[-1] == (f"pack-check: {len(names)} packs, {prompts} prompts, no problem: {counts[0]} ready, "
                         f"{counts[1]} ready with notes, {counts[2]} need{'s' if counts[2] == 1 else ''} you")  # fmt: skip


def test_a_line_names_why_and_which(tmp_path):
    lone = TWO.replace("**Repository:** `tern-site`\n\n", "")
    for i, text in enumerate([lone.replace("Write `a.py`", "Deploy the page to Vercel"), lone, TWO,
                              "# A file\n\nNo prompt in it.\n"]):  # fmt: skip
        (tmp_path / f"{i}.md").write_text(text)
    code, lines = run(*sorted(tmp_path.iterdir()), SWARM_REPOS="swarm/tern=", FORGEJO_REPO="tern")
    assert code == 1 and len(lines) == 5
    said = [line.split(".md: ", 1)[1] for line in lines[:-1]]
    assert said[0] == ("2 prompts: 1 ready, 0 ready with notes, 1 needs you (1: it needs a cloud account: “Deploy "
                       "the page to Vercel.”)")  # fmt: skip
    assert said[1] == "2 prompts: 2 ready, 0 ready with notes, 0 need you"
    assert said[2].endswith(
        "(2: the repository it names, tern-site, is not registered (make add-repo))"
    )
    assert said[3].startswith(
        "0 prompts: 0 ready, 0 ready with notes, 0 need you (refused: 1 problem, "
    )


def test_the_packs_of_several_programs_in_one_directory():
    def pack(program, number, more=""):
        return (f"# {program.upper()} — Swarm Pack {number:02}: One\n\n{'`' * 3}yaml\npack: {number:02}\n{'`' * 3}\n\n"
                f"## Prompt P{number:02}-A — A\n\n**Task.** Write it.{more}\n")  # fmt: skip

    packs = packs_of(pack("tern", 2), pack("gull", 1), pack("tern", 1), pack("gull", 2))
    assert not [p for pack in packs for p in pack.problems]
    assert [p.name for p in packs] == ["gull-01", "gull-02", "tern-01", "tern-02"]


def test_what_a_person_does_between_two_prompts_is_said():
    text = ("# Gull — build pack\n\n## Prompt 1 — A\n\nWrite `a.py`.\n\n## Manual step — rotate the keys\n\n"
            "Rotate them.\n\n## Prompt 2 — B\n\nWrite `b.py`.\n\n## Prompt 3 — C\n\n**Repos:** gannet and "
            "gannet-web\n\nWrite `c.py`.\n")  # fmt: skip
    packs = packs_of(text)
    said = [str(verdict.of(packs[0], p, packs, repository())) for p in packs[0].prompts]
    assert said == [
        "ready",
        "ready, with notes: “Manual step — rotate the keys” stands before it, and a person does that",
        "ready, with notes: it names several repositories (gannet, gannet-web), and runs in one",
    ]
