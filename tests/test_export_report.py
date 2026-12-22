import json
import stat
import subprocess

import pytest

from lab import export_report

RUN_ID = "abcd1234"


@pytest.fixture
def run(tmp_path):
    directory = tmp_path / ".private" / "infra" / RUN_ID
    directory.mkdir(parents=True)
    (directory / "operator").touch()
    (directory / "known_hosts").touch()
    state = {"outputs": {"host_public_ip": {"value": "192.0.2.10"}}}
    (directory / "terraform.tfstate").write_text(json.dumps(state))
    return tmp_path


@pytest.fixture
def ssh(monkeypatch):
    summary = {
        "submitted": 100,
        "items": {},
        "background": 2,
        "disconnected": 3,
        "first_pass_remaining": None,
        "unvisited": [],
        "elapsed": 7,
        "unused": "synthetic excluded detail",
    }
    calls = []

    def fetch(command, **kwargs):
        calls.append(command)
        assert kwargs["stderr"] == subprocess.DEVNULL
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps(summary).encode())

    monkeypatch.setattr(export_report.subprocess, "run", fetch)
    return calls


def test_export_is_private_and_compact(run, ssh):
    export_report.export_report(run, RUN_ID)
    report = run / ".private" / "reports" / (RUN_ID + ".json")
    assert stat.S_IMODE(report.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(report.stat().st_mode) == 0o600
    assert json.loads(report.read_text())["elapsed"] == 7
    assert "unused" not in json.loads(report.read_text())
    (command,) = ssh
    assert command[-2] == "labadmin@192.0.2.10"
    assert command[-1].endswith("cat " + export_report.REMOTE_SUMMARY)
    assert "StrictHostKeyChecking=yes" in command


def test_traversal_rejected_before_ssh(run, ssh):
    with pytest.raises(ValueError, match="Invalid run ID"):
        export_report.export_report(run, "../other")
    assert not ssh


def test_symlinked_config_rejected_before_ssh(run, ssh):
    key = run / ".private" / "infra" / RUN_ID / "operator"
    key.unlink()
    outside = run / "outside-key"
    outside.touch()
    key.symlink_to(outside)
    with pytest.raises(ValueError, match="Missing private operator configuration"):
        export_report.export_report(run, RUN_ID)
    assert not ssh


def test_symlinked_report_directory_cannot_escape(run, ssh):
    outside = run / "outside"
    outside.mkdir(mode=0o700)
    (run / ".private" / "reports").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="Report directory"):
        export_report.export_report(run, RUN_ID)
    assert not list(outside.iterdir())


def test_missing_remote_summary_leaves_prior_report(run, ssh, monkeypatch):
    export_report.export_report(run, RUN_ID)
    report = run / ".private" / "reports" / (RUN_ID + ".json")
    prior = report.read_bytes()

    def fail(command, **kwargs):
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(export_report.subprocess, "run", fail)
    with pytest.raises(subprocess.CalledProcessError):
        export_report.export_report(run, RUN_ID)
    assert report.read_bytes() == prior


def test_activity_is_separate_and_expires(run, ssh, monkeypatch):
    monkeypatch.setattr(export_report.time, "time", lambda: 1000)
    summary = {
        "submitted": 999,
        "items": {
            "X01": {
                "visits": 1,
                "first": 7,
                "return": 0,
                "final": {"passed": 1, "total": 2, "unknown": 1},
                "live": {"passed": 1, "total": 2, "unknown": 1},
            }
        },
        "final": {"passed": 1, "total": 2, "unknown": 1, "complete": 0, "percent": None},
        "live": {"passed": 1, "total": 2, "unknown": 1, "complete": 0, "percent": None},
        "activity": [[0, "X01", True], [7, "X01", False]],
        "commands": {
            "sources_read": 1,
            "sources_expected": 2,
            "rows": [
                {
                    "seconds": 2,
                    "duration_ms": 20,
                    "exit": 1,
                    "category": "kubectl/get",
                    "machine": "W01",
                    "open_item": "X01",
                    "unsafe_extra": "not retained",
                },
            ],
        },
        "flags": [],
        "background": 0,
        "disconnected": 3,
        "first_pass_remaining": 600,
        "unvisited": [],
        "elapsed": 10,
        "started": 989,
        "deadline": 7190,
    }

    def fetch(command, **kwargs):
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps(summary).encode())

    monkeypatch.setattr(export_report.subprocess, "run", fetch)
    export_report.export_report(run, RUN_ID)
    reports = run / ".private" / "reports"
    report = reports / (RUN_ID + ".json")
    detail = reports / (RUN_ID + ".activity.json")
    data = json.loads(report.read_text())
    assert data["rows"][0]["unknown"] == 1
    assert data["scores"]["final"]["percent"] is None
    assert "activity" not in data
    activity = json.loads(detail.read_text())
    assert activity["events"][1]["state"] == "poll_gap"
    assert activity["commands"]["rows"][0]["category"] == "kubectl/get"
    assert "unsafe_extra" not in activity["commands"]["rows"][0]
    assert "commands" not in data
    expiry = 999 + export_report.ACTIVITY_TTL
    export_report.prune_activity(run, expiry - 1)
    assert detail.exists()
    export_report.prune_activity(run, expiry)
    assert not detail.exists()
    assert report.exists()
