"""Check the public pack's launch contract without exposing prompts or checks."""

from pathlib import Path

from lab.authoring_check import inspect
from simulator.engine import load_pack
from simulator.labplan import load_plan


def test_bundled_pack_matches_the_deployment_contract():
    bundle = Path(__file__).resolve().parents[1] / "packs" / "mock-01"
    pack = load_pack(bundle / "candidate.json")
    plan = load_plan(bundle / "environment.json", pack["items"])

    assert len(pack["items"]) == 17
    assert len(plan["routes"]) == 5
    assert len(plan["machines"]) == 5
    report = inspect(pack, plan)
    assert report["setup_steps"] == 69
    assert report["checks"] == 52
    assert report["items_without_setup"] == 0
    assert not report["bash_failures"]
    assert not report["early_exit_items"]
    assert not report["mutating_check_items"]
