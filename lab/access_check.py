"""Check the candidate SSH account on a running private lab.

Run from the operator machine. Prints only pass or fail labels. Never prints
addresses, keys or remote output.
"""

import argparse
import http.client
import json
import socket
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def ssh_args(host, key, known):
    return [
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
        "candidate@" + host,
    ]


def wait_port(port, deadline):
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def shell_denied(args):
    done = subprocess.run(
        args + ["id"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=15,
        check=False,
    )
    return done.returncode != 0


def local_forward(args, target, deadline):
    port = free_port()
    proc = subprocess.Popen(
        args
        + [
            "-N",
            "-o",
            "ExitOnForwardFailure=yes",
            "-L",
            f"127.0.0.1:{port}:127.0.0.1:{target}",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        if not wait_port(port, deadline):
            return False, port, proc
        return True, port, proc
    except OSError:
        return False, port, proc


def allowed_forward(args, deadline):
    ok, port, proc = local_forward(args, 8765, deadline)
    try:
        if not ok:
            return False
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/state")
        response = conn.getresponse()
        body = response.read()
        conn.close()
        return response.status == 200 and isinstance(json.loads(body), dict)
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()


def blocked_forward(args, target, deadline):
    ok, port, proc = local_forward(args, target, deadline)
    try:
        if not ok:
            return False
        with socket.create_connection(("127.0.0.1", port), timeout=3) as sock:
            sock.sendall(b"GET / HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")
            sock.settimeout(3)
            try:
                data = sock.recv(16)
            except OSError:
                return True
        return not data.startswith(b"HTTP/")
    except OSError:
        return True
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()


def remote_forward_denied(args):
    port = free_port()
    try:
        done = subprocess.run(
            args
            + [
                "-N",
                "-o",
                "ExitOnForwardFailure=yes",
                "-R",
                f"127.0.0.1:{port}:127.0.0.1:8765",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=6,
            check=False,
        )
        return done.returncode != 0
    except subprocess.TimeoutExpired:
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    run_dir = ROOT / ".private" / "infra" / args.run_id
    state = json.loads((run_dir / "terraform.tfstate").read_text())
    host = state["outputs"]["host_public_ip"]["value"]
    key = run_dir / "candidate"
    known = run_dir / "known_hosts"
    if not key.is_file() or not known.is_file():
        raise SystemExit("Candidate credentials are missing.")
    command = ssh_args(host, key, known)
    results = {
        "shell denied": shell_denied(command),
        "allowed forward": allowed_forward(command, time.time() + 8),
        "other local forward blocked": blocked_forward(command, 6901, time.time() + 8),
        "remote forward blocked": remote_forward_denied(command),
    }
    for label, ok in results.items():
        print(label + (" passed" if ok else " failed"))
    if not all(results.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
