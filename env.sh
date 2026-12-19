#!/usr/bin/env bash
# Source this file (`source ./env.sh`) to keep all tools, caches, and configs inside this folder.

if [ -n "${BASH_VERSION:-}" ]; then
  _MM_SRC="${BASH_SOURCE[0]}"
elif [ -n "${ZSH_VERSION:-}" ]; then
  _MM_SRC="${(%):-%N}"
else
  _MM_SRC="$0"
fi

export MARKETMIND_ROOT="$(cd "$(dirname "$_MM_SRC")" && pwd)"
export TOOLCHAIN_DIR="$MARKETMIND_ROOT/.toolchain"

export UV_PYTHON_INSTALL_DIR="$TOOLCHAIN_DIR/python"
export UV_CACHE_DIR="$TOOLCHAIN_DIR/caches/uv"
export PIP_CACHE_DIR="$TOOLCHAIN_DIR/caches/pip"
export npm_config_cache="$TOOLCHAIN_DIR/caches/npm"
export NEXT_TELEMETRY_DISABLED=1

export CLOUDSDK_CONFIG="$TOOLCHAIN_DIR/gcloud-config"
export HF_HOME="$TOOLCHAIN_DIR/caches/hf"
export XDG_CACHE_HOME="$TOOLCHAIN_DIR/xdg/cache"
export XDG_CONFIG_HOME="$TOOLCHAIN_DIR/xdg/config"
export XDG_DATA_HOME="$TOOLCHAIN_DIR/xdg/data"
export YFINANCE_TZ_CACHE_DIR="$MARKETMIND_ROOT/backend/data/cache/py-yfinance"

mkdir -p \
  "$TOOLCHAIN_DIR/bin" \
  "$UV_PYTHON_INSTALL_DIR" \
  "$UV_CACHE_DIR" \
  "$PIP_CACHE_DIR" \
  "$npm_config_cache" \
  "$CLOUDSDK_CONFIG" \
  "$XDG_CACHE_HOME" \
  "$XDG_CONFIG_HOME" \
  "$XDG_DATA_HOME" \
  "$YFINANCE_TZ_CACHE_DIR"

export PATH="$MARKETMIND_ROOT/backend/.venv/bin:$TOOLCHAIN_DIR/bin:$TOOLCHAIN_DIR/node/bin:$TOOLCHAIN_DIR/google-cloud-sdk/bin:$PATH"
