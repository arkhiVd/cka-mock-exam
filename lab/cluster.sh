#!/bin/bash
# Disposable Ubuntu guest, fresh single-node health rehearsal only.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
test "$(id -u)" = 0
[[ "$(hostname)" =~ ^room[1-9]$ ]]
test ! -e /etc/kubernetes/admin.conf
version=1.37.4
mkdir -p /etc/apt/keyrings /etc/containerd
printf 'overlay\nbr_netfilter\n' >/etc/modules-load.d/lab.conf
modprobe overlay
modprobe br_netfilter
printf 'net.ipv4.ip_forward = 1\nnet.bridge.bridge-nf-call-iptables = 1\n' >/etc/sysctl.d/99-lab.conf
sysctl -p /etc/sysctl.d/99-lab.conf
curl -fsSL --retry 3 https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
printf '%s\n' 'deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu noble stable' >/etc/apt/sources.list.d/docker.list
repo="https://pkgs.k8s.io/core:/stable:/v${version%.*}/deb/"
curl -fsSL --retry 3 "${repo}Release.key" | gpg --batch --yes --dearmor -o /etc/apt/keyrings/orchestration.gpg
echo "deb [signed-by=/etc/apt/keyrings/orchestration.gpg] $repo /" >/etc/apt/sources.list.d/orchestration.list
apt-get -o Acquire::Retries=3 -q update
package=$(apt-cache madison kubeadm | awk -v pattern="$version-" 'index($3,pattern)==1 { if (!seen++) print $3 }')
test -n "$package"
apt-get -o Acquire::Retries=3 install -y --no-install-recommends containerd.io kubelet="$package" kubeadm="$package" kubectl="$package" conntrack socat iptables
containerd config default | sed 's/SystemdCgroup = false/SystemdCgroup = true/' >/etc/containerd/config.toml
systemctl restart containerd
systemctl enable --now kubelet
kubeadm init --kubernetes-version=v"$version" --pod-network-cidr=10.244.0.0/16 --skip-token-print --skip-certificate-key-print >/dev/null
export KUBECONFIG=/etc/kubernetes/admin.conf
kubectl get --raw=/readyz
