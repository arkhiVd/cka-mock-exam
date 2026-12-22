import asyncio
import json
import subprocess

import pytest

from simulator.hostdriver import (
    DockerDesktop,
    HostDriver,
    RunnerUnavailable,
    SetupError,
    SSHRunner,
)
from simulator.labplan import fingerprint


def plan():
    return {
        "schema": 1,
        "desktop": "desk",
        "machines": {
            "room1": {"ip": "10.42.0.11", "user": "labworker", "key": "room1/setup", "port": 22},
            "room2": {"ip": "10.42.0.12", "user": "labworker", "key": "room2/setup", "port": 22},
        },
        "items": {
            "X01": {
                "setup": [{"machine": "room1", "script": "s1", "root": True, "timeout": 30}],
                "checks": [
                    {
                        "machine": "room1",
                        "label": "One",
                        "script": "c1",
                        "root": False,
                        "timeout": 30,
                        "note_fail": "bad one",
                        "note_unknown": "unknown one",
                    },
                    {
                        "machine": "room2",
                        "label": "Two",
                        "script": "c2",
                        "root": True,
                        "timeout": 30,
                        "note_fail": "bad two",
                        "note_unknown": "unknown two",
                    },
                ],
            },
            "X02": {
                "setup": [{"machine": "room2", "script": "s2", "root": False, "timeout": 30}],
                "checks": [
                    {
                        "machine": "room1",
                        "label": "Three",
                        "script": "c3",
                        "root": False,
                        "timeout": 30,
                        "note_fail": "bad three",
                        "note_unknown": "unknown three",
                    }
                ],
            },
        },
    }


def pack():
    return {
        "name": "test",
        "items": [
            {"id": "X01", "target": "room1", "title": "one", "body": "body"},
            {"id": "X02", "target": "room2", "title": "two", "body": "body"},
        ],
    }


class FakeRunner:
    def __init__(self, replies=None, unreachable=()):
        self.replies = replies or {}
        self.unreachable = set(unreachable)
        self.calls = []

    def reachable(self, machine):
        return machine not in self.unreachable

    def run(self, machine, script, root=False, timeout=30):
        self.calls.append((machine, script, root, timeout))
        reply = self.replies.get(script, (0, b"", ""))
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakeDesktop:
    name = "desk"

    def __init__(self, fail_pause=False):
        self.calls = []
        self.fail_pause = fail_pause

    def pause(self):
        self.calls.append("pause")
        if self.fail_pause:
            raise RuntimeError("no pause")

    def unpause(self):
        self.calls.append("unpause")

    def copy(self, text):
        self.calls.append(("copy", text))

    def close(self):
        self.calls.append("close")


def test_prepare_runs_setup_in_order(tmp_path):
    runner = FakeRunner()
    driver = HostDriver(tmp_path / "run", pack(), plan(), runner, FakeDesktop())
    driver.prepare()
    assert [call[1] for call in runner.calls] == ["s1", "s2"]
    assert runner.calls[0] == ("room1", "s1", True, 30)
    prepared = json.loads((tmp_path / "run" / "prepared.json").read_text())
    assert prepared["plan"] == fingerprint(plan())
    assert prepared["pack"] == fingerprint(pack())
    assert prepared["desktop"] == "desk"
    HostDriver.from_prepared(tmp_path / "run", pack(), plan(), runner, FakeDesktop())


@pytest.mark.parametrize(
    ("runner", "message"),
    [
        (FakeRunner(unreachable={"room2"}), "machine unavailable"),
        (
            FakeRunner({"later": (17, b"private stdout", "private stderr")}),
            "setup failed at item 2, step 2 (exit status 17)",
        ),
        (
            FakeRunner({"later": RunnerUnavailable("private runner detail")}),
            "setup unavailable at item 2, step 2",
        ),
    ],
)
def test_prepare_fails_on_unreachable_or_setup(tmp_path, runner, message):
    setup_plan = plan()
    steps = setup_plan["items"]["X02"]["setup"]
    steps.append({**steps[0], "script": "later"})
    driver = HostDriver(tmp_path / "run", pack(), setup_plan, runner, FakeDesktop())
    with pytest.raises(SetupError) as error:
        driver.prepare()
    assert str(error.value) == message
    assert error.value.__cause__ is None
    assert not (tmp_path / "run" / "prepared.json").exists()


def test_from_prepared_rejects_mismatch(tmp_path):
    runner = FakeRunner()
    driver = HostDriver(tmp_path / "run", pack(), plan(), runner, FakeDesktop())
    with pytest.raises(ValueError):
        HostDriver.from_prepared(tmp_path / "run", pack(), plan(), runner, FakeDesktop())
    driver.prepare()
    other = plan()
    other["items"]["X01"]["checks"][0]["label"] = "Changed"
    with pytest.raises(ValueError):
        HostDriver.from_prepared(tmp_path / "run", pack(), other, runner, FakeDesktop())
    other_pack = pack()
    other_pack["items"][0]["body"] = "other"
    with pytest.raises(ValueError):
        HostDriver.from_prepared(tmp_path / "run", other_pack, plan(), runner, FakeDesktop())


def test_collect_maps_status_and_never_leaks_output(tmp_path):
    runner = FakeRunner(
        {
            "c1": (0, b"secret output", ""),
            "c2": (1, b"", "stderr"),
            "c3": (2, b"weird", ""),
        }
    )
    desktop = FakeDesktop()
    driver = HostDriver(tmp_path / "run", pack(), plan(), runner, desktop, tmp_path / "logs")
    rows = asyncio.run(driver.collect(True))
    assert desktop.calls == ["pause", "unpause"]
    assert rows["X01"][0] == {"label": "One", "status": "pass", "note": ""}
    assert rows["X01"][1] == {"label": "Two", "status": "fail", "note": "bad two"}
    assert rows["X02"][0] == {"label": "Three", "status": "unknown", "note": "unknown three"}
    assert "secret" not in json.dumps(rows)
    assert (tmp_path / "logs" / "X01-0.log").exists()


def test_collect_unknown_on_unavailable(tmp_path):
    runner = FakeRunner({"c2": RunnerUnavailable()})
    desktop = FakeDesktop()
    driver = HostDriver(tmp_path / "run", pack(), plan(), runner, desktop)
    rows = asyncio.run(driver.collect(True))
    assert rows["X01"][1] == {"label": "Two", "status": "unknown", "note": "unknown two"}
    assert desktop.calls == ["pause", "unpause"]


def test_collect_refuses_without_freeze(tmp_path):
    runner = FakeRunner()
    desktop = FakeDesktop(fail_pause=True)
    driver = HostDriver(tmp_path / "run", pack(), plan(), runner, desktop)
    with pytest.raises(RuntimeError):
        asyncio.run(driver.collect(True))
    assert runner.calls == []


def test_collect_unpauses_when_a_check_raises(tmp_path):
    runner = FakeRunner({"c1": RuntimeError("unexpected")})
    desktop = FakeDesktop()
    driver = HostDriver(tmp_path / "run", pack(), plan(), runner, desktop)
    with pytest.raises(RuntimeError):
        asyncio.run(driver.collect(True))
    assert desktop.calls == ["pause", "unpause"]


def test_copy_and_close(tmp_path):
    desktop = FakeDesktop()
    driver = HostDriver(tmp_path / "run", pack(), plan(), FakeRunner(), desktop)
    asyncio.run(driver.copy("text"))
    asyncio.run(driver.close())
    assert desktop.calls == [("copy", "text"), "close"]


def test_ssh_runner_sentinel_and_transport(tmp_path, monkeypatch):
    (tmp_path / "room1").mkdir()
    (tmp_path / "room1" / "setup").write_text("key")
    runner = SSHRunner(tmp_path, plan()["machines"])
    seen = {}

    def fake(args, **kwargs):
        seen["args"] = args
        seen["input"] = kwargs["input"]
        return subprocess.CompletedProcess(args, 0, b"hello\n__LAB_RC__1\n", b"note")

    monkeypatch.setattr(subprocess, "run", fake)
    assert runner.run("room1", "echo hi", root=True) == (1, b"hello", "note")
    assert "sudo -n bash -s" in seen["args"][-1]
    assert seen["input"] == b"echo hi"

    def failed(args, **kwargs):
        return subprocess.CompletedProcess(args, 255, b"", b"denied")

    monkeypatch.setattr(subprocess, "run", failed)
    with pytest.raises(RunnerUnavailable):
        runner.run("room1", "true")

    def no_marker(args, **kwargs):
        return subprocess.CompletedProcess(args, 0, b"hello", b"")

    monkeypatch.setattr(subprocess, "run", no_marker)
    with pytest.raises(RunnerUnavailable):
        runner.run("room1", "true")

    def timeout(args, **kwargs):
        raise subprocess.TimeoutExpired(args, 1)

    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(RunnerUnavailable):
        runner.run("room1", "true")


def test_docker_desktop_wraps_local_commands(monkeypatch):
    calls = []

    def fake(args, **kwargs):
        calls.append((args, kwargs.get("input")))
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(subprocess, "run", fake)
    desktop = DockerDesktop("desk")
    desktop.pause()
    desktop.unpause()
    desktop.copy("copy text")
    desktop.close()
    assert calls[0][0][:2] == ["docker", "pause"]
    assert calls[2][0][3:6] == ["desk", "xclip", "-selection"]
    assert calls[2][1] == b"copy text"
    assert calls[3][0][:3] == ["docker", "stop", "-t"]


def test_collection_budget_preserves_completed_checks(tmp_path):
    import time

    class SlowRunner(FakeRunner):
        def run(self, machine, script, root=False, timeout=30):
            if script == "c3":
                assert 0 < timeout <= 0.10
                time.sleep(timeout)
                raise RunnerUnavailable()
            return super().run(machine, script, root, timeout)

    desktop = FakeDesktop()
    driver = HostDriver(tmp_path / "run", pack(), plan(), SlowRunner(), desktop)
    rows = asyncio.run(driver.collect(True, check_budget=0.10))
    assert [row["status"] for row in rows["X01"]] == ["pass", "pass"]
    assert [row["status"] for row in rows["X02"]] == ["unknown"]
    assert desktop.calls == ["pause", "unpause"]
