"""What the work of a prompt needs and an agent does not have (lane B, row B12).

An agent works on the files of one repository. It has no network, no account, no cluster, no
device, and nobody to talk to. What counts is what a prompt tells its reader to do, clause by
clause, a clause being a verb in the imperative and what follows it:

    Build the image and push it to GHCR.        two clauses; the second needs a cloud account
    Write the workflow that pushes it to GHCR.  one clause, and its work is a file
    Create the S3 bucket in `infra/s3.tf`.      a file again
    After the merge, deploy it to staging.      not this prompt's work, and worth a note
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

from .markdown import CODE, ITEM, plain
from .model import Pack, Prompt
from .parts import Line, Part, parts_of

ACCOUNT, CLUSTER, LIVE = "a cloud account", "a live cluster", "a live environment"
HARDWARE, NETWORK, PEOPLE = "hardware", "the network", "people to talk to"

# --- the words --------------------------------------------------------------------------------

_CLOUDS = (
    r"(?-i:AWS|Amazon(?: Web Services)?|GCP|Google Cloud(?: Platform)?|Azure|Cloudflare|Vercel|"
    r"Netlify|Fly(?:\.io)?|Supabase|Firebase|Heroku|DigitalOcean|Hetzner|Render|Railway|Linode|"
    r"OVH|Scaleway|Stripe|Twilio|Auth0|Okta|Datadog|Sentry|SendGrid|Mailgun|Postmark|Mapbox|"
    r"Cloud Run|App Engine|ECS|EKS|GKE|AKS|TestFlight|(?:the )?App Store(?: Connect)?|"
    r"(?:the )?(?:Google )?Play (?:Store|Console)|Docker Hub|ECR|GHCR|PyPI|npm|crates\.io|"
    r"GitHub Pages|GitHub Packages|Grafana Cloud|MongoDB Atlas|Neon|PlanetScale|Upstash|OpenAI|"
    r"Slack|1Password|LaunchDarkly|Grafana|Search Console|Google Analytics)"
)
# what follows a thing that stands by itself: "to the cluster." and not "to the cluster bus"
_ENDS = (
    r"(?=\s*(?:$|[.,;:!?()\[\]—–\"”]|(?:and|or|but|with|using|by|for|via|through|without|within|in|"
    r"on|at|to|from|of|once|twice|so|that|when|where|which|before|after|then|as|while|until|not|"
    r"over|under|first|again|now|today|every|each|if|is|are)\b))"
)
_A = (
    r"(?:(?:the|a|an|our|your|my|this|these|its|their|all|new|first|second|whole|built|final|"
    r"current|own|two|three|four|some)\s+)*"
)
_PLACE = (
    r"(?:production|prod|staging|pre-?prod(?:uction)?|live)(?:\s+(?:database|db|servers?|hosts?|"
    r"environments?|systems?|sites?|clusters?|accounts?|tenants?|deployment|traffic|instances?|"
    r"vps|machines?|cloud))?|(?:real|actual)\s+(?:servers?|environment|site|system|database|"
    r"deployment)|(?:demo|public)\s+(?:server|environment|site)"
)
_A_CLUSTER = (
    r"(?:(?:[\w-]+\s+){0,2}?(?:k3s|k8s|kubernetes|openshift|nomad|eks|gke|aks|staging|production|"
    r"prod|live|real|dev|demo)\s+clusters?|cluster(?!\s+of\b)|k3s|k8s|kubernetes)"
)
_DEVICE = (
    r"(?:(?:(?:real|physical|actual|connected)\s+)?(?:raspberry pi|arduino|esp-?32|esp8266|stm32|"
    r"jetson|iphone|ipad|pixel \d+|android (?:phone|device|tablet)s?|microcontroller|"
    r"oscilloscope|dev(?:elopment)? board)|(?:real|physical|actual|connected)\s+(?:\w+\s+)?"
    r"(?:devices?|hardware|phones?|tablets?|printers?|scanners?|robots?|boards?|sensors?|"
    r"machines?)|target (?:hardware|board|device)|(?:gpu|a100|h100|tpu)"
    r"(?:\s+(?:host|box|machine|server|node))?|hardware)"
)
# a thing that is made of files, whatever it is about: `Write the workflow that deploys …`
_MEANS = re.compile(
    r"\b(?:workflows?|scripts?|manifests?|charts?|modules?|runbooks?|playbooks?|roles?|docs?|"
    r"documents?|documentation|config(?:uration)?s?|files?|jobs?|stages?|steps?|pipelines?|"
    r"targets?|templates?|guides?|checklists?|instructions|makefile|dockerfile|containerfile|"
    r"readme|plans?|commands?|cli|recipes?|actions?|code|functions?|class|classes|adapters?|"
    r"clients?|tests?|helpers?|mocks?|stubs?|fakes?|interfaces?|endpoints?|buttons?|pages?|"
    r"handlers?|services?|hooks?|tools?)\b",
    re.I,
)
# right behind the verb: "Deploy workflow", "Release notes", "Push notifications"
_A_FILE_ABOUT = re.compile(
    r"^(?:\s+[\w-]+){0,2}?\s+(?:workflows?|scripts?|jobs?|steps?|stages?|targets?|pipelines?|"
    r"buttons?|commands?|runbooks?|docs?|documentation|config|plans?|notes|policy|hooks?|"
    r"guides?|notifications?|checklists?|templates?|settings|section|module|helper|logic|"
    r"tests?)\b",
    re.I,
)
# infrastructure that is written down: a file, or a tool that reads files
_AS_FILES = re.compile(
    r"\b(?:terraform|opentofu|pulumi|cdk|cloudformation|bicep|ansible|helm chart|kustomize|"
    r"octodns|crossplane|docker[- ]compose|compose file)\b",
    re.I,
)
_DOMAIN = re.compile(r"(?:[a-z0-9-]+\.)+(?:com|org|net|io|dev|app|ai|co|eu|de|nl|fr|uk|ch|at|it|es|"
                     r"se|dk|info|example|invalid|test)", re.I)  # fmt: skip
_PATH = re.compile(r"[\w.*-]+/[\w./*-]*|[\w-]+\.[a-z]{1,6}")
_NOT_REAL = re.compile(
    r"\b(?:fakes?|mock(?:s|ed)?|stub(?:s|bed)?|fixtures?|test ?containers?|emulators?|simulat\w+|"
    r"simulators?|locally|local|localhost|embedded|in-memory|dry[- ]run|replay\w*|test (?:database|"
    r"db|server|cluster|environment|double)|dev(?:elopment)? server|in (?:the|a) tests?|kind|"
    r"minikube|from (?:a|the) files?)\b",
    re.I,
)
_MAYBE = re.compile(
    r"\b(?:unless|optional(?:ly)?|later|would|could|whether|eventually|someday|nice to have|"
    r"in (?:a|the) (?:later|next|following|separate) (?:prompt|pack|phase|step))\b|"
    r"\b(?:if|when|where)\b(?!\s+(?:all\s+|the\s+|your\s+)*(?:tests?|checks?|gates?|ci|suite|build|"
    r"everything|it|that)\s+(?:\w+\s+)?(?:pass(?:es)?|green|succeeds?|works?|done|clean|ready))",
    re.I,
)
_LATER = re.compile(
    r"^(?:(?:right\s+|shortly\s+)?(?:after|once|when)\s+(?:the\s+|this\s+|it\s+|all\s+)?(?:\w+\s+)?"
    r"(?:is\s+|has\s+been\s+|are\s+)?(?:merged?|merging|deploy(?:ed|ment)?|released?|approved|"
    r"review(?:ed)?|sign-off|landed)|post-(?:merge|deploy))\b",
    re.I,
)
_LATER_BEHIND = re.compile(
    r"\b(?:after|once|when)\s+(?:the\s+|this\s+|it\s+)?(?:\w+\s+)?(?:is\s+|has\s+been\s+)?"
    r"(?:merged?|deployed|released|approved)\b",
    re.I,
)
_NEGATED = re.compile(
    r"^(?:\W*(?:you\s+)?(?:do\s+not|don[’']?t|never|must\s+not|should\s+not|may\s+not|cannot|can[’']t|"
    r"no\s+need\s+to|avoid|refrain|without|instead\s+of|nothing|nobody|no)\b)",
    re.I,
)
_FIRST = re.compile(
    r"^(?:\W*(?:(?:then|now|finally|next|first|firstly|second|secondly|third|last|lastly|also|and|"
    r"afterwards|please|you|we|must|should|will|need to|have to|to|once (?:green|done)|at the end|"
    r"in the end|step \d+|make sure to|be sure to|go ahead and|\d+[.)])[,:]?\s+)+|\W+)",
    re.I,
)

_DEPLOY = (
    r"(?:re-?)?deploy|roll\s+(?:\w+\s+|⟦\d+⟧\s+){0,4}?out|promote|provision|go\s+live|cut\s+over"
)
_PUT = (
    r"release|ship|launch|apply|install|sync|publish|push|upload|submit|migrate|bring|move|copy|"
    r"import|restore|roll\s+back|set\s+up|configure|enable|start|restart|reboot|stop|scale|switch|"
    r"point|register|send|build|create|add|open|change|update|put|store|save|set|bootstrap|join|"
    r"turn|flip|upgrade|downgrade|take|dump|back\s+up|import"
)
_TRY = (
    r"run|re-?run|test|try|execute|load[- ]?test|smoke[- ]?test|measure|check|probe|verify|"
    r"validate|"
    r"confirm|calibrate|record|pair|watch|monitor|benchmark|profile|train|fine-?tune|query|debug|"
    r"demonstrate|seed|backfill|observe|inspect"
)
_GET = (
    r"download|crawl|scrape|fetch|pull|clone|call|hit|request|obtain|get|order|buy|purchase|rent|"
    r"renew|generate|issue|sign\s+up|sign\s+in|log\s+in|log\s+into|ssh|connect|activate|spin\s+up|"
    r"invite|verify|delete|rotate|grant"
)
_HANDS = (
    r"flash|burn|solder|plug|unplug|wire|attach|mount|photograph|film|interview|ask|post|announce|tweet|email|"
    r"e-mail|phone|meet|negotiate|sign|sketch|draw|design|use|write|implement|document|define|"
    r"make|ensure|tag|export|paste"
)
_VERBS = rf"(?:{_DEPLOY}|{_PUT}|{_TRY}|{_GET}|{_HANDS})"
_CUT = re.compile(
    rf"(\s*[,;:—–]\s*(?:and\s+|then\s+|or\s+|but\s+|finally\s+|lastly\s+)*|\s+(?:and\s+then|and|then|or|"
    rf"but)\s+)(?=(?:{_VERBS})\b)",
    re.I,
)

# --- what each clause needs --------------------------------------------------------------------

_TO = r"\b[^;:]{0,90}?\b(?:to|on|in|into|onto|through|with|via|against|across|at|from|using)\s+"


def _re(text: str) -> re.Pattern:
    return re.compile(text, re.I)


_KEY = r"(?:api\s+|access\s+|secret\s+|auth\s+|personal\s+)?(?:keys?|tokens?|credentials?|secrets?)"
_RESOURCE = (
    r"(?:hosted\s+zones?|dns\s+(?:records?|zones?|entries|entry)|(?:s3|gcs|r2)\s+buckets?|"
    r"(?:storage\s+)?buckets?\s+(?:on|in|at)\s+" + _CLOUDS + r"|rds\s+(?:instances?|databases?)|"
    r"(?:ec2\s+)?instances?\s+(?:on|in|at)\s+" + _CLOUDS + r"|vpcs?|iam\s+(?:roles?|users?|"
    r"polic(?:y|ies))|(?:eks|gke|aks|k3s|kubernetes|k8s)\s+clusters?|load\s+balancers?|"
    r"(?:github|slack|oauth|discord|gitlab)\s+(?:apps?|bots?)|resource\s+groups?|lambda\s+functions?"
    r"\s+(?:on|in)\s+" + _CLOUDS + r")"
)
_FILES_DO = True  # the same words about a file mean work on a file
# (what it needs, the clause that says so, whether a file in the sentence makes it work on files)
_ACTS: tuple[tuple[str, re.Pattern, bool], ...] = (
    (CLUSTER, _re(rf"(?:{_DEPLOY}|{_PUT}|{_TRY}){_TO}{_A}{_A_CLUSTER}{_ENDS}"), False),
    (
        HARDWARE,
        _re(rf"(?:{_DEPLOY}|{_PUT}|{_TRY}|connect|plug|mount|attach){_TO}{_A}{_DEVICE}{_ENDS}"),
        False,
    ),
    (
        HARDWARE,
        _re(
            rf"(?:flash|burn|solder|plug\s+in|unplug|wire\s+up|calibrate)\s+{_A}(?:\w+\s+)"
            r"{0,3}?(?:firmware|boards?|devices?|sensors?|chips?|cables?|sd\s+cards?|"
            r"microcontrollers?|load\s+cells?|probes?|esp-?32|leds?)\b"
        ),
        False,
    ),
    (HARDWARE, _re(r"(?:photograph|film)\s+(?:the|each|all|every|our)\b"), False),
    (
        HARDWARE,
        _re(
            rf"(?:attach|connect|mount)\s+{_A}(?:\w+\s+){{0,2}}?(?:boards?|sensors?|cables?|"
            rf"sd\s+cards?|probes?|displays?){_ENDS}"
        ),
        _FILES_DO,
    ),
    (
        HARDWARE,
        _re(
            rf"(?:{_PUT}|{_TRY}|connect|plug)\b[^;:]{{0,80}}?\b(?:by|over|via|through)\s+"
            r"(?:usb|jtag|serial)\b"
        ),
        _FILES_DO,
    ),
    (ACCOUNT, _re(rf"(?:{_DEPLOY}|{_PUT}){_TO}{_A}{_CLOUDS}{_ENDS}"), _FILES_DO),
    (
        ACCOUNT,
        _re(
            rf"(?:{_DEPLOY}|{_PUT}|{_TRY}){_TO}{_A}(?:{_CLOUDS}\s+)?(?:account|(?:cloud\s+|web\s+)"
            rf"?console|registrar|(?:repository|repo|github|gitlab|organi[sz]ation)\s+settings){_ENDS}"
        ),
        _FILES_DO,
    ),
    (
        ACCOUNT,
        _re(rf"(?:in|on)\s+{_A}{_CLOUDS}\s+(?:console|dashboard|portal|settings)\b"),
        _FILES_DO,
    ),
    (
        ACCOUNT,
        _re(rf"(?:log\s*in(?:to)?|sign\s+in(?:to)?)\b[^.;:]{{0,30}}?{_A}{_CLOUDS}\b"),
        _FILES_DO,
    ),
    (ACCOUNT, _re(r"sign\s+up\s+(?:for|at|with|to)\b"), False),
    (
        ACCOUNT,
        _re(
            rf"(?:{_PUT}|{_GET}|{_DEPLOY})\s+{_A}(?:[\w-]+\s+){{0,2}}?{_CLOUDS}\s+(?:\w+\s+)?"
            r"(?:accounts?|projects?|organi[sz]ations?|subscriptions?|buckets?|zones?|tenants?|"
            rf"apps?|workspaces?|{_KEY}|dashboards?){_ENDS}"
        ),
        _FILES_DO,
    ),
    (
        ACCOUNT,
        _re(
            rf"(?:{_PUT}|{_GET})\s+{_A}(?:[\w-]+\s+){{0,2}}?accounts?\s+(?:at|with|on)\s+"
            rf"{_CLOUDS}"
        ),
        _FILES_DO,
    ),
    (
        ACCOUNT,
        _re(rf"(?:{_PUT}|{_GET}|{_DEPLOY})\s+{_A}(?:[\w-]+\s+){{0,2}}?{_RESOURCE}\b"),
        _FILES_DO,
    ),
    (
        ACCOUNT,
        _re(
            rf"(?:{_PUT}|{_GET})\s+{_A}{_KEY}\s+(?:from|at|with|in)\s+{_A}"
            rf"(?:{_CLOUDS}|(?-i:[A-Z])\w+){_ENDS}"
        ),
        _FILES_DO,
    ),
    (
        ACCOUNT,
        _re(
            r"(?:buy|purchase|register|order|renew)\s+(?:\w+\s+){0,2}?domains?\b(?:\s+names?\b|"
            r"\s+⟦|\s*$)"
        ),
        _FILES_DO,
    ),
    (
        ACCOUNT,
        _re(
            rf"(?:(?:provision|rent|spin\s+up)\s+{_A}[^.;:]{{0,60}}?|(?:buy|purchase)\s+{_A}"
            r"(?:\w+\s+){0,2}?|order\s+(?:a|new|two|three|four|\d+)\s+(?:\w+\s+){0,2}?)\b(?:servers?|machines?|vps|vms?|instances?|nodes?|"
            r"infrastructure|droplets?|environments?|hardware|licen[cs]es?)\b(?!\s+by\b)" + _ENDS
        ),
        _FILES_DO,
    ),
    (
        ACCOUNT,
        _re(
            rf"apply\s+(?:it|them|this|{_A}(?:terraform|plan|infrastructure|stack)(?:\s+"
            rf"(?:plan|changes))?){_ENDS}"
        ),
        False,
    ),
    (
        NETWORK,
        _re(
            rf"(?:obtain|get|request|issue|renew)\s+{_A}(?:\w+\s+){{0,2}}?certificates?\b[^;:]"
            r"{0,40}?\b(?:from|via|with)\s+(?:let['’]?s\s+encrypt|acme|certbot)"
        ),
        _FILES_DO,
    ),
    (
        LIVE,
        _re(
            rf"(?:{_DEPLOY}|{_PUT}|{_TRY}|ssh|connect|log\s+in|log\s+into)(?:{_TO}|\s+(?:in)?to\s+)"
            rf"{_A}(?:{_PLACE}){_ENDS}"
        ),
        False,
    ),
    (LIVE, _re(r"ssh\s+(?:in)?to\b"), False),
    (LIVE, _re(r"go\s+live\b|cut\s+over\b"), False),
    (
        LIVE,
        _re(
            r"switch\s+(?:the\s+)?(?:dns|traffic)\b|(?:make|put|bring)\b[^;:]{0,50}?\b(?:online|"
            r"(?:available|reachable|public)\s+(?:at|on|under)\s+(?:⟦url|the\s+(?:web|internet))|"
            r"on\s+the\s+(?:web|internet))"
        ),
        _FILES_DO,
    ),
    (LIVE, _re(r"(?:re-?)?deploy\s+(?!nothing|no\b|is\b|as\b|by\b|-)"), _FILES_DO),
    (
        NETWORK,
        _re(
            rf"(?:download|crawl|scrape|fetch|pull|clone|get)\s+{_A}(?:[^;:]{{0,80}}?\bfrom\s+"
            rf"{_A}(?:⟦url|web{_ENDS}|internet|site{_ENDS}|hugging\s?face|github"
            rf"{_ENDS}|kaggle|zenodo|npm{_ENDS}|pypi{_ENDS})|⟦url)"
        ),
        False,
    ),
    (
        NETWORK,
        _re(
            rf"(?:download|pull|fetch)\s+{_A}(?:[\w-]+\s+){{0,3}}?(?:model\s+weights|weights|"
            rf"datasets?|checkpoints?){_ENDS}"
        ),
        _FILES_DO,
    ),
    (NETWORK, _re(r"(?:crawl|scrape)\s+(?:\w+\s+){0,6}?⟦url"), False),
    (
        NETWORK,
        _re(
            rf"(?:call|query|hit|request|fetch|{_TRY})\b[^;:]{{0,60}}?\b(?:live|real|production|"
            rf"actual)\s+(?:\w+\s+){{0,3}}?(?:apis?|internet|web\s?services?|endpoints?|service){_ENDS}"
        ),
        _FILES_DO,
    ),
    (
        PEOPLE,
        _re(
            r"(?:post|announce|publish|tweet|share)\b[^;:]{0,60}?\b(?:on|to)\s+(?-i:LinkedIn|"
            r"Twitter|X|Mastodon|Bluesky|Facebook|Instagram|Hacker News|Reddit|Product Hunt)\b"
        ),
        False,
    ),
    (
        PEOPLE,
        _re(
            r"(?:interview|phone|negotiate\s+with|meet(?:\s+with)?|talk\s+to|ask)\s+"
            r"(?:\w+\s+){0,3}?(?:users?|customers?|people|stakeholders?|masters?|owners?|"
            r"librarians?|readers?|lawyers?|clients|operators?|teachers?|experts?)\b"
        ),
        False,
    ),
    (PEOPLE, _re(rf"(?:sign|negotiate)\s+{_A}(?:\w+\s+)?(?:contract|agreement|dpa|nda)\b"), False),
)

_COMMANDS = tuple((what, re.compile(way)) for what, way in (
    (CLUSTER, r"(?:kubectl (?:apply|create|delete|rollout|exec|get|logs|port-forward|scale|patch|"
              r"set|cp|run|drain|label)|helm (?:install|upgrade|uninstall|rollback)|argocd|"
              r"flux (?:bootstrap|reconcile)|istioctl|k9s)\b"),
    (ACCOUNT, r"(?:terraform|tofu|terragrunt|pulumi|cdk) (?:apply|up|destroy|deploy|import)\b|"
              r"(?:aws|gcloud|az|doctl|flyctl|fly|heroku|vercel|netlify|wrangler|firebase|supabase|"
              r"eas|railway|hcloud|stripe|sentry-cli) (?!--version|--help)|(?:docker|podman) (?:"
              r"push|login)\b|(?:npm|pnpm|yarn|cargo|uv|poetry) publish\b|twine upload\b|"
              r"fastlane \w|"
              r"gh (?:secret|release|api|workflow|variable) "),
    (HARDWARE, r"(?:esptool(?:\.py)?|openocd|(?:platformio|pio) run .*(?:-t|--target) upload|"
               r"arduino-cli upload|adb|idf\.py (?:-p \S+ )?flash)\b"),
    (LIVE, r"(?:ssh|scp|sftp) \S|rsync .*\w:\S"),
    (NETWORK, r"(?:huggingface-cli|hf) download\b|kaggle |(?:curl|wget) .*https?://(?!localhost|"
              r"127\.|0\.0\.0\.0)"),
))  # fmt: skip
_RUN = re.compile(
    rf"^(?:{_DEPLOY}|run|re-?run|execute|type|issue|use|apply|install|push|publish|log\s*in|upload|"
    r"release|start|call)\b",
    re.I,
)

_REPOSITORY = re.compile(
    r"^(?:(?:create|initiali[sz]e|init|make|set\s+up|open|start|bootstrap|add)\s+"
    r"(?:(?:a|an|the|our|your|new|empty|private|public|separate|fresh|second|blank|bare|own)\s+)*"
    r"(?P<host>(?:git|github|gitlab|forgejo|gitea|bitbucket)\s+)?(?:mono)?repo(?:sitory)?\b"
    r"|(?:run\s+|execute\s+)?`?(?P<command>(?:gh|glab) repo(?:sitory)? create)\s+"
    r"(?P<its>[\w./-]*))",
    re.I)  # fmt: skip
# "create `tern-web` as a new repository", "split the page out into its own repository"
_INTO_ITS_OWN = re.compile(
    r"^(?:create|make|set\s+up|start|split|move|extract|put|factor|pull)\b(?P<what>[^;:]{0,80}?)\b"
    r"(?:as|in|into|to)\s+(?:a|an|its|their)\s+(?:(?:new|separate|fresh|private|public|own)\s+)+"
    r"(?:git\s+|github\s+)?repo(?:sitory)?(?:\s+`|" + _ENDS + ")", re.I)  # fmt: skip
_ON_A_HOST = re.compile(r"\b(?:on|at|in)\s+(?-i:GitHub|GitLab|Bitbucket|Forgejo|Gitea|Codeberg)\b|"
                        r"\bunder\s+the\s+\S+\s+organi[sz]ation\b", re.I)  # fmt: skip
_NEW_FOR = re.compile(
    r"^\s+for\s+(?:the|our|this|a|an)\s+(?:\w+\s+){0,2}?(?:app|site|website|product|project|service|"
    r"frontend|backend|api|library|docs|documentation|infrastructure|game)"
    + _ENDS, re.I)  # fmt: skip
# a repository that is a class, or what is in one
_PATTERN = re.compile(
    r"^\s*(?:layout|structure|skeleton|scaffold\w*|pattern|class(?:es)?|interface|methods?|"
    r"functions?|modules?|layer|settings?|object|tests?|hygiene|root|files?|for\s+(?!this|the "
    r"(?:project|product|site|app|code)))\b|^`?\w*Repository\b", re.I)  # fmt: skip
_CALLED = re.compile(r"^\s*(?:,?\s*(?:named|called)\s+)?(?:[*_]{0,2}`|[*_]{2}|(?<=named )|"
                     r"(?<=called ))([\w.@/-]+)", re.I)  # fmt: skip

_TITLE_BY_HAND = re.compile(
    r"[(\[](?:manual(?:ly)?|by hand|human|by a (?:person|human)|(?:human|owner|operator)[- ]only|"
    r"owner|operator|no (?:agent|ai))[)\]]|^(?:manual|human)\s+(?:steps?|tasks?|work|checks?|qa|"
    r"testing|verification|reviews?|actions?|tests?)(?=\s*(?:$|[:(\[—–-]|(?:of|on|for|in)\b))|"
    r"\bdone by (?:hand|a (?:person|human))\b|"
    r"^(?-i:HUMAN|MANUAL)\b",
    re.I)  # fmt: skip
_SAID_BY_HAND = re.compile(
    r"^(?:this (?:step|prompt|one|part|task|phase) (?:is|must be|has to be)\s+(?:\w+\s+)?(?:manual|"
    r"(?:done|carried out|performed|run) (?:manually|by (?:hand|a (?:human|person)|the (?:owner|"
    r"operator)|you)))\b|(?:a (?:person|human)|the (?:owner|operator)) (?:does|runs|performs|"
    r"carries out) (?:this(?=\s*(?:$|[.,;:!]|(?:prompt|step|one|part|by hand)\b))|"
    r"every (?:prompt|step) of this)|no agent (?:can|may|does|runs)\b)",
    re.I)  # fmt: skip

_TOOLS = (r"(?-i:Figma(?: Make)?|FigJam|Lovable|Claude Design|Canva|Sketch|Framer(?! Motion)|"
          r"Webflow|Penpot|Adobe XD|Photoshop|Illustrator|Blender|Bolt\.new|v0\.dev|"
          r"v0(?=\s*(?:$|[,;:)]|\.(?:\s|$)|and\b)))")  # fmt: skip
_OF_FILES = (r"(?!['’]s\b|-|\s+(?:files?|tokens?|link|url|plugin|json|export|import\w*|integration|"
             r"api|embed|component|the|a|an|of)\b)")  # fmt: skip
_DESIGN = re.compile(
    rf"^(?:(?:in|with|using)\s+(?P<tool>{_TOOLS})\b|use\s+(?P<tool3>{_TOOLS})\s+to\b|"
    rf"(?:create|make|open|start|duplicate)\s+(?:an?\s+|the\s+|new\s+)*(?P<tool4>{_TOOLS})\s+(?:files?|"
    r"boards?|projects?|documents?|canvas)\b|(?:design|draw|create|build|make|open|sketch|lay out|"
    r"prototype|paste|compose|update|change|publish|generate|export|go to|start|mock up)\b"
    rf"[^.;:]{{0,90}}?\s(?P<tool2>{_TOOLS})\b{_OF_FILES})", re.I)  # fmt: skip
_DESIGN_TITLE = re.compile(rf"^(?P<tool>{_TOOLS})\b{_OF_FILES}|"
                           rf"\b(?:in|with)\s+(?P<tool2>{_TOOLS})\s*$", re.I)  # fmt: skip
_FROM_IT = re.compile(rf"\b(?:from|after|as|like|per|following)\b[^.;:]{{0,40}}{_TOOLS}", re.I)

_DONE_THERE = re.compile(
    rf"\b(?:(?:is|are|stays?|goes)\s+(?:now\s+)?(?:live|deployed|running|reachable|published|up|"
    rf"online|available|visible)?|runs?|shows?|answers?|works?)\s*\b(?:at|in|on|to)\s+{_A}"
    rf"(?:{_PLACE}|{_CLOUDS}|(?:the|our)\s+(?:\w+\s+)?cluster){_ENDS}|"
    r"\b(?:is|are) (?:live|deployed)\b(?! (?:by|with) )",
    re.I)  # fmt: skip
_ABOUT = re.compile(r"\b(?:workflows?|scripts?|manifests?|charts?|runbooks?|configs?|docs?|"
                    r"documentation|how|what|which|where)\b", re.I)  # fmt: skip
_NOT = re.compile(r"\b(?:not|never|no|without|don['’]?t|nothing|unless|instead of|later|would|"
                  r"could|optional(?:ly)?|if)\b", re.I)  # fmt: skip
# parts that tell nobody to do something
_ASIDE = re.compile(
    r"\b(?:context|background|why|constraints?|invariants?|rules|guardrails?|not|never|scope|"
    r"out of scope|non goals?|read first|preconditions?|prerequisites|depends(?: on)?|stop|"
    r"idempotency|commit|files?|notes?|branch|repo(?:sitory)?|implements|references?|"
    r"standing instructions|later|reviewer|human|title|example|assumptions?)\b"
)
_AIM = re.compile(r"\b(?:objective|goal|aim|purpose|outcome)\b")
_WRITES = re.compile(
    r"^(?:write|create|add|implement|extend|update|change|edit|fix|refactor|define|generate|build|"
    r"document|draft|put|move|rename|split|introduce|make)\b",
    re.I,
)


# --- the text ------------------------------------------------------------------------------------


@dataclass
class Work:
    """What a prompt tells its reader, by what it is for."""

    does: list[Line]  # what is to be done
    done: list[Line]  # when it is done
    aim: list[Line]  # what it is for: read where nothing else says it


def work(pack: Pack, prompt: Prompt) -> Work:
    found = Work([], [], [])
    above = Part("")
    for part in parts_of(pack, prompt):
        named = part if part.known or part.kinds or part.by in ("heading", "capitals") else above
        above = named
        if part.kinds & {"accepts", "verifies"}:
            found.done += part.lines
        elif part.kinds:
            continue
        elif part.name and _AIM.search(named.name or part.name):
            found.aim += part.lines
        elif not (part.name and _ASIDE.search(named.name or part.name)):
            found.does += part.lines
    return found


def sentences(lines: Iterable[Line]) -> Iterator[tuple[str, str]]:
    """(the sentence or lead that an item stands below, the sentence): what is not code, without
    the signs of Markdown. Code spans stay."""
    units: list[tuple[bool, str]] = []  # (whether it is an item, its text)
    goes_on = False
    for line in lines:
        text = line.text.strip()
        if line.code is not None or not text:
            goes_on = False
            continue
        item = ITEM.match(line.text)
        if item or not goes_on or not units:
            units.append((bool(item), item[1] if item else text))
        else:
            units[-1] = (units[-1][0], f"{units[-1][1]} {text}")
        goes_on = True
    lead = ""
    for item, text in units:
        text = re.sub(r"^\[[ xX]\]\s*", "", re.sub(r"\*\*|__", "", text)).strip()
        found = [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z`*(])|;\s+", text) if s.strip()]
        for one in found:
            yield (lead if item else ""), one.strip()
        if not item:
            lead = found[-1].strip() if found and re.search(r":\W*$", found[-1]) else ""


# Enable the flag for staging in `flags.yaml`
_SET_IN_A_FILE = re.compile(
    r"(?:enable|configure|set(?:\s+up)?|add|create|change|update|turn|flip|put|store|save|"
    r"register)\b.*\b(?:in|into|to)\s+(?:the\s+|a\s+|new\s+)*(?:\w+\s+)?⟦\d", re.I)  # fmt: skip
_MASK = re.compile(r"⟦(?:url)?(\d+)⟧")


class _Masked:
    """A sentence with its code spans and dotted words taken out: no stop in them ends it."""

    def __init__(self, text: str) -> None:
        self.names: list[str] = []
        self.marked: list[bool] = []
        text = CODE.sub(lambda m: self._take(m[2].strip(), True), re.sub("[⟦⟧]", " ", text))
        self.text = re.sub(r"(?<![\w⟦])(?:https?://[^\s)>\]]+|[\w@-]*[\w/][./][\w./-]*[\w/])",
                           self._bare, text)  # fmt: skip

    def _take(self, name: str, marked: bool) -> str:
        self.names.append(name)
        self.marked.append(marked)
        away = re.match(r"https?://(?!localhost|127\.)", name) or _DOMAIN.fullmatch(name)
        return f"⟦{'url' if away else ''}{len(self.names) - 1}⟧"

    def _bare(self, m: re.Match) -> str:
        known = m[0][:4] == "http" or _DOMAIN.fullmatch(m[0]) or _PATH.fullmatch(m[0])
        return self._take(m[0], False) if known else m[0]

    def paths(self) -> list[str]:
        return [n for n in self.names if _PATH.fullmatch(n.split("::")[0]) and " " not in n
                and not _DOMAIN.fullmatch(n)]  # fmt: skip

    def shown(self, text: str) -> str:
        return _MASK.sub(lambda m: f"`{self.names[int(m[1])]}`" if self.marked[int(m[1])]
                         else self.names[int(m[1])], text)  # fmt: skip

    def whole(self, text: str) -> str:
        return _MASK.sub(lambda m: f"`{self.names[int(m[1])]}`", text)

    def spans(self, text: str) -> list[str]:
        return [self.names[int(n)] for n in _MASK.findall(text) if self.marked[int(n)]]


def _clauses(text: str) -> list[tuple[str, str]]:
    """(what stands before it, the clause) of a sentence, cut before each verb that tells
    somebody to do something."""
    found, at, before = [], 0, ""
    for m in _CUT.finditer(text):
        found.append((before, text[at : m.start()]))
        at, before = m.end(), m[1]
    return [*found, (before, text[at:])]


@dataclass
class _Clause:
    text: str  # without "then", "you must"
    masked: _Masked
    of_a_file: bool  # a sentence about files, or below a lead about one
    later: bool  # after the merge, and not this prompt's work


def _told(lines: Iterable[Line], as_files: bool = False) -> Iterator[_Clause]:
    """What a text tells its reader to do, clause by clause."""
    for lead, sentence in sentences(lines):
        over = _Masked(lead)
        masked = _Masked(sentence)
        # below "Write `deploy.yml` with these jobs:" each item is what stands in the file
        if lead and _writes_means(over, _stripped(over.text)):
            continue
        parts = _clauses(masked.text)
        first = _stripped(parts[0][1])
        if _MAYBE.search(masked.text) and not _LATER_BEHIND.search(masked.text):
            continue
        later = bool(_LATER.match(first) or _LATER_BEHIND.search(masked.text))
        refused = bool(_NEGATED.match(parts[0][1].lstrip()))
        means = _writes_means(masked, first)
        infinitive = re.search(r"\b(?:to|that|which|who|for)\s+\w+", first)
        files = as_files or bool(masked.paths() or _AS_FILES.search(masked.text))
        in_place = re.fullmatch(rf"(?:on|in|against|at|from)\s+{_A}(?:{_PLACE}|{_A_CLUSTER}|"
                                rf"{_DEVICE}"
                                rf"|{_CLOUDS})", first, re.I)  # fmt: skip
        for i, (before, clause) in enumerate(parts):
            if i and refused and not re.search(r"\b(?:but|then|instead)\b|;", before, re.I):
                continue
            if i and re.search(r"\b(?:but|then|instead)\b|;", before, re.I):
                refused = bool(_NEGATED.match(clause))
            # Write the workflow to build and push it; Implement the CD stage: deploy on merge
            if i and means and (infinitive or re.search("[:—]", first + before)):
                break
            text = _stripped(clause)
            if i and in_place:  # On the staging server, restart it
                text = f"{text} {first}"
            if not (i == 0 and refused):
                yield _Clause(text, masked, files, later)


def _stripped(text: str) -> str:
    text = text.strip()
    while (new := _FIRST.sub("", text, count=1)) != text:
        text = new
    return text


def _writes_means(masked: _Masked, first: str) -> bool:
    """Whether the first clause of a sentence is about a file that does something."""
    if not _WRITES.match(first):
        return False
    return bool(_MEANS.search(first) or masked.paths() or _AS_FILES.search(first))


def _writes(lines: list[Line]) -> bool:
    """Whether the work names a file that it writes."""
    return any(c.masked.paths() and _WRITES.match(c.text) for c in _told(lines))


# --- what is asked ------------------------------------------------------------------------------


def _commands(lines: list[Line]) -> Iterator[str]:
    """The commands of the blocks below a sentence that says to run them."""
    said, inside = "", False
    for line in lines:
        if line.code is None:
            inside = False
            if line.text.strip():
                said = line.text
        elif line.code in ("", "bash", "sh", "shell", "console", "zsh", "terminal"):
            last = re.split(r"(?<=[.;])\s+", ITEM.sub(lambda m: m[1], said).strip())[-1]
            inside = inside or bool(
                re.search(r"\b(?:run|execute|type|issue|apply it with|deploy it with|using|with)\b",
                          last, re.I) and not _NOT.search(last)
                and not re.search(r"`[^`]*\.\w{1,5}`|\bconten\w*|\bcontain\w*", last))  # fmt: skip
            if inside:
                yield re.sub(r"^\s*[$>]\s+", "", line.text).strip()


def _of_command(command: str) -> str:
    bare = re.sub(r"^(?:\w+=\S*\s+|sudo\s+)+", "", command)
    return next((what for what, way in _COMMANDS if way.match(bare)), "")


def _of_clause(clause: _Clause) -> tuple[str, str]:
    """(what it needs, the words that say so), or ("", "")"""
    text, masked = clause.text, clause.masked
    if _RUN.match(text) and not re.search(
        r"\b(?:script|workflow|runbook|docs?|readme|file)\b", text
    ):
        for span in masked.spans(text):
            if what := _of_command(span):
                return what, f"`{short(span)}`"
    if _NOT_REAL.search(text) or _SET_IN_A_FILE.match(text) and masked.paths():
        return "", ""
    for what, way, files_do in _ACTS:
        m = way.match(text)
        if not m or files_do and clause.of_a_file and not _DEPLOYS.match(text):
            continue
        verb = re.match(rf"(?:{_VERBS})\b", text, re.I)
        if verb and _A_FILE_ABOUT.match(text[verb.end() :]) and not re.match(_TRY, text, re.I):
            continue
        return what, f"“{short(masked.shown(text))}”"
    return "", ""


_DEPLOYS = re.compile(r"(?:re-?)?deploy\b(?!\s+(?:to|on|by)\b.{0,40}\bin\s+⟦)", re.I)


def found_in(pack: Pack, prompt: Prompt) -> tuple[str, str]:
    """(why the work of a prompt is out of an agent's reach, what of it is for a person after the
    merge), each in plain words or "" """
    of = work(pack, prompt)
    later = ""
    for command in _commands(of.does):
        if what := _of_command(command):
            return f"it needs {what}: `{short(command)}`", ""
    as_files = any(
        _AS_FILES.search(s) and _WRITES.match(_stripped(s)) for _, s in sentences(of.does)
    )
    aims = (
        [] if _writes(of.does) else [Line(prompt.line, plain(prompt.title)), Line(0, ""), *of.aim]
    )
    for clause in (*_told(aims), *_told(of.does, as_files)):
        what, words = _of_clause(clause)
        if what and not clause.later:
            return f"it needs {what}: {words}", ""
        later = later or (words if what else "")
    for _, text in sentences(of.done):
        m = _DONE_THERE.search(text)
        if m and not _NOT.search(text) and not _NOT_REAL.search(text) \
                and not _ABOUT.search(text[: m.start()]):  # fmt: skip
            return f"it needs {LIVE}: “{short(text)}”", ""
    return "", later and f"something is left for after the merge, and a person does it: {later}"


def design(pack: Pack, prompt: Prompt) -> str:
    of = work(pack, prompt)
    title = _DESIGN_TITLE.search(plain(prompt.title))
    asked = [_DESIGN.match(_stripped(s)) for _, s in sentences([*of.aim, Line(0, ""), *of.does])
             if not _NOT.search(s)]  # fmt: skip
    for m in (title, _DESIGN.match(plain(prompt.title)), *asked):
        if m and not (m.groupdict().get("tool2") and _FROM_IT.search(m[0])):
            tool = next(value for value in m.groupdict().values() if value)
            return f"it is work in a design tool ({tool})"
    return ""


def by_hand(pack: Pack, prompt: Prompt) -> str:
    """Whether the pack itself leaves the prompt to a person."""
    names = (plain(prompt.title), *plain(prompt.phase).split(" · "))
    said = any(_SAID_BY_HAND.match(s) for _, s in sentences(work(pack, prompt).does))
    return "it says itself that a person does it" if said or any(
        _TITLE_BY_HAND.search(name) for name in names) else ""  # fmt: skip


def creates(pack: Pack, prompt: Prompt, there: Callable[[str], bool]) -> bool:
    """Whether its work makes a repository that is not `there`."""
    of = work(pack, prompt)
    title = Line(0, plain(prompt.title))
    for _, sentence in sentences([title, Line(0, ""), *of.does]):
        masked = _Masked(sentence)
        parts = _clauses(masked.text)
        if _MAYBE.search(masked.text) or _NEGATED.match(parts[0][1].lstrip()):
            continue
        for _, clause in parts:
            text = masked.whole(_stripped(clause))
            if m := _INTO_ITS_OWN.match(text):
                name = next((n for n in CODE.findall(m["what"])), ("", "", ""))[1]
                if not (name and there(name)):
                    return True
            m = _REPOSITORY.match(text)
            if not m:
                continue
            rest = text[m.end() :]
            new = re.search(r"\bnew\b", m[0], re.I) and _NEW_FOR.match(rest)
            there_already = re.search(r"\bthe\s+git\s", m[0], re.I)  # set up the git repository
            hosted = (m["host"] and not there_already) or m["command"] or _ON_A_HOST.search(rest)
            if not hosted and not new and _PATTERN.match(rest):
                continue
            called = _CALLED.match(rest)
            name = m["its"] or (called[1].strip("`*\"'.,;:") if called else "")
            if name and there(name):
                continue
            if hosted or new or re.fullmatch(r"[a-z0-9][a-z0-9._/-]*", name):
                return True
    return False


_ENGLISH = {"the", "a", "an", "and", "of", "to", "in", "is", "with", "for", "that", "it", "be",
            "on", "not", "are", "or", "by", "from", "as", "at", "write", "add"}  # fmt: skip
_OTHERS = {"der", "die", "das", "und", "ein", "eine", "einen", "mit", "für", "auf", "den", "im",
           "le", "la", "les", "et", "un", "une", "dans", "avec", "des", "du", "pour", "el", "los",
           "las", "una", "con", "para", "y", "het", "een", "van", "voor", "met", "de", "en", "il",
           "che", "uma", "com", "os", "nicht", "ist", "je", "och", "att", "som"}  # fmt: skip


def foreign(pack: Pack, prompt: Prompt) -> bool:
    """Whether the work is told in another language than English: then nobody has judged it."""
    text = " ".join(s for _, s in sentences(work(pack, prompt).does))
    said = re.findall(r"[^\W\d_]+", CODE.sub(" ", text).lower())
    english = sum(word in _ENGLISH for word in said)
    return sum(word in _OTHERS for word in said) > 2 * english


def short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= 90 else f"{text[:89]}…"
