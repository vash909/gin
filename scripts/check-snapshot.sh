#!/bin/sh
# Verify one committed development tree. Nothing is tagged or uploaded.
set -eu
cd "$(dirname "$0")/.."
sha=$(git rev-parse --verify 'HEAD^{commit}')
name=gin-$sha
mkdir -p .build
work=$(mktemp -d "$PWD/.build/snapshot.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
trap 'exit 1' INT TERM HUP
for run in first second; do
    git archive --format=tar --prefix="$name/" "$sha" > "$work/$run.tar"
    gzip -n -c "$work/$run.tar" > "$work/$run.tar.gz"
done
cmp "$work/first.tar.gz" "$work/second.tar.gz"
python3 - "$sha" "$name" "$work/first.tar.gz" <<'PY'
import os
import subprocess
import sys
import tarfile

sha, prefix, archive = sys.argv[1:]
tree = subprocess.check_output(['git', 'ls-tree', '-rz', sha])
expected = {}
for item in tree.split(b'\0')[:-1]:
    meta, path = item.split(b'\t', 1)
    mode, kind, oid = meta.split()
    if kind != b'blob' or mode not in (b'100644', b'100755'):
        sys.exit('Unexpected source type: ' + os.fsdecode(path))
    expected[prefix + '/' + os.fsdecode(path)] = (mode, oid)
with tarfile.open(archive, 'r:gz') as source:
    for member in source:
        if member.isdir():
            if member.name != prefix and not any(p.startswith(member.name + '/') for p in expected):
                sys.exit('Unexpected source directory')
            continue
        if not member.isfile() or member.name not in expected:
            sys.exit('Unexpected or duplicate entry: ' + member.name)
        mode, oid = expected.pop(member.name)
        if bool(member.mode & 0o111) != (mode == b'100755'):
            sys.exit('Executable bit mismatch: ' + member.name)
        data = source.extractfile(member).read()
        if subprocess.check_output(['git', 'hash-object', '--stdin'], input=data).strip() != oid:
            sys.exit('Content mismatch: ' + member.name)
if expected:
    sys.exit('Missing source files')
PY
tar -xzf "$work/first.tar.gz" -C "$work"
(
    cd "$work/$name"
    make CURL_CONFIG="${CURL_CONFIG:-curl-config}"
    python3 tests/test_install.py make
)
mkdir -p ".build/$name"
mv "$work/first.tar.gz" ".build/$name/$name.tar.gz"
cd ".build/$name"
sha256sum "$name.tar.gz" > SHA256SUMS
sha256sum -c SHA256SUMS
