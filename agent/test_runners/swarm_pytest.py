"""pytest plugin: what became of every test in the files the named tests are in.

Loaded with `-p swarm_pytest` from a new directory outside the repository, which holds
names.json — {"root": the repository, "files": [whole paths], "bare": […]} — and gets
report.json. The tests of all other files are left out, after every deselection the
repository's own settings make. The working directory says nothing: pytest may have been
started in another, and a conftest.py can change it.
"""

from __future__ import annotations

import json
import os

import pytest
import swarm_names

HERE = os.path.dirname(os.path.abspath(__file__))
_tests: dict = {}
_errors: list = []


def _place(config, nodeid: str) -> tuple:
    """(the file, [class …, test[params]]) of a node id, which begins at pytest's root."""
    path, _, rest = nodeid.partition("::")
    head, bracket, params = rest.partition("[")
    names = head.split("::") if rest else []
    if names:
        names[-1] += bracket + params
    root = str(getattr(config, "rootpath", None) or config.rootdir)
    return os.path.join(root, *path.split("/")), names


def _note(config, nodeid: str, outcome: str, said: object = "") -> None:
    file, names = _place(config, nodeid)
    known = _tests.setdefault(nodeid, {"file": file, "path": names, "outcome": "", "said": ""})
    if known["outcome"] != "failed":  # a test that passes and whose teardown fails has failed
        known.update(outcome=outcome, said=str(said)[-3000:])


class Report:
    def __init__(self, config) -> None:
        self.config = config
        with open(os.path.join(HERE, "names.json")) as f:
            self.wanted = json.load(f)

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, items) -> None:
        keep = {os.path.realpath(name) for name in self.wanted["files"]}
        places = [_place(self.config, item.nodeid) for item in items]
        for file, names in places:
            near = os.path.relpath(os.path.realpath(file), self.wanted["root"])
            near = near.replace(os.sep, "/")
            if any(swarm_names.means(name, names, near) for name in self.wanted["bare"]):
                keep.add(os.path.realpath(file))
        kept = [item for item, place in zip(items, places)  # noqa: B905 - strict: 3.10's
                if os.path.realpath(place[0]) in keep]  # fmt: skip
        items[:] = kept
        for item in kept:
            _note(self.config, item.nodeid, "not run")

    def pytest_deselected(self, items) -> None:
        for item in items:
            _note(self.config, item.nodeid, "deselected")

    def pytest_collectreport(self, report) -> None:
        if report.failed:
            file, _ = _place(self.config, report.nodeid)
            _errors.append({"file": file, "said": str(report.longrepr)[-3000:]})
        elif report.skipped:
            _note(self.config, report.nodeid, "skipped", _reason(report))

    def pytest_runtest_logreport(self, report) -> None:
        if report.failed:
            _note(self.config, report.nodeid, "failed", report.longrepr)
        elif report.skipped:
            known = "xfailed" if hasattr(report, "wasxfail") else "skipped"
            _note(self.config, report.nodeid, known, _reason(report))
        elif report.passed and report.when == "call":
            # marked xfail and passes: nobody would hear of it when it fails again
            known = "xfailed" if hasattr(report, "wasxfail") else "passed"
            _note(self.config, report.nodeid, known)

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self) -> None:
        if hasattr(self.config, "workerinput"):  # pytest-xdist: its controller hears of all
            return
        with open(os.path.join(HERE, "report.json"), "w") as f:
            json.dump({"tests": list(_tests.values()), "errors": _errors}, f)


def _reason(report) -> str:
    if getattr(report, "wasxfail", ""):
        return report.wasxfail
    told = report.longrepr
    text = str(told[2] if isinstance(told, tuple) and len(told) == 3 else told or "")
    return text[len("Skipped: ") :] if text.startswith("Skipped: ") else text


def pytest_configure(config) -> None:
    config.pluginmanager.register(Report(config), "swarm-named-tests")
