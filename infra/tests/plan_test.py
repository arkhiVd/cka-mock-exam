"""Exercise the operator wrapper with a stand-in CLI and no provider or account."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


class PlanWrapper(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.module = root / "infra"
        self.module.mkdir()
        shutil.copy("plan.sh", self.module)
        self.run_id = "abcd1234"
        self.directory = root / ".private" / "infra" / self.run_id
        self.directory.mkdir(mode=0o700, parents=True)
        self.inputs = self.directory / "run.tfvars.json"
        fields = (
            "subscription_id resource_group_name location owner expires_at admin_cidr "
            "candidate_cidr admin_ssh_public_key image_version vm_size"
        )
        self.data = dict.fromkeys(fields.split(), "synthetic")
        self.data.update(run_id=self.run_id, target_count=0)
        self.inputs.write_text(json.dumps(self.data))
        self.inputs.chmod(0o600)
        stub = self.module / "terraform"
        stub.write_text(
            """#!/bin/bash
echo fake-output
echo fake-output >&2
[[ -z ${TF_LOG:-} && -z ${TF_CLI_ARGS_plan:-} ]] || exit 53
printf '%s\\n' "$@" > arguments
exit "$RESULT"
"""
        )
        stub.chmod(0o700)

    def invoke(self, result=0):
        proc = subprocess.run(
            ["./plan.sh", self.run_id],
            cwd=self.module,
            env={
                "PATH": f"{self.module}:/usr/bin:/bin",
                "RESULT": str(result),
                "TF_CLI_ARGS_plan": "-destroy",
                "TF_LOG": "TRACE",
            },
            capture_output=True,
        )
        self.assertNotIn(b"fake-output", proc.stdout + proc.stderr)
        return proc.returncode

    def test_isolated_paths(self):
        self.assertEqual(self.invoke(), 0)
        args = (self.module / "arguments").read_text().splitlines()
        self.assertEqual(args[:3], ["plan", "-input=false", "-no-color"])
        for flag, name in {
            "-state": "terraform.tfstate",
            "-out": "lab.tfplan",
            "-var-file": "run.tfvars.json",
        }.items():
            (value,) = [v.split("=", 1)[1] for v in args if v.startswith(flag + "=")]
            self.assertEqual(Path(value).resolve(), self.directory / name)

    def test_hide_failure_output(self):
        self.assertEqual(self.invoke(result=1), 1)

    def test_require_explicit_count_and_private_mode(self):
        self.inputs.chmod(0o644)
        self.assertEqual(self.invoke(), 2)
        self.inputs.chmod(0o600)
        del self.data["target_count"]
        self.inputs.write_text(json.dumps(self.data))
        self.assertEqual(self.invoke(), 2)
        self.assertFalse((self.module / "arguments").exists())

    def test_refuse_overwriting(self):
        (self.directory / "lab.tfplan").touch()
        self.assertEqual(self.invoke(), 2)
        self.assertFalse((self.module / "arguments").exists())


if __name__ == "__main__":
    unittest.main()
