#!/bin/bash
# Installs everything into this folder (delete the folder to remove it) and adds the axonproof command. Run it again if you move the folder.
set -e
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:$PATH"
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
uv python install 3.12
uv pip install --dry-run --quiet --target env_check --python 3.12 -r requirements.lock   # stop here, before touching a working install, if this computer is not supported
rm -rf env_check
kept=models_kept; mkdir -p $kept; inside=env/lib/python3.12/site-packages/AxonDeepSeg/models; mv -n $inside/model_seg_* $kept/ 2>/dev/null || true   # an update does not download the AI models again
uv venv --clear --python 3.12 env
uv pip install --python env/bin/python -r requirements.lock   # exact version of every package
mkdir -p $inside; mv -n $kept/* $inside/ 2>/dev/null || true; rmdir $kept 2>/dev/null || true
for f in nerve.py review.py axonproof.py; do env/bin/python "$f" $([ "$f" = axonproof.py ] && echo test || echo --test); done
env/bin/python nerve.py --models   # about 680 MB, only the first time
mkdir -p "$HOME/.local/bin"
printf '#!/bin/bash\nexec "%s/env/bin/python" "%s/axonproof.py" "$@"\n' "$PWD" "$PWD" > "$HOME/.local/bin/axonproof"
chmod +x "$HOME/.local/bin/axonproof"
uv tool update-shell >/dev/null 2>&1 || true   # so that a new Terminal window finds the command
if [ "$(uname)" = Darwin ] && [ -d "$HOME/Desktop" ]; then
  cp "$HOME/.local/bin/axonproof" "$HOME/Desktop/AxonProof.command" 2>/dev/null && echo "You can also open AxonProof by double-clicking AxonProof.command on your Desktop" || true
fi
echo "Setup finished. Open a new Terminal window and type: axonproof"
