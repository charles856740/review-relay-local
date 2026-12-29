#!/usr/bin/env python3
"""Local, deterministic review ledger for human-directed development."""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import uuid
from contextlib import contextmanager

VERSION = "0.1.0"
SCHEMA = 1
MAX_REVIEWS = 3
SHA = re.compile(r"^[0-9a-f]{40}$")
IDENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
VERDICTS = {"PASS", "CONDITIONAL PASS", "FAIL"}
STATES = {"PENDING", "ACCEPTED", "BLOCKED", "REVIEW"}
MAX_STORE_BYTES = 16 * 1024 * 1024


class RelayError(Exception):
    """A rejected operation; existing ledger is unchanged."""


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def require(condition, message):
    if not condition:
        raise RelayError(message)


def ident(value, label):
    require(isinstance(value, str) and IDENT.fullmatch(value), f"invalid {label}")
    return value


def sha(value, label):
    require(isinstance(value, str) and SHA.fullmatch(value), f"{label} must be a lowercase 40-character Git SHA")
    return value


def bounded(value, label, limit=400):
    require(isinstance(value, str) and 0 < len(value.strip()) <= limit
            and not any(ord(c) < 32 for c in value), f"invalid {label} (1-{limit} printable characters)")
    return value.strip()


def empty():
    return {"schema": SCHEMA, "revision": 0, "tasks": {}}


def get_task(ledger, task_id):
    ident(task_id, "task ID")
    require(task_id in ledger["tasks"], "task does not exist")
    return ledger["tasks"][task_id]


def ref_key(head, base):
    return head + ":" + base


def validate(ledger):
    """Reject malformed records instead of overwriting them."""
    require(isinstance(ledger, dict) and ledger.get("schema") == SCHEMA
            and type(ledger.get("revision")) is int and ledger["revision"] >= 0
            and isinstance(ledger.get("tasks"), dict), "invalid ledger schema")
    seen = set()
    for name, t in ledger["tasks"].items():
        ident(name, "task ID")
        require(isinstance(t, dict) and t.get("task_id") == name, "invalid task record")
        for field in ("repo", "branch", "author", "reviewer", "authorization"):
            bounded(t.get(field), field)
        require(type(t.get("pr")) is int and t["pr"] > 0, "invalid PR")
        owner = (t["repo"].casefold(), t["pr"])
        require(owner not in seen, "duplicate PR ownership")
        seen.add(owner)
        require(t["author"].casefold() != t["reviewer"].casefold(), "author cannot review their own implementation")
        for field in ("head", "base", "merge_base"):
            sha(t.get(field), field)
        require(t.get("state") in STATES and isinstance(t.get("reviews"), list)
                and isinstance(t.get("history"), list), "invalid task state")
        reviews = t["reviews"]
        require(len(reviews) <= MAX_REVIEWS, "review cap violated")
        keys = set()
        for i, record in enumerate(reviews, 1):
            require(isinstance(record, dict) and record.get("round") == i
                    and record.get("verdict") in VERDICTS, "invalid review record")
            h = sha(record.get("head"), "review head")
            b = sha(record.get("base"), "review base")
            sha(record.get("merge_base"), "review merge base")
            key = ref_key(h, b)
            require(key not in keys, "duplicate completed review")
            keys.add(key)
            bounded(record.get("evidence"), "evidence", 1000)
            bounded(record.get("reviewer"), "reviewer")
        lease = t.get("lease")
        require((t["state"] == "ACCEPTED") == (lease is not None), "inconsistent lease state")
        if lease is not None:
            require(isinstance(lease, dict) and isinstance(lease.get("id"), str)
                    and re.fullmatch(r"[0-9a-f]{32}", lease["id"])
                    and lease.get("head") == t["head"] and lease.get("base") == t["base"]
                    and lease.get("reviewer") == t["reviewer"], "invalid lease")
        if t["state"] == "REVIEW":
            require(ref_key(t["head"], t["base"]) in keys, "review state has no completed result")
    return ledger


class Store:
    def __init__(self, filename):
        self.path = Path(filename).absolute()
        self.lock_path = self.path.with_name(self.path.name + ".lock")

    def read(self):
        require(not self.path.is_symlink(), "refusing symlink ledger")
        require(self.path.is_file(), "ledger does not exist; run init")
        require(self.path.stat().st_size <= MAX_STORE_BYTES, "ledger exceeds size limit")
        try:
            with self.path.open(encoding="utf-8") as f:
                return validate(json.load(f))
        except (OSError, ValueError, TypeError, KeyError, UnicodeError) as exc:
            raise RelayError("unreadable or invalid ledger; preserve it and inspect a backup") from exc

    @contextmanager
    def lock(self):
        require(self.path.parent.is_dir(), "ledger parent directory does not exist")
        try:
            fd = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError as exc:
            raise RelayError("ledger locked; wait for the writer, do not automatically remove the lock") from exc
        created = None
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(json.dumps({"pid": os.getpid(), "created_at": now()}) + "\n")
                f.flush()
                created = os.fstat(f.fileno())
            yield
        finally:
            # Never delete a replaced lock file.
            if created is not None:
                try:
                    current = self.lock_path.lstat()
                    if (current.st_dev, current.st_ino) == (created.st_dev, created.st_ino):
                        self.lock_path.unlink()
                except FileNotFoundError:
                    pass

    def write(self, ledger):
        validate(ledger)
        require(not self.path.is_symlink(), "refusing symlink ledger")
        data = (json.dumps(ledger, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        require(len(data) <= MAX_STORE_BYTES, "ledger exceeds size limit")
        temp = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent, prefix=".relay-", delete=False) as f:
                temp = Path(f.name)
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp, self.path)
            temp = None
            # Best-effort directory fsync on POSIX. Atomic replacement is filesystem-dependent.
            if os.name == "posix":
                try:
                    fd = os.open(self.path.parent, os.O_RDONLY)
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
                except OSError:
                    pass
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)

    def init(self):
        with self.lock():
            require(not self.path.exists() and not self.path.is_symlink(), "ledger already exists")
            self.write(empty())
            return {"status": "INITIALIZED", "revision": 0}

    def mutate(self, fn, expected_revision=None):
        with self.lock():
            ledger = self.read()
            if expected_revision is not None:
                require(ledger["revision"] == expected_revision, "revision changed; read status and reconsider")
            before = copy.deepcopy(ledger)
            result = fn(ledger)
            if ledger != before:
                ledger["revision"] += 1
                self.write(ledger)
            return dict(result, revision=ledger["revision"])


def event(t, kind, **kwargs):
    t["history"].append({"kind": kind, "at": now(), **kwargs})


def observe(data, *, task, repo, pr, branch, head, base, merge_base, author, reviewer, authorization):
    ident(task, "task ID")
    repo = bounded(repo, "repository")
    require(type(pr) is int and pr > 0, "PR must be positive")
    branch = bounded(branch, "branch")
    head, base, merge_base = sha(head, "head"), sha(base, "base"), sha(merge_base, "merge base")
    author, reviewer = bounded(author, "author"), bounded(reviewer, "reviewer")
    require(author.casefold() != reviewer.casefold(), "independent reviewer required")
    authorization = bounded(authorization, "authorization reference")
    for other_id, other in data["tasks"].items():
        require(other_id == task or (other["repo"].casefold(), other["pr"]) != (repo.casefold(), pr),
                "PR already belongs to a different task")
    t = data["tasks"].get(task)
    if t is None:
        t = {"task_id": task, "repo": repo, "pr": pr, "branch": branch,
             "author": author, "reviewer": reviewer, "authorization": authorization,
             "head": head, "base": base, "merge_base": merge_base,
             "state": "PENDING", "lease": None, "checkpoint": None,
             "blocker": None, "reviews": [], "history": []}
        event(t, "OBSERVED", head=head, base=base, merge_base=merge_base, authorization=authorization)
        data["tasks"][task] = t
        return {"status": "PENDING", "task_id": task}
    require((repo, pr, branch, author, reviewer) ==
            (t["repo"], t["pr"], t["branch"], t["author"], t["reviewer"]),
            "immutable task ownership mismatch; resolve manually")
    key = ref_key(head, base)
    current = ref_key(t["head"], t["base"])
    if key == current:
        require(merge_base == t["merge_base"], "merge base mismatch for same review key")
        return {"status": "UNCHANGED", "task_id": task, "state": t["state"]}
    require(t["lease"] is None, "active claim: owner must safely stop the worker and release before changing refs")
    reason = None
    matched = next((x for x in t["reviews"] if ref_key(x["head"], x["base"]) == key), None)
    if matched:
        require(matched["merge_base"] == merge_base, "historical merge base mismatch")
        state = "REVIEW"
    elif len(t["reviews"]) >= MAX_REVIEWS:
        state, reason = "BLOCKED", "completed review cap reached; manual decision required"
    else:
        state = "PENDING"
    event(t, "REF_CHANGED", old_head=t["head"], old_base=t["base"], old_merge_base=t["merge_base"],
          old_checkpoint=t["checkpoint"], head=head, base=base, merge_base=merge_base, authorization=authorization)
    t.update(head=head, base=base, merge_base=merge_base, authorization=authorization,
             state=state, blocker=reason, checkpoint=None)
    return {"status": "ALREADY_REVIEWED" if matched else state, "task_id": task}


def exact(t, head, base):
    require(t["head"] == sha(head, "head") and t["base"] == sha(base, "base"), "stale head or base")


def claim(data, *, task, reviewer, head, base):
    t = get_task(data, task)
    exact(t, head, base)
    require(reviewer == t["reviewer"], "reviewer mismatch")
    require(t["state"] == "PENDING" and t["lease"] is None, "task is not pending or already claimed")
    require(len(t["reviews"]) < MAX_REVIEWS, "completed review cap reached")
    require(not any(ref_key(x["head"], x["base"]) == ref_key(head, base) for x in t["reviews"]),
            "already reviewed")
    lease = uuid.uuid4().hex
    t["lease"] = {"id": lease, "reviewer": reviewer, "head": head, "base": base, "at": now()}
    t["state"] = "ACCEPTED"
    event(t, "ACCEPTED", head=head, base=base, reviewer=reviewer)
    return {"status": "ACCEPTED", "task_id": task, "lease": lease,
            "checkpoint": t["checkpoint"], "note": "acceptance is not evidence of model execution"}


def require_lease(t, reviewer, lease, head, base):
    exact(t, head, base)
    require(t["state"] == "ACCEPTED" and t["lease"] is not None, "no active claim")
    require(t["reviewer"] == reviewer and t["lease"]["id"] == lease, "reviewer or lease mismatch")


def checkpoint(data, *, task, reviewer, lease, head, base, reference):
    t = get_task(data, task)
    require_lease(t, reviewer, lease, head, base)
    reference = bounded(reference, "checkpoint reference", 1000)
    if reference != t["checkpoint"]:
        t["checkpoint"] = reference
        event(t, "CHECKPOINT", head=head, base=base, ref=reference)
    return {"status": "CHECKPOINTED", "task_id": task}


def release(data, *, task, reviewer, lease, head, base, reason, blocked):
    t = get_task(data, task)
    require_lease(t, reviewer, lease, head, base)
    reason = bounded(reason, "release reason")
    t.update(lease=None, state="BLOCKED" if blocked else "PENDING", blocker=reason if blocked else None)
    event(t, "RELEASED", head=head, base=base, reviewer=reviewer, reason=reason, blocked=blocked)
    return {"status": t["state"], "task_id": task}


def unblock(data, *, task, head, base, authorization):
    t = get_task(data, task)
    exact(t, head, base)
    require(t["state"] == "BLOCKED" and t["lease"] is None, "task is not blocked")
    require(len(t["reviews"]) < MAX_REVIEWS, "completed review cap reached; no override")
    authorization = bounded(authorization, "authorization reference")
    t.update(state="PENDING", authorization=authorization, blocker=None)
    event(t, "UNBLOCKED", head=head, base=base, authorization=authorization)
    return {"status": "PENDING", "task_id": task}


def record(data, *, task, reviewer, lease, head, base, verdict, evidence):
    t = get_task(data, task)
    sha(head, "head")
    sha(base, "base")
    require(verdict in VERDICTS, "invalid verdict")
    evidence = bounded(evidence, "evidence reference", 1000)
    old = next((x for x in t["reviews"] if ref_key(x["head"], x["base"]) == ref_key(head, base)), None)
    if old is not None:
        require((old["reviewer"], old["verdict"], old["evidence"]) == (reviewer, verdict, evidence),
                "conflicting completed review: preserve evidence and ask for a manual decision")
        return {"status": "ALREADY_REVIEWED", "task_id": task, "round": old["round"]}
    require_lease(t, reviewer, lease, head, base)
    require(len(t["reviews"]) < MAX_REVIEWS, "completed review cap reached")
    result = {"round": len(t["reviews"]) + 1, "head": head, "base": base,
              "merge_base": t["merge_base"], "reviewer": reviewer, "verdict": verdict,
              "evidence": evidence, "authorization": t["authorization"], "completed_at": now()}
    t["reviews"].append(result)
    t.update(state="REVIEW", lease=None, blocker=None)
    event(t, "REVIEW_RECORDED", head=head, base=base, round=result["round"])
    return {"status": "REVIEW", "task_id": task, "round": result["round"], "verdict": verdict}


def status(data, task=None):
    result = copy.deepcopy(data)
    if task is not None:
        result["tasks"] = {task: copy.deepcopy(get_task(data, task))}
    # Status does not reveal coordination tokens.
    for t in result["tasks"].values():
        if t["lease"] is not None:
            t["lease"]["id"] = "<redacted>"
        t["rounds_completed"] = len(t["reviews"])
    result["execution_evidence"] = "UNKNOWN: this ledger never starts or monitors an AI worker"
    return result


def make_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--store", default="review-relay.json", help="local JSON ledger path")
    parser.add_argument("--expect-revision", type=int, help="optional compare-and-set guard for writes")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init")
    q = sub.add_parser("status")
    q.add_argument("--task")
    o = sub.add_parser("observe")
    for field in ("task", "repo", "branch", "head", "base", "merge-base", "author", "reviewer", "authorization"):
        o.add_argument("--" + field, required=True)
    o.add_argument("--pr", type=int, required=True)
    for name in ("claim", "checkpoint", "release", "record", "unblock"):
        q = sub.add_parser(name)
        for field in ("task", "head", "base"):
            q.add_argument("--" + field, required=True)
        if name != "unblock":
            q.add_argument("--reviewer", required=True)
        if name in ("checkpoint", "release", "record"):
            q.add_argument("--lease", required=True)
        if name == "checkpoint":
            q.add_argument("--reference", required=True)
        if name == "release":
            q.add_argument("--reason", required=True)
            q.add_argument("--blocked", action="store_true")
        if name == "record":
            q.add_argument("--verdict", choices=sorted(VERDICTS), required=True)
            q.add_argument("--evidence", required=True)
        if name == "unblock":
            q.add_argument("--authorization", required=True)
    return parser


def main(argv=None):
    args = vars(make_parser().parse_args(argv))
    store = Store(args.pop("store"))
    revision = args.pop("expect_revision")
    command = args.pop("command")
    functions = {"observe": observe, "claim": claim, "checkpoint": checkpoint,
                 "release": release, "record": record, "unblock": unblock}
    try:
        if command == "init":
            result = store.init()
        elif command == "status":
            result = status(store.read(), **args)
        else:
            result = store.mutate(lambda data: functions[command](data, **args), revision)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (RelayError, OSError) as exc:
        print(f"Rejected: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
