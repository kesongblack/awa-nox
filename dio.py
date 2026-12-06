"""AWA: diagrams. The local model gives a small description of a diagram (boxes, arrows, optional swimlanes); THIS code lays it out and writes a
valid draw.io file (.drawio), so a small model never has to get draw.io's file format or coordinates right. A simple picture (SVG) can be drawn
from the file for a quick look in Chat, and the draw.io editor (a local container) is used to edit it.

Spec the model returns:  {"title": str, "direction": "TB"|"LR",
                          "nodes": [{"id": "a", "label": "Receive request", "shape": "start|end|process|decision|data|document"}],
                          "edges": [{"from": "a", "to": "b", "label": "yes"}],
                          "lanes": [{"name": "Audit team", "nodes": ["a", "b"]}]}
"""
import html as _html, json, re
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

MAX_NODES = 40
MAX_EDGES = 80
SHAPES = {"start", "end", "process", "decision", "data", "document"}
SIZE = {"start": (130, 50), "end": (130, 50), "process": (170, 64), "decision": (170, 96), "data": (170, 64), "document": (170, 72)}
STYLE = {
    "start": "ellipse;whiteSpace=wrap;html=1;fillColor=#d5e8d4;strokeColor=#82b366;",
    "end": "ellipse;whiteSpace=wrap;html=1;fillColor=#f8cecc;strokeColor=#b85450;",
    "process": "rounded=1;whiteSpace=wrap;html=1;fillColor=#dae8fc;strokeColor=#6c8ebf;",
    "decision": "rhombus;whiteSpace=wrap;html=1;fillColor=#fff2cc;strokeColor=#d6b656;",
    "data": "shape=parallelogram;perimeter=parallelogramPerimeter;whiteSpace=wrap;html=1;fillColor=#e1d5e7;strokeColor=#9673a6;",
    "document": "shape=document;whiteSpace=wrap;html=1;boundedLbl=1;fillColor=#f5f5f5;strokeColor=#666666;",
}
GAP_X, GAP_Y = 50, 70
LANE_HEAD = 34


class DiagramError(ValueError):
    pass


# ---------- reading the model's answer ----------
def parse_spec(text):
    """The first {...} JSON object in the model's reply, or DiagramError."""
    t = str(text or "")
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise DiagramError("I couldn't turn that into a diagram. Try describing the steps and who does them in a sentence or two.")
    try:
        v = json.loads(t[a:b + 1])
    except ValueError:
        raise DiagramError("I couldn't turn that into a diagram. Try describing the steps and who does them in a sentence or two.")
    if not isinstance(v, dict):
        raise DiagramError("I couldn't turn that into a diagram.")
    return v


def _label(x, n=80):
    return re.sub(r"\s+", " ", str(x or "")).strip()[:n]


def clean_spec(spec):
    """Checks and tidies the description: bad ids, unknown arrows, duplicates and too many shapes can never reach the file."""
    nodes, ids = [], {}
    for n in (spec.get("nodes") or [])[:MAX_NODES * 2]:
        if not isinstance(n, dict):
            continue
        raw = re.sub(r"[^A-Za-z0-9_-]", "", str(n.get("id") or ""))[:30] or ("n%d" % (len(nodes) + 1))
        label = _label(n.get("label")) or raw
        if raw in ids:
            continue
        shape = str(n.get("shape") or "process").lower()
        shape = shape if shape in SHAPES else ("decision" if shape in ("diamond", "choice", "condition", "gateway") else "process")
        ids[raw] = len(nodes)
        nodes.append({"id": raw, "label": label, "shape": shape})
        if len(nodes) >= MAX_NODES:
            break
    if not nodes:
        raise DiagramError("The diagram came out empty. Describe the steps you want in it.")
    edges, seen = [], set()
    for e in (spec.get("edges") or [])[:MAX_EDGES * 2]:
        if not isinstance(e, dict):
            continue
        a, b = str(e.get("from") or e.get("source") or ""), str(e.get("to") or e.get("target") or "")
        if a not in ids or b not in ids or a == b or (a, b) in seen:
            continue
        seen.add((a, b))
        edges.append({"from": a, "to": b, "label": _label(e.get("label"), 30)})
        if len(edges) >= MAX_EDGES:
            break
    lanes, placed = [], set()
    for ln in (spec.get("lanes") or [])[:8]:
        if not isinstance(ln, dict):
            continue
        mem = [i for i in (ln.get("nodes") or []) if i in ids and i not in placed]
        if mem:
            placed.update(mem)
            lanes.append({"name": _label(ln.get("name"), 40) or "Lane %d" % (len(lanes) + 1), "nodes": mem})
    if lanes and len(placed) < len(nodes):
        lanes.append({"name": "Other", "nodes": [n["id"] for n in nodes if n["id"] not in placed]})
    direction = "LR" if (str(spec.get("direction") or "").upper() == "LR" or lanes) else "TB"
    return {"title": _label(spec.get("title"), 60), "direction": direction, "nodes": nodes, "edges": edges, "lanes": lanes}


# ---------- layout ----------
def _layers(spec):
    ids = [n["id"] for n in spec["nodes"]]
    out = {i: [] for i in ids}
    for e in spec["edges"]:
        out[e["from"]].append(e["to"])
    indeg = {i: 0 for i in ids}
    for e in spec["edges"]:
        indeg[e["to"]] += 1
    # depth-first from the starts; an edge back to something still being visited is a loop and does not count for the layering
    state, back = {}, set()

    def dfs(u):
        state[u] = 1
        for v in out[u]:
            if state.get(v) == 1:
                back.add((u, v))
            elif v not in state:
                dfs(v)
        state[u] = 2
    for i in ids:
        if indeg[i] == 0 and i not in state:
            dfs(i)
    for i in ids:
        if i not in state:
            dfs(i)
    dag = [(e["from"], e["to"]) for e in spec["edges"] if (e["from"], e["to"]) not in back]
    layer = {i: 0 for i in ids}
    for _ in range(len(ids) + 1):          # longest path layering
        changed = False
        for a, b in dag:
            if layer[b] < layer[a] + 1:
                layer[b] = layer[a] + 1
                changed = True
        if not changed:
            break
    return layer, back


def layout(spec):
    """Returns {id: (x, y, w, h)} for nodes, and {lane index: (x, y, w, h)} when there are lanes. Coordinates for lane children are absolute here."""
    layer, back = _layers(spec)
    byid = {n["id"]: n for n in spec["nodes"]}
    nlayers = max(layer.values()) + 1
    cols = [[] for _ in range(nlayers)]
    for n in spec["nodes"]:
        cols[layer[n["id"]]].append(n["id"])
    nbrs = {i: [] for i in byid}
    for e in spec["edges"]:
        if (e["from"], e["to"]) in back:
            continue
        nbrs[e["to"]].append(e["from"])
        nbrs[e["from"]].append(e["to"])
    pos = {i: k for c in cols for k, i in enumerate(c)}
    for _ in range(4):                       # a few sweeps to reduce crossing arrows: order by the average position of the neighbours
        for c in cols:
            c.sort(key=lambda i: (sum(pos[j] for j in nbrs[i]) / len(nbrs[i])) if nbrs[i] else pos[i])
            for k, i in enumerate(c):
                pos[i] = k
    lr = spec["direction"] == "LR"
    boxes, lanes_box = {}, {}
    if not spec["lanes"]:
        span = [sum((SIZE[byid[i]["shape"]][1 if lr else 0] + (GAP_Y if lr else GAP_X)) for i in c) for c in cols]
        widest = max(span) if span else 0
        x0 = 0
        for li, c in enumerate(cols):
            lw = max(SIZE[byid[i]["shape"]][0 if lr else 1] for i in c) if c else 0
            off = (widest - span[li]) / 2
            for i in c:
                w, h = SIZE[byid[i]["shape"]]
                if lr:
                    boxes[i] = (x0, off, w, h)
                    off += h + GAP_Y
                else:
                    boxes[i] = (off, x0, w, h)
                    off += w + GAP_X
            x0 += lw + (GAP_X + 30 if lr else GAP_Y)
        return boxes, lanes_box
    # swimlanes: each lane is a horizontal band (left to right flow); inside a band, the nodes of one step sit above each other
    colw = [max([SIZE[byid[i]["shape"]][0] for i in c] or [0]) for c in cols]
    xs, x = [], 40 + LANE_HEAD
    for w in colw:
        xs.append(x)
        x += w + GAP_X + 30
    total_w = x
    y = 0
    for k, lane in enumerate(spec["lanes"]):
        stack = {}
        top = 20
        for i in lane["nodes"]:
            li = layer[i]
            w, h = SIZE[byid[i]["shape"]]
            yy = stack.get(li, top)
            boxes[i] = (xs[li] + (colw[li] - w) / 2, y + yy, w, h)
            stack[li] = yy + h + 30
        lane_h = max([v + 20 for v in stack.values()] or [top + 80])
        lanes_box[k] = (0, y, total_w, lane_h)
        y += lane_h
    return boxes, lanes_box


# ---------- draw.io file ----------
def to_drawio(spec, name="Diagram"):
    boxes, lanes = layout(spec)
    cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']
    lane_of = {}
    for k, ln in enumerate(spec["lanes"]):
        x, y, w, h = lanes[k]
        cells.append('<mxCell id="lane%d" value=%s style="swimlane;horizontal=0;whiteSpace=wrap;html=1;startSize=%d;fillColor=none;" vertex="1" parent="1">'
                     '<mxGeometry x="%d" y="%d" width="%d" height="%d" as="geometry"/></mxCell>' % (k, quoteattr(escape(ln["name"])), LANE_HEAD, x, y, w, h))
        for i in ln["nodes"]:
            lane_of[i] = k
    cid = {n["id"]: "n%d" % (j + 1) for j, n in enumerate(spec["nodes"])}
    for n in spec["nodes"]:
        x, y, w, h = boxes[n["id"]]
        parent, px, py = "1", 0, 0
        if n["id"] in lane_of:
            parent = "lane%d" % lane_of[n["id"]]
            px, py = lanes[lane_of[n["id"]]][0], lanes[lane_of[n["id"]]][1]
        cells.append('<mxCell id="%s" value=%s style=%s vertex="1" parent="%s"><mxGeometry x="%d" y="%d" width="%d" height="%d" as="geometry"/></mxCell>'
                     % (cid[n["id"]], quoteattr(escape(n["label"])), quoteattr(STYLE[n["shape"]]), parent, round(x - px), round(y - py), w, h))
    for j, e in enumerate(spec["edges"]):
        cells.append('<mxCell id="e%d" value=%s style="edgeStyle=orthogonalEdgeStyle;rounded=0;orthogonalLoop=1;html=1;endArrow=block;endFill=1;" edge="1" parent="1" source="%s" target="%s">'
                     '<mxGeometry relative="1" as="geometry"/></mxCell>' % (j + 1, quoteattr(escape(e["label"])), cid[e["from"]], cid[e["to"]]))
    return ('<mxfile host="awa" agent="AWA"><diagram name=%s id="awa-1"><mxGraphModel dx="1000" dy="700" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" fold="1" page="0" '
            'pageScale="1" math="0" shadow="0"><root>%s</root></mxGraphModel></diagram></mxfile>' % (quoteattr(_label(name, 40) or "Diagram"), "".join(cells)))


def valid_drawio(xml):
    """True if this is well-formed draw.io content (an <mxfile> or <mxGraphModel>). Used before anything an editor sends is kept."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return False
    return root.tag in ("mxfile", "mxGraphModel") and not re.search(r"<!DOCTYPE|<!ENTITY", xml[:2000])


# ---------- a quick picture (SVG) of a .drawio file ----------
def _model(xml):
    root = ET.fromstring(xml)
    if root.tag == "mxfile":
        d = root.find("diagram")
        if d is None:
            raise DiagramError("This drawing has no page.")
        inner = d.find("mxGraphModel")
        if inner is None:
            raise DiagramError("This drawing is stored in a compressed form, so a quick picture isn't available here. Open it in draw.io to see it.")
        root = inner
    return root.find("root")


def to_svg(xml):
    r = _model(xml)
    cells = {c.get("id"): c for c in r.findall("mxCell")}
    abs_pos = {}

    def geom(c):
        g = c.find("mxGeometry")
        return None if g is None else (float(g.get("x") or 0), float(g.get("y") or 0), float(g.get("width") or 0), float(g.get("height") or 0))

    def absolute(cid):
        if cid in abs_pos:
            return abs_pos[cid]
        c = cells[cid]
        g = geom(c)
        if g is None:
            return None
        px, py = 0, 0
        par = c.get("parent")
        if par in cells and par not in ("0", "1"):
            pp = absolute(par)
            if pp:
                px, py = pp[0], pp[1]
        abs_pos[cid] = (g[0] + px, g[1] + py, g[2], g[3])
        return abs_pos[cid]
    verts = [c for c in cells.values() if c.get("vertex") == "1"]
    if not verts:
        raise DiagramError("There is nothing to draw yet.")
    parts, minx, miny, maxx, maxy = [], 1e9, 1e9, -1e9, -1e9
    for c in sorted(verts, key=lambda c: 0 if "swimlane" in (c.get("style") or "") else 1):
        a = absolute(c.get("id"))
        if not a:
            continue
        x, y, w, h = a
        minx, miny, maxx, maxy = min(minx, x), min(miny, y), max(maxx, x + w), max(maxy, y + h)
        st = c.get("style") or ""
        label = escape(_html.unescape(re.sub(r"<[^>]+>", " ", c.get("value") or "")).strip())
        fill = re.search(r"fillColor=(#[0-9a-fA-F]{3,6})", st)
        stroke = re.search(r"strokeColor=(#[0-9a-fA-F]{3,6})", st)
        fc, sc = (fill.group(1) if fill else "#ffffff"), (stroke.group(1) if stroke else "#555555")
        if "swimlane" in st:
            parts.append('<rect x="%g" y="%g" width="%g" height="%g" fill="none" stroke="#999"/><rect x="%g" y="%g" width="%d" height="%g" fill="#eef" stroke="#999"/>'
                         '<text x="%g" y="%g" font-size="13" text-anchor="middle" transform="rotate(-90 %g %g)">%s</text>' % (x, y, w, h, x, y, LANE_HEAD, h, x + LANE_HEAD / 2, y + h / 2, x + LANE_HEAD / 2, y + h / 2, label))
            continue
        if "ellipse" in st:
            shape = '<ellipse cx="%g" cy="%g" rx="%g" ry="%g" fill="%s" stroke="%s"/>' % (x + w / 2, y + h / 2, w / 2, h / 2, fc, sc)
        elif "rhombus" in st:
            shape = '<polygon points="%g,%g %g,%g %g,%g %g,%g" fill="%s" stroke="%s"/>' % (x + w / 2, y, x + w, y + h / 2, x + w / 2, y + h, x, y + h / 2, fc, sc)
        elif "parallelogram" in st:
            shape = '<polygon points="%g,%g %g,%g %g,%g %g,%g" fill="%s" stroke="%s"/>' % (x + w * 0.15, y, x + w, y, x + w * 0.85, y + h, x, y + h, fc, sc)
        else:
            shape = '<rect x="%g" y="%g" width="%g" height="%g" rx="%d" fill="%s" stroke="%s"/>' % (x, y, w, h, 10 if "rounded=1" in st else 2, fc, sc)
        words, lines, cur = label.split(), [], ""
        for wd in words:
            if len(cur) + len(wd) + 1 > max(8, int(w / 7.5)):
                lines.append(cur)
                cur = wd
            else:
                cur = (cur + " " + wd).strip()
        lines.append(cur)
        ty = y + h / 2 - (len(lines) - 1) * 8 + 4
        txt = "".join('<text x="%g" y="%g" font-size="13" text-anchor="middle" font-family="sans-serif">%s</text>' % (x + w / 2, ty + k * 16, ln) for k, ln in enumerate(lines))
        parts.append(shape + txt)
    arrows = []
    for c in cells.values():
        if c.get("edge") != "1":
            continue
        sa, ta = absolute(c.get("source")) if c.get("source") in cells else None, absolute(c.get("target")) if c.get("target") in cells else None
        if not sa or not ta:
            continue
        (x1, y1), (x2, y2) = (sa[0] + sa[2] / 2, sa[1] + sa[3] / 2), (ta[0] + ta[2] / 2, ta[1] + ta[3] / 2)

        def edge_point(box, fx, fy, tx, ty):       # where the line leaves the box
            bx, by, bw, bh = box
            dx, dy = tx - fx, ty - fy
            if dx == 0 and dy == 0:
                return fx, fy
            k = min((bw / 2) / abs(dx) if dx else 1e9, (bh / 2) / abs(dy) if dy else 1e9)
            return fx + dx * k, fy + dy * k
        px1, py1 = edge_point(sa, x1, y1, x2, y2)
        px2, py2 = edge_point(ta, x2, y2, x1, y1)
        arrows.append('<line x1="%g" y1="%g" x2="%g" y2="%g" stroke="#444" stroke-width="1.5" marker-end="url(#ah)"/>' % (px1, py1, px2, py2))
        lab = escape(_html.unescape(re.sub(r"<[^>]+>", " ", c.get("value") or "")))
        if lab:
            arrows.append('<text x="%g" y="%g" font-size="12" fill="#333" text-anchor="middle" font-family="sans-serif">%s</text>' % ((px1 + px2) / 2 + 6, (py1 + py2) / 2 - 4, lab))
    pad = 30
    vb = (minx - pad, miny - pad, maxx - minx + 2 * pad, maxy - miny + 2 * pad)
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="%g %g %g %g" width="%g" height="%g"><defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" '
            'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#444"/></marker></defs><rect x="%g" y="%g" width="%g" height="%g" fill="#fff"/>%s%s</svg>'
            % (vb + (vb[2], vb[3]) + vb + ("".join(parts), "".join(arrows))))
