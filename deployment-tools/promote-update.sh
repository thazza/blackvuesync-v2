#!/usr/bin/env bash
set -euo pipefail
umask 077

BASE="/opt/blackvuesync-v2"
REPO="$BASE/upstream"
STATE="$BASE/deployment"
READY="$STATE/update-ready"

exec 8>/run/lock/blackvue-update.lock
flock -n 8 || {
    echo "Another update operation is running."
    exit 1
}

[[ -f "$READY" ]] || {
    echo "No tested candidate available."
    exit 1
}

[[ "$(cat "$STATE/update-status")" == "ready" ]] || {
    echo "Candidate status is not ready."
    exit 1
}

mapfile -t CANDIDATE < "$READY"

[[ "${#CANDIDATE[@]}" -eq 6 ]]

VERSION="${CANDIDATE[0]}"
BRANCH="${CANDIDATE[1]}"
COMMIT="${CANDIDATE[2]}"
IMAGE="${CANDIDATE[3]}"
IMAGE_ID="${CANDIDATE[4]}"
BASE_COMMIT="${CANDIDATE[5]}"

cd "$REPO"

[[ "$(git branch --show-current)" == "production-custom" ]] || {
    echo "Switch to production-custom first."
    exit 1
}

[[ -z "$(git status --porcelain)" ]] || {
    echo "Git working tree is not clean."
    exit 1
}

[[ "$(git rev-parse HEAD)" == "$BASE_COMMIT" ]] || {
    echo "Production source has changed. Prepare candidate again."
    exit 1
}

[[ "$(git rev-parse "$BRANCH")" == "$COMMIT" ]] || {
    echo "Candidate branch has changed."
    exit 1
}

[[ "$(docker image inspect "$IMAGE" --format '{{.Id}}')" == "$IMAGE_ID" ]] || {
    echo "Candidate Docker image has changed."
    exit 1
}

git merge-base --is-ancestor HEAD "$COMMIT"

echo "Release: $VERSION"
echo "Candidate: $IMAGE"
echo "Commit: $COMMIT"
echo
read -r -p "Deploy this tested update? Type YES: " ANSWER

[[ "$ANSWER" == "YES" ]] || {
    echo "Deployment cancelled."
    exit 0
}

printf '%s\n' "deploying" > "$STATE/update-status"

if ! "$BASE/scripts/deploy.sh" "$IMAGE"; then
    printf '%s\n' "deployment-failed" > "$STATE/update-status"
    exit 1
fi

printf '%s\n' "deployed-source-pending" > "$STATE/update-status"

git merge --ff-only "$COMMIT"

printf '%s\n' "deployed-push-pending" > "$STATE/update-status"

git push fork production-custom

rm -f "$READY"
printf '%s\n' "deployed" > "$STATE/update-status"

echo "Production updated to $VERSION."
echo "Production source uploaded to GitHub."
