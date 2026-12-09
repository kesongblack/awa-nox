"""What shapes Nox: your rules, Teach Nox, routing words, the actions she proposes, and the weekly review.

Nothing here changes a rule or runs an action unless you ticked it and tapped Accept.
"""
from contextlib import contextmanager

from ... import noxactions, noxreview, noxrules, routing, server, teach, workspace
from ..common import Body, Refused, job, workspace_router

router = workspace_router()
routers = [router]


@contextmanager
def refuse_bad_values():
    try:
        yield
    except ValueError as e:
        raise Refused(400, str(e))


@router.get("/nox/instructions")
def instructions():
    """Read-only: what Nox is told in each place."""
    return {"sections": server.nox_instructions()}


# ---------- actions ----------

@router.post("/nox/actions/apply")
def accept_actions(body: Body):
    """The Accept button. Only the plan id and the ticked rows come from the app; the laptop kept the plan itself.
    (No data lock here: noxactions takes it row by row.)"""
    with refuse_bad_values():
        return noxactions.apply(server, body.get("plan", ""), body.get("accept") or [], str(body.get("said") or "")[:200])


@router.post("/nox/actions/cascade")
def cascade(body: Body):
    """The button on a refused archive: a NEW list (the task and what waits on it). Nothing runs until Accept on that list."""
    with refuse_bad_values():
        return noxactions.cascade(server, body.get("offer", ""))


@router.post("/nox/actions/decline")
def decline_actions(body: Body):
    return noxactions.decline(server, body.get("plan", ""), str(body.get("said") or "")[:200])


@router.get("/nox/actions/log")
def action_log():
    """Everything Nox proposed, and what was accepted, done or declined."""
    return {"text": noxactions.read_log(server, 200)}


# ---------- routing words ----------

@router.get("/nox/routing")
def routing_words():
    """Your own words for what sends a message to which route."""
    return {"routes": [{"id": k, **v} for k, v in routing.ROUTES.items()], "phrases": routing.load()}


@router.post("/nox/routing/save")
def save_routing_words(body: Body):
    return {"phrases": routing.save(body.get("phrases"))}


@router.post("/nox/routing/test")
def test_routing(body: Body):
    """The Settings test box: which route would this sentence take, and why."""
    return {"routes": routing.explain(str(body.get("text", ""))[:2000])}


# ---------- your standing rules (noxrules takes the data lock itself) ----------

@router.get("/nox/rules")
def rules():
    return {"rules": noxrules.load(server)}


@router.post("/nox/rules/add")
def add_rule(body: Body):
    with refuse_bad_values():
        return {"rule": noxrules.add(server, body.get("text", ""), body.get("scope", ""), where=body.get("where", ""))}


@router.post("/nox/rules/update")
def update_rule(body: Body):
    with refuse_bad_values():
        return {"rule": noxrules.update(server, str(body.get("id", "")), body.get("text"), body.get("scope"), body.get("where"), body.get("on"))}


@router.post("/nox/rules/remove")
def remove_rule(body: Body):
    with refuse_bad_values():
        return {"ok": noxrules.remove(server, str(body.get("id", "")))}


@router.post("/nox/rules/order")
def order_rules(body: Body):
    with refuse_bad_values():
        return {"rules": noxrules.reorder(server, body.get("ids") or [])}


@router.post("/nox/rules/accept")
def accept_rules(body: Body):
    with refuse_bad_values():
        return noxrules.accept(server, body.get("id", ""), body.get("chosen") or [])


@router.post("/nox/rules/suggest")
def suggest_rules(body: Body):
    """Nox reads the recent chats and suggests rules. Nothing is saved until you accept."""
    return job(body["cid"], "nox|rules", lambda: noxrules.suggest(server, body.get("model")))


# ---------- weekly review ----------

@router.get("/nox/review")
def review():
    """The schedule, the last run, and the suggestions waiting for you."""
    return noxreview.status(server)


@router.post("/nox/review/settings")
def review_schedule(body: Body):
    with refuse_bad_values():
        return noxreview.set_schedule(server, body.get("enabled"), body.get("weekday"), body.get("time"))


@router.post("/nox/review/run")
def review_now(body: Body):
    return job(body["cid"], "nox|review", lambda: noxreview.review(server, "now"))


@router.post("/nox/review/accept")
def review_accept(body: Body):
    with refuse_bad_values():
        return noxreview.accept(server, body.get("chosen") or [])


@router.post("/nox/review/dismiss")
def review_dismiss(body: Body):
    with refuse_bad_values():
        return noxreview.dismiss(server, body.get("ids") or [])


# ---------- Teach Nox ----------

@contextmanager
def teach_errors():
    try:
        yield
    except teach.TeachError as e:
        raise Refused(400, str(e))


@router.get("/teach")
def taught():
    """This workspace's entries and the Everywhere ones."""
    with teach_errors():
        return server.teach_overview()


@router.post("/teach/test")
def teach_try(body: Body):
    with teach_errors():
        return server.teach_test(body)


@router.post("/teach/history")
def teach_history():
    with teach_errors():
        here, everywhere = server.teach_stores()
        return {"history": here.history_list(), "everywhere": everywhere.history_list(50)}


@router.post("/teach/undo")
def teach_undo(body: Body):
    """body: {"layer": "workspace" or "everywhere", "n": line number}"""
    with teach_errors():
        here, everywhere = server.teach_stores()
        (everywhere if body.get("layer") == "everywhere" else here).undo(int(body.get("n", -1)))
        return server.teach_overview()


@router.post("/teach/remember/draft")
def remember_draft(body: Body):
    """The local model proposes ONE entry from the exchange. Nothing is saved."""
    with teach_errors():
        draft = teach.draft_from_exchange(lambda m: server.call_ollama(m, server.MODELS[0]["id"], 0.2),
                                          body.get("user", ""), body.get("reply", ""), body.get("correction", ""))
        draft["scope"] = {"workspace": workspace.current_id(), **({"topic": body["topic"]} if body.get("topic") else {})}
        return {"draft": draft}


@router.post("/teach/remember/save")
def remember_save(body: Body):
    """Only on your tap. The checks run first; a privacy note needs "confirm"."""
    with teach_errors():
        here, everywhere = server.teach_stores()
        entry = body.get("entry") or {}
        text = str(entry.get("text") or entry.get("phrase") or "")
        note = teach.privacy_flag(text)
        if note and not body.get("confirm"):
            return {"needs_confirm": note}
        if entry.get("kind") == "instruction" and noxrules.locked_problem(text):
            raise teach.TeachError(noxrules.locked_problem(text))
        store = everywhere if (entry.get("scope") or {}).get("workspace") == "*" else here
        store.add(entry, source="remember")
        return dict(server.teach_overview(), saved=True)


@router.post("/teach/check")
def teach_check(body: Body):
    """Before saving: conflicts, the privacy note, and (optionally) a model check."""
    with teach_errors():
        return server.teach_check(body)


@router.post("/teach/entry-update")
def update_entry(body: Body):
    with teach_errors():
        here, _ = server.teach_stores()
        here.update(str(body.get("id", "")), {k: body[k] for k in ("enabled", "text", "phrase") if k in body})
        return server.teach_overview()


@router.post("/teach/entry-remove")
def remove_entry(body: Body):
    with teach_errors():
        here, _ = server.teach_stores()
        here.remove(str(body.get("id", "")))
        return server.teach_overview()


@router.post("/teach/{action:path}")       # keep below the other /teach routes
def teach_change(action: str, body: Body):
    with teach_errors():
        server.teach_change(action.rsplit("/", 1)[-1], body)
        return server.teach_overview()
