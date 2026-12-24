#!/bin/sh
# Build a single executable file that needs only python3 on the user's machine.
set -eu
cd "$(dirname "$0")"
rm -rf build dist
mkdir -p dist

# Resolving for the oldest supported Python keeps the bundled dependencies usable on all of them.
uv pip install --quiet --python-version 3.9 --target build/app .
cp eks_node_viewer/__main__.py build/app/__main__.py
sed -i.bak 's/from \.cli/from eks_node_viewer.cli/' build/app/__main__.py

# Installer leftovers record paths from the build machine.
rm -rf build/app/bin build/app/__main__.py.bak build/app/.lock
find build/app \( -name direct_url.json -o -name uv_cache.json \) -delete
find build/app -name __pycache__ -prune -exec rm -rf {} +

python3 -m zipapp build/app --compress --python "/usr/bin/env python3" --output dist/eks-node-viewer-py
