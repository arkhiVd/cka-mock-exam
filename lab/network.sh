#!/bin/bash
# Verify the pinned plugin on the clean synthetic control plane only.
set -euo pipefail
[[ "$(hostname)" =~ ^room[1-9]$ ]]
export KUBECONFIG=/etc/kubernetes/admin.conf
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
curl -fsSL --retry 3 https://github.com/flannel-io/flannel/releases/download/v0.29.0/kube-flannel.yml -o "$tmp"
echo "7d26cd507c544cadf9efc2f13f48e9820bc2e593cdd0ea3149f3649c50799b5e  $tmp" | sha256sum -c -
kubectl apply --dry-run=client -f "$tmp" >/dev/null
kubectl apply -f "$tmp" >/dev/null
kubectl taint node --all node-role.kubernetes.io/control-plane- || true
kubectl wait --for=condition=Ready node --all --timeout=180s
kubectl -n kube-system rollout status deployment/coredns --timeout=180s
kubectl get --raw=/readyz
