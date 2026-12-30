"""One exempted call in the pack reader, not two."""
import sys
p = sys.argv[1] + "/agent/packs/registry.py"; s = open(p).read()
def r(a, b):
    global s
    assert s.count(a) == 1, (s.count(a), a[:80]); s = s.replace(a, b)
if "def _documents(" not in s:
    r('''                    front = yaml.load("\\n".join(lines[1:i]), yaml.BaseLoader)
                except yaml.YAMLError:
                    front = None
''', '''                    front = (_documents("\\n".join(lines[1:i])) or [None])[0]
                except (yaml.YAMLError, ValueError, TypeError, RecursionError):
                    front = None
''')
    r('''            data = list(yaml.load_all(text, _Loader))  # nosec B506 - builds text, lists and dicts
''', '''            data = _documents(text)
''')
    r('''def _entries(path: str, text: str)''', '''def _documents(text: str) -> list[Any]:
    """The documents of a YAML text. bandit's B506 warns of a loader that can build any
    object; this one is a BaseLoader, which builds text, lists and mappings and nothing else
    (SafeLoader, which B506 accepts, would make 3.10 a 3.1 and NO a False)."""
    return list(yaml.load_all(text, _Loader))  # nosec B506 - builds text, lists and mappings only


def _entries(path: str, text: str)''')
    open(p, "w").write(s)
