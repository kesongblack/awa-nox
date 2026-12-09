"""Topics, tasks, the trash, and search."""
from contextlib import contextmanager

from ... import search, server, taskrules, topics_admin
from ..common import Body, Params, Refused, workspace_router

router = workspace_router()
routers = [router]


@router.get("/topics")
def topics():
    with server.LOCK:
        return {"topics": server.load_topics(), "status": server.STATUS, "priority": server.PRIORITY, "kind": server.KIND}


@router.get("/search")
def find(q: Params):
    return search.run(server, q.get("q", "")[:200])


@contextmanager
def changing_topics():
    """Read the topic list, let the route change it, save it. The answer carries the new list."""
    with server.LOCK:
        answer = {"topics": server.load_topics()}
        yield answer
        server.save_topics(answer["topics"])


# ---------- topics ----------

@router.post("/topic")
def new_topic(body: Body):
    with changing_topics() as data:
        name = body["name"].strip()
        if not name or any(t["name"] == name for t in data["topics"]):
            raise Refused(400, "empty or duplicate topic name")
        data["topics"].append({"name": name, "label": server.WS().default_label(), "features": body.get("features", []), "tasks": []})
    return data


@router.post("/topic/delete")
def delete_topic(body: Body):
    with changing_topics() as data:
        data["topics"] = [t for t in data["topics"] if t["name"] != body["name"]]
    return data


@router.post("/topic/label")
def label_topic(body: Body):
    """Whether this topic may ever be sent to the cloud."""
    if body.get("label") not in server.LABELS:
        raise Refused(400, "Unknown label.")
    with changing_topics() as data:
        topic = next(t for t in data["topics"] if t["name"] == body["name"])
        topic["label"] = body["label"]
    return data


def topics_and_trash(**extra):
    return {"topics": server.load_topics(), "trash": topics_admin.list_trash(server), **extra}


@contextmanager
def refuse_bad_values():
    try:
        yield
    except ValueError as e:
        raise Refused(400, str(e))


@router.post("/topic/rename")
def rename_topic(body: Body):
    with refuse_bad_values():
        topics_admin.rename(server, body["name"], body["new"])
    return topics_and_trash()


@router.post("/topic/archive")
def archive_topic(body: Body):
    with refuse_bad_values():
        topics_admin.set_archived(server, body["name"], bool(body.get("archived", True)))
    return topics_and_trash()


@router.post("/topic/trash")
def trash_topic(body: Body):
    with refuse_bad_values():
        topics_admin.trash(server, body["name"])
    return topics_and_trash()


@router.get("/trash")
def trash():
    return {"trash": topics_admin.list_trash(server)}


@router.post("/trash/restore")
def restore(body: Body):
    with refuse_bad_values():
        _, restored_as = topics_admin.restore(server, body["id"])
    return topics_and_trash(restored_as=restored_as)


@router.post("/trash/purge")
def delete_for_good(body: Body):
    if body.get("confirm") is not True:
        raise Refused(400, "Deleting for good needs your confirmation.")
    with refuse_bad_values():
        topics_admin.purge(server, body["id"])
    return topics_and_trash()


# ---------- tasks ----------

@router.post("/task")
def save_task(body: Body):
    """Creates or changes a task."""
    with changing_topics() as data:
        server.task_save(data["topics"], body["topic"], body["task"])
    return data


@router.post("/task/delete")
def delete_task(body: Body):
    with changing_topics() as data:
        topic = next(t for t in data["topics"] if t["name"] == body["topic"])
        taskrules.check_remove(topic, body["id"], "deleted")      # unfinished work waiting on it: refused with a plain message
        topic["tasks"] = [x for x in topic["tasks"] if x["id"] != body["id"]]
        taskrules.forget(topic, body["id"])
    return data


@router.post("/task/move")
def move_task(body: Body):
    """Puts a task just before another one (or at the end)."""
    with changing_topics() as data:
        topic = next(t for t in data["topics"] if t["name"] == body["topic"])
        taskrules.move(topic, body["id"], body.get("before", ""))
    return data
