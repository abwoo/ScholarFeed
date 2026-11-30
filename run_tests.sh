#!/usr/bin/env bash
# ScholarFeed test runner: one command, no manual PYTHONPATH.
#
# Usage:
#   ./run_tests.sh                              # full suite: Backend + EmailWorker
#   ./run_tests.sh Backend/tests/test_wiring.py  # any args are passed to pytest
#
# How it picks a Python (in order):
#   1. ./.venv/bin/python, if the repo already has a venv (created below).
#   2. system python3, if it already imports pytest AND fastapi.
#   3. otherwise create ./.venv with `python3 -m venv` and install
#      Backend/requirements.txt into it (covers pytest, fastapi, bs4, ...).
# Nothing is installed outside the repo, nothing under /tmp or any one
# person's home directory is hardcoded, and .venv/ is gitignored.
#
# Why this exists: pytest / beautifulsoup4 were installed with pip --user,
# so a bare `python3 -m pytest` fails with `No module named pytest` and
# even with PYTHONPATH set, `fastapi` is missing. A repo-local venv is the
# fix; this script is the one place that knows how to build it.
set -euo pipefail
cd "$(dirname "$0")"

pick_python() {
    if [ -x .venv/bin/python ]; then
        echo .venv/bin/python
        return 0
    fi
    if python3 -c "import pytest, fastapi" 2>/dev/null; then
        echo python3
        return 0
    fi
    return 1
}

if ! PY="$(pick_python)"; then
    echo "run_tests.sh: no usable test env found; creating ./.venv ..." >&2
    python3 -m venv .venv
    ./.venv/bin/python -m pip install --quiet --upgrade pip
    ./.venv/bin/python -m pip install --quiet -r Backend/requirements.txt
    PY=.venv/bin/python
fi

# Tests must run from the repo root: Backend/tests/conftest.py and
# EmailWorker/tests/conftest.py resolve imports relative to it.
if [ "$#" -eq 0 ]; then
    exec "$PY" -m pytest Backend/tests/ EmailWorker/tests/ -q
else
    exec "$PY" -m pytest "$@"
fi
