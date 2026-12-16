#!/bin/bash

set -euo pipefail

SCRIPT_DIR=$(dirname -- "$(readlink -f "$0")")
REPO_DIR=$(cd "$SCRIPT_DIR/../.." && pwd)

cd "$REPO_DIR" || {
	echo -e "\033[31mDirectory $REPO_DIR does not exist.\033[0m\n" >&2
	exit 1
}

if ! git rev-parse --git-dir >/dev/null 2>&1; then
	exit 0
fi

if ! git rev-parse --abbrev-ref --symbolic-full-name '@{u}' >/dev/null 2>&1; then
	exit 0
fi

if command -v timeout >/dev/null 2>&1; then
	timeout 10 git fetch --quiet || exit 0
else
	git fetch --quiet || exit 0
fi

LOCAL=$(git rev-parse @)
REMOTE=$(git rev-parse '@{u}')

if [ "$LOCAL" != "$REMOTE" ] && command -v notify-send >/dev/null 2>&1; then
	notify-send "Bar Update" "New updates are available. Pull changes to update the bar."
fi
