import json

import pytest

from simulator.engine import Conflict, Exam, load_pack, save, score, summarize


def pack():
    return {
        "name": "demo",
        "items": [
            {
                "id": i,
                "title": i,
                "body": "training",
                "target": "east",
                "hidden": "private",
            }
            for i in ["X", "Y"]
        ],
    }


def results(status="pass"):
    return {
        "X": [{"label": "a", "status": status, "note": "", "leak": "bad"}],
        "Y": [{"label": "b", "status": "pass"}, {"label": "c", "status": "fail"}],
    }


def test_privacy_clock_and_deadline(tmp_path):
    path = tmp_path / "a.json"
    save(path, pack())
    exam = Exam(tmp_path / "s", load_pack(path), 7200, False)
    assert exam.public(40)["items"] == []
    exam.action("start", {}, 100)
    with pytest.raises(Conflict):
        exam.action("start", {}, 120)
    exam.action("flag", {"id": "X"}, 124)
    exam.action("visit", {"id": "Y"}, 130)
    exam = Exam(tmp_path / "s", load_pack(path), 7200, False)
    view = exam.public(131)
    assert view["flags"] == ["X"] and view["current"] == "Y" and "private" not in json.dumps(view)
    assert exam.public(131.5)["seconds"] == 7169
    assert exam.public(7299)["phase"] == "running"
    assert exam.public(7300)["phase"] == "grading"
    assert not exam.public(7300)["items"]
    with pytest.raises(Conflict):
        exam.action("flag", {"id": "X"}, 7301)
    exam.graded(results("unknown"), 7320)
    assert exam.public(7321)["seconds"] == 21599
    assert exam.public(7321)["final"]["percent"] is None
    exam.graded(results(), 7330)
    assert exam.public(7330)["final"]["unknown"] == 1
    assert exam.public(7330)["live"]["unknown"] == 0
    assert "leak" not in json.dumps(exam.public(7330))
    assert exam.public(7320 + 21600)["phase"] == "expired"
    assert not exam.public(7320 + 21600)["items"]
    with pytest.raises(Conflict):
        exam.graded(results(), 7320 + 21601)


def test_early_submit_and_recover(tmp_path):
    e = Exam(tmp_path, pack(), 7200, True)
    e.action("start", {}, 100)
    e.action("submit", {}, 140)
    with pytest.raises(Conflict):
        e.action("submit", {}, 140)
    e = Exam(tmp_path, pack(), 7200, True)
    assert e.public(150)["phase"] == "grading"
    e.graded(results(), 150)
    assert e.public(160)["final"]["percent"] == 75
    assert e.public(160)["final"]["passed"] == 2
    assert e.public(160)["final"]["complete"] == 1
    assert e.public(160)["final"]["total"] == 3
    assert e.report()["elapsed"] == 40
    with pytest.raises(ValueError):
        Exam(tmp_path, {"name": "B", "items": pack()["items"]}, 7200, True)


def test_missing_data():
    r = score(pack()["items"], {"Y": []})
    assert r["unknown"] == 2 and r["percent"] is None and r["complete"] == 0


def test_overlap():
    visits = [
        (0, "X", True),
        (240, "Y", True),
        (420, "Y", False),
        (480, "X", True),
        (480, "X", True),
    ]
    t = summarize(visits, 600)
    assert t["elapsed"] == 600
    assert t["items"]["X"] == {"visits": 2, "first": 240, "return": 120}
    assert t["items"]["Y"]["first"] == 180
    assert t["disconnected"] == 60
    assert t["background"] == 0
