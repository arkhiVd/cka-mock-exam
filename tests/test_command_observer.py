import os
import pty
import stat
import subprocess
import time
from pathlib import Path
from select import select

HOOK = Path(__file__).resolve().parents[1] / "lab" / "command-observer.sh"


def interactive_session(home, startup, lines):
    rc = home / "startup"
    rc.write_text(
        startup + '\nsource "$OBSERVER_HOOK"\n_practice_observer_enable "$(trap -p DEBUG)"\n'
    )
    master, slave = pty.openpty()

    def prompt():
        received = b""
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if select([master], [], [], 0.1)[0]:
                received += os.read(master, 4096)
                if received.endswith(b"observer-test> "):
                    return received
        raise AssertionError("synthetic interactive prompt unavailable")

    child = subprocess.Popen(
        ["bash", "--noprofile", "--rcfile", str(rc), "-i"],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        env={**os.environ, "HOME": str(home), "OBSERVER_HOOK": str(HOOK), "TERM": "dumb"},
    )
    os.close(slave)
    try:
        prompt()
        output = []
        for line in lines:
            os.write(master, line.encode() + b"\n")
            output.append(prompt())
        return output
    finally:
        child.kill()
        child.wait(timeout=5)
        os.close(master)


def test_observes_interactive_lines_without_arguments(tmp_path):
    output = interactive_session(
        tmp_path,
        """
PS1='observer-test> '
PROMPT_COMMAND=('printf "prompt-status=%s\\n" "$?"' 'true')
kubectl() { [[ $1 == get ]]; }
ssh() { return 0; }
helm() { return 0; }
""",
        [
            "kubectl get SYNTHETIC_ARGUMENT",
            "kubectl apply SYNTHETIC_ARGUMENT",
            "ssh SYNTHETIC_USER@SYNTHETIC_ADDRESS && false",
            "printf '%s' https://SYNTHETIC_URL.invalid | cat",
            "helm list SYNTHETIC_ARGUMENT",
            "",
        ],
    )
    directory = tmp_path / ".local/state/practice-observer"
    (log,) = directory.glob("bash.*")
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE(log.stat().st_mode) == 0o600
    assert b"prompt-status=1" in output[1]
    assert b"prompt-status=1" in output[2]
    raw = log.read_text()
    assert "SYNTHETIC" not in raw
    records = [line.split("\t") for line in raw.splitlines()]
    assert [record[2:] for record in records] == [
        ["0", "kubectl/get"],
        ["1", "kubectl/apply"],
        ["1", "ssh/connect"],
        ["0", "shell/other"],
        ["0", "helm/list"],
    ]
    for started, duration, _, _ in records:
        assert float(started) > 0
        assert int(duration) >= 0


def test_leaves_existing_debug_trap_and_scalar_prompt_in_place(tmp_path):
    output = interactive_session(
        tmp_path,
        """
PS1='observer-test> '
PROMPT_COMMAND='printf "old-prompt=%s\\n" "$?"'
trap '[[ $BASH_COMMAND != false ]] || printf "old-debug\\n"' DEBUG
""",
        ["false"],
    )
    assert b"old-debug" in output[0]
    assert b"old-prompt=1" in output[0]
    assert not (tmp_path / ".local/state/practice-observer").exists()


def test_records_elapsed_time_and_failure_for_foreground_line(tmp_path):
    interactive_session(tmp_path, "PS1='observer-test> '", ["sleep 0.25; false"])
    (log,) = (tmp_path / ".local/state/practice-observer").glob("bash.*")
    (_, duration, status, category) = log.read_text().rstrip("\n").split("\t")
    assert 200 <= int(duration) <= 4000
    assert (status, category) == ("1", "shell/other")
