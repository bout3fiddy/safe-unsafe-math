#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PATCH_FILE="$ROOT_DIR/patches/vyper-venom-assume-arithmetic.patch"
cd "$ROOT_DIR"

mkdir -p .deps

if [[ ! -d .deps/vyper/.git ]]; then
  git clone --depth 1 https://github.com/vyperlang/vyper.git .deps/vyper
elif [[ -f "$PATCH_FILE" ]] && git -C .deps/vyper apply --reverse --check "$PATCH_FILE" >/dev/null 2>&1; then
  echo "Vyper vendor patch already applied; leaving checkout in place."
else
  git -C .deps/vyper fetch --depth 1 origin master
  git -C .deps/vyper checkout -q FETCH_HEAD
fi

if [[ -f "$PATCH_FILE" ]]; then
  if git -C .deps/vyper apply --check "$PATCH_FILE" >/dev/null 2>&1; then
    git -C .deps/vyper apply "$PATCH_FILE"
  elif git -C .deps/vyper apply --reverse --check "$PATCH_FILE" >/dev/null 2>&1; then
    echo "Vyper vendor patch already applied."
  else
    echo "Cannot apply $PATCH_FILE to .deps/vyper" >&2
    exit 1
  fi
fi

uv venv --python "${VYPER_PYTHON:-3.13}" .venv
uv pip install -e .deps/vyper
uv pip install -e .

.venv/bin/vyper --version
git -C .deps/vyper log -1 --oneline
