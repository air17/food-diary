#!/usr/bin/env bash
# Called as the dedicated non-root deployment user, no private diary/auth/CI secrets required.
set -Eeuo pipefail
export PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1
unset GH_TOKEN GITHUB_TOKEN PORTION_REPO_TOKEN OPENAI_API_KEY CODEX_API_KEY
dir=${1:?release directory}; cd -- "$dir"
[[ -r requirements.txt && -f portion/app.py ]]
python3 -c 'import sys; assert sys.version_info >= (3,12), "Python >=3.12 required"'
python3 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: -r requirements.txt
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
export PORTION_DATA="$tmp" PORTION_ORIGIN=http://127.0.0.1:8765
.venv/bin/python -m portion.admin init >/dev/null
.venv/bin/python -m portion.admin check
.venv/bin/python -c 'from portion.app import app; assert len(app.routes) >= 20'
touch -- "$dir/.ready"
