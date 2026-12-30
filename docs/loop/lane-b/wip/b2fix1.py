R='/home/user/team-swarm/'
def edit(path, pairs):
    s=open(R+path).read()
    for a,b in pairs:
        n=s.count(a)
        assert n==1,(path,n,a[:100]); s=s.replace(a,b)
    open(R+path,'w').write(s)

# --- the model: a prompt is its words; its number is a column of its own
edit('agent/packs/model.py',[
('''        """Changes with what the prompt says, and with nothing else of its file."""
''','''        """Changes with what the prompt says, and with nothing else of its file: not with its
        number, which a prompt put before it may change."""
'''),
('json.dumps([self.number, self.title, text])','json.dumps([self.title, text])'),
('''    allow_missing_gates: list[str] = field(default_factory=list)
''','''    allow_missing_gates: list[str] = field(default_factory=list)
    depends_on: list[str] = field(default_factory=list)  # packs that are to be done before
'''),
])
edit('agent/packs/forms.py',[('''    if "allow_missing_gates" in head:
''','''    if "depends_on" in head:
        pack.depends_on = [n.name for n in head["depends_on"].names(pack)]
    if "allow_missing_gates" in head:
''')])

# --- the tables
for path in ('db/migrations/016_packs.sql','db/schema.sql'):
    edit(path,[
('''-- of its number, title and text
''','''-- of its title and text: a prompt is known by it
'''),
('''  issue       int,
  task_id     uuid REFERENCES tasks(task_id),
''','''  sent        text NOT NULL DEFAULT '',           -- the digest of what the task carries
  issue       int,
  task_id     uuid REFERENCES tasks(task_id),
''')])

# --- Forgejo
edit('agent/packs/forge.py',[
('''    def issue_with(self, mark: str, label: str) -> int | None:
        """The open issue whose text holds `mark`: what a run that was cut short had made."""
        page = 1
        while True:
            found = self.call("GET", "/issues", params={
                "labels": label, "state": "open", "type": "issues", "limit": PAGE, "page": page,
            })  # fmt: skip
            for issue in found:
                if mark in (issue.get("body") or ""):
                    return int(issue["number"])
            if len(found) < PAGE:
                return None
            page += 1
''','''    def _ours(self) -> list[tuple[int, str]]:
        """(number, text) of every open issue about a pack."""
        ours: list[tuple[int, str]] = []
        while True:
            found = self.call("GET", "/issues", params={
                "labels": LABEL, "state": "open", "type": "issues", "limit": PAGE,
                "page": len(ours) // PAGE + 1})  # fmt: skip
            ours += [(int(issue["number"]), issue.get("body") or "") for issue in found]
            if len(found) < PAGE:
                return ours
'''),
('''        if number := self.issue_with(mark, LABEL):  # from a run that was cut short
''','''        number = next((n for n, text in self._ours() if mark in text), None)
        if number:  # from a run that was cut short
'''),
('''        issue = self.call("GET", f"/issues/{number}", missing_ok=True) if number else None
        if issue and issue["state"] == "open":
            try:
                self.call("POST", f"/issues/{number}/comments", json={"body": comment})
                self.call("PATCH", f"/issues/{number}", json={"state": "closed"})
            except Unreachable as err:
                if "HTTP 4" not in str(err):
                    raise
                log.warning("issue #%s stays open: %s", number, err)

    def close_marked(self, mark: str, comment: str) -> None:
        """Every open issue of ours whose text holds `mark`."""
        while number := self.issue_with(mark, LABEL):
            self.close_issue(number, comment)
            if self.issue_with(mark, LABEL) == number:
                return  # it stays open: close_issue has said why
''','''        issue = self.call("GET", f"/issues/{number}", missing_ok=True) if number else None
        if issue and issue["state"] == "open":
            self._close("issues", issue["number"], comment)

    def _close(self, kind: str, number: int, comment: str) -> None:
        # the word last: what stays open gets none, however often this is tried
        try:
            self.call("PATCH", f"/{kind}/{number}", json={"state": "closed"})
            self.call("POST", f"/issues/{number}/comments", json={"body": comment})
        except Unreachable as err:
            if "HTTP 4" not in str(err):
                raise
            log.warning("#%s stays open: %s", number, err)

    def sweep(self, pack: str, keep: Iterable[int | None], comment: str) -> None:
        """Closes every issue about this pack but `keep`: an issue whose answer was lost, or
        that a run made just before it was cut short, is in no table."""
        about = re.compile(rf"^<!-- pack(?:-red|-gate)?:{re.escape(pack)}/", re.M)
        for number, text in self._ours():
            if about.search(text) and number not in keep:
                self._close("issues", number, comment)
'''),
('''    def close_pull(self, number: int, comment: str) -> None:
        self.call("POST", f"/issues/{number}/comments", json={"body": comment})
        self.call("PATCH", f"/pulls/{number}", json={"state": "closed"})
''','''    def withdraw(self, pull: dict | None, comment: str) -> bool:
        """Closes a pull request of an earlier try. -> whether it is merged into
        `integration` all the same: somebody was faster."""
        if pull and pull["state"] == "open":
            self._close("pulls", pull["number"], comment)
            pull = self.pull(pull["number"], "")
        return bool(pull and pull.get("merged") and pull["base"]["ref"] == self.base)
'''),
])
