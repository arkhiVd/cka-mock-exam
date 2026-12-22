"""Coordinator driver for a real, isolated lab on an owned host.

The coordinator runs on the lab host. It reaches guests over SSH with setup
keys held on that host. The browser only receives labels and statuses.
"""

from __future__ import annotations

import asyncio
import json
import re
import shlex
import shutil
import subprocess
import time
from pathlib import Path

from simulator.engine import save
from simulator.labplan import fingerprint
from simulator.observations import CATEGORY, ROW, parse_observations

SENTINEL = re.compile(rb"\n__LAB_RC__(\d+)\n$")
OBSERVER_READER = Path(__file__).resolve().parents[1] / "lab" / "read_command_observer.py"


class RunnerUnavailable(RuntimeError):
    pass


class SetupError(RuntimeError):
    pass


class SSHRunner:
    """Run root or user shell snippets on private guests over SSH."""

    def __init__(self, root, machines):
        self.root = Path(root)
        self.machines = machines

    def run(self, machine, script, root=False, timeout=30):
        info = self.machines[machine]
        key = self.root / info["key"]
        hosts = key.with_name("known_hosts")
        if not key.is_file() or key.is_symlink():
            raise RunnerUnavailable("missing key")
        remote = ["sudo", "-n", "bash", "-s"] if root else ["bash", "-s"]
        command = (
            " ".join(shlex.quote(part) for part in remote)
            + "; rc=$?; printf '\\n__LAB_RC__%s\\n' \"$rc\""
        )
        args = [
            "ssh",
            "-T",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=5",
            "-o",
            "ServerAliveInterval=5",
            "-o",
            "ServerAliveCountMax=2",
            "-o",
            "StrictHostKeyChecking=accept-new",
            "-o",
            "HashKnownHosts=no",
            "-o",
            "UserKnownHostsFile=" + str(hosts),
            "-i",
            str(key),
            "-p",
            str(info["port"]),
            info["user"] + "@" + info["ip"],
            command,
        ]
        try:
            done = subprocess.run(
                args,
                input=script.encode(),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RunnerUnavailable("ssh failed") from exc
        if done.returncode != 0:
            raise RunnerUnavailable("ssh transport")
        match = SENTINEL.search(done.stdout)
        if not match:
            raise RunnerUnavailable("no exit marker")
        stdout = done.stdout[: match.start()]
        return int(match.group(1)), stdout, done.stderr.decode(errors="replace")

    def reachable(self, machine):
        try:
            code, _, _ = self.run(machine, "true", timeout=10)
        except RunnerUnavailable:
            return False
        return code == 0


class DockerDesktop:
    """The candidate workstation container on the lab host."""

    def __init__(self, name):
        self.name = name

    def _run(self, *args, data=None, timeout=15):
        try:
            done = subprocess.run(
                ["docker", *args],
                input=data,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError("desktop command failed") from exc
        if done.returncode != 0:
            raise RuntimeError("desktop command failed")

    def pause(self):
        self._run("pause", self.name)

    def unpause(self):
        self._run("unpause", self.name)

    def copy(self, text):
        # Text only through stdin. xclip detaches after reading.
        self._run(
            "exec",
            "-i",
            self.name,
            "xclip",
            "-selection",
            "clipboard",
            "-in",
            data=text.encode(),
            timeout=4,
        )

    def close(self):
        self._run("stop", "-t", "5", self.name, timeout=15)

    def read_observer(self, source):
        return subprocess.check_output(
            ["docker", "exec", "-i", self.name, "python3", "-", "candidate"],
            input=source.encode(),
            stderr=subprocess.DEVNULL,
            timeout=8,
        )


class HostDriver:
    """Lab plan lifecycle and evidence collection for one disposable attempt."""

    def __init__(self, folder, pack, plan, runner, desktop, debug_dir=None):
        self.folder = Path(folder)
        self.pack = pack
        self.plan = plan
        self.runner = runner
        self.desktop = desktop
        self.debug_dir = Path(debug_dir) if debug_dir else None
        self.base = None

    def manifest(self):
        return {
            "schema": 1,
            "plan": fingerprint(self.plan),
            "pack": fingerprint(self.pack),
            "desktop": self.plan["desktop"],
        }

    def prepare(self):
        """Run every setup snippet in pack order. Called before the timer starts."""
        started = time.time()
        for machine in self.plan["machines"]:
            if not self.runner.reachable(machine):
                raise SetupError("machine unavailable")
        for item_index, item in enumerate(self.pack["items"], start=1):
            steps = self.plan["items"][item["id"]]["setup"]
            for step_index, step in enumerate(steps, start=1):
                try:
                    code, _, _ = self.runner.run(
                        step["machine"],
                        step["script"],
                        root=step["root"],
                        timeout=step["timeout"],
                    )
                except RunnerUnavailable:
                    raise SetupError(
                        f"setup unavailable at item {item_index}, step {step_index}"
                    ) from None
                if code != 0:
                    raise SetupError(
                        f"setup failed at item {item_index}, step {step_index} (exit status {code})"
                    )
        save(
            self.folder / "prepared.json",
            {**self.manifest(), "prepared_at": started, "seconds": round(time.time() - started, 3)},
        )

    @classmethod
    def from_prepared(cls, folder, pack, plan, runner, desktop, debug_dir=None):
        try:
            prepared = json.loads((Path(folder) / "prepared.json").read_text())
        except (OSError, ValueError):
            raise ValueError("Lab was not prepared") from None
        expected = cls(folder, pack, plan, runner, desktop).manifest()
        if not isinstance(prepared, dict) or any(
            prepared.get(key) != value for key, value in expected.items()
        ):
            raise ValueError("Lab preparation does not match this attempt")
        return cls(folder, pack, plan, runner, desktop, debug_dir)

    def _record(self, name, stdout, stderr):
        if not self.debug_dir:
            return
        self.debug_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = self.debug_dir / name
        if path.is_symlink():
            return
        path.write_bytes(stdout + b"\n" + stderr.encode())
        path.chmod(0o600)

    def _check(self, item_id, index, check, deadline):
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RunnerUnavailable("check budget exhausted")
            code, stdout, stderr = self.runner.run(
                check["machine"],
                check["script"],
                root=check["root"],
                timeout=min(check["timeout"], remaining),
            )
        except RunnerUnavailable:
            return {"label": check["label"], "status": "unknown", "note": check["note_unknown"]}
        self._record(item_id + "-" + str(index) + ".log", stdout, stderr)
        status = {0: "pass", 1: "fail"}.get(code, "unknown")
        note = {"pass": "", "fail": check["note_fail"], "unknown": check["note_unknown"]}[status]
        return {"label": check["label"], "status": status, "note": note}

    def unverified(self):
        return {
            item["id"]: [
                {"label": check["label"], "status": "unknown", "note": check["note_unknown"]}
                for check in self.plan["items"][item["id"]]["checks"]
            ]
            for item in self.pack["items"]
        }

    async def collect(self, frozen, *, check_budget=95):
        rows = self.unverified()
        if frozen:
            # A failure here raises so the coordinator records unknown evidence
            # instead of scoring while the workstation is still usable.
            await asyncio.to_thread(self.desktop.pause)
        try:
            jobs = []
            for item in self.pack["items"]:
                key = item["id"]
                checks = self.plan["items"][key]["checks"]
                jobs.extend((key, index, check) for index, check in enumerate(checks))
            limit = asyncio.Semaphore(4)
            deadline = time.monotonic() + check_budget

            async def check_one(key, index, check):
                async with limit:
                    rows[key][index] = await asyncio.to_thread(
                        self._check, key, index, check, deadline
                    )

            await asyncio.gather(*(check_one(key, index, check) for key, index, check in jobs))
        finally:
            if frozen:
                await asyncio.to_thread(self.desktop.unpause)
        return rows

    async def copy(self, text):
        await asyncio.to_thread(self.desktop.copy, text)

    async def collect_commands(self, start, end):
        source = (
            f"import re\nROW = re.compile({ROW.pattern!r})\n"
            f"CATEGORY = re.compile({CATEGORY.pattern!r})\n" + OBSERVER_READER.read_text()
        )
        machines = tuple(sorted(self.plan["machines"]))

        async def read(position, machine):
            try:
                if machine is None:
                    raw = await asyncio.to_thread(self.desktop.read_observer, source)
                else:
                    account = self.plan["machines"][machine]["user"]
                    script = (
                        "python3 - "
                        + shlex.join(dict.fromkeys((account, "root")))
                        + " <<'PRACTICE_OBSERVER_READ'\n"
                        + source
                        + "\nPRACTICE_OBSERVER_READ"
                    )
                    status, raw, _ = await asyncio.to_thread(
                        self.runner.run, machine, script, root=True, timeout=8
                    )
                    if status != 0:
                        raise RunnerUnavailable()
                return (
                    parse_observations(raw.decode(errors="replace"), position, start, end),
                    b"\n!observer\n" in raw,
                )
            except (AttributeError, OSError, subprocess.SubprocessError, RunnerUnavailable):
                return [], False

        results = await asyncio.gather(
            read("W00", None),
            *(read(f"W{i:02d}", machine) for i, machine in enumerate(machines, 1)),
        )
        return {
            "rows": [row for rows, _ in results for row in rows],
            "sources_read": sum(ok for _, ok in results),
            "sources_expected": len(results),
        }

    def empty_commands(self):
        return {"rows": [], "sources_read": 0, "sources_expected": len(self.plan["machines"]) + 1}

    async def close(self):
        await asyncio.to_thread(self.desktop.close)


def require_tools():
    for tool in ("ssh", "docker"):
        if not shutil.which(tool):
            raise RuntimeError("Missing lab tool")
