#!/usr/bin/env bash
set -euo pipefail

: "${DEPLOY_HOST:?DEPLOY_HOST is required}"
: "${DEPLOY_USER:?DEPLOY_USER is required}"
: "${DOCKER_IMAGE:?DOCKER_IMAGE is required}"
: "${BITBUCKET_COMMIT:?BITBUCKET_COMMIT is required}"

DEPLOY_PATH="${DEPLOY_PATH:-/opt/bugsy/main_server}"
IMAGE_TAG="${BITBUCKET_COMMIT}"
SSH_TARGET="${DEPLOY_USER}@${DEPLOY_HOST}"
REMOTE_COMPOSE_PATH="${DEPLOY_PATH%/}/docker-compose.yml"

ssh "$SSH_TARGET" "mkdir -p '$DEPLOY_PATH'"
scp main_server/docker-compose.prod.yml "$SSH_TARGET:$REMOTE_COMPOSE_PATH"

remote_env="$(printf 'DEPLOY_PATH=%q DOCKER_IMAGE=%q IMAGE_TAG=%q' "$DEPLOY_PATH" "$DOCKER_IMAGE" "$IMAGE_TAG")"

ssh "$SSH_TARGET" "$remote_env bash -s" <<'REMOTE_SCRIPT'
set -euo pipefail

cd "$DEPLOY_PATH"

if [ ! -f .env ]; then
  echo "Missing $DEPLOY_PATH/.env on the deployment server." >&2
  echo "Create it from main_server/.env.example before running the deployment." >&2
  exit 1
fi

docker network inspect bugsy_net >/dev/null 2>&1 || docker network create bugsy_net >/dev/null

tmp_env="$(mktemp)"
grep -v -E '^(DOCKER_IMAGE|IMAGE_TAG)=' .env > "$tmp_env" || true
{
  printf '\n'
  printf 'DOCKER_IMAGE=%s\n' "$DOCKER_IMAGE"
  printf 'IMAGE_TAG=%s\n' "$IMAGE_TAG"
} >> "$tmp_env"
mv "$tmp_env" .env

docker compose -f docker-compose.yml pull app
docker compose -f docker-compose.yml up -d --remove-orphans
docker image prune -f --filter "until=168h" >/dev/null || true
REMOTE_SCRIPT
