import sys, json, time, os
sys.path.insert(0,"/app")
import requests
from agent.packs import write
from agent import verifier
seen={}
class Stop(Exception): pass
def ask(prompt, schema):
    seen.update(prompt=prompt, schema=schema); raise Stop
import inspect
print([n for n in dir(write) if not n.startswith("_")][:80])
