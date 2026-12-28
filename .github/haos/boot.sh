#!/usr/bin/env bash
set -euo pipefail

probe="$GITHUB_WORKSPACE/.github/haos/probe.mjs"
cd "$(mktemp -d "$RUNNER_TEMP/haos.XXXXXXXX")"
curl -fsSL --retry 3 -o haos.qcow2.xz \
  https://github.com/home-assistant/operating-system/releases/download/18.4/haos_ova-18.4.qcow2.xz
echo "756ec485b1b153099ca53e88a5eebd63a801d56b791afe5c6d63ef94a35dc02d  haos.qcow2.xz" | sha256sum -c -
xz -d haos.qcow2.xz

# Keep firmware writes and the entire guest on this disposable runner.
cp /usr/share/OVMF/OVMF_VARS_4M.fd vars.fd
# New Supervisor installs serve both the landing page and Core on port 80.
# Port 8123 is a legacy redirect and loses the runner-side port mapping.
qemu-system-x86_64 \
  -machine q35,accel=kvm -cpu host -smp 2 -m 5120 \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
  -drive if=pflash,format=raw,file=vars.fd \
  -drive if=virtio,format=qcow2,file=haos.qcow2,discard=unmap \
  -device virtio-rng-pci \
  -nic user,model=virtio-net-pci,ipv6=off,hostfwd=tcp:127.0.0.1:18080-:80 \
  -display none -serial null -monitor none &
vm=$!
trap 'kill "$vm" 2>/dev/null || true; wait "$vm" || true' EXIT
node "$probe" "$vm"
