"""aider for the run after a repair that changed nothing (P3, D-100).

With the edit format `whole`, aider 0.86.2 applies the first of two listings of
one file: a model that shows the file as it was, then as it should be, changes
nothing. Here a listing equal to its file is dropped when the reply also names the
same file above one that is not; aider's own get_edits does the rest. Run by path,
with aider's own interpreter (agent/sandbox.py, noop_fallback_cmd).
"""

import os
import sys


def drop_unchanged_listings(coder_class) -> None:
    get_edits = coder_class.get_edits

    def changing_edits(self, mode="update"):
        if mode != "update":  # the live display
            return get_edits(self, mode)

        def parse(text):
            self.get_multi_response_content_in_progress = lambda final=False: text
            try:
                return get_edits(self)
            finally:
                del self.get_multi_response_content_in_progress

        def changes(edit):
            path, _, lines = edit
            now = self.io.read_text(self.abs_root_path(path), silent=True) or ""
            return "".join(lines).rstrip("\n") != now.rstrip("\n")

        reply = self.get_multi_response_content_in_progress()
        lines = reply.splitlines(keepends=True)
        fences = [i for i, line in enumerate(lines) if line.startswith(tuple(self.fence))]
        ends = [i + 1 for i in fences[1::2]]  # a listing: up to its closing fence
        parts = ["".join(lines[a:b]) for a, b in zip([0, *ends], [*ends, None], strict=True)]
        # "block": the file's name stands above the listing. Without another such listing
        # an equal one stays, or aider would give the file to the next unnamed code block
        named = {
            edit[0] for p in parts for edit in parse(p) if edit[1] == "block" and changes(edit)
        }

        def gives_way(part):
            return any(edit[0] in named and not changes(edit) for edit in parse(part))

        return parse("".join(p for p in parts if not gives_way(p)))

    coder_class.get_edits = changing_edits


if __name__ == "__main__":
    if os.environ.get("AIDER_PATHS_INSIDE", "1") != "0":  # A5c, as in every other run
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from aider_inside import stay_inside

        sys.path.pop(0)
        from aider.coders.base_coder import Coder

        stay_inside(Coder)
    from aider.coders.wholefile_coder import WholeFileCoder
    from aider.main import main

    drop_unchanged_listings(WholeFileCoder)
    sys.exit(main())
