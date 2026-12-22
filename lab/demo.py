"""Disposable, isolated, fictional two-destination practice smoke lab."""

import argparse
import ipaddress
import os
import re
import secrets
import subprocess
import time
from pathlib import Path

from simulator.engine import save

ROOT = Path(__file__).resolve().parents[1] / ".private" / "runs"
LABEL = "local.blind.practice"
ROUTES = ("east", "west")


def execute(*args, data=None, limit=25):
    return (
        subprocess.run(
            args,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            input=data,
            timeout=limit,
        )
        .stdout.decode()
        .strip()
    )


def docker(*args, **kw):
    return execute("docker", *args, **kw)


def folder(name):
    if not re.fullmatch(r"pr-[0-9a-f]{12}", name):
        raise ValueError("Invalid run id")
    return ROOT / name


def owned(name, kind, object_name):
    return (
        docker(
            kind,
            "inspect",
            "--format",
            "{{index ." + ("Config." if kind == "container" else "") + 'Labels "' + LABEL + '"}}',
            object_name,
        )
        == name
    )


def discard(name):
    path = folder(name)
    if not (path / "owner").exists():
        raise ValueError("No owner")
    for suffix in ["desktop", *ROUTES]:
        obj = name + "-" + suffix
        if docker("ps", "-aq", "--filter", "name=^/" + obj + "$"):
            if not owned(name, "container", obj):
                raise ValueError("Owner mismatch")
            docker("rm", "-f", obj)
    if docker("network", "ls", "-q", "--filter", "name=^" + name + "$"):
        if not owned(name, "network", name):
            raise ValueError("Owner mismatch")
        docker("network", "rm", name)
    for filename in ("key", "key.pub", "hosts", "access"):
        (path / filename).unlink(missing_ok=True)
    save(path / "closed.json", {"closed": time.time()})


def create():
    os.umask(0o077)
    name = "pr-" + secrets.token_hex(6)
    path = folder(name)
    path.mkdir(parents=True)
    label = LABEL + "=" + name
    save(path / "owner", {"name": name, "created": time.time()})
    try:
        execute("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(path / "key"))
        docker("network", "create", "--internal", "--label", label, name)
        hosts = []
        items = []
        for i, route in enumerate(ROUTES):
            obj = name + "-" + route
            docker(
                "run",
                "-d",
                "--network",
                name,
                "--network-alias",
                route,
                "--hostname",
                route,
                "--name",
                obj,
                "--pids-limit",
                "64",
                "--memory",
                "96m",
                "--cpus",
                "0.25",
                "--label",
                label,
                "-v",
                str(path / "key.pub") + ":/access.pub:ro",
                "local/practice-target:dev",
            )
            for _ in range(50):
                try:
                    pub = docker("exec", obj, "cat", "/etc/ssh/ssh_host_ed25519_key.pub")
                    if pub.startswith("ssh-ed25519 "):
                        break
                except subprocess.CalledProcessError:
                    pass
                time.sleep(0.2)
            else:
                raise RuntimeError("Key generation failed")
            hosts.append(route + " " + pub)
            items.append(
                {
                    "id": f"X{i + 1:02}",
                    "target": route,
                    "title": f"Postcard {i + 1}",
                    "body": f"Fictional practice only. On the {route} machine, save the city name `{['Kyoto', 'Lisbon'][i]}` on one line in `~/postcard.txt`.\n\nReturn to the desktop when done.",
                }
            )
        (path / "hosts").write_text("\n".join(hosts) + "\n")
        # Never bind a root-readable private key into an unprivileged workstation.
        obj = name + "-desktop"
        docker(
            "create",
            "--name",
            obj,
            "--hostname",
            "workstation",
            "--network",
            name,
            "--pids-limit",
            "400",
            "--cpus",
            "1.5",
            "--memory",
            "1200m",
            "--shm-size",
            "192m",
            "--label",
            label,
            "--security-opt",
            "no-new-privileges",
            "--cap-drop",
            "ALL",
            "local/practice-desktop:dev",
        )
        # The private staging directory stays mode 0700. Copy into this container only.
        for source, dest in [("key", "access"), ("hosts", "hosts")]:
            import io
            import tarfile

            payload = (path / source).read_bytes()
            f = io.BytesIO()
            with tarfile.open(fileobj=f, mode="w") as tar:
                info = tarfile.TarInfo(dest)
                info.uid = info.gid = 1000
                info.mode = 0o400
                info.size = len(payload)
                tar.addfile(info, io.BytesIO(payload))
            docker("cp", "-a", "-", obj + ":/", data=f.getvalue())
        docker("start", obj)
        ip = docker(
            "inspect", "--format", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", obj
        )
        if not ipaddress.ip_address(ip).is_private:
            raise RuntimeError("Unexpected address")
        save(path / "pack.json", dict(name="Desktop rehearsal", items=items))
        save(path / "desktop.json", dict(host=ip, name=name))
        return name
    except BaseException:
        discard(name)
        raise


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--close")
    a = p.parse_args()
    if a.close:
        discard(a.close)
    else:
        print(create())
