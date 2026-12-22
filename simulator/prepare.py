"""Run private setup before an attempt. The timer is not started here."""

import argparse
import os
import sys

from simulator.engine import load_pack
from simulator.hostdriver import HostDriver, SetupError, SSHRunner
from simulator.labplan import load_plan


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pack", required=True)
    parser.add_argument("--lab", required=True)
    parser.add_argument("--folder", required=True)
    parser.add_argument("--keys", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    pack = load_pack(args.pack)
    plan = load_plan(args.lab, pack["items"])
    runner = SSHRunner(args.keys, plan["machines"])
    driver = HostDriver(args.folder, pack, plan, runner, None)
    try:
        driver.prepare()
    except SetupError:
        print("Preparation failed.", file=sys.stderr)
        raise SystemExit(1) from None
    print("Prepared.")


if __name__ == "__main__":
    main()
