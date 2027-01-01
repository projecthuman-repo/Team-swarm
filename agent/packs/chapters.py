"""What a chapter of a pack is over, by its heading: rules for every prompt, what a person reads,
the list at the end (lane B, row B8)."""

from __future__ import annotations

import re

from .markdown import Heading, words
from .outline import RANK, RANKED, THE_PROMPTS, Outline, by_p, grouped


def bare(title: str) -> str:
    """The words of a heading without the outline's number."""
    return re.sub(r"^\d{1,3}(?: \d{1,3}){0,2} (?=[a-z])", "", words(title))


_CLOSING = re.compile(
    r"^(?:appendix|appendices|closing|glossary|change ?log|(?:revision|version|document) history|"
    r"epilogue|how to (?:run|use)|running|using|gap audit|gap analysis|what (?:comes )?next|"
    r"next steps|references|notes for (?:me|you|the)|for (?:me|you|the)|end of (?:the "
    r")?(?:pack|file))\b"
)
_CONTENTS = re.compile(r"^(?:table of )?contents$|^toc$|^index$")


def closes(title: str) -> bool:
    """A heading that stands at the end of a file, on whatever level: an appendix, a glossary."""
    return bool(_CLOSING.search(bare(title)))


def holds_the_prompts(title: str) -> bool:
    """`## 7. Prompts`, `## 10. Prompt Pack for a Swarm`."""
    return bool(THE_PROMPTS.match(re.sub(r"^\d[\d ]*", "", words(title))))


def is_contents(title: str) -> bool:
    return bool(_CONTENTS.search(bare(title)))


def for_people(title: str) -> bool:
    """A heading over what a person reads: an audit, how to run the pack, an index."""
    if grouped(title) or governs(title):
        return False
    said = re.sub(r"^[a-z] (?=\w{3})", "", bare(title))  # A. Glossary
    return (
        bool(_PEOPLE.search(said))
        or is_template(title)
        or bool(
            re.search(r"(?i)\((?:you|a person|by hand|the owner|manual(?:ly)?)\b[^()]*\)", title)
        )
    )


def by_a_person(title: str) -> bool:
    """`Checkpoint`, `Deploy to staging`, `Manual step: …` between two prompts."""
    return bool(_BY_A_PERSON.search(bare(title))) and not (grouped(title) or governs(title))


def governs(title: str) -> bool:
    """A heading over what holds for every prompt."""
    return bool(_GOVERNS.search(words(title) + " " + re.sub(r"[^a-z0-9]+", " ", title.lower())))


def for_every(title: str) -> bool:
    """One that says so itself, wherever it stands."""
    return bool(_EVERY.search(re.sub(r"[^a-z0-9]+", " ", title.lower())))


_THIS = r"(?:this|the|these|your|each|all)"
_OF_THE_PACK = r"(?:packs?|documents?|files?|plans?|prompts?)"
_THE_MODEL = r"(?:agents?|models?|claude|codex|swarm|coder|implementers?|ai|llm|engine)"
# of these an audit speaks that is part of the product, or a rule
_PEOPLE = re.compile(
    r"^(?:the |repo(?:sitory)? |code |gap |initial |pre )*audit$|^audit (?:of|findings?|results?|"
    r"summary|report|notes)\b|\b(?:gap|repo(?:sitory)?|codebase) audit\b|"
    r"\bgap analysis\b|^(?:the |open |known )?gaps\b|"
    rf"\bhow (?:to|i|we) (?:run|use|paste|work with|read|apply)\b.*\b{_OF_THE_PACK}\b|"
    r"^how (?:to|i|we) (?:run|use|paste|work|read|apply)(?: (?:it|this|them|these))?$|"
    r"\bhow you (?:run|use|paste|read|apply)\b|\bhowto\b|^usage(?: (?:of|notes?|guide)\b.*)?$|"
    rf"\b{_OF_THE_PACK} usage\b|"
    rf"\bhow {_THIS} {_OF_THE_PACK} (?:works?|is used|are used|runs?|is run)|"
    rf"^(?:running|using|pasting|working through) (?:(?:{_THIS}|it) )*(?:\w+ )?{_OF_THE_PACK}\b|"
    r"^(?:running|using|pasting)(?: (?:it|this|them))?$|\brun(?:ning)? order\b|"
    r"\binstructions for (?:the )?(?:operator|human|person|owner|user|you)$|"
    r"\bfor (?:the )?(?:operator|human|humans|people|person|owner|reader|reviewer|maintainer)s?$|"
    r"\bfor (?:me|you|humans|people)$|"
    r"^(?:table of )?contents$|^toc$|^index$|\bat a glance$|\bin (?:short|brief)$|"
    r"\b(?:prompt|pack|prompts|packs) (?:dependency )?(?:index|map|list|overview|sequence|order|"
    r"inventory|summary|table|schedule|graph)\b|^(?:execution |run |work |recommended |suggested )?"
    r"(?:order|sequence|sequencing)$|"
    r"\border of (?:execution|work)$|^execution (?:plan|order)$|^(?:the )?reading guide$|"
    r"^(?:(?:the|suggested|recommended|proposed) )?(?:schedule|timeline|calendar|budget|costs?|"
    r"estimates?|efforts?|status|progress|history|legend|approvals?|sign offs?|milestones|"
    r"risk register|critical path|epilogue|dependency graph|troubleshooting|faq|retrospective)"
    r"(?: and (?:schedule|timeline|calendar|budget|costs?|estimates?|efforts?|mitigations?))?$|"
    r"^(?:human |manual )?prerequisites for (?:you|humans?|people)$|^human prerequisites$|"
    r"^(?:user )?stories$|^epics?$|^(?:sprint|release|delivery|project|rollout) plan$|^roadmap$|"
    r"^backlog$|^executive summary$|"
    r"^model recommendations?$|^risks and mitigations?$|"
    r"\b(?:effort|time|cost) estimates?\b|^(?:current|project) status$|^change ?log\b|"
    r"^(?:revision|version|document) history$|"
    rf"^about {_THIS} (?:pack|document|file|plan)\b|"
    r"^what this (?:pack|document|file) (?:is|does|covers)\b|^who this\b|"
    r"^before you (?:begin|paste|run)\b|^after (?:the|each|all|this|you)\b|"
    r"^appendix\b|^what (?:comes )?next\b|^next steps\b|^closing (?:notes?|words?|remarks?)$|"
    r"\bretrospective$|\b(?:reviewer|operator|personal|private) notes?$|"
    rf"^notes for (?:me|you|the)\b(?! {_THE_MODEL}\b)(?!.*\b{_THE_MODEL}$)|"
    r"\boperating (?:manual|notes)\b|^parallel(?:ism|ization| lanes)?$|"
    r"^open questions?\b|^questions (?:for|to)\b|^(?:what you do )?by hand$|^manual set ?up\b"
)
_RULES = (r"(?:instructions?|rules?|orders?|context|constraints?|conventions?|requirements?|"
          r"guidelines?|guardrails|directives?|principles|settings|standards?|prompts?|text|block|"
          r"preamble|contracts?|decisions?|invariants?|definitions?|notes|acceptance|gates?|scope|"
          r"policy|policies|brief|header)")  # fmt: skip
_GOVERNS = re.compile(
    r"\b(?:govern\w*|every prompt|all prompts|each prompt|any prompt|every session|paste once|"
    rf"(?:standing|global)(?: (?:\w+ )?{_RULES}\b|$)|constitution|conventions?|ground rules|"
    r"house rules|rules|constraints|invariants|guardrails|"
    r"contracts?(?= (?:for|of|between|all|every|that|governing)\b)|contracts?$|"
    r"read first|inherit\w*|non negotiables?|preamble|"
    r"(?:coding|code|engineering|quality) standards?|"
    r"(?:apply|applies|holds?|valid) (?:to (?:all|every|each)|throughout|everywhere)|"
    r"(?:commit|coding|code) style|quality bar|house style)\b"
)
_EVERY = re.compile(
    r"\b(?:every|all|each|any) (?:of the )?(?:prompts?|packs?|sessions?|tasks?)\b|"
    rf"\bstanding(?: (?:\w+ )?{_RULES}\b|$)|\bpaste once\b|\bgoverns?\b"
)
# between two prompts, a thing that a person does
_BY_A_PERSON = re.compile(
    r"^(?:owner |human |phase \w+ |mid ?point |manual )?(?:check ?points?|sync(?: point)?|demo|"
    r"go live|"
    r"smoke test|hand ?over|sign off|review|break|pause)\b|^manual\b|^(?:deploy|release|ship|"
    r"launch|merge)(?: (?:it|this|to|the)\b|$)|\bby hand\b|^(?:human|owner|person|you)\b"
)
_CHECKLIST = re.compile(
    r"\bcompletion checklist\b|^(?:pack |phase |part )?(?:\w+ )?checklist$|\bexit checklist\b|"
    r"\bclosing checklist\b|\bpack checklist\b|"
    r"\bchecklist (?:for|of) (?:the )?(?:pack|phase|part)\b"
)


def is_checklist(title: str) -> bool:
    """The list a person goes through when the prompts are done."""
    said = words(title)
    return bool(_CHECKLIST.search(said)) and not re.search(r"\bpre ?flight\b", said)


_TEMPLATE = re.compile(
    r"\b(?:prompts?|packs?) (?:templates?|formats?|skeletons?|structure|anatomy|examples?)\b|"
    r"\b(?:templates?|skeletons?|anatomy|examples?|samples?) (?:of|for) (?:a|each|every|the) "
    r"(?:prompt|pack)\b|^(?:example|sample|template) prompts?\b|^(?:the )?(?:template|format)$"
)
_OFF = (r"(?:superseded|obsolete|withdrawn|cancell?ed|do not (?:run|use|paste)|don t (?:run|use)|"
        r"not to be run|no longer (?:needed|used)|old version)")  # fmt: skip


def is_template(title: str) -> bool:
    """What a prompt looks like, and none to run."""
    return bool(_TEMPLATE.search(bare(title))) and not grouped(title)


def not_to_run(title: str, whole: bool = False) -> bool:
    """`Prompt 3 — Fees (withdrawn)`; `whole`: a chapter that says so: `Superseded prompts`."""
    said = re.sub(r"[^a-z0-9()\[\]~]+", " ", title.lower())
    if whole:
        return bool(re.search(rf"\b{_OFF}\b|\bold (?:prompts?|versions?)\b", said))
    return bool(re.search(rf"[(\[][^()\[\]]*\b{_OFF}\b[^()\[\]]*[)\]]\s*$|~~.+~~|"
                          rf"(?<=\w) {_OFF}\s*$", said))  # fmt: skip


def ranked(out: Outline, h: Heading) -> bool:
    """`### P0 — Blockers`, or any P1 in an audit: a rank, no prompt."""
    x = by_p(h.title, loose=True)
    if not x or not re.fullmatch(r"P[0-5](?:\.\d+)?", x[0]):
        return False
    over = [up.title for up in out.over[h.at] if up is not out.title]
    if "." in x[0]:
        return any((for_people(t) or RANKED.search(words(t))) and not grouped(t) for t in over)
    return bool(RANK.match(x[1])) or any(RANKED.search(words(t)) for t in over)
