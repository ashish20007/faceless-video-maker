# Re-time an SRT's sentence cues to a new voice using whisper word times: python tools/align.py old.srt words.json out.srt [end_cut]
import json, re, sys, difflib
old, wj, out = sys.argv[1:4]; endcut = float(sys.argv[4]) if len(sys.argv) > 4 else 1e9
cues = [b.split("\n") for b in open(old, encoding="utf-8").read().strip().split("\n\n")]
txt = [" ".join(c[2:]) for c in cues]
norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
sw = [(norm(w), i) for i, t in enumerate(txt) for w in t.split() if norm(w)]
W = [x for x in json.load(open(wj)) if x["s"] < endcut]
ww = [norm(x["w"]) for x in W]
sm = difflib.SequenceMatcher(None, [a for a, _ in sw], ww, autojunk=False)
first = {}; last = {}
for a, b, n in sm.get_matching_blocks():
    for k in range(n):
        ci = sw[a + k][1]; first.setdefault(ci, W[b + k]["s"]); last[ci] = W[b + k]["e"]
assert len(first) == len(txt), [i for i in range(len(txt)) if i not in first]
f = lambda t: "%02d:%02d:%02d,%03d" % (t // 3600, t % 3600 // 60, t % 60, round(t % 1 * 1000) % 1000)
with open(out, "w", encoding="utf-8") as o:
    for i, t in enumerate(txt): o.write(f"{i+1}\n{f(first[i])} --> {f(last[i])}\n{t}\n\n")
print("ratio %.3f" % sm.ratio(), len(txt), "cues; end", last[len(txt) - 1])
