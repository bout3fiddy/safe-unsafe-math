#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

mkdir -p .deps

if [[ ! -d .deps/vyper/.git ]]; then
  git clone --depth 1 https://github.com/vyperlang/vyper.git .deps/vyper
else
  git -C .deps/vyper fetch --depth 1 origin master
  git -C .deps/vyper checkout -q FETCH_HEAD
fi

uv venv --python 3.12 .venv
uv pip install -e .deps/vyper

.venv/bin/vyper --version
git -C .deps/vyper log -1 --oneline

