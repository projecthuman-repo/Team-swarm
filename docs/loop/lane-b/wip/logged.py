"""agent.packs write, with every question and answer written down"""
import json, sys, time
from agent.packs import write
real = write._chat
def chat(*a, **k):
    ask = real(*a, **k)
    def one(prompt, schema):
        t = time.time()
        try: said = ask(prompt, schema)
        except Exception as e: said = repr(e); raise
        finally:
            with open("/out/asks.jsonl", "a") as f: f.write(json.dumps({"s": round(time.time()-t), "prompt": prompt, "said": said}, ensure_ascii=False)+"\n")
        return said
    return one
write._chat = chat
sys.exit(write.main(sys.argv[2:]))
