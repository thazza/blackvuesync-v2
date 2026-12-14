#!/usr/bin/env bash
set -euo pipefail
umask 077

BASE="/opt/blackvuesync-v2"
REPO="$BASE/upstream"
STATE="$BASE/deployment"
SCRIPTS="$BASE/scripts"

mkdir -p "$STATE"

exec 8>/run/lock/blackvue-update.lock
flock -n 8 || {
    echo "Another update operation is running."
    exit 1
}

WORKTREE=""

set_status() {
    printf '%s\n' "$1" > "$STATE/update-status.tmp"
    mv "$STATE/update-status.tmp" "$STATE/update-status"
}

cleanup() {
    local rc=$?

    if [[ -n "$WORKTREE" && -d "$WORKTREE" ]]; then
        git -C "$REPO" worktree remove --force "$WORKTREE" || true
    fi

    if [[ "$rc" -ne 0 ]]; then
        set_status "failed"
    fi
}

trap cleanup EXIT

set_status "checking"

git -C "$REPO" fetch origin --tags --prune

LATEST=$(git -C "$REPO" tag \
    --merged origin/main \
    --list 'v[0-9]*' \
    --sort=-version:refname |
    grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' |
    sed -n '1p')

[[ -n "$LATEST" ]] || {
    echo "No stable upstream release found."
    exit 1
}

BASE_COMMIT=$(git -C "$REPO" rev-parse production-custom)
UPSTREAM_COMMIT=$(git -C "$REPO" rev-parse "$LATEST^{commit}")

echo "Production source: $BASE_COMMIT"
echo "Latest release: $LATEST"

if git -C "$REPO" merge-base \
    --is-ancestor "$UPSTREAM_COMMIT" "$BASE_COMMIT"; then

    rm -f "$STATE/update-ready"
    set_status "up-to-date"
    echo "Production source already includes $LATEST."
    exit 0
fi

BRANCH="candidate-${LATEST}-${BASE_COMMIT:0:12}-${UPSTREAM_COMMIT:0:12}"

WORKTREE=$(mktemp -d /var/tmp/blackvue-build.XXXXXX)
rmdir "$WORKTREE"

set_status "merging"

if git -C "$REPO" show-ref \
    --verify --quiet "refs/heads/$BRANCH"; then

    git -C "$REPO" worktree add \
        --detach "$WORKTREE" "$BRANCH"
else
    git -C "$REPO" worktree add \
        --detach "$WORKTREE" "$BASE_COMMIT"

    if ! git -C "$WORKTREE" merge --no-edit "$UPSTREAM_COMMIT"; then
        git -C "$WORKTREE" status \
            > "$STATE/merge-conflict.log"

        git -C "$WORKTREE" diff --name-only --diff-filter=U \
            >> "$STATE/merge-conflict.log"

        git -C "$WORKTREE" merge --abort || true

        echo "Merge conflict detected."
        cat "$STATE/merge-conflict.log"
        exit 1
    fi

    git -C "$WORKTREE" branch "$BRANCH"
fi

COMMIT=$(git -C "$WORKTREE" rev-parse HEAD)
IMAGE="blackvuesync-v2:candidate-${COMMIT:0:12}"

git -C "$WORKTREE" merge-base \
    --is-ancestor "$BASE_COMMIT" "$COMMIT"

git -C "$WORKTREE" merge-base \
    --is-ancestor "$UPSTREAM_COMMIT" "$COMMIT"

set_status "building"

docker build --pull \
    --label "org.opencontainers.image.revision=$COMMIT" \
    --label "org.opencontainers.image.version=$LATEST" \
    -t "$IMAGE" "$WORKTREE"

set_status "testing"

"$SCRIPTS/test-image.sh" "$IMAGE"

IMAGE_ID=$(docker image inspect "$IMAGE" \
    --format '{{.Id}}')

set_status "uploading"

git -C "$REPO" push fork \
    "refs/heads/$BRANCH:refs/heads/$BRANCH"

printf '%s\n' \
    "$LATEST" \
    "$BRANCH" \
    "$COMMIT" \
    "$IMAGE" \
    "$IMAGE_ID" \
    "$BASE_COMMIT" \
    > "$STATE/update-ready.tmp"

mv "$STATE/update-ready.tmp" "$STATE/update-ready"

set_status "ready"

echo "========================================"
echo "UPDATE READY FOR APPROVAL"
echo "Release: $LATEST"
echo "Commit: $COMMIT"
echo "Image: $IMAGE"
echo "GitHub branch: $BRANCH"
echo "Production has not been changed."
echo "========================================"
