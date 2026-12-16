#!/usr/bin/env bash
# Install portable standalone Python (via uv), Node.js LTS, and Google Cloud CLI inside .toolchain/
# Target: macOS Apple Silicon (arm64) on APFS drive. Zero writes outside $MARKETMIND_ROOT.

set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
# shellcheck source=../env.sh
source "$REPO_ROOT/env.sh"

ARCH="$(uname -m)"
if [ "$ARCH" != "arm64" ]; then
  echo "Expected arm64 macOS, got $ARCH. Adjust download URLs if using x86_64." >&2
  exit 1
fi

NODE_VERSION="${NODE_VERSION:-v22.14.0}"
INSTALL_GCLOUD="${INSTALL_GCLOUD:-0}"

echo "[1/4] Installing portable uv into $TOOLCHAIN_DIR/bin ..."
if [ ! -x "$TOOLCHAIN_DIR/bin/uv" ]; then
  curl -LsSf https://astral.sh/uv/install.sh | env UV_UNMANAGED_INSTALL="$TOOLCHAIN_DIR/bin" sh
fi
"$TOOLCHAIN_DIR/bin/uv" --version

echo "[2/4] Installing standalone relocatable Python 3.14 into $UV_PYTHON_INSTALL_DIR ..."
"$TOOLCHAIN_DIR/bin/uv" python install 3.14

echo "[3/4] Recreating portable backend/.venv backed by standalone Python ..."
"$TOOLCHAIN_DIR/bin/uv" venv "$REPO_ROOT/backend/.venv" --python 3.14 --clear
"$TOOLCHAIN_DIR/bin/uv" pip install --python "$REPO_ROOT/backend/.venv/bin/python" -r "$REPO_ROOT/backend/requirements.txt"

echo "[4/4] Installing standalone Node.js $NODE_VERSION into $TOOLCHAIN_DIR/node ..."
if [ ! -x "$TOOLCHAIN_DIR/node/bin/node" ]; then
  NODE_TGZ="$TOOLCHAIN_DIR/caches/node-${NODE_VERSION}-darwin-arm64.tar.gz"
  curl -fL "https://nodejs.org/dist/${NODE_VERSION}/node-${NODE_VERSION}-darwin-arm64.tar.gz" -o "$NODE_TGZ"
  rm -rf "$TOOLCHAIN_DIR/node"
  mkdir -p "$TOOLCHAIN_DIR/node"
  tar -xzf "$NODE_TGZ" -C "$TOOLCHAIN_DIR/node" --strip-components=1
  rm -f "$NODE_TGZ"
fi
"$TOOLCHAIN_DIR/node/bin/node" -v
"$TOOLCHAIN_DIR/node/bin/npm" -v

if [ "$INSTALL_GCLOUD" = "1" ] && [ ! -x "$TOOLCHAIN_DIR/google-cloud-sdk/bin/gcloud" ]; then
  echo "[Optional] Installing standalone Google Cloud CLI into $TOOLCHAIN_DIR/google-cloud-sdk ..."
  GCLOUD_TGZ="$TOOLCHAIN_DIR/caches/google-cloud-cli-darwin-arm64.tar.gz"
  curl -fL "https://dl.google.com/dl/cloudsdk/channels/rapid/downloads/google-cloud-cli-darwin-arm64.tar.gz" -o "$GCLOUD_TGZ"
  rm -rf "$TOOLCHAIN_DIR/google-cloud-sdk"
  tar -xzf "$GCLOUD_TGZ" -C "$TOOLCHAIN_DIR"
  "$TOOLCHAIN_DIR/google-cloud-sdk/install.sh" --quiet --path-update=false --usage-reporting=false
  rm -f "$GCLOUD_TGZ"
fi

echo "Portable toolchain ready inside $TOOLCHAIN_DIR."
