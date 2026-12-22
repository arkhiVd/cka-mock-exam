"""Private lab plan: per-item setup and outcome checks for a real lab.

The candidate pack is a separate file. Nothing in this module is sent to the
browser: scripts, labels and notes stay with the coordinator.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
from pathlib import Path

SCHEMA = 1
ITEM = re.compile(r"[A-Za-z0-9_-]{1,20}")
MACHINE = re.compile(r"[a-z][a-z0-9-]{0,15}")
USER = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
KEY = re.compile(r"[a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)*")
CONTAINER = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}")
ROUTE = re.compile(r"[A-Za-z0-9._:-]{1,64}")

# Check scripts exit 0 for pass, 1 for fail and any other code for unknown.
# Output is never returned to the browser.


class PlanError(ValueError):
    pass


def _unique(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise PlanError("duplicate key")
        out[key] = value
    return out


def _text(value, limit, name):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise PlanError("invalid " + name)
    return value


def _timeout(value):
    if type(value) is not int or not 1 <= value <= 120:
        raise PlanError("invalid timeout")
    return value


def _machine(value, machines):
    if not isinstance(value, str) or value not in machines:
        raise PlanError("unknown machine")
    return value


def _step(raw, machines, check):
    if not isinstance(raw, dict):
        raise PlanError("invalid step")
    allowed = {"machine", "label", "script", "root", "timeout"}
    if check:
        allowed |= {"note_fail", "note_unknown"}
    if not set(raw) <= allowed or "machine" not in raw or "script" not in raw:
        raise PlanError("invalid step fields")
    out = {
        "machine": _machine(raw["machine"], machines),
        "script": _text(raw["script"], 20000, "script"),
        "root": raw.get("root", False),
        "timeout": _timeout(raw.get("timeout", 30)),
    }
    if type(out["root"]) is not bool:
        raise PlanError("invalid root flag")
    if check:
        out["label"] = _text(raw.get("label"), 200, "label")
        out["note_fail"] = _text(raw.get("note_fail"), 400, "note")
        out["note_unknown"] = _text(raw.get("note_unknown"), 400, "note")
    return out


def load_plan(path, items):
    """Read and validate a private plan against the candidate pack items."""
    try:
        raw = json.loads(Path(path).read_text(), object_pairs_hook=_unique)
    except (OSError, UnicodeError) as exc:
        raise PlanError("unreadable plan") from exc
    if not isinstance(raw, dict) or set(raw) != {
        "schema",
        "desktop",
        "machines",
        "routes",
        "items",
    }:
        raise PlanError("invalid plan fields")
    if type(raw["schema"]) is not int or raw["schema"] != SCHEMA:
        raise PlanError("unsupported schema")
    if not isinstance(raw["desktop"], str) or not CONTAINER.fullmatch(raw["desktop"]):
        raise PlanError("invalid desktop name")
    if not isinstance(raw["machines"], dict) or not raw["machines"]:
        raise PlanError("missing machines")
    machines = {}
    for name, body in raw["machines"].items():
        if not isinstance(name, str) or not MACHINE.fullmatch(name):
            raise PlanError("invalid machine name")
        if not isinstance(body, dict) or not set(body) <= {"ip", "user", "key", "port"}:
            raise PlanError("invalid machine fields")
        if not {"ip", "key"} <= set(body):
            raise PlanError("missing machine fields")
        try:
            ip = ipaddress.ip_address(body["ip"])
        except ValueError as exc:
            raise PlanError("invalid address") from exc
        if (
            ip.version != 4
            or not ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_unspecified
        ):
            raise PlanError("invalid address")
        user = body.get("user", "labworker")
        if not isinstance(user, str) or not USER.fullmatch(user):
            raise PlanError("invalid user")
        key = body["key"]
        if not isinstance(key, str) or not KEY.fullmatch(key) or ".." in key:
            raise PlanError("invalid key path")
        port = body.get("port", 22)
        if type(port) is not int or not 1 <= port <= 65535:
            raise PlanError("invalid port")
        machines[name] = {"ip": str(ip), "user": user, "key": key, "port": port}
    targets = {item["target"] for item in items}
    routes = raw["routes"]
    if not isinstance(routes, dict) or set(routes) != targets:
        raise PlanError("route coverage mismatch")
    for target, machine in routes.items():
        if not isinstance(target, str) or not ROUTE.fullmatch(target):
            raise PlanError("invalid route")
        if not isinstance(machine, str) or machine not in machines:
            raise PlanError("unknown route machine")
    ids = {item["id"] for item in items}
    if not isinstance(raw["items"], dict) or set(raw["items"]) != ids:
        raise PlanError("item coverage mismatch")
    plan_items = {}
    for key, body in raw["items"].items():
        if not ITEM.fullmatch(key):
            raise PlanError("invalid item id")
        if not isinstance(body, dict) or not set(body) <= {"setup", "checks"}:
            raise PlanError("invalid item fields")
        setup = body.get("setup", [])
        checks = body.get("checks")
        if not isinstance(setup, list) or len(setup) > 50:
            raise PlanError("invalid setup")
        if not isinstance(checks, list) or not 1 <= len(checks) <= 20:
            raise PlanError("invalid checks")
        plan_items[key] = {
            "setup": [_step(step, machines, False) for step in setup],
            "checks": [_step(step, machines, True) for step in checks],
        }
    return {
        "schema": SCHEMA,
        "desktop": raw["desktop"],
        "machines": machines,
        "routes": dict(routes),
        "items": plan_items,
    }


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
