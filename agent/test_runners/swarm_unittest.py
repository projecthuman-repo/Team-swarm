"""`python -m unittest`, and what became of every test in the files the named tests are in.

    python <new directory>/swarm_unittest.py <what follows `-m unittest`>

The directory is outside the repository and holds names.json — {"root": the repository,
"files": [whole paths], "bare"} —; it gets report.json.
"""

from __future__ import annotations

import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if sys.path and os.path.realpath(sys.path[0] or ".") == os.path.realpath(HERE):
    sys.path[0] = os.getcwd()  # as `python -m` has it; `python -P` has neither
sys.path.insert(0, HERE)

import swarm_names  # noqa: E402

sys.path.remove(HERE)
_tests: dict = {}


def _all(suite) -> list:
    if isinstance(suite, unittest.TestSuite):
        return [test for part in suite for test in _all(part)]
    return [] if suite is None else [suite]


def _place(test) -> tuple:
    """(its file, [class …, method])"""
    kind = type(test)
    name = getattr(test, "_testMethodName", "") or str(test)
    if kind.__module__.startswith("unittest."):  # a module that cannot be imported, or
        return None, [name]  # setUpClass (…): none of the class's tests ran
    file = getattr(sys.modules.get(kind.__module__), "__file__", None)
    return file, [*kind.__qualname__.split("."), name]


def _note(test, outcome: str, said: str = "") -> None:
    file, path = _place(test)
    known = _tests.setdefault(test.id(), {"file": file, "path": path, "outcome": "", "said": ""})
    if known["outcome"] != "failed":
        known.update(outcome=outcome, said=said[-3000:])


class Result(unittest.TextTestResult):
    def addSuccess(self, test) -> None:  # noqa: N802 - unittest's names, here and below
        super().addSuccess(test)
        _note(test, "passed")

    def addError(self, test, err) -> None:  # noqa: N802
        super().addError(test, err)
        _note(test, "failed", self.errors[-1][1])

    def addFailure(self, test, err) -> None:  # noqa: N802
        super().addFailure(test, err)
        _note(test, "failed", self.failures[-1][1])

    def addSubTest(self, test, subtest, err) -> None:  # noqa: N802
        super().addSubTest(test, subtest, err)
        if err is not None:
            failed = issubclass(err[0], test.failureException)
            _note(test, "failed", (self.failures if failed else self.errors)[-1][1])

    def addSkip(self, test, reason) -> None:  # noqa: N802
        super().addSkip(test, reason)
        _note(test, "skipped", str(reason))

    def addExpectedFailure(self, test, err) -> None:  # noqa: N802
        super().addExpectedFailure(test, err)
        _note(test, "xfailed")

    def addUnexpectedSuccess(self, test) -> None:  # noqa: N802
        super().addUnexpectedSuccess(test)
        _note(test, "failed", "it is marked as an expected failure, and passes")


class Runner(unittest.TextTestRunner):
    resultclass = Result  # type: ignore[assignment]

    def run(self, test):
        with open(os.path.join(HERE, "names.json")) as f:
            wanted = json.load(f)
        tests = _all(test)
        keep = {os.path.realpath(name) for name in wanted["files"]}
        for one in tests:
            file, path = _place(one)
            near = os.path.relpath(os.path.realpath(file), wanted["root"]) if file else ""
            near = near.replace(os.sep, "/")
            if file and any(swarm_names.means(name, path, near) for name in wanted["bare"]):
                keep.add(os.path.realpath(file))
        kept = []
        for one in tests:
            file, _ = _place(one)
            if file is None or os.path.realpath(file) in keep:
                kept.append(one)
                _note(one, "not run")
        try:
            return super().run(unittest.TestSuite(kept))
        finally:
            errors = [{"file": None, "said": f"{t['path'][0]}: {t['said']}"}
                      for t in _tests.values() if t["file"] is None]  # fmt: skip
            found = [t for t in _tests.values() if t["file"] is not None]
            with open(os.path.join(HERE, "report.json"), "w") as f:
                json.dump({"tests": found, "errors": errors}, f)


if __name__ == "__main__":
    unittest.main(module=None, argv=["python -m unittest", *sys.argv[1:]], testRunner=Runner)
