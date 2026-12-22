"""Host-side deployment for a prepared real lab. Run on the owned disposable host.

Copies are already under the app and practice directories. This script builds
the desktop image, starts guests, checks the desktop to guest path, prepares
private state and starts the coordinator. It does not expose the pack.
"""

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from simulator.hostdriver import HostDriver, SetupError, SSHRunner  # noqa: E402
from simulator.labplan import fingerprint, load_plan  # noqa: E402


def run(args, *, input_data=None, timeout=300, check=True):
    done = subprocess.run(
        args,
        input=input_data,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
    )
    if check and done.returncode != 0:
        raise RuntimeError("command failed: " + args[0])
    return done


def build_desktop(app, practice):
    ctx = practice / "desktop-context"
    ctx.mkdir(mode=0o700, exist_ok=True)
    for name in ("Dockerfile", "desktop.sh", "target.sh", "command-observer.sh"):
        shutil.copy(app / "lab" / name, ctx / name)
    for name in ("firefox-policies.json", "helpers.rc", "LICENSE"):
        source = app / "ckx" / name
        if not source.is_file():
            raise RuntimeError("missing desktop input")
        shutil.copy(source, ctx / name)
    run(
        ["docker", "build", "--target", "desktop", "-t", "local/practice-desktop:dev", str(ctx)],
        timeout=900,
    )


def ensure_guests(app, practice, plan):
    for name, machine in plan["machines"].items():
        if not name.startswith("room") or not name[4:].isdigit():
            raise RuntimeError("machine name must be roomN")
        slot = int(name[4:])
        if not 1 <= slot <= 9 or machine["ip"] != "10.42.0.1" + str(slot) or machine["port"] != 22:
            raise RuntimeError("machine does not match bridge address plan")
        pidfile = practice / name / "qemu.pid"
        alive = False
        if pidfile.is_file():
            try:
                os.kill(int(pidfile.read_text().strip()), 0)
                alive = True
            except (ValueError, OSError):
                alive = False
        if not alive:
            run(["bash", str(app / "lab" / "guest.sh"), str(slot), "bridge"], timeout=600)


def guest_keys(practice, machines):
    known = practice / "known_hosts"
    out = {}
    if not known.is_file():
        raise RuntimeError("missing guest host keys")
    for line in known.read_text().splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[1] == "ssh-ed25519":
            out[parts[0]] = parts[2]
    result = {}
    for name, machine in machines.items():
        key = out.get(machine["ip"])
        if not key:
            raise RuntimeError("missing guest key")
        result[name] = key
    return result


def write_desktop_inputs(practice, run_dir, plan, keys):
    lines = []
    hosts = []
    seen = set()
    for target, machine in sorted(plan["routes"].items()):
        info = plan["machines"][machine]
        lines += [
            "Host " + target,
            "  HostName " + info["ip"],
            "  User " + info["user"],
            "  HostKeyAlias " + target,
            "  IdentityFile ~/.ssh/id_ed25519",
            "  IdentitiesOnly yes",
            "  StrictHostKeyChecking yes",
            "  UserKnownHostsFile ~/.ssh/known_hosts",
            "",
        ]
        if (target, machine) not in seen:
            hosts.append(target + " ssh-ed25519 " + keys[machine])
            seen.add((target, machine))
    (run_dir / "ssh_config").write_text("\n".join(lines))
    (run_dir / "hosts").write_text("\n".join(hosts) + "\n")


def desktop_container(run_dir, practice, plan, plan_hash):
    name = plan["desktop"]
    exists = run(["docker", "inspect", name], check=False).returncode == 0
    if exists:
        labels = (
            run(["docker", "inspect", "--format", '{{index .Config.Labels "practice.plan"}}', name])
            .stdout.decode()
            .strip()
        )
        if labels != plan_hash:
            raise RuntimeError("desktop name belongs to another plan")
        run(["docker", "rm", "-f", name])
    run(
        [
            "docker",
            "create",
            "--name",
            name,
            "--hostname",
            "workstation",
            "--network",
            "host",
            "--pids-limit",
            "400",
            "--cpus",
            "2",
            "--memory",
            "1200m",
            "--shm-size",
            "192m",
            "--label",
            "practice.plan=" + plan_hash,
            "--security-opt",
            "no-new-privileges",
            "--cap-drop",
            "ALL",
            "local/practice-desktop:dev",
        ]
    )
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode="w") as tar:
        for source, dest in [
            (practice / "access", "access"),
            (run_dir / "hosts", "hosts"),
            (run_dir / "ssh_config", "ssh_config"),
        ]:
            data = source.read_bytes()
            info = tarfile.TarInfo(dest)
            info.uid = info.gid = 1000
            info.mode = 0o400
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    run(["docker", "cp", "-a", "-", name + ":/"], input_data=payload.getvalue())
    run(["docker", "start", name])


def wait_desktop(name, plan, timeout=120):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if run(["docker", "exec", name, "xdpyinfo"], check=False).returncode == 0:
            break
        time.sleep(1)
    else:
        raise RuntimeError("desktop did not start")
    for target in plan["routes"]:
        done = run(
            [
                "docker",
                "exec",
                name,
                "ssh",
                "-oBatchMode=yes",
                "-oStrictHostKeyChecking=yes",
                target,
                "hostname",
            ],
            check=False,
            timeout=30,
        )
        # Guest hostnames are private lab data and need not match the machine
        # key used by the plan. A successful login proves the route.
        if done.returncode != 0 or not done.stdout.strip():
            raise RuntimeError("desktop route failed")


def start_server(app, practice, run_dir, pack, lab, port=8765, duration=7200, start_by=None):
    log = run_dir / "server.log"
    with open(log, "ab") as handle:
        proc = subprocess.Popen(
            [
                str(app / "venv" / "bin" / "python"),
                "-m",
                "simulator.server",
                "--pack",
                str(pack),
                "--lab",
                str(lab),
                "--folder",
                str(run_dir),
                "--keys",
                str(practice),
                "--port",
                str(port),
                "--duration",
                str(duration),
                *(["--start-by", str(start_by)] if start_by is not None else []),
            ],
            cwd=app,
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            env={**os.environ, "PYTHONPATH": str(app)},
        )
    (run_dir / "server.pid").write_text(str(proc.pid))
    deadline = time.time() + 20
    while time.time() < deadline:
        done = run(
            [
                "curl",
                "-fsS",
                "-H",
                "Host: 127.0.0.1:" + str(port),
                "http://127.0.0.1:" + str(port) + "/api/state",
            ],
            check=False,
            timeout=5,
        )
        if done.returncode == 0:
            if json.loads(done.stdout).get("phase") != "ready":
                raise RuntimeError("unexpected initial phase")
            return
        if proc.poll() is not None:
            raise RuntimeError("coordinator exited")
        time.sleep(1)
    raise RuntimeError("coordinator did not start")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", required=True)
    parser.add_argument("--practice", required=True)
    parser.add_argument("--pack", required=True)
    parser.add_argument("--lab", required=True)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--duration", type=int, default=7200, choices=range(10, 7201))
    parser.add_argument("--start-by", type=int)
    args = parser.parse_args()
    os.umask(0o077)
    app = Path(args.app).resolve()
    practice = Path(args.practice).resolve()
    pack_path = Path(args.pack).resolve()
    lab_path = Path(args.lab).resolve()
    pack = json.loads(pack_path.read_text())
    plan = load_plan(lab_path, pack["items"])
    plan_hash = fingerprint(plan)
    run(["sudo", "-n", "bash", str(app / "lab" / "bridge.sh"), "up"])
    build_desktop(app, practice)
    ensure_guests(app, practice, plan)
    keys = guest_keys(practice, plan["machines"])
    run_dir = practice / "run"
    run_dir.mkdir(mode=0o700, exist_ok=True)
    write_desktop_inputs(practice, run_dir, plan, keys)
    desktop_container(run_dir, practice, plan, plan_hash)
    wait_desktop(plan["desktop"], plan)
    runner = SSHRunner(practice, plan["machines"])
    driver = HostDriver(run_dir, pack, plan, runner, None)
    try:
        driver.prepare()
    except SetupError as exc:
        raise RuntimeError(f"private preparation failed: {exc}") from None
    observer = (app / "lab" / "command-observer.sh").read_text()
    install_observer = (
        "set -e\n"
        "cat >/etc/practice-command-observer.sh <<'PRACTICE_OBSERVER_SOURCE'\n"
        + observer
        + "\nPRACTICE_OBSERVER_SOURCE\n"
        "entry='. /etc/practice-command-observer.sh'\n"
        'if ! grep -Fxq "$entry" /etc/bash.bashrc; then\n'
        "printf '\\n%s\\n' \"$entry\" '_practice_observer_enable \"$(trap -p DEBUG)\"' >> /etc/bash.bashrc\n"
        "fi\n"
    )
    for position, machine in enumerate(plan["machines"], 1):
        code, _, _ = runner.run(machine, install_observer, root=True, timeout=20)
        if code != 0:
            raise RuntimeError(f"command observer installation failed on guest {position}")
    start_server(
        app, practice, run_dir, pack_path, lab_path, args.port, args.duration, args.start_by
    )
    print("Lab ready.")


if __name__ == "__main__":
    main()
