"""Whether a prompt can be given to an agent as it stands (lane B, row B12).

    ready               it can
    ready, with notes   it can, and somebody should read what is said of it
    needs you           it cannot: it is for another repository, or its work is out of an agent's
                        reach, which has no network, no account, no cluster and no device

`make pack-check` says it of every prompt, and the pack runner stops before the first one that
needs a person. What counts is what a prompt tells its reader to do. That a workflow is to be
written which deploys something, or what a later pack will do, is work on files like any other.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from agent import repos
from agent.test_runners import swarm_names

from . import known, verify
from .markdown import CODE, ITEM, plain
from .model import Pack, Prompt
from .parts import Line, Part, parts_of
from .registry import Repository

READY, NOTES, PERSON = "ready", "ready, with notes", "needs you"
NAMED = "a person named it with FROM="  # pack_prompts.reason: it runs whatever is said here


@dataclass(frozen=True)
class Verdict:
    kind: str
    why: tuple[str, ...] = ()

    def __str__(self) -> str:
        return self.kind + (f": {'; '.join(self.why)}" if self.why else "")


# --- where it runs -----------------------------------------------------------------------------


def same(one: str, other: str) -> bool:
    """An owner on another host may differ."""
    return one.rsplit("/", 1)[-1].lower() == other.rsplit("/", 1)[-1].lower()


def registered(name: str) -> str | None:
    """The repository as the swarm serves it; "": it is not registered; None: nobody knows."""
    served = repos.served()
    if not served:
        return None
    return next((one for one in served if same(one, name)), "")


def _elsewhere(pack: Pack, prompt: Prompt, here: str) -> str:
    """Why it cannot run in `here` ("": nobody has said yet where it will run)."""
    name = prompt.repository or pack.repository
    if pack.placed or not name or (here and same(name, here)):
        return ""
    known_as = registered(name)
    if known_as is None:
        return ""
    if not known_as:
        return f"the repository it names, {name}, is not registered (make add-repo)"
    return f"it is for {known_as}, and here is {here}: a pack of its own, with REPO={known_as}" \
        if here else ""  # fmt: skip


def _creates(pack: Pack, prompt: Prompt, work: list[Line], here: str) -> str:
    """A repository is made by a person: an agent works in one that is there."""
    why = "it creates a repository: make it, and register it (make add-repo)"
    if pack.makes_repository and prompt is pack.prompts[0] and not pack.placed:
        return why
    for text in _told(prompt, work):
        m = _REPOSITORY.match(text)
        if not m or _PATTERN.match(text[m.end() :]):
            continue
        called = _CALLED.match(text[m.end() :])
        name = m["its"] or (called[1].strip("`*\"'.,;:") if called else "")
        if name and ((here and same(name, here)) or registered(name)):
            continue  # it is there
        if m["host"] or m["command"] or re.fullmatch(r"[a-z0-9][a-z0-9._/-]*", name):
            return why
    return ""


# --- what it needs -----------------------------------------------------------------------------

_CLOUDS = (r"(?:AWS|Amazon|GCP|Google Cloud|Azure|Cloudflare|Vercel|Netlify|Fly(?:\.io)?|Supabase|"
           r"Firebase|Heroku|DigitalOcean|Hetzner|Render|Railway|Linode|OVH|Scaleway|Stripe|Twilio|"
           r"Auth0|Okta|Datadog|Sentry|SendGrid|Mailgun|Cloud Run|App Engine|ECS|EKS|GKE|AKS|"
           r"Lambda|TestFlight|App Store(?: Connect)?|Play (?:Store|Console)|Docker Hub|ECR|GHCR|"
           r"PyPI|npm registry)")  # fmt: skip
_THERE = (rf"(?:production|prod|staging|live|pre-?prod|the (?:live |staging |production |demo |"
          rf"real |k3s |k8s |kubernetes )?(?:cluster|environment|server|servers|host|hosts|cloud|"
          rf"vps|site)|{_CLOUDS})")  # fmt: skip
_A = r"(?:(?:the|a|an|our|your|my|this|these|its|all|new|first|whole|built|final|current)\s+)*"
# a file about it, and not the thing itself: `Create a Terraform module for RDS`, `Deploy workflow`
_ARTEFACT = re.compile(
    r"\b(?:workflows?|scripts?|manifests?|charts?|modules?|runbooks?|docs?|documents?|"
    r"documentation|config(?:uration)?s?|files?|jobs?|tests?|templates?|helpers?|functions?|"
    r"classes|class|adapters?|clients?|interfaces?|mocks?|stubs?|fakes?|steps?|pipelines?|"
    r"targets?|plans?|pages?|guides?|checklists?|schemas?|types?|code|dockerfiles?|instructions|"
    r"examples?|stages?|policy|policies|commands?|parsers?|buttons?|screens?|forms?|"
    r"components?|endpoints?|tables?|models?|events?|handlers?|services?|logic|flows?)\b",
    re.I,
)
_MEANS = re.compile(r"\b(?:workflows?|scripts?|manifests?|charts?|runbooks?|configs?|docs?|"
                    r"documentation|how|what|which|where)\b", re.I)  # fmt: skip
_FIRST = (r"(?:(?:then|now|finally|next|first|last|also|and|lastly|afterwards|please|you|must|"
          r"once (?:green|merged|done)),?\s+)*")  # fmt: skip
_ACCOUNT, _CLUSTER = "a cloud account", "a live cluster"
_SERVER = "a live environment"
_HARDWARE, _NETWORK = "hardware", "the network"
_MAKE = (r"(?:create|open|register|sign up for|set up|provision|configure|enable|buy|order|rent|"
         r"activate|connect|spin up)")  # fmt: skip
_PUT = (r"(?:deploy|roll (?:it )?out|promote|release|ship|launch|apply|install|sync|publish|push|"
        r"upload|submit|migrate|bring|move)(?! (?:workflow|script|job|step|target|pipeline|button|"
        r"command|runbook|docs|config|plan|notes|stage)s?\b)")  # fmt: skip
_TRY = (r"(?:run|test|try|execute|load[- ]test|smoke[- ]test|measure|check|probe|verify|calibrate|"
        r"record|pair|watch)")  # fmt: skip
_TO = r"\b[^.;:]{0,80}?\b(?:to|on|in|into|onto|through|with|via|against|across)\s+"
# (what it needs, a sentence that tells the reader to do it, whether a file about it is meant as
# well). Each begins at the first word
_ACTS = tuple((what, re.compile(_FIRST + way, re.I), thing) for what, way, thing in (
    (_HARDWARE, rf"(?:flash|burn|solder|plug in|wire up|attach)\s+{_A}(?:\w+\s+){{0,3}}(?:firmware|"
                r"boards?|devices?|sensors?|chips?|cables?|sd cards?|image|microcontrollers?)\b",
     False),
    (_HARDWARE, rf"(?:{_TRY}|{_PUT}){_TO}{_A}(?:real |physical |actual |connected )*(?:raspberry "
                r"pi|arduino|esp32|jetson|iphone|ipad|android (?:phone|device)|phone|"
                r"(?:physical|real) (?:device|hardware|printer|scanner|robot)|hardware|"
                r"dev(?:elopment)? board|"
                r"(?:gpu|nvidia) (?:host|box|machine|server)|scanner|printer|robot|oscilloscope)\b",
     False),
    (_CLUSTER, rf"(?:{_TRY}|{_PUT}){_TO}{_A}(?:[\w-]+\s+){{0,2}}(?:clusters?|k3s|k8s|"
               r"kubernetes)\b", False),
    (_ACCOUNT, rf"{_PUT}{_TO}{_A}{_CLOUDS}\b", False),
    (_ACCOUNT, rf"(?:log|sign) in(?:to)?\b[^.;:]{{0,30}}?{_A}{_CLOUDS}\b", False),
    (_ACCOUNT, rf"{_MAKE}\s+{_A}(?:\S+\s+){{0,2}}?{_CLOUDS}\s+(?:\w+\s+)?(?:accounts?|projects?|"
               r"apps?|workers?|organi[sz]ations?|subscriptions?|buckets?|services?|zones?|keys?|"
               r"tokens?|instances?|clusters?|roles?|users?)\b", True),
    (_ACCOUNT, rf"{_MAKE}\s+{_A}(?:\S+\s+){{0,2}}?(?:accounts?\s+(?:at|with|on)\s+{_CLOUDS}|"
               r"hosted zones?|dns (?:records?|zones?|entries)|domain names?|domain\s+`?[\w-]+\."
               r"[a-z]{2,}|(?:s3|gcs|r2) buckets?|rds (?:instances?|databases?)|vpcs?|iam "
               r"(?:roles?|users?)|(?:eks|gke|aks|k3s|kubernetes) clusters?|load balancers?|"
               r"(?:github|slack|oauth) apps?)\b", True),
    (_ACCOUNT, rf"(?:(?:provision|rent|spin up)\s+{_A}[^.;:]{{0,60}}?|(?:buy|order)\s+{_A}"
               r"(?:\w+\s+){0,2}?)\b(?:servers?|machines?|vps|vms?|instances?|nodes?|infrastructure|"
               rf"droplets?|environments?)\b(?!\s+by\b)", True),
    (_SERVER, rf"{_PUT}{_TO}{_A}{_THERE}\b", False),
    (_SERVER, rf"{_TRY}{_TO}{_A}(?:(?:production|prod|staging)\b|(?:live|real)\s+(?:system|site|"
              r"environment|server|database|db|deployment|traffic|data)\b)", False),
    (_SERVER, r"go(?:ing)? live\b|cut over\b|switch (?:the )?(?:dns|traffic)\b", False),
    (_NETWORK, rf"(?:download|crawl|scrape)\s+{_A}(?:[^.;:]{{0,80}}?\bfrom\s+(?:https?://|the "
               r"(?:web|internet|site)|hugging ?face|github|kaggle)|(?:[\w-]+\s+){0,3}(?:model "
               r"weights|weights|datasets?)\b)", False),
    (_NETWORK, r"(?:call|query|hit|request|fetch|test)\b[^.;:]{0,60}?\b(?:live|real|production)\s+"
               r"(?:\w+\s+)?(?:api|service|internet)s?\b", False),
))  # fmt: skip
_COMMANDS = tuple((what, re.compile(way)) for what, way in (
    (_CLUSTER, r"(?:kubectl (?:apply|create|delete|rollout|exec|get|logs|port-forward|scale|patch)|"
               r"helm (?:install|upgrade|uninstall)|argocd|flux (?:bootstrap|reconcile)|"
               r"istioctl)\b"),
    (_ACCOUNT, r"(?:terraform|tofu|terragrunt|pulumi|cdk) (?:apply|up|destroy|deploy|import)\b|"
               r"(?:aws|gcloud|az|doctl|flyctl|fly|heroku|vercel|netlify|wrangler|firebase|supabase|"
               r"eas|railway) (?!--version|--help)|(?:docker|podman) push\b|"
               r"(?:npm|pnpm|yarn|cargo|uv|poetry) publish\b|twine upload\b|fastlane \w"),
    (_HARDWARE, r"(?:esptool(?:\.py)?|openocd|platformio run -t upload|pio run -t upload|"
                r"arduino-cli upload|adb|idf\.py flash)\b"),
    (_NETWORK, r"(?:huggingface-cli|hf) download\b|(?:curl|wget) .*https?://(?!localhost|127\.)"),
))  # fmt: skip
_RUN = re.compile(rf"{_FIRST}(?:run|execute|type|issue|apply it with|deploy it with)\b", re.I)
_REPOSITORY = re.compile(
    rf"{_FIRST}(?:(?:create|initiali[sz]e|make|set up|open|start|bootstrap)\s+"
    r"(?:(?:a|an|the|our|your|new|empty|private|public|separate|fresh|second|blank|bare)\s+)*"
    r"(?P<host>(?:git|github|gitlab|forgejo|gitea|bitbucket)\s+)?(?:mono)?repo(?:sitory)?\b"
    r"|(?:run\s+|execute\s+)?`?(?P<command>(?:gh|glab) repo(?:sitory)? create)\s+"
    r"(?P<its>[\w./-]*))",
    re.I)  # fmt: skip
# a repository that is a class, or what is in one
_PATTERN = re.compile(
    r"^\s*(?:layout|structure|skeleton|scaffold\w*|pattern|class(?:es)?|interface|methods?|"
    r"functions?|modules?|layer|settings?|object|tests?|hygiene|root|files?|for\s+(?!this|the "
    r"(?:project|product|site|app|code)))\b|^`?\w*Repository\b", re.I)  # fmt: skip
_CALLED = re.compile(r"^\s*(?:,?\s*(?:named|called)\s+)?(?:[*_]{0,2}`|[*_]{2}|(?<=named )|"
                     r"(?<=called ))([\w.@/-]+)", re.I)  # fmt: skip
_BY_HAND = re.compile(
    r"\((?:manual(?:ly)?|by hand|human|by a (?:person|human)|human[- ]only|owner|no (?:agent|ai))"
    r"\)|"
    r"\[(?:manual|human|owner)\]|^(?:manual|human)\b(?: (?:step|task|work|check|qa|review|test))?\b"
    r"|\bdone by (?:hand|a (?:person|human))\b", re.I)  # fmt: skip
_SAID_BY_HAND = re.compile(
    r"^(?:this (?:step|prompt|one|part|task) (?:is|must be|has to be)\s+(?:\w+\s+)?(?:manual|"
    r"(?:done|carried out|performed|run) (?:manually|by (?:hand|a (?:human|person)|the owner|"
    r"you)))\b|"
    r"(?:a (?:person|human)|the owner) (?:does|runs|performs|carries out) this\b|"
    r"no agent (?:can|may|does|runs)\b)", re.I)  # fmt: skip
_TOOLS = (r"(?-i:Figma(?: Make)?|FigJam|Lovable|Claude Design|Canva|Sketch|Framer|Webflow|Penpot|"
          r"Adobe XD|Photoshop|Illustrator|Blender|Bolt\.new|v0(?:\.dev)?)")  # fmt: skip
_OF_FILES = (r"(?!['’]s\b|\s+(?:file|tokens?|link|url|plugin|json|export|import\w*|integration|api|"
             r"embed|component|the|a|an)\b)")  # fmt: skip
_DESIGN = re.compile(
    rf"{_FIRST}(?:(?:in|with|using)\s+(?P<tool>{_TOOLS})\b|(?:design|draw|create|build|make|open|"
    rf"sketch|lay out|prototype|paste|compose|update|change|publish|generate|export|go to|start)\b"
    rf"[^.;:]{{0,90}}?\s(?P<tool2>{_TOOLS})\b{_OF_FILES})", re.I)  # fmt: skip
_DESIGN_TITLE = re.compile(rf"^(?P<tool>{_TOOLS})\b{_OF_FILES}|"
                           rf"\b(?:in|with)\s+(?P<tool2>{_TOOLS})\s*$", re.I)  # fmt: skip
_DONE_THERE = re.compile(
    rf"\b(?:is|are|runs?|stays?|goes)\s+(?:now\s+)?(?:live|deployed|running|reachable|published|up|"
    rf"available)?\s*(?:at|in|on|to)\s+{_A}{_THERE}\b|\bis (?:live|deployed)\b(?! (?:by|with) )",
    re.I)  # fmt: skip
_NOT = re.compile(r"\b(?:not|never|no|without|don['’]?t|nothing|unless|instead of|later|would|"
                  r"could|optional(?:ly)?|if)\b", re.I)  # fmt: skip
# parts that tell nobody to do something
_ASIDE = re.compile(
    r"\b(?:context|background|why|constraints?|invariants?|rules|guardrails?|not|never|scope|"
    r"out of scope|non goals?|read first|preconditions?|prerequisites|depends(?: on)?|stop|"
    r"idempotency|commit|files?|notes?|branch|repo(?:sitory)?|implements|references?|"
    r"standing instructions|later|reviewer|human|title|objective|goal)\b"
)


def _work(pack: Pack, prompt: Prompt) -> tuple[list[Line], list[Line]]:
    """(the lines that say what is to be done, those that say when it is done)"""
    work: list[Line] = []
    done: list[Line] = []
    above = Part("")
    for part in parts_of(pack, prompt):
        named = part if part.known or part.kinds or part.by in ("heading", "capitals") else above
        above = named
        if part.kinds & {"accepts", "verifies"}:
            done += part.lines
        elif not part.kinds and not (part.name and _ASIDE.search(named.name or part.name)):
            work += part.lines
    return work, done


def _sentences(lines: Iterable[Line]) -> Iterable[str]:
    """What is not code, sentence by sentence, without the signs of Markdown. Code spans stay."""
    text = ""
    for line in lines:
        if line.code is not None:
            continue
        item = ITEM.match(line.text)
        text += ("\n" if item or not line.text.strip() else " ") + (
            item[1] if item else line.text.strip())  # fmt: skip
    for one in re.split(r"\n|(?<=[.!?])\s+(?=[A-Z`*])|;\s+", text):
        one = re.sub(r"^\[[ xX]\]\s*", "", re.sub(r"\*\*|__", "", one)).strip()
        if one:
            yield one


def _told(prompt: Prompt, work: list[Line]) -> list[str]:
    return [plain(prompt.title), *_sentences(work)]


def _commands(work: list[Line]) -> Iterable[str]:
    """The commands a prompt tells its reader to run: behind `run`, or in a block below it."""
    said, inside = "", False
    for line in work:
        if line.code is None:
            inside = False
            if line.text.strip():
                said = line.text
        elif line.code in ("", "bash", "sh", "shell", "console", "zsh", "terminal"):
            last = re.split(r"(?<=[.;])\s+", ITEM.sub(lambda m: m[1], said).strip())[-1]
            inside = inside or bool(_RUN.search(last) and not _NOT.search(last)
                                    and not re.search(r"`[^`]*\.\w{1,5}`", last))  # fmt: skip
            if inside:
                yield re.sub(r"^\s*[$>]\s+", "", line.text).strip()
    for one in _sentences(work):
        if _RUN.match(one) and not _NOT.search(one.split("`")[0]):
            yield from (m[2].strip() for m in CODE.finditer(one))


def _needs(prompt: Prompt, work: list[Line], done: list[Line]) -> str:
    """What the work of a prompt needs and an agent does not have, with the words that say so."""
    for command in _commands(work):
        for what, way in _COMMANDS:
            if way.match(re.sub(r"^(?:\w+=\S*\s+|sudo\s+)+", "", command)):
                return f"it needs {what}: `{_short(command)}`"
    for text in _told(prompt, work):
        for what, way, thing in _ACTS:
            m = way.match(text)
            about = m and re.match(r"(?:\s+[\w-]+){0,2}", text[m.end() :])
            if m and not (thing and _ARTEFACT.search(m[0] + about[0])) \
                    and not _NOT.search(text[: m.end() + 12]):  # fmt: skip
                return f"it needs {what}: “{_short(text)}”"
    for text in _sentences(done):
        if (m := _DONE_THERE.search(text)) and not _NOT.search(text) and "localhost" not in text \
                and not _MEANS.search(text[: m.start()]):  # fmt: skip
            return f"it needs {_SERVER}: “{_short(text)}”"
    return ""


def _design(prompt: Prompt, work: list[Line]) -> str:
    title = _DESIGN_TITLE.search(plain(prompt.title))
    for m in (title, *(_DESIGN.match(s) for s in _told(prompt, work) if not _NOT.search(s))):
        if m:
            return f"it is work in a design tool ({m['tool'] or m['tool2']})"
    return ""


def _by_hand(prompt: Prompt, work: list[Line]) -> str:
    if _BY_HAND.search(plain(prompt.title)) or any(map(_SAID_BY_HAND.match, _sentences(work))):
        return "it says itself that a person does it"
    return ""


def _no_runner(pack: Pack, prompt: Prompt, repository: Repository | None) -> str:
    """A named test that the checks of its repository cannot judge: its gate is red whatever the
    agent does (agent/acceptance.py). Who writes a pack in one of the forms here names tests for
    that gate, and is told by it."""
    if repository is None or pack.form != known.WRITTEN or not prompt.tests:
        return ""
    runners = verify.runners_of(repository)
    for test in prompt.tests:
        file = swarm_names.split(test.name)[0]
        if not any(not file or runner.files.search(file) for runner in runners):
            return (f"no test runner among the checks of {repository.name} can judge the test "
                    f"`{_short(test.name)}` (.swarm/checks.toml)")  # fmt: skip
    return ""


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= 90 else f"{text[:89]}…"


# --- the verdict -------------------------------------------------------------------------------


def person_for(pack: Pack, prompt: Prompt, repository: Repository | None,
               here: str = "") -> list[str]:  # fmt: skip
    """Why the prompt needs a person, in plain words; nothing: an agent can do it. `here`: the
    repository the pack runs in, where that is known."""
    work, done = _work(pack, prompt)
    found = [_elsewhere(pack, prompt, here), _creates(pack, prompt, work, here),
             _design(prompt, work) or _needs(prompt, work, done), _by_hand(prompt, work),
             _no_runner(pack, prompt, repository)]  # fmt: skip
    return [why for why in found if why]


def _noted(pack: Pack, prompt: Prompt, packs: list[Pack],
           repository: Repository | None) -> list[str]:  # fmt: skip
    """What somebody should read before, and where."""
    span = range(prompt.line, max(prompt.span.stop, prompt.line) + 1)
    lines = sorted({n.line for n in pack.notes if n.line in span})
    found = [f"line{'s' if len(lines) > 1 else ''} {', '.join(map(str, lines))}"] if lines else []
    if pack.form != known.WRITTEN:
        return found
    left = [one for one in verify.of(prompt, repository) if one.why]
    if left and not any(one.command.line in lines for one in left):
        found.append(f"nobody runs {len(left)} of its commands")
    if repository is not None:
        absent = verify.gates_absent(prompt.gates, pack, repository)
        if absent and not any(g.line in lines for g in absent):
            found.append("it names gates the repository does not have")
        if known.told(pack, prompt, packs, repository):
            found.append("it leans on what the repository does not define")
    return found


def of(pack: Pack, prompt: Prompt, packs: list[Pack], repository: Repository | None,
       here: str = "") -> Verdict:  # fmt: skip
    if pack.problems:
        return Verdict(PERSON, ("its pack is refused, see the problems",))
    if why := person_for(pack, prompt, repository, here):
        return Verdict(PERSON, tuple(why))
    if said := _noted(pack, prompt, packs, repository):
        return Verdict(NOTES, tuple(said))
    return Verdict(READY)


def counted(verdicts: Iterable[Verdict]) -> str:
    """`9 ready, 2 ready with notes, 1 needs you`"""
    kinds = [v.kind for v in verdicts]
    people = kinds.count(PERSON)
    return (f"{kinds.count(READY)} ready, {kinds.count(NOTES)} ready with notes, "
            f"{people} need{'s' if people == 1 else ''} you")  # fmt: skip
