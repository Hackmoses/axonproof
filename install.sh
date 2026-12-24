#!/bin/bash
# curl -LsSf https://raw.githubusercontent.com/Hackmoses/axonproof/main/install.sh | bash
# Installs AxonProof, or updates it, in ~/axonproof. Images, results and reviews are never touched.
set -e
new="$(mktemp -d)"; trap 'rm -rf "$new"' EXIT
curl -LsSf https://github.com/Hackmoses/axonproof/archive/refs/heads/main.tar.gz | tar xz -C "$new"
mkdir -p "$HOME/axonproof"
cp -R "$new"/axonproof-main/. "$HOME/axonproof/"
bash "$HOME/axonproof/setup.sh"
