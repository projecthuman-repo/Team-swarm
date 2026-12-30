import sys
p = sys.argv[1] + "/agent/packs/registry.py"; s = open(p).read()
a = '''                    front = yaml.load("\\n".join(lines[1:i]), yaml.BaseLoader)
'''
b = '''                    text = "\\n".join(lines[1:i])
                    front = yaml.load(text, yaml.BaseLoader)  # nosec B506 - builds text only
'''
if "nosec B506 - builds text only" not in s:
    assert s.count(a) == 1; open(p, "w").write(s.replace(a, b))
