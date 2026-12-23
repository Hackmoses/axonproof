#!/bin/bash
# One-time install into this folder only (delete the folder to remove it). Run again if you move the folder.
set -e
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:$PATH"
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
uv python install 3.12
uv pip install --dry-run --quiet --target env_check --python 3.12 -r requirements.lock   # stop here, before touching a working install, if this computer is not supported
rm -rf env_check
uv venv --clear --python 3.12 env
uv pip install --python env/bin/python -r requirements.lock   # exact version of every package
env/bin/python nerve.py --test
env/bin/python review.py --test
echo "Setup finished. Try the example: bash run.sh --example"
