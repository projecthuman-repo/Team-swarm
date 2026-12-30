{
 "findings": [
  {
   "title": "A paid answer the gateway cannot read is counted as free and asked for again: the cap does not hold",
   "severity": "blocks",
   "evidence": "deploy/litellm/swarm_gateway/ladder.py:144-146: `failure()` holds only for 408, 504 and named transport errors; every other status >= 500 is released and marked transient, and LiteLLM's router then repeats the call. On an OpenAI route LiteLLM turns an HTTP 200 whose body it cannot parse into InternalServerError 500, so an answer the provider sent (and bills) is released.\nRun against the real LiteLLM 1.115.1 image with the repository's config and entrypoint (/tmp/claude-0/s/187625299374/scratchpad/refute-b6-work/run1.py and run4.py):\n`cap $0.40, 10 requests, provider answers 200 unreadable: [503 x10] provider calls 40 used 0.000000`\n`openai garbage plain -> 503 4 [('openai','released') x4] 0.000000` and the same for `garbagejson` and `empty200`.\n`openai 524 plain -> 503 4 [released x4] 0.000000`, and the same for 520 and 502 on both providers. A 524 means that the origin received the request and did not answer in time, the same case as the 504 that is held.\nOn the Anthropic route the same unreadable 200 is held (1 call, $0.708691 kept), so the two routes disagree. The brief says: 'a failed upstream call releases its reservation; a lost one keeps it.' The existing tests cover only 401, 504, 529, connection errors and cut connections.",
   "fix": "In `failure()`, release only where the provider surely said no: 4xx except 408, plus 503 and 529. Treat every other status, 500, 502 and 52x included, as lost: keep the hold, transient=False, go to the next route. Add the unreadable 200 (OpenAI) and 524 to test_lane_b_gateway_real.py."
  },
  {
   "title": "A stream without the provider's usage is settled with LiteLLM's own guess, not kept held",
   "severity": "blocks",
   "evidence": "deploy/litellm/swarm_gateway/server.py:75 says 'Without the provider's count the hold stays', and the report says the hold is replaced by 'the provider's token count'. For streams that is not what happens. `_chunks` (lines 112 and 124) takes `usage` from LiteLLM's stream wrapper, which invents a usage chunk from its local tokenizer when the provider sent none. Reasoning tokens are not in that guess.\nReal image, shipped `openai` route, stream that delivers finish_reason and is then cut before the usage chunk: `finishcut 200 [('openai','settled')] 0.000061` with `completion_tokens: 1, reasoning_tokens: 0`, although $0.354932 had been held.\nProvider that sends no usage in streams ('any other provider is one more entry'): `cap $0.40, 20 streams without usage: [200 x20] calls 20 used 0.001220 {('openai','settled')}`. Without streaming the same provider is correctly left held ($0.354932). aider streams, so this is the api tier's normal path. No test covers it.",
   "fix": "Settle a stream from what the provider reported: in `_chunks` use `await _settle(model, answer, answer.value.final_usage())`. LiteLLM's CustomStreamWrapper.final_usage() is documented as 'None when it reported none'. I applied exactly this in a copy and reran on the real image: openai ok 0.007040 settled, anthropic ok 0.012760 settled, anthropic with 9000 output tokens 0.203280 settled, openai without usage held at 0.354932. Add tests for the stream without usage and for the cut after finish_reason."
  },
  {
   "title": "With the documented $5 cap, reviews are blocked after eight cents",
   "severity": "wrong",
   "evidence": "agent/gateway.py:81 sends no max_tokens, so every lens holds $0.70 plus its input. verifier.verify asks three lenses at once. When a hold does not fit, ladder.py:198-202 refuses at once with 402, although the room comes back seconds later when the other calls settle. The reviewer is then ERROR, which blocks the change.\nReal image, HOSTED_ROUTE_CAPS=anthropic=5 (the example in every document of the row), provider answering `VERDICT: PASS` (run3.py):\n`4 reviews at once, cap 5: [('BLOCK',['ERROR','ERROR','ERROR']), ('BLOCK',['PASS','PASS','ERROR']), ('BLOCK',['PASS','ERROR','PASS']), ('BLOCK',['PASS','PASS','ERROR'])] {'anthropic': Decimal('0.076560')}`\n`one review with $2 left: BLOCK ['PASS','PASS','ERROR']`\nWith cap $1 a single review gives 1 PASS and 2 ERROR with $0.0128 spent (run2.py).\nThe sentence shown is 'its cap of $5 leaves no room … raise it', which is wrong: the cap is not reached. So a $5 cap stops serving hard reviews at about $3, and four agents can block each other from the first dollar.",
   "fix": "In `Ladder._try`, when `reserve` returns None but the settled part (used minus holds that are out) plus this hold fits the cap, wait and reserve again for a bounded time (for example 1 s steps, up to two or three minutes) before passing the route over. Also let `gateway.reviewed` name a max_tokens (for example 8000), so that a lens holds cents. Say 'held by calls that are out' instead of 'raise it' in that case."
  },
  {
   "title": "`make task … LABELS=\"tier:api\"` is still refused, and no repository has the label",
   "severity": "wrong",
   "evidence": "`make api-tier` ends with 'the agents of the api tier are up: they take the tasks labelled tier:api', but the user's command to give a task rejects exactly that label. ingest/new_task.py:75-77 refuses every `tier:` label and was not changed. Ran in the copy: `TASK_TITLE=x TASK_LABELS=tier:api python -m ingest.new_task` printed `task: tier:api: no worker here listens to a tier; the task would wait for ever`, exit 1. scripts/task.sh runs that module, so this holds with the api agents up too.\nscripts/forgejo_setup.sh:39-45 creates swarm-ready, role:* and needs-human only, so `tier:api` does not exist in a repository the swarm made. The tier can be reached only by making a label by hand in Forgejo, labelling an issue there and running the ingest. Neither the report nor the proposed documentation says so.",
   "fix": "One marked line in ingest/new_task.py that lets `tier:api` through (other tiers stay refused, as tests/test_p1_tasks.py:425 pins with tier:35b-q4), with a note when the api agents are not up. Create the label `tier:api` in the active repository, in `make api-tier` or in forgejo_setup.sh. Add a test that `make task` with this label makes a task on swarm.tasks.backend.api."
  },
  {
   "title": "After `make add-repo` the api agents go on working in the old repository",
   "severity": "wrong",
   "evidence": "By exact reading. The api agents get FORGEJO_OWNER, FORGEJO_REPO and AGENT_IMAGE when they are created; `docker compose -f deploy/compose.yaml -f deploy/compose.api-tier.yaml config` shows `FORGEJO_REPO: sandbox-repo` in api-agent-backend. scripts/add_repo.sh:177-180 recreates relay and the four agent-* services and then, as 'the opt-in engines read the same settings', mini-engine and codex-engine if they run. The api-agent-* services are missing there. The worker clones and pushes to the module constant FORGEJO_REPO (agent/sandbox.py:46 and _remote at 1753-1758), and agent_worker.py never compares the task with its repository. So a tier:api task of the newly active repository is claimed from swarm.tasks.<role>.api, done in the previous repository with its old target image, and its pull request is opened there with auto-merge on.\nThe same omission leaves the api agents on the old image after a repeated `make start`.",
   "fix": "In scripts/add_repo.sh, after the codex-engine line: `if running api-agent-backend; then logged api-tier ./scripts/api_tier.sh start; fi # lane B`. Do the same after `logged swarm …` in scripts/start.sh. Hold it with a test in the style of test_api_tier_stops_with_the_swarm."
  },
  {
   "title": "LiteLLM's enterprise code is loaded and in use with routes on; the block comes too late",
   "severity": "wrong",
   "evidence": "The report says 'With routes on I block that import (checked: none loaded)', and start.py:160-162 sets `sys.modules[\"litellm_enterprise\"] = None` because 'its licence is not one the swarm may use'. But start.py:115 (in decided()) and :147 have by then imported swarm_gateway.server, which imports litellm, which imports the enterprise modules.\nI ran start.decided() and start.with_routes() in the pinned image with a live route and then imported the proxy (refute-b6-work/ent2.py):\n`as built -> enterprise modules in memory: ['litellm_enterprise.enterprise_callbacks', '….callback_controls', '….pagerduty', '….send_emails', 'litellm_enterprise.litellm_core_utils', '….litellm_logging']`\n`in use by litellm_logging: EnterpriseCallbackControls, EnterpriseStandardLoggingPayloadSetupVAR` (called in litellm_logging.py:948 and :9126).\nNo test asserts it. The local-only path loads the same modules, as in 4.4, which the engineer did report.",
   "fix": "Set `sys.modules[\"litellm_enterprise\"] = None` at the top of main() in start.py, before anything imports litellm. With that order the same script printed `early block -> enterprise modules in memory: []`, and LiteLLM's proxy still imported. Add this check to test_lane_b_gateway_real.py."
  },
  {
   "title": "REVIEW_ROUTE alone reviews nothing, and nothing says so",
   "severity": "wrong",
   "evidence": "scripts/litellm_routes.sh:30 ends with 'Reviews: REVIEW_ROUTE=swarm-review'. .env.example:79 and deploy/agent-settings.toml say 'a hosted route … reads the changes instead of the local model'. The proposed documentation says 'REVIEW_ROUTE=swarm-review lets a hosted model read the changes; without an answer the change is blocked'. The review step runs only with RUBRIC_ENABLED=1, or CODEX_REVIEW=1 on swarm-hard tasks, and both are off by default. Ran `REVIEW_ROUTE=swarm-review python -c 'from agent import review_gate as r; print(r.wanted(True), r.wanted(False))'`: False False. An owner who follows the text believes that a model of another family read each change, while every change is pushed unread. Which tasks are reviewed was rightly left alone; the texts are what is wrong.",
   "fix": "Name the switch in the three texts and in the documentation, for example: 'Reviews (RUBRIC_ENABLED=1, or CODEX_REVIEW=1 for swarm-hard tasks) are read by it with REVIEW_ROUTE=swarm-review'. Let litellm_routes.sh or routes_status.py say 'REVIEW_ROUTE is set, but no review is switched on' when that is so."
  },
  {
   "title": "An empty HTTP 200 stream counts as an answer, and the ladder stops there",
   "severity": "minor",
   "evidence": "Real image, first route answering a streamed request with an empty 200, the second healthy (run4.py): `empty stream on the first: 200 ['anthropic']`, and the client gets one chunk with finish_reason `stop` and no text. The second route is never asked. LiteLLM makes up the closing chunk, so `answer.first` is not None in Ladder._try. The hold does stay.",
   "fix": "In `_try`, take the first chunk that has text (or a finish_reason together with usage the provider reported) as the start of an answer. A stream that ends before that is a lost call, and the next route is asked."
  },
  {
   "title": "An OpenBao answer that is cut off or is not HTTP stops the whole gateway, the local route included",
   "severity": "minor",
   "evidence": "routes.py:149 and start.py:43/119 catch OSError only. http.client.IncompleteRead and BadStatusLine are not OSErrors. Ran start.decided() against a socket (refute-b6-work/bao.py): `cut in its answer -> CRASH IncompleteRead(7 bytes read, 493 more expected)` and `no HTTP -> CRASH BadStatusLine`. The brief wants 'OpenBao not answering = all hosted routes off, the local route works'. The container's restart policy hides the first case; the second loops.",
   "fix": "In Bao._call, catch http.client.HTTPException and raise it as OSError."
  },
  {
   "title": "Three of the row's tests fail in a checkout below a directory named tmp",
   "severity": "minor",
   "evidence": "tests/test_lane_b_gateway.py:589 first puts the checkout's path into the script and then replaces '/tmp/' everywhere, so a path with /tmp/ in it is mangled. In my copy under /tmp: `3 failed, 183 passed, 2 skipped` (test_the_gateway_is_local_only_without_the_switch, test_the_fallback_drill_works_as_before, test_the_switch_starts_the_gateway_with_routes), with `…/deploy/litellm/config.yaml: No such file or directory`. The swarm's own checks clone into /tmp/repo (scripts/add_repo.sh).",
   "fix": "Do the `/tmp/` replacement before the `/config` one."
  }
 ],
 "sound": [
  "Local route on the real 1.115.1 image: hosted routes are off by default. A reviewer against a local-only gateway gets ERROR and does not fall back to the local model.",
  "Concurrent holds: with the cap condition taken out of the RESERVE statement, or the order of the ladder reversed, tests/test_lane_b_gateway.py fails, so these tests do test the feature.",
  "Anthropic calls that are lost stay held: unreadable or empty 200, 408, 504, a body or a stream cut in the middle, and an error event inside a stream (all on the real image). A body cut short on the OpenAI route is held too.",
  "Usage the provider does report is charged correctly, hidden thinking tokens included: 1200 in and 9000 out gave $0.203280. The prices and ids of claude-opus-5-6 and claude-opus-5-5 ($4/$20) and the 30-day retention note match Anthropic's reference.",
  "A client that goes away: the call ran to its end, was settled once, and nothing was sent twice.",
  "The agents' key: duplicate JSON keys, UTF-16 bodies, NaN, model given as a list or an object, form bodies, other paths (/engines/…, /openai/deployments/…), query strings and x-litellm headers opened nothing but a hosted chat. max_tokens above the limit was cut to 32000.",
  "Provider keys: with a trailing newline or a non-ASCII character in the key, neither the key nor a part of it appeared in the answer or in the container's log.",
  "The api tier's rendered compose: swarm-internal only, no key, no build, same limits as the other agents. The secret's name and field match what B5's make hosted-key writes.",
  "Migration 019: the contract tests (applied twice, the same as schema.sql) pass on Postgres. B5's worktree has no 019, so the numbers do not collide.",
  "Kubernetes: install.sh still builds the ConfigMap from the two files, and nothing there sets HOSTED_ROUTES."
 ]
}