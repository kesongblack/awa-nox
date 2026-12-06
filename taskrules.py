"""AWA: rules for the sub-tasks of a topic: order, and "this can't start until that is done".

* A sub-task can list other sub-tasks of the SAME topic that must be done first ("depends"). It cannot be moved to doing or done while any of them
  is unfinished, and it cannot wait on itself or on something that (directly or through others) waits on it, which would be a loop.
* A sub-task that unfinished work waits on can't be archived or deleted (finish the waiting work or remove the link first). Once it is done (or everything waiting on it is done or archived) it can be.
* Reopening a prerequisite later does not undo work already started; it only blocks sub-tasks that have not been started.
* Order is the order in the list; the app moves a sub-task to just before another (or to the end).
"""


class TaskRuleError(ValueError):
    pass


def deps_of(t):
    return [i for i in (t.get("depends") or "").split(",") if i]


def index(tp):
    return {t["id"]: t for t in tp["tasks"]}


def blockers(tp, t):
    """The unfinished prerequisites that stop `t` from being started."""
    idx = index(tp)
    return [idx[i] for i in deps_of(t) if i in idx and idx[i]["status"] != "done" and not idx[i].get("archived")]


def _loop_path(tp, tid, new_deps):
    """If `tid` (waiting on new_deps) would end up waiting on itself, returns the chain of titles, else None."""
    idx = index(tp)
    graph = {i: deps_of(t) for i, t in idx.items()}
    graph[tid] = list(new_deps)
    seen = set()

    def walk(node, path):
        for d in graph.get(node, []):
            if d == tid:
                return path + [d]
            if d in seen:
                continue
            seen.add(d)
            r = walk(d, path + [d])
            if r:
                return r
        return None
    return walk(tid, [tid])


def _title(tp, i, fallback):
    return (index(tp).get(i) or {}).get("title") or fallback


def check_update(tp, old, new):
    """Validates a create/update of one sub-task and tidies its `depends` (unknown ids are dropped). Raises TaskRuleError with a plain message."""
    idx = index(tp)
    tid = new["id"]
    wanted = deps_of(new)
    if tid in wanted:
        raise TaskRuleError("A sub-task can't wait on itself.")
    deps = [i for i in wanted if i in idx]                 # a prerequisite that has been deleted simply falls away
    new["depends"] = ",".join(deps)
    loop = _loop_path(tp, tid, deps)
    if loop:
        names = " → ".join("“%s”" % (new["title"] if i == tid else _title(tp, i, i)) for i in loop)
        raise TaskRuleError("That would make a loop (%s). A sub-task can't wait on something that waits on it." % names)
    if new.get("archived") and not (old or {}).get("archived"):
        check_remove(tp, tid, "archived", new["status"])
    started = new["status"] in ("doing", "done")
    changed_status = old is None or old["status"] != new["status"]
    changed_deps = set(deps) != set(deps_of(old or {}))
    if started and (changed_status or changed_deps):
        probe = {**new, "depends": ",".join(deps)}
        bl = blockers(tp, probe)
        if bl:
            names = ", ".join("“%s”" % b["title"] for b in bl)
            if changed_status:
                verb = "completed" if new["status"] == "done" else "started"
                raise TaskRuleError("“%s” can't be %s yet. Finish %s first." % (new["title"], verb, names))
            raise TaskRuleError("“%s” is already %s, so it can't also wait on unfinished work (%s). Move it back to todo first." % (
                new["title"], "done" if new["status"] == "done" else "in progress", names))
    return new


def active_dependents(tp, tid):
    """Sub-tasks that still wait on `tid` (not finished, not archived)."""
    return [t for t in tp["tasks"] if tid in deps_of(t) and t["status"] != "done" and not t.get("archived")]


def check_remove(tp, tid, verb="deleted", status=None):
    """A sub-task that unfinished work waits on can't be archived or deleted: that would quietly remove the wait. Raises a plain message."""
    me_t = index(tp).get(tid) or {}
    if (status or me_t.get("status")) == "done":
        return                                  # a finished prerequisite blocks nothing, so putting it away changes nothing
    waiting = active_dependents(tp, tid)
    if waiting:
        me = _title(tp, tid, "This sub-task")
        names = ", ".join("“%s”" % t["title"] for t in waiting)
        raise TaskRuleError("“%s” can't be %s because %s still waiting on it. Finish %s, or remove the link in its Edit screen, first." % (
            me, verb, (names + " is" if len(waiting) == 1 else names + " are"), "that" if len(waiting) == 1 else "those"))


def forget(tp, tid):
    """After a sub-task is deleted, nothing waits on it any more."""
    for t in tp["tasks"]:
        if tid in deps_of(t):
            t["depends"] = ",".join(i for i in deps_of(t) if i != tid)


def dependents(tp, tid):
    return [t for t in tp["tasks"] if tid in deps_of(t)]


def move(tp, tid, before):
    """Puts sub-task `tid` just before `before` (an id), or at the end when `before` is empty."""
    tasks = tp["tasks"]
    me = next((t for t in tasks if t["id"] == tid), None)
    if me is None:
        raise TaskRuleError("That sub-task isn't there any more.")
    if before == tid:
        return tasks
    rest = [t for t in tasks if t["id"] != tid]
    if before:
        pos = next((i for i, t in enumerate(rest) if t["id"] == before), None)
        if pos is None:
            raise TaskRuleError("The sub-task to place it before isn't there any more.")
        rest.insert(pos, me)
    else:
        rest.append(me)
    tp["tasks"] = rest
    return rest
