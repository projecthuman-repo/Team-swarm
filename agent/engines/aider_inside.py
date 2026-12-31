"""aider that writes only in its clone (PHC-fit round, A5c; D-114).

aider 0.86.2 shows a file outside the repository, as the swarm's guidance is, by its path
from there: `../../app/AGENTS.md`. A model that puts the same beginning before a new file's
name has aider make the file out there, empty, and the edit is lost. Here such a file is
shown by its name alone, and an edit of a path outside the clone, or of its .git, is refused
in words that go back to the model. Run by path, with aider's own interpreter
(agent/sandbox.py inside_cmd); aider_noop.py uses it too.
"""

import os
import sys

REFUSED = (
    "{path} is not a file of this repository, and nothing was changed. Name every file by its "
    "path from the repository's root, for example tests/test_example.py, and give the edit again."
)


def stay_inside(coder_class) -> None:
    prepare_to_edit, get_rel_fname = coder_class.prepare_to_edit, coder_class.get_rel_fname

    def outside(self, path) -> bool:
        way = os.path.relpath(self.abs_root_path(path), os.path.realpath(self.root))
        parts = way.split(os.sep)
        return parts[0] == ".." or any(p.lower() == ".git" for p in parts)

    def refusing(self, edits):
        edits = list(edits)
        for edit in edits:  # all of them before the first is touched
            goes_to = getattr(edit[1], "move_path", None) if len(edit) > 1 else None  # `patch`
            for path in (edit[0], goes_to):
                if path is not None and outside(self, path):
                    raise ValueError(REFUSED.format(path=path))  # aider gives it to the model
        return prepare_to_edit(self, edits)

    def by_name(self, fname):
        if fname in self.abs_read_only_fnames and outside(self, fname):
            return f"{os.path.basename(fname)} (guidance, not a file of this repository)"
        return get_rel_fname(self, fname)

    coder_class.prepare_to_edit, coder_class.get_rel_fname = refusing, by_name


if __name__ == "__main__":
    from aider.coders.base_coder import Coder
    from aider.main import main

    stay_inside(Coder)
    sys.exit(main())
