"""Durable, single-writer attempt. All authority stays outside the browser."""

import hashlib
import json
import math
import os
import re
import tempfile
from pathlib import Path

from simulator.observations import align_commands

REVIEW = 6 * 3600
GRACE = 8


class Conflict(Exception):
    pass


def save(path, obj):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as f:
        json.dump(obj, f, ensure_ascii=False, allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def load_pack(path):
    p = json.loads(Path(path).read_text())
    ids = set()
    for item in p["items"]:
        if (
            not all(isinstance(item[k], str) for k in ("id", "target", "title", "body"))
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,20}", item["id"])
            or item["id"] in ids
        ):
            raise ValueError("Invalid item")
        ids.add(item["id"])
    if not ids or not isinstance(p["name"], str):
        raise ValueError("Invalid pack")
    return p


def score(items, raw):
    rows = []
    for item in items:
        key = item["id"]
        checks = []
        for c in raw.get(key, []) or [{}]:
            status = c.get("status")
            if status not in ("pass", "fail", "unknown"):
                status = "unknown"
            checks.append(
                {
                    "label": c.get("label", "Evidence unavailable"),
                    "status": status,
                    "note": c.get("note", ""),
                }
            )
        rows.append(
            {
                "id": key,
                "checks": checks,
                "total": len(checks),
                "passed": sum(c["status"] == "pass" for c in checks),
            }
        )
    unknown = sum(c["status"] == "unknown" for r in rows for c in r["checks"])
    return dict(
        items=rows,
        total=sum(r["total"] for r in rows),
        passed=sum(r["passed"] for r in rows),
        unknown=unknown,
        complete=sum(r["passed"] == r["total"] for r in rows),
        percent=None
        if unknown
        else round(100 * sum(r["passed"] / r["total"] for r in rows) / len(rows), 2),
    )


def summarize(events, end):
    """Each interval has exactly one foreground item, or an explicit gap."""
    totals = {"items": {}, "background": 0, "disconnected": 0, "elapsed": 0}
    last = None
    for n, (start, key, active) in enumerate(events):
        stop = events[n + 1][0] if n + 1 < len(events) else end
        seconds = max(0, min(end, stop) - start)
        totals["elapsed"] += seconds
        row = totals["items"].setdefault(key, dict(first=0, visits=0, **{"return": 0}))
        if key != last:
            row["visits"] += 1
            last = key
        if active is True:
            row["first" if row["visits"] == 1 else "return"] += seconds
        else:
            totals["background" if active == "background" else "disconnected"] += seconds
    return totals


class Exam:
    def __init__(self, folder, pack, duration, desktop, *, start_by=None):
        self.folder = Path(folder)
        self.path = self.folder / "state.json"
        self.pack = pack
        self.desktop = desktop
        self.start_by = start_by
        self.ids = [i["id"] for i in pack["items"]]
        fingerprint = hashlib.sha256(json.dumps(pack, sort_keys=True).encode()).hexdigest()
        if self.path.exists():
            self.s = json.loads(self.path.read_text())
            if self.s["pack"] != fingerprint:
                raise ValueError("Wrong pack for this attempt")
        else:
            self.s = dict(
                pack=fingerprint,
                phase="ready",
                current=self.ids[0],
                duration=duration,
                flags=[],
                events=[],
                active=True,
                deadline=0,
                final=None,
                live=None,
            )
            self.persist()
        self.last_write = self.s.get("seen", 0)

    def persist(self):
        save(self.path, self.s)

    def mark(self, t, active):
        e = self.s["events"]
        key = self.s["current"]
        if not e or e[-1][1:] != [key, active]:
            e.append([t, key, active])

    def gap(self, now):
        s = self.s
        if now > s["seen"] + GRACE:
            self.mark(s["seen"] + GRACE, False)

    def heartbeat(self, now):
        if self.s["phase"] != "running":
            return
        self.gap(now)
        self.mark(now, self.s["active"])
        self.s["seen"] = now
        if now - self.last_write >= 3:
            self.persist()
            self.last_write = now

    def finish(self, now):
        self.gap(now)
        self.s.update(phase="grading", submitted=now)
        self.persist()

    def advance(self, now):
        s = self.s
        if s["phase"] == "ready" and self.start_by is not None and now >= self.start_by:
            s["phase"] = "expired"
            self.persist()
        if s["phase"] == "running" and now >= s["deadline"]:
            self.finish(s["deadline"])
        if s["phase"] == "review" and now >= s["deadline"]:
            s["phase"] = "expired"
            self.persist()
        return s["phase"]

    def action(self, op, data, now):
        phase = self.advance(now)
        s = self.s
        if op == "start" and phase == "ready":
            s.update(phase="running", started=now, deadline=now + s["duration"], seen=now)
            self.mark(now, True)
        elif phase == "running" and op == "submit":
            self.finish(now)
        elif (
            phase in ("running", "review")
            and op in ("visit", "flag")
            and data.get("id") in self.ids
        ):
            key = data["id"]
            self.heartbeat(now)
            if op == "visit":
                s["current"] = key
                if phase == "running":
                    self.mark(now, s["active"])
            elif phase == "running":
                if key in s["flags"]:
                    s["flags"].remove(key)
                else:
                    s["flags"].append(key)
            else:
                raise Conflict
        elif op == "focus" and phase == "running" and isinstance(data.get("active"), bool):
            s["active"] = True if data["active"] else "background"
            self.heartbeat(now)
        else:
            raise Conflict
        self.persist()

    def graded(self, raw, now):
        phase = self.advance(now)
        if phase not in ("grading", "review"):
            raise Conflict
        result = score(self.pack["items"], raw)
        if phase == "grading":
            self.s.update(phase="review", final=result, deadline=now + REVIEW, review_started=now)
        self.s["live"] = result
        self.persist()
        s = self.s
        summary = self.report()
        summary["activity"] = [
            [round(when - s["started"], 3), item_id, active]
            for when, item_id, active in s["events"]
        ]
        if "commands" in s:
            summary["commands"] = s["commands"]
        save(self.folder / "summary.json", summary)

    def record_commands(self, observed):
        if self.s["phase"] != "grading":
            raise Conflict
        self.s["commands"] = {
            "rows": align_commands(observed["rows"], self.s["events"], self.s["started"]),
            "sources_read": observed["sources_read"],
            "sources_expected": observed["sources_expected"],
        }
        self.persist()

    def report(self):
        s = self.s
        stats = summarize(s["events"], s["submitted"])
        for k in self.ids:
            stats["items"].setdefault(k, {"visits": 0, "first": 0, "return": 0})
        visited = set()
        stats["first_pass_remaining"] = None
        for t, k, _ in s["events"]:
            visited.add(k)
            if len(visited) == len(self.ids):
                stats["first_pass_remaining"] = s["started"] + s["duration"] - t
                break
        stats["flags"] = s["flags"]
        stats["submitted"] = s["submitted"]
        stats["started"] = s["started"]
        stats["deadline"] = s["started"] + s["duration"]
        stats["unvisited"] = [k for k in self.ids if k not in visited]
        if "commands" in s:
            stats["command_observations"] = len(s["commands"]["rows"])
        for when in ("final", "live"):
            score = s[when]
            stats[when] = {k: v for k, v in score.items() if k != "items"}
            for row in score["items"]:
                stats["items"][row["id"]][when] = {
                    "passed": row["passed"],
                    "total": row["total"],
                    "unknown": sum(check["status"] == "unknown" for check in row["checks"]),
                }
        return stats

    def public(self, now):
        phase = self.advance(now)
        s = self.s
        visible = phase in ("running", "review")
        review = phase == "review"
        return dict(
            phase=phase,
            name=self.pack["name"],
            seconds=max(0, math.ceil(s["deadline"] - now))
            if visible
            else s["duration"]
            if phase == "ready"
            else 0,
            duration=s["duration"],
            current=s["current"] if visible else "",
            flags=s["flags"] if visible else [],
            items=[{k: i[k] for k in ("id", "title", "body", "target")} for i in self.pack["items"]]
            if visible
            else [],
            desktop=visible and self.desktop,
            final=s["final"] if review else None,
            live=s["live"] if review else None,
        )
