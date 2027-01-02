"""P5: the documents a stranger follows match the tree: the README's opening, the
user guide, troubleshooting, the release notes, the changelog, the reference."""

import json
import os
import re
import subprocess
import tomllib

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
VERSION = "4.5.0"
GUIDE = "docs/USER_GUIDE.md"
TROUBLE = "docs/TROUBLESHOOTING.md"
NOTES = f"docs/RELEASE_NOTES-{VERSION}.md"
DOCUMENTS = ("README.md", GUIDE, TROUBLE, NOTES, "CHANGELOG.md", "docs/REFERENCE.md")


def read(path):
    with open(os.path.join(ROOT, path)) as f:
        return f.read()


def opening():
    """What the README says to a user, before the part for developers."""
    first, _, rest = read("README.md").partition("\n## For developers and operators\n")
    assert rest
    return first


def code(text):
    """The fenced blocks and the `code` of a text: prose may say "make it"."""
    fences = re.findall(r"^```.*?^```", text, re.M | re.S)
    return "\n".join(fences + re.findall(r"`([^`\n]+)`", re.sub(r"(?ms)^```.*?^```", "", text)))


def targets(text):
    return set(re.findall(r"\bmake ([a-z][a-z0-9-]+)", code(text)))


@pytest.mark.parametrize("name", ["README.md", GUIDE, TROUBLE, NOTES, "CHANGELOG.md"])
def test_every_make_target_named_exists(name):
    text = opening() if name == "README.md" else read(name)
    named = targets(text)
    makefiles = ["Makefile", *(f"mk/{f}" for f in os.listdir(f"{ROOT}/mk"))]
    there = set(re.findall(r"^([a-z][a-z0-9-]*):", "\n".join(map(read, makefiles)), re.M))
    assert named and named <= there, sorted(named - there)
    if name in ("README.md", GUIDE, NOTES):
        assert {"doctor", "start", "add-repo", "task", "status", "results", "stop"} <= named


def test_the_guides_path_is_the_one_the_walkthrough_walks():
    block = read(GUIDE).split("<!-- walkthrough -->")[1].split("<!-- /walkthrough -->")[0]
    walked = [line.split()[1] for line in block.splitlines() if line.startswith("make ")]
    want = re.search(r'^want="(.*)"$', read("scripts/walkthrough.sh"), re.M).group(1)
    assert walked == want.split()
    assert walked == "doctor start add-repo task status results stop start status".split()


def slugs(text):
    heads = re.findall(r"^#+ (.+)$", re.sub(r"(?ms)^```.*?^```", "", text), re.M)
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in heads}


@pytest.mark.parametrize("name", DOCUMENTS)
def test_every_relative_link_resolves(name):
    for link in re.findall(r"\]\(([^)\s]+)\)", read(name)):
        if link.startswith(("http://", "https://")):
            continue
        path, _, anchor = link.partition("#")
        there = os.path.normpath(os.path.join(os.path.dirname(name), path)) if path else name
        assert os.path.exists(os.path.join(ROOT, there)), f"{name}: {link}"
        assert not anchor or anchor in slugs(read(there)), f"{name}: {link}"


def test_the_version_is_the_same_everywhere():
    project = tomllib.loads(read("pyproject.toml"))["project"]
    lock = json.loads(read("relay/package-lock.json"))
    (locked,) = [p["version"] for p in tomllib.loads(read("uv.lock"))["package"]
                 if p["name"] == project["name"]]  # fmt: skip
    stated = {
        "pyproject.toml": project["version"],
        "pyproject.toml, description": re.search(r"v([\d.]+)", project["description"]).group(1),
        "uv.lock": locked,
        "relay/package.json": json.loads(read("relay/package.json"))["version"],
        "relay/package-lock.json": lock["version"],
        "relay/package-lock.json, root": lock["packages"][""]["version"],
        "perses-sla.json": re.search(r"Swarm SLA — v([\d.]+)",
                                     read("deploy/observability/perses-sla.json")).group(1),
        "README.md": re.search(r"v([\d.]+)", read("README.md").splitlines()[0]).group(1),
        "CHANGELOG.md": re.search(r"^## ([\d.]+)", read("CHANGELOG.md"), re.M).group(1),
        "release notes": re.search(r"[\d.]+$", read(NOTES).splitlines()[0]).group(0),
    }  # fmt: skip
    assert set(stated.values()) == {VERSION}, stated


def test_the_changelog_goes_back_to_4_1():
    found = re.findall(r"^## ([\d.]+)", read("CHANGELOG.md"), re.M)
    assert found == ["4.5.0", "4.4.0", "4.3.0", "4.2.0", "4.1.1", "4.1"]


def sources():
    """What may read a setting: not a document, a test or a comment of .env.example."""
    listed = subprocess.run(
        ["git", "ls-files", "agent", "ingest", "scripts", "relay/*.ts", "deploy", "Makefile", "mk"],
        cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()  # fmt: skip
    return "\n".join(
        read(p) for p in listed if p.endswith((".py", ".sh", ".ts", ".yaml", ".mk", "Makefile"))
    )


@pytest.mark.parametrize("name", [GUIDE, TROUBLE, NOTES])
def test_every_setting_named_is_read_somewhere(name):
    text = code(read(name))
    named = set(re.findall(r"\b([A-Z][A-Z0-9_]{2,})=", text))
    named |= set(re.findall(r"^([A-Z][A-Z0-9]*_[A-Z0-9_]+)$", text, re.M))
    assert len(named) >= 8, named
    tree = sources()
    for setting in named:
        how = rf"chosen {setting}\b|\$[({{]?!?{setting}\b|environ[^\n]*[\"']{setting}[\"']|"
        how += rf"process\.env\.{setting}\b"
        assert re.search(how, tree), f"{name} names {setting}, which nothing reads"


# --- proven and not proven ---------------------------------------------------------------
# What the release notes call not proven, as a document may name it, and the word that
# must stand in the same paragraph, list item or table row of the README's opening.
UNPROVEN = ("NVIDIA", r"\bMac\b", "macOS", "Windows", "WSL", "Podman", "[Hh]osted", "Kubernetes")
CLAIMS = (
    r"(works|runs|tested|proven|supported) (on|with|under) (macOS|a Mac|Windows|WSL|Podman|NVIDIA)",
    r"production[- ]ready", r"\bblazing", r"\bseamless", r"better than (Claude|GPT|Codex)",
    r"measured resolved rate of",
)  # fmt: skip


def blocks(text):
    text = re.sub(r"(?ms)^```.*?^```", "", text)
    return [b for b in re.split(r"\n\s*\n|\n(?=[|-])", text) if b.strip()]


def test_the_release_notes_say_what_is_not_proven():
    table = read(NOTES).split("## Proven and not proven")[1].split("\n## ")[0]
    rows = [line for line in table.splitlines() if line.startswith("| ")]
    for subject in (*UNPROVEN, "F8, F9"):
        about = [r for r in rows if re.search(subject, r)]
        assert about, subject
        assert any(re.search(r"\b(not|[Nn]ever)\b", r) for r in about), about
    (linux,) = [r for r in rows if r.startswith("| Linux on x86-64")]
    assert "proven here" in linux and "docs/loop/product-evidence.tsv" in linux


def test_the_readmes_opening_claims_nothing_that_is_not_proven():
    for block in blocks(opening()):
        if any(re.search(subject, block) for subject in UNPROVEN):
            assert re.search(r"\b(not|[Nn]ever)\b", block), block


@pytest.mark.parametrize("name", ["README.md", GUIDE, TROUBLE, NOTES, "CHANGELOG.md"])
def test_no_document_makes_a_claim_of_its_own(name):
    for claim in CLAIMS:
        found = re.search(claim, read(name))
        assert not found, f"{name}: {found.group(0)}"


# --- nothing is dropped ----------------------------------------------------------------------
# the headings of the README before this row: git show fbb1686:README.md
OLD_HEADINGS = (
    "Quickstart (Tier A — one laptop, Podman, no Kubernetes)",
    "Lite path (smallest footprint)",
    "Repo layout",
    "Hard rules (enforced — see `guardrails.md`)",
    "Failure semantics",
    "Models (lineup by hardware tier — v4.1 T4.5)",
    "Every documented option is executable",
    "v4.3 code-quality round — the work committed, judged by the target, measured",
    'v4.1.1 "Lean & Precise" — smaller footprint, sharper code generation',
    'v4.1 "Elevation" — best code as output',
    'v4.2 "Elevation+" — engines, security depth, model improvement',
    "Tier B (production: k3s + Istio ambient)",
    "Qualification gates (pass before unattended overnight runs)",
    "Notes on deviations from the runbook",
)


def test_every_section_the_readme_had_is_still_in_the_repository():
    text = read("README.md") + read("docs/REFERENCE.md")
    for heading in OLD_HEADINGS:
        body = re.search(rf"^#+ {re.escape(heading)}\n(.*?)(?=^##|\Z)", text, re.M | re.S)
        assert body and len(body.group(1)) > 100, heading
