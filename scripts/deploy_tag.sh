#!/usr/bin/env bash
# Deploy one tagged release of one deployment, on the server that runs it (docs/OPERATIONS.md, "Deploying a tag").
#
#   scripts/deploy_tag.sh <tag> <deployment> [compose file]
#
# <tag>         a release tag (v*). A branch, a bare commit or a commit with no tag is refused.
# <deployment>  a folder under RCM_DEPLOY_ROOT (default /srv/teriaq) holding compose.env: the compose variables of
#               that deployment (RCM_DEPLOYMENT_NAME, RCM_PRODUCT_PROFILE, RCM_ENV_FILE, ports, COMPOSE_PROFILES).
#               The private env file it names is read by Docker only; this script never prints either file.
# [compose]     default docker/products/compose.yml; Control: docker/products/control.yml.
#
# It refuses a dirty checkout, checks out the tag (detached), builds the image tagged by the commit, takes a backup
# when the deployment is running, restarts the compose project and waits for the API's health check. The previous
# image stays tagged by its commit: deploying the previous tag again is the rollback.
set -euo pipefail

main() {
  if [[ $# -lt 2 || $# -gt 3 ]]; then
    echo "usage: $0 <tag> <deployment> [compose file]" >&2
    return 2
  fi
  local tag="$1" deployment="$2" compose="${3:-docker/products/compose.yml}"
  local root="${RCM_DEPLOY_ROOT:-/srv/teriaq}"
  local repo
  repo="$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --show-toplevel)"
  cd "$repo"

  if [[ ! "$deployment" =~ ^[a-z0-9][a-z0-9_-]*$ ]]; then
    echo "refused: a deployment name is lower-case letters, digits, - and _" >&2
    return 2
  fi
  local settings="$root/$deployment/compose.env"
  if [[ ! -f "$settings" ]]; then
    echo "refused: $settings does not exist" >&2
    return 2
  fi
  if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
    echo "refused: the checkout has uncommitted changes" >&2
    return 1
  fi

  git fetch --quiet --tags origin
  if [[ ! "$tag" =~ ^v[0-9A-Za-z._-]+$ ]] || ! git rev-parse --quiet --verify "refs/tags/$tag" > /dev/null; then
    echo "refused: $tag is not a release tag (v*) of this repository" >&2
    return 1
  fi
  local commit
  commit="$(git rev-parse --short=12 "refs/tags/$tag^{commit}")"

  git -c advice.detachedHead=false checkout --quiet --detach "refs/tags/$tag"
  echo "deploying $tag ($commit) to $deployment with $compose"

  local -a dc=(docker compose --env-file "$settings" -f "$compose")
  export RCM_IMAGE_TAG="$commit"
  "${dc[@]}" build api

  # a backup first, while the running version still owns the database
  if [[ -n "$("${dc[@]}" ps --quiet --status running api 2> /dev/null)" ]]; then
    local module="rcm.platform.operations.backups"
    [[ "$compose" == *control* ]] && module="rcm.control.backups"
    "${dc[@]}" exec -T api python -m "$module" create > /dev/null
    echo "backup taken"
  fi

  "${dc[@]}" up --detach --no-build --remove-orphans
  local container state
  container="$("${dc[@]}" ps --quiet api)"
  for _ in $(seq 1 36); do
    state="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$container")"
    if [[ "$state" == "healthy" ]]; then
      echo "$deployment runs $tag ($commit)"
      return 0
    fi
    sleep 5
  done
  echo "the API is not healthy after 180 s (state: $state); the previous image is teriaq-product-api:<its commit>" >&2
  return 1
}

# a function read whole before it runs: the checkout above replaces this file on disk
main "$@"
