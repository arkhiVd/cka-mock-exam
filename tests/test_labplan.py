import json

import pytest

from simulator.labplan import PlanError, load_plan


def plan_text(**overrides):
    value = {
        "schema": 1,
        "desktop": "practice-desktop-1",
        "machines": {
            "room1": {"ip": "10.42.0.11", "key": "room1/setup"},
            "room2": {"ip": "10.42.0.12", "user": "other", "key": "room2/setup", "port": 2202},
        },
        "routes": {"host1": "room1", "host2": "room2"},
        "items": {
            "X01": {
                "checks": [
                    {
                        "machine": "room1",
                        "label": "File present",
                        "script": "test -f /tmp/x",
                        "note_fail": "The file is missing.",
                        "note_unknown": "The guest could not be checked.",
                    }
                ]
            },
            "X02": {
                "setup": [{"machine": "room2", "script": "touch /tmp/y", "root": True}],
                "checks": [
                    {
                        "machine": "room2",
                        "label": "Ready",
                        "script": "true",
                        "note_fail": "x",
                        "note_unknown": "y",
                    }
                ],
            },
        },
    }
    value.update(overrides)
    return json.dumps(value)


def items():
    return [
        {"id": "X01", "target": "host1", "title": "one", "body": "body"},
        {"id": "X02", "target": "host2", "title": "two", "body": "body"},
    ]


def load(tmp_path, text, pack_items=None):
    path = tmp_path / "plan.json"
    path.write_text(text)
    return load_plan(path, pack_items or items())


def test_valid_plan(tmp_path):
    plan = load(tmp_path, plan_text())
    assert plan["desktop"] == "practice-desktop-1"
    assert plan["routes"] == {"host1": "room1", "host2": "room2"}
    assert plan["machines"]["room2"] == {
        "ip": "10.42.0.12",
        "user": "other",
        "key": "room2/setup",
        "port": 2202,
    }
    assert plan["items"]["X01"]["setup"] == []
    step = plan["items"]["X02"]["setup"][0]
    assert step == {"machine": "room2", "script": "touch /tmp/y", "root": True, "timeout": 30}
    check = plan["items"]["X01"]["checks"][0]
    assert check["label"] == "File present" and check["root"] is False


@pytest.mark.parametrize(
    "text",
    [
        plan_text(schema=2),
        plan_text(schema=True),
        plan_text(desktop="../bad"),
        plan_text(
            machines={"Room1": {"ip": "10.42.0.11", "key": "k"}},
            routes={"host1": "Room1", "host2": "Room1"},
        ),
        plan_text(machines={"room1": {"ip": "8.8.8.8", "key": "k"}}),
        plan_text(machines={"room1": {"ip": "127.0.0.1", "key": "k"}}),
        plan_text(machines={"room1": {"ip": "10.42.0.11", "key": "../k"}}),
        plan_text(machines={"room1": {"ip": "10.42.0.11", "key": "k", "extra": 1}}),
        plan_text(routes={"host1": "room1"}),
        plan_text(routes={"host1": "room1", "host 2": "room2"}),
        plan_text(routes={"host1": "room1", "host2": "missing"}),
        plan_text(items={}),
        plan_text(
            items={
                "X01": {"checks": []},
                "X02": {
                    "checks": [
                        {
                            "machine": "room1",
                            "label": "x",
                            "script": "true",
                            "note_fail": "a",
                            "note_unknown": "b",
                        }
                    ]
                },
            }
        ),
        plan_text(
            items={
                "X01": {
                    "checks": [
                        {
                            "machine": "room1",
                            "label": "x",
                            "script": "true",
                            "note_fail": "",
                            "note_unknown": "y",
                        }
                    ]
                },
                "X02": {
                    "checks": [
                        {
                            "machine": "room1",
                            "label": "x",
                            "script": "true",
                            "note_fail": "a",
                            "note_unknown": "b",
                        }
                    ]
                },
            }
        ),
        plan_text(
            items={
                "X01": {
                    "checks": [
                        {
                            "machine": "missing",
                            "label": "x",
                            "script": "true",
                            "note_fail": "a",
                            "note_unknown": "b",
                        }
                    ]
                },
                "X02": {
                    "checks": [
                        {
                            "machine": "room1",
                            "label": "x",
                            "script": "true",
                            "note_fail": "a",
                            "note_unknown": "b",
                        }
                    ]
                },
            }
        ),
        plan_text(
            items={
                "X01": {
                    "checks": [
                        {
                            "machine": "room1",
                            "label": "x",
                            "script": "true",
                            "note_fail": "a",
                            "note_unknown": "b",
                            "timeout": 121,
                        }
                    ]
                },
                "X02": {
                    "checks": [
                        {
                            "machine": "room1",
                            "label": "x",
                            "script": "true",
                            "note_fail": "a",
                            "note_unknown": "b",
                        }
                    ]
                },
            }
        ),
        plan_text(
            items={
                "X01": {
                    "checks": [
                        {
                            "machine": "room1",
                            "label": "x",
                            "script": "true",
                            "note_fail": "a",
                            "note_unknown": "b",
                            "root": "yes",
                        }
                    ]
                },
                "X02": {
                    "checks": [
                        {
                            "machine": "room1",
                            "label": "x",
                            "script": "true",
                            "note_fail": "a",
                            "note_unknown": "b",
                        }
                    ]
                },
            }
        ),
    ],
)
def test_rejects_invalid_plans(tmp_path, text):
    with pytest.raises(PlanError):
        load(tmp_path, text)


def test_rejects_duplicate_keys(tmp_path):
    text = plan_text().replace('"schema": 1', '"schema": 1, "schema": 1')
    with pytest.raises(PlanError):
        load(tmp_path, text)
