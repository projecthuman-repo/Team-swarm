# asks the outline question as `write` does and shows what comes back, thoughts included
import json, sys, time
sys.path.insert(0, "/app")
import requests
from pathlib import Path
from agent.packs import write
mode = sys.argv[1]
got = {}
class Stop(Exception): pass
def ask(prompt, schema):
    got.update(prompt=prompt, schema=schema); raise Stop
spec = Path("/in/plan.md").read_text()
from agent.packs import registry
repo = registry.Repository("sandbox-repo", [], lambda *a, **k: "")
around = write.setting("plan.md", spec, repo, [], [])
try: write.outline(spec, around, ask)
except Stop: pass
print("PROMPT", len(got["prompt"])); print(got["prompt"][:3000]); print("SCHEMA", json.dumps(got["schema"])[:1500])
body = {"model": "maxwell1500/ornith-9b:Q4_K_M", "stream": True, "messages": [{"role":"user","content":got["prompt"]}],
        "response_format": {"type":"json_schema","json_schema":{"name":"pack","strict":True,"schema":got["schema"]}}, "temperature": 0.2}
if mode == "none": body["reasoning_effort"] = "none"
t = time.time(); n = {}
r = requests.post("http://ollama:11434/v1/chat/completions", json=body, stream=True, timeout=600)
last = None
for line in r.iter_lines():
    if not line.startswith(b"data: ") or line.endswith(b"[DONE]"): continue
    c = json.loads(line[6:])["choices"]
    if not c: continue
    for k, v in c[0]["delta"].items():
        if k in ("role",) or not v: continue
        if k != last: print(f"\n=== {k} at {time.time()-t:.0f}s"); last = k
        n[k] = n.get(k, 0) + 1
        print(v, end="", flush=True)
    if c[0].get("finish_reason"): print("\nFINISH", c[0]["finish_reason"])
    if sum(n.values()) > int(sys.argv[2]): print("\nSTOPPED"); break
print("\n", n, f"{time.time()-t:.0f}s")
