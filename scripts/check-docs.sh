#!/bin/sh
# Offline document links and retained upstream bytes; no application execution.
set -eu
cd "$(dirname "$0")/.."
python3 scripts/check_docs.py
for manifest in docs/upstream/grappa/*/SHA256SUMS; do
    (cd "${manifest%/*}" && sha256sum -c SHA256SUMS)
done
git diff --check
