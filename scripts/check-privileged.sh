#!/bin/sh
# Explicit CI-only foreign-owner checks; never run by default local checks.
set -eu
cd "$(dirname "$0")/.."
: "${TMPDIR:?Set a private scratch directory for privileged tests}"
python3 tests/test_cli.py
python3 tests/test_locking.py
python3 tests/test_input.py
python3 tests/test_runtime.py
python3 tests/test_session_permissions.py
python3 tests/test_credentials.py
.build/test_render_output
python3 tests/test_control.py ControlTests.test_local_rejections_before_discovery
