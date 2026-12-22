#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
upstream=.private/research/CK-X
test "$(git -C "$upstream" rev-parse HEAD)" = fef44a7f4421c144ad33db7635e18f7196b8f5b0
ctx=.private/desktop-build
mkdir -p "$ctx"
cp lab/{Dockerfile,desktop.sh,target.sh,command-observer.sh} "$upstream"/remote-desktop/config/{firefox-policies.json,helpers.rc} "$upstream"/LICENSE "$ctx/"
for stage in target desktop; do
  docker build --target "$stage" -t "local/practice-$stage:dev" "$ctx"
done
