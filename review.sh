#!/bin/bash
cd "$(dirname "$0")"
[ -x env/bin/python ] || { echo "Run this first: bash setup.sh"; exit 1; }
exec env/bin/python review.py "$@"
