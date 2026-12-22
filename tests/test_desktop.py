import os
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(not os.getenv("LAB_TEST"), reason="requires a disposable desktop")
def test_real_workstation():
    name = os.environ["LAB_TEST"]

    def inside(*args):
        return (
            subprocess.check_output(
                ["docker", "exec", name, *args], timeout=20, stderr=subprocess.DEVNULL
            )
            .decode()
            .strip()
        )

    assert inside("id", "-u") != "0"
    assert inside("xdpyinfo").startswith("name of display")
    for target in ("east", "west"):
        assert inside("ssh", "-oBatchMode=yes", target, "hostname") == target
    assert inside("sh", "-c", "test ! -S /var/run/docker.sock; printf '%s' $?") == "0"


def test_image_controls():
    d = Path("lab/Dockerfile").read_text()
    assert "USER candidate" in d and "sha256:" in d
