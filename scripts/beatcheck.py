import sys
import xml.etree.ElementTree as ET
from fractions import Fraction as F
ln = lambda t: t.rsplit("}", 1)[-1]
for path in sys.argv[1:]:
    root = ET.parse(path).getroot()
    bad = []
    for part in [c for c in root if ln(c.tag) == "part"]:
        div, meter = None, F(4)
        for k, m in enumerate([c for c in part if ln(c.tag) == "measure"], 1):
            cur = top = F(0)
            for el in m:
                t = ln(el.tag)
                if t == "attributes":
                    for x in el:
                        if ln(x.tag) == "divisions":
                            div = F(x.text)
                        if ln(x.tag) == "time":
                            d = {ln(y.tag): y.text for y in x}
                            meter = F(d["beats"]) * 4 / F(d["beat-type"])
                elif t in ("note", "backup", "forward") and div:
                    if t == "note":
                        kids = [ln(y.tag) for y in el]
                        if "grace" in kids or "chord" in kids:
                            continue
                    dur = el.find("duration")
                    if dur is None:
                        continue
                    d = F(dur.text) / div
                    cur = cur - d if t == "backup" else cur + d
                    top = max(top, cur)
            if top > meter:
                bad.append(f"bar {k} {part.get('id')}: reaches {float(top)} of {float(meter)}")
    print(path.split("/")[-3] + "/" + path.split("/")[-1], "| overfull bars:", len(bad))
    for b in bad:
        print("   OVER", b)
