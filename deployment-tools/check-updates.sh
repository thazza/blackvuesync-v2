#!/usr/bin/env bash

set -euo pipefail

REPO="/opt/blackvuesync-v2/upstream"

cd "$REPO"

echo "=========================================="
echo "BlackVue Sync v2 - Upstream Update Check"
echo "Checked: $(date -Is)"
echo "=========================================="

git fetch origin --tags --prune

BASE=$(git merge-base production-custom origin/main)

LATEST_TAG=$(git tag \
    --merged origin/main \
    --list 'v[0-9]*' \
    --sort=-version:refname | head -n 1)

PENDING=$(git rev-list --count production-custom..origin/main)

echo "Local custom commit: $(git rev-parse --short production-custom)"
echo "Upstream commit:     $(git rev-parse --short origin/main)"
echo "Latest release:      ${LATEST_TAG:-Unknown}"
echo "Pending commits:     $PENDING"

if [ "$PENDING" -eq 0 ]; then
    echo "STATUS: UP TO DATE"
else
    echo "STATUS: UPDATES AVAILABLE"

    echo
    echo "New upstream commits:"
    git log production-custom..origin/main \
        --oneline

    echo
    echo "Upstream changed files:"
    git diff --stat "$BASE" origin/main

    echo
    echo "Potentially conflicting files:"

    comm -12 \
        <(git diff --name-only "$BASE" production-custom | sort) \
        <(git diff --name-only "$BASE" origin/main | sort)
fi

echo
echo "=========================================="
