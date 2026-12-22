"""Copy and start a prepared private lab on a fresh Terraform-owned host."""

import argparse
import io
import json
import os
import subprocess
import sys
import tarfile
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from simulator.engine import REVIEW, load_pack  # noqa: E402
from simulator.labplan import load_plan  # noqa: E402

CKX_REVISION = "fef44a7f4421c144ad33db7635e18f7196b8f5b0"


def add(tar, name, data, mode=0o644):
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mode = mode
    tar.addfile(info, io.BytesIO(data))


def bundle():
    upstream = ROOT / ".private" / "research" / "CK-X"
    head = (
        subprocess.check_output(["git", "-C", str(upstream), "rev-parse", "HEAD"]).decode().strip()
    )
    if head != CKX_REVISION:
        raise RuntimeError("Unexpected CK-X revision")
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode="w") as tar:
        for folder in ("lab", "simulator"):
            for path in sorted((ROOT / folder).iterdir()):
                if path.is_file() and (path.suffix in (".py", ".sh") or path.name == "Dockerfile"):
                    add(tar, folder + "/" + path.name, path.read_bytes())
        for path in sorted((ROOT / "web" / "dist").glob("*")):
            if path.is_file():
                add(tar, "web/dist/" + path.name, path.read_bytes())
        for name in ("requirements.txt", "pyproject.toml"):
            add(tar, name, (ROOT / name).read_bytes())
        for source, name in [
            (upstream / "remote-desktop/config/firefox-policies.json", "firefox-policies.json"),
            (upstream / "remote-desktop/config/helpers.rc", "helpers.rc"),
            (upstream / "LICENSE", "LICENSE"),
        ]:
            add(tar, "ckx/" + name, source.read_bytes())
    return payload.getvalue()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--pack", required=True)
    parser.add_argument("--lab", required=True)
    parser.add_argument("--duration", type=int, default=7200, choices=range(10, 7201))
    parser.add_argument("--rehearsal", action="store_true", help="Disposable operator-only test")
    args = parser.parse_args()
    os.umask(0o077)
    run_id = args.run_id
    run_dir = ROOT / ".private" / "infra" / run_id
    start_by = None
    if args.rehearsal:
        inputs = json.loads((run_dir / "run.tfvars.json").read_text())
        if inputs["candidate_cidr"] != inputs["admin_cidr"]:
            raise RuntimeError("A rehearsal must restrict candidate access to the operator network")
    else:
        lease_dir = ROOT / ".private" / "leases" / run_id
        lease = json.loads((lease_dir / "ledger.json").read_text())
        if (
            lease["run_id"] != run_id
            or not (lease_dir / "active").is_file()
            or (lease_dir / "retired").exists()
        ):
            raise RuntimeError("No active lease for the learner session")
        expires = datetime.fromisoformat(lease["expires_at"]).timestamp()
        start_by = int(expires) - args.duration - REVIEW - 600
        if start_by <= time.time():
            raise RuntimeError("Lease is too short for the exam and review")
    state = json.loads((run_dir / "terraform.tfstate").read_text())
    host = state["outputs"]["host_public_ip"]["value"]
    key = run_dir / "operator"
    known = run_dir / "known_hosts"
    logs = ROOT / ".private" / "logs"
    logs.mkdir(mode=0o700, exist_ok=True)
    log = open(logs / ("azure-" + run_id + ".log"), "ab")

    def ssh(command, data=None, ttl=600):
        call = [
            "ssh",
            "-T",
            "-o",
            "IdentitiesOnly=yes",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=8",
            "-o",
            "StrictHostKeyChecking=accept-new",
            "-o",
            "UserKnownHostsFile=" + str(known),
            "-i",
            str(key),
            "labadmin@" + host,
            command,
        ]
        done = subprocess.run(
            call, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=ttl
        )
        log.write(done.stderr)
        log.flush()
        if done.returncode != 0:
            raise RuntimeError("remote step failed")
        return done.stdout

    pack_path = Path(args.pack)
    lab_path = Path(args.lab)
    pack = load_pack(pack_path)
    load_plan(lab_path, pack["items"])
    for attempt in range(60):
        try:
            ssh("true", ttl=20)
            break
        except (RuntimeError, subprocess.TimeoutExpired):
            if attempt == 59:
                raise
            time.sleep(5)
    bootstrap = (ROOT / "lab" / "bootstrap.sh").read_bytes()
    ssh("sudo -n bash -s", data=bootstrap, ttl=900)
    ssh("mkdir -p /mnt/practice/app && tar -C /mnt/practice/app -xf -", data=bundle(), ttl=300)
    ssh(
        "umask 077; mkdir -p /mnt/practice/run && cat > /mnt/practice/run/pack.json",
        data=pack_path.read_bytes(),
        ttl=60,
    )
    ssh("umask 077; cat > /mnt/practice/run/lab.json", data=lab_path.read_bytes(), ttl=60)
    ssh(
        "cd /mnt/practice/app && python3 -m venv venv && "
        "venv/bin/pip install --disable-pip-version-check --no-cache-dir -q -r requirements.txt",
        ttl=600,
    )
    ssh(
        "cd /mnt/practice/app && PYTHONPATH=/mnt/practice/app venv/bin/python lab/deploy.py "
        "--app /mnt/practice/app --practice /mnt/practice "
        "--pack /mnt/practice/run/pack.json --lab /mnt/practice/run/lab.json "
        "--duration "
        + str(args.duration)
        + (f" --start-by {start_by}" if start_by is not None else ""),
        ttl=2400,
    )
    view = json.loads(ssh("curl -fsS http://127.0.0.1:8765/api/state", ttl=30))
    if view.get("phase") != "ready" or view.get("items"):
        raise RuntimeError("unexpected coordinator view")
    access = subprocess.run(
        [sys.executable, str(ROOT / "lab" / "access_check.py"), "--run-id", run_id],
        timeout=90,
        check=False,
    )
    if access.returncode != 0:
        raise RuntimeError("candidate access check failed")
    candidate = run_dir / "candidate"
    if not candidate.is_file():
        raise RuntimeError("missing candidate key")
    details = ROOT / ".private" / "cloud" / ("connect-" + run_id + ".txt")
    details.write_text(
        "ssh -i " + str(candidate) + " -N -L 8765:127.0.0.1:8765 candidate@" + host + "\n"
        "Then open http://127.0.0.1:8765 in the browser.\n"
    )
    details.chmod(0o600)
    print("Lab ready.")
    print("Private connection details: " + str(details.relative_to(ROOT)))


if __name__ == "__main__":
    try:
        main()
    except RuntimeError:
        print("Azure lab step failed. Review the private log.", file=sys.stderr)
        raise SystemExit(1) from None
