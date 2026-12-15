#!/bin/sh
# Rust in the manylinux container of the catalog workflow's wheel job (CIBW_BEFORE_ALL_LINUX):
# rustup-init of a pinned version, checked against its pinned SHA-256 before it runs (no script
# piped from the network into a shell), then a pinned toolchain. Linux x86_64 and aarch64 only:
# the macOS and Windows runners carry Rust.
set -eu
RUSTUP_VERSION=1.29.3
TOOLCHAIN=1.98.1
arch=$(uname -m)
case "$arch" in
  x86_64) sum=b1c8cb14e30889e7e2999e6b69e62d9e9b9ffc0f4df8180564d306d9680e6c55 ;;
  aarch64) sum=9f608c142e0e38a78957d0661ba1dfaf0b6fb37184cfaa4b9a0aa57af6184282 ;;
  *) echo "install_rust.sh: no pinned rustup-init for $arch" >&2; exit 1 ;;
esac
dir=$(mktemp -d)
curl --proto '=https' --tlsv1.2 -sSf -o "$dir/rustup-init" \
  "https://static.rust-lang.org/rustup/archive/$RUSTUP_VERSION/$arch-unknown-linux-gnu/rustup-init"
echo "$sum  $dir/rustup-init" | sha256sum -c -
chmod +x "$dir/rustup-init"
"$dir/rustup-init" -y --no-modify-path --profile minimal --default-toolchain "$TOOLCHAIN"
rm -rf "$dir"
