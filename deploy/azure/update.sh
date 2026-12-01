#!/usr/bin/env bash
set -euo pipefail

# systemd runs this in the production checkout as its owner.
export GIT_TERMINAL_PROMPT=0
git fetch origin refs/heads/main
target=$(git rev-parse FETCH_HEAD)
[[ $(git symbolic-ref --short HEAD) == main ]]
git diff --quiet
git diff --cached --quiet
git merge-base --is-ancestor HEAD "$target"
if [[ $(git rev-parse HEAD) == "$target" && -f "$STATE_DIRECTORY/deployed" ]] &&
   [[ $(cat "$STATE_DIRECTORY/deployed") == "$target" ]]; then
    exit 0
fi

# Exercise the candidate away from the running service and its database.
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
git archive "$target" | tar -x -C "$stage"
(
    cd "$stage"
    python3 -m venv venv
    venv/bin/python -m pip install -q -r requirements.txt
    venv/bin/python -m pytest -q
)

if [[ -f data/mercari_monitor.db ]]; then
    python3 - "$STATE_DIRECTORY/before-update.db" <<'PY'
import os
import sqlite3
import sys
from contextlib import closing

path = sys.argv[1]
with closing(sqlite3.connect("file:data/mercari_monitor.db?mode=ro", uri=True)) as source:
    with closing(sqlite3.connect(path + ".tmp")) as backup:
        source.backup(backup)
os.replace(path + ".tmp", path)
PY
fi
git merge --ff-only "$target"
.venv/bin/python -m pip install -q -r requirements.txt
echo "$target" > "$RUNTIME_DIRECTORY/restart"
