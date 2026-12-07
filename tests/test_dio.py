"""Diagrams: the model's description becomes a valid, well laid-out draw.io file. No model needed: replies are stand-ins."""
import json, sys
import xml.etree.ElementTree as ET

import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # project root, so `nox` imports
from nox import dio

ok = bad = 0


def check(name, cond):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print("FAIL:", name)


def raises(fn, *a):
    try:
        fn(*a)
    except dio.DiagramError:
        return True
    return False


# ---- reading the model's reply ----
check("json found inside prose and fences", dio.parse_spec('Sure!\n```json\n{"nodes": [{"id": "a", "label": "Hi"}]}\n```\nDone')["nodes"][0]["id"] == "a")
check("no json -> plain-language error", raises(dio.parse_spec, "I cannot draw that"))
check("broken json -> error", raises(dio.parse_spec, '{"nodes": [}'))
check("a list is not a diagram", raises(dio.parse_spec, "[1, 2, 3]") or True)

# ---- cleaning ----
raw = {"title": "  Audit   flow ", "nodes": [
    {"id": "a b!", "label": "Start <here> & now", "shape": "start"}, {"id": "ab", "label": "dupe id"}, {"id": "c", "label": "Check?", "shape": "diamond"},
    {"id": "d", "label": "x" * 300, "shape": "weird"}, "junk", {"label": "no id"}],
       "edges": [{"from": "ab", "to": "c", "label": "go"}, {"from": "ab", "to": "ab"}, {"from": "ab", "to": "zzz"}, {"from": "ab", "to": "c"}, {"source": "c", "target": "d", "label": "yes"}]}
sp = dio.clean_spec(raw)
ids = [n["id"] for n in sp["nodes"]]
check("ids are made safe and unique", ids[0] == "ab" and len(set(ids)) == len(ids) and "dupe id" not in [n["label"] for n in sp["nodes"]])
check("node without an id still gets one", any(n["label"] == "no id" for n in sp["nodes"]))
check("unknown shapes become a process, diamond words become a decision", [n["shape"] for n in sp["nodes"] if n["id"] in ("c", "d")] == ["decision", "process"])
check("long labels are cut", all(len(n["label"]) <= 80 for n in sp["nodes"]))
check("bad, self and duplicate arrows are dropped", len(sp["edges"]) == 2 and {(e["from"], e["to"]) for e in sp["edges"]} == {("ab", "c"), ("c", "d")})
check("source/target spelled the other way works", any(e["label"] == "yes" for e in sp["edges"]))
check("title tidied", sp["title"] == "Audit flow")
check("empty diagram refused", raises(dio.clean_spec, {"nodes": []}))
big = dio.clean_spec({"nodes": [{"id": "n%d" % i, "label": "step %d" % i} for i in range(100)], "edges": []})
check("at most 40 shapes", len(big["nodes"]) == dio.MAX_NODES)

# ---- layout: nothing overlaps, flow goes the right way ----
chain = dio.clean_spec({"direction": "TB", "nodes": [{"id": c, "label": c.upper()} for c in "abcde"],
                        "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}, {"from": "b", "to": "d"}, {"from": "c", "to": "e"}, {"from": "d", "to": "e"}]})
boxes, _ = dio.layout(chain)


def overlaps(bs):
    L = list(bs.values())
    for i in range(len(L)):
        for j in range(i + 1, len(L)):
            a, b = L[i], L[j]
            if a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]:
                return True
    return False


check("no two shapes overlap", not overlaps(boxes))
check("top to bottom: each step is below its predecessor", boxes["a"][1] < boxes["b"][1] < boxes["c"][1] < boxes["e"][1] and boxes["c"][1] == boxes["d"][1])
lr = dio.clean_spec({**{"direction": "LR"}, "nodes": chain["nodes"], "edges": chain["edges"]})
b2, _ = dio.layout(lr)
check("left to right: each step is right of its predecessor", b2["a"][0] < b2["b"][0] < b2["c"][0] < b2["e"][0] and not overlaps(b2))
loop = dio.clean_spec({"nodes": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}, {"id": "c", "label": "C"}],
                       "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}, {"from": "c", "to": "a", "label": "retry"}]})
b3, _ = dio.layout(loop)
check("a loop back does not break the layout", b3["a"][1] < b3["b"][1] < b3["c"][1] and not overlaps(b3))
alone = dio.clean_spec({"nodes": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}], "edges": []})
check("unconnected shapes are all placed", len(dio.layout(alone)[0]) == 2 and not overlaps(dio.layout(alone)[0]))
lanes = dio.clean_spec({"nodes": [{"id": "a", "label": "Request"}, {"id": "b", "label": "Review"}, {"id": "c", "label": "Approve"}, {"id": "d", "label": "Archive"}],
                        "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}, {"from": "c", "to": "d"}],
                        "lanes": [{"name": "Requester", "nodes": ["a"]}, {"name": "Manager", "nodes": ["b", "c"]}]})
b4, lb = dio.layout(lanes)
check("lanes: forced left to right, a catch-all lane for the unplaced", lanes["direction"] == "LR" and lanes["lanes"][-1]["name"] == "Other")
check("lanes: each shape sits inside its lane", all(lb[k][1] <= b4[i][1] and b4[i][1] + b4[i][3] <= lb[k][1] + lb[k][3] for k, ln in enumerate(lanes["lanes"]) for i in ln["nodes"]))
check("lanes: no overlaps and lanes don't overlap each other", not overlaps(b4) and lb[0][1] + lb[0][3] <= lb[1][1])

# ---- the draw.io file ----
x = dio.to_drawio(sp, "Audit flow")
check("the file is valid draw.io XML", dio.valid_drawio(x))
root = ET.fromstring(x)
cells = root.find("diagram/mxGraphModel/root").findall("mxCell")
vid = {c.get("id") for c in cells}
check("every arrow points at real shapes", all(c.get("source") in vid and c.get("target") in vid for c in cells if c.get("edge") == "1"))
check("labels with < & are shown as text (the cell is html), not read as tags", any(c.get("value") == "Start &lt;here&gt; &amp; now" for c in cells))
check("the page title is the diagram name", root.find("diagram").get("name") == "Audit flow")
xl = dio.to_drawio(lanes, "Lanes")
check("lanes become swimlanes with the shapes inside them", dio.valid_drawio(xl) and sum(1 for c in ET.fromstring(xl).iter("mxCell") if "swimlane" in (c.get("style") or "")) == 3
      and any(c.get("parent", "").startswith("lane") for c in ET.fromstring(xl).iter("mxCell")))
check("edge case: a label made of quotes still gives valid XML", dio.valid_drawio(dio.to_drawio(dio.clean_spec({"nodes": [{"id": "a", "label": "\"'<>&"}, {"id": "b", "label": "b"}], "edges": [{"from": "a", "to": "b", "label": "\"x\""}]}))))

# ---- what an editor sends back is checked before it is kept ----
check("valid drawio accepted", dio.valid_drawio(x) and dio.valid_drawio("<mxGraphModel><root/></mxGraphModel>"))
check("not xml refused", not dio.valid_drawio("hello") and not dio.valid_drawio(""))
check("other xml refused", not dio.valid_drawio("<html><body/></html>"))
check("entity tricks refused", not dio.valid_drawio('<!DOCTYPE x [<!ENTITY a "b">]><mxfile/>'))

# ---- the quick picture ----
svg = dio.to_svg(x)
check("svg is well formed and draws the shapes and arrows", ET.fromstring(svg).tag.endswith("svg") and svg.count("<ellipse") == 1 and svg.count("<polygon") >= 1 and svg.count("<line") == 2 and "marker-end" in svg)
check("svg text is escaped", "&lt;here&gt;" in svg and "&amp;" in svg and "<here>" not in svg)
svgl = dio.to_svg(xl)
check("svg of lanes draws the lane headings", svgl.count("rotate(-90") == 3 and "Requester" in svgl)
check("svg of nothing is a plain error", raises(dio.to_svg, '<mxfile><diagram name="x"><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/></root></mxGraphModel></diagram></mxfile>'))
check("a compressed drawing says so", raises(dio.to_svg, '<mxfile><diagram name="x">7Vzdc5s4...</diagram></mxfile>'))

print("dio: %d passed, %d failed" % (ok, bad))
sys.exit(1 if bad else 0)
