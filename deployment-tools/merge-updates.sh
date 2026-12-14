#!/usr/bin/env bash

set -euo pipefail

cd /opt/blackvuesync-v2/upstream

if [[ -n "$(git status --porcelain)" ]]; then
    echo "ERROR: Git working tree is not clean."
    exit 1
fi

git fetch origin --tags --prune

LATEST=$(git tag --merged origin/main \
    --list 'v[0-9]*' \
    --sort=-version:refname | sed -n '1p')

if [[ -z "$LATEST" ]]; then
    echo "ERROR: No upstream release found."
    exit 1
fi

echo "Latest upstream release: $LATEST"

if git merge-base --is-ancestor "$LATEST" production-custom; then
    echo "Production source already includes $LATEST."
    exit 0
fi

BRANCH="update-candidate-$LATEST"

if git show-ref --verify --quiet "refs/heads/$BRANCH"; then
    echo "Candidate branch already exists: $BRANCH"
    exit 1
fi

git switch -c "$BRANCH" production-custom

if ! git merge --no-edit "$LATEST"; then
    echo "MERGE CONFLICT DETECTED"
    git status
    echo "Resolve conflicts or run git merge --abort."
    exit 1
fi

echo "Upstream merge completed."
echo "Candidate branch: $BRANCH"
echo "Review, build and test before deploying."
