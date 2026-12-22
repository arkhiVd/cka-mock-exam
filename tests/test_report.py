import json

from test_engine import pack, results

from simulator.engine import Exam
from simulator.report import coach, prune


def test_review_export(tmp_path):
    e = Exam(tmp_path, pack(), 7200, True)
    e.action("start", {}, 100)
    e.action("visit", {"id": "Y"}, 105)
    e.action("visit", {"id": "X"}, 110)
    e.action("submit", {}, 115)
    e.graded(results(), 120)
    s = e.report()
    r = coach(s)
    assert r["rows"][0]["return"] == 5 and r["rows"][0]["visits"] == 2
    assert r["rows"][1]["remaining"] == 1
    assert "checks" not in json.dumps(r)
    assert not prune(tmp_path, 115 + 604799)
    assert prune(tmp_path, 115 + 604800)
    assert (tmp_path / "summary.json").exists()
    assert not (tmp_path / "state.json").exists()
