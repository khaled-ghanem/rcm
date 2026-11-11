#!/usr/bin/env bash
# Argument checks of scripts/server/teriaq-action, with bash only: docker, git and rsync are stubs on PATH that only
# record their calls, so nothing here touches Docker, a server or Control. Run: bash tests/server/teriaq_action_test.sh
# (tests/unit/server/test_teriaq_action_script.py runs it under pytest).
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$HERE/../.."
SCRIPT="$REPO/scripts/server/teriaq-action"
WORK="$(mktemp -d)"
trap 'rm -rf -- "$WORK"' EXIT
export TERIAQ_ROOT="$WORK/srv" TERIAQ_LOG_DIR="$WORK/logs" TERIAQ_READY_SECONDS=5
CALLS="$WORK/calls"
CODE="AbCdEfGhIjKlMnOpQrStUvWxYz012-_3"   # 32 characters, the shape of Control's enrollment code
mkdir -p "$WORK/bin" "$TERIAQ_ROOT/demo/app/docker/deployments/demo" "$TERIAQ_ROOT/bin"
printf 'RCM_JWT_SECRET=never-printed-demo\n' >"$TERIAQ_ROOT/demo/compose.env"
: >"$TERIAQ_ROOT/demo/app/docker/deployments/demo/compose.yml"
# recovery: provisioned and deployed (its deployment.env, secrets and the service template in app/)
mkdir -p "$TERIAQ_ROOT/recovery/app/docker/deployments/service"
printf 'RCM_DEPLOYMENT_NAME=teriaq-recovery\nRCM_SERVICE_DIR=%s\n' "$TERIAQ_ROOT/recovery" >"$TERIAQ_ROOT/recovery/deployment.env"
printf 'RCM_JWT_SECRET=never-printed-recovery\n' >"$TERIAQ_ROOT/recovery/compose.env"
: >"$TERIAQ_ROOT/recovery/app/docker/deployments/service/compose.yml"
printf '#!/usr/bin/env bash\necho "copied"\n' >"$TERIAQ_ROOT/recovery/app/docker/backup_db.sh"
chmod +x "$TERIAQ_ROOT/recovery/app/docker/backup_db.sh"
# claims: provisioned, never deployed
mkdir -p "$TERIAQ_ROOT/claims"
printf 'RCM_DEPLOYMENT_NAME=teriaq-claims\n' >"$TERIAQ_ROOT/claims/deployment.env"
for tool in docker git rsync; do
  printf '#!/usr/bin/env bash\necho "%s $*" >>"%s"\n[[ "$*" == "compose ps"* ]] && echo "api: Up 2 hours"\nexit 0\n' \
    "$tool" "$CALLS" >"$WORK/bin/$tool"
  chmod +x "$WORK/bin/$tool"
done
# docker also answers the restore drill: the image of the API, the restored copy's counts, the live counts
cat >"$WORK/bin/docker" <<EOF
#!/usr/bin/env bash
echo "docker \$*" >>"$CALLS"
case "\$*" in
  "compose ps"*) echo "api: Up 2 hours" ;;
  inspect*) echo "sha256:synthetic-image" ;;
  "run --rm --network none"*) echo '{"integrity": "ok", "tables": {"claims": 4, "tenants": 2}}' ;;
  "compose exec -T api python -c import json"*) echo '{"integrity": null, "tables": {"claims": 5, "tenants": 2}}' ;;
  *"privacy.purge --tenant hospital-held"*) echo "refused: the organization is under a retention hold" >&2; exit 2 ;;
  *"privacy.purge --tenant hospital-a --dry-run"*) echo '{"kind": "purge", "tenant": "hospital-a", "dry_run": true, "tables": {"claims": 3, "tenants": 1}, "rows": 4, "files": {"found": 2, "removed": 0, "failed": 0}, "backups": []}' ;;
  *"privacy.purge --tenant hospital-a --confirm hospital-a"*) echo '{"kind": "purge", "tenant": "hospital-a", "dry_run": false, "tables": {"claims": 3, "tenants": 1}, "rows": 4, "files": {"found": 2, "removed": 2, "failed": 0}, "backups": [{"name": "b.bin", "made": "2026-11-10", "ages_out": "2026-11-24"}]}' ;;
esac
exit 0
EOF
chmod +x "$WORK/bin/docker"
export PATH="$WORK/bin:$PATH"

passed=0 failed=0
ok() { passed=$((passed + 1)); }
bad() { failed=$((failed + 1)); echo "FAIL $*"; }
check() {  # expected exit code, a name, the arguments
  local want="$1" name="$2"
  shift 2
  : >"$CALLS"
  local out code
  out="$(bash "$SCRIPT" "$@" 2>&1)"
  code=$?
  if [[ "$code" == "$want" ]]; then ok; else bad "$name: exit $code, wanted $want: $out"; fi
  LAST_OUT="$out"
}
untouched() {  # a refusal never reaches docker, git or rsync
  if [[ -s "$CALLS" ]]; then bad "$1 called: $(cat "$CALLS")"; else ok; fi
}
called() {  # a line the stubs recorded
  grep -qx -- "$1" "$CALLS" && ok || bad "$2: no '$1' in: $(tr '\n' '|' <"$CALLS")"
}

check 2 "no arguments"
untouched "no arguments"
check 2 "one argument" status
check 2 "five arguments" deploy demo v1.2.3 "" extra
check 2 "an unknown action" rm demo
untouched "an unknown action"
check 2 "a command in the action" "status;id" demo
untouched "a command in the action"
check 2 "a shell command as the action" "bash -c id" demo
for bad in Demo "../etc" "demo/../recovery" "demo;id" '$(id)' a "$(printf 'x%.0s' {1..32})" "-demo" "demo " "" src bin \
    gateway other prior-auth "prior_auth;id" "recovery recovery"; do
  check 2 "deployment '$bad'" status "$bad"
  untouched "deployment '$bad'"
done
check 2 "a service that is not provisioned" status insights
untouched "a service that is not provisioned"
check 2 "deploy without a tag" deploy demo
for tag in v1.2 1.2.3 "v1.2.3;id" "v1.2.3 " "v1.2.3-rc1" "v01.2.x" "main" "\$(id)" "v1.2.3
id"; do
  check 2 "deploy tag '$tag'" deploy demo "$tag"
  untouched "deploy tag '$tag'"
done
check 2 "a tag on another action" restart demo v1.2.3
untouched "a tag on another action"
check 2 "a code on another action" restart demo "" "$CODE"
untouched "a code on another action"
check 2 "a code on deploy" deploy demo v1.2.3 "$CODE"
check 2 "demo-reset off the demo" demo-reset recovery
untouched "demo-reset off the demo"

# provision: a service and Control's 32-character code, nothing else
check 2 "provision without a code" provision recovery
for code in short "${CODE}x" "AbCdEfGhIjKlMnOpQrStUvWxYz012;id" "AbCdEfGhIjKlMnOpQrStUvWxYz01 2-_" '$(id)AbCdEfGhIjKlMnOpQrStUvWxYz01'; do
  check 2 "provision code '$code'" provision insights "" "$code"
  untouched "provision code '$code'"
done
check 2 "provision with a tag" provision insights v1.2.3 "$CODE"
check 2 "provision of the demo" provision demo "" "$CODE"
untouched "provision of the demo"
check 1 "provision without the read-only clone" provision insights "" "$CODE"
[[ "$LAST_OUT" == *"no read-only clone"* && ! -e "$TERIAQ_ROOT/insights/compose.env" ]] && ok || bad "clone: $LAST_OUT"
# with a clone (the repository's own init_env.py), the folder and secrets are made, then the enrollment needs https
mkdir -p "$TERIAQ_ROOT/src/.git" "$TERIAQ_ROOT/src/docker/products"
cp "$REPO/docker/products/init_env.py" "$TERIAQ_ROOT/src/docker/products/"
TERIAQ_CONTROL_URL="http://control.example" check 1 "provision with Control over plain http" provision insights "" "$CODE"
[[ "$LAST_OUT" == *"must be https"* ]] && ok || bad "https: $LAST_OUT"
[[ "$LAST_OUT" != *"$CODE"* && "$LAST_OUT" != *"RCM_"*"="* ]] && ok || bad "provision printed a secret: $LAST_OUT"
env="$TERIAQ_ROOT/insights/deployment.env"
grep -qx "RCM_DEPLOYMENT_NAME=teriaq-insights" "$env" && grep -qx "RCM_API_PORT=8112" "$env" \
  && grep -qx "RCM_WEB_MODE=insights" "$env" && grep -qx "COMPOSE_PROFILES=web" "$env" && ok || bad "deployment.env: $(cat "$env")"
[[ "$(stat -c %a "$TERIAQ_ROOT/insights/compose.env")" == 600 && "$(stat -c %a "$TERIAQ_ROOT/insights/reporter.env")" == 600 ]] \
  && ok || bad "secret files are not 600"
grep -q "^RCM_DATA_KEY=" "$TERIAQ_ROOT/insights/compose.env" && ok || bad "compose.env has no data key"
[[ -d "$TERIAQ_ROOT/insights/web-dist" && ! -e "$TERIAQ_ROOT/insights/agent.env" ]] && ok || bad "web-dist or agent.env"
before="$(sha256sum "$TERIAQ_ROOT/insights/compose.env")"
TERIAQ_CONTROL_URL="http://control.example" check 1 "a second provision keeps the secrets" provision insights "" "$CODE"
[[ "$(sha256sum "$TERIAQ_ROOT/insights/compose.env")" == "$before" && "$LAST_OUT" == *"secrets: kept"* ]] && ok || bad "kept: $LAST_OUT"

# retire: a provisioned service only
check 2 "retire the demo" retire demo
untouched "retire the demo"
check 2 "retire with a tag" retire recovery v1.2.3
check 2 "retire a service that was never provisioned" retire documentation
untouched "retire a service that was never provisioned"
check 1 "retire a service never deployed" retire claims
check 0 "retire" retire recovery
called "docker compose down" "retire"
[[ -f "$TERIAQ_ROOT/recovery/RETIRED" && "$LAST_OUT" == *"the folder stays at $TERIAQ_ROOT/recovery"* ]] && ok || bad "retire: $LAST_OUT"
[[ "$LAST_OUT" != *"never-printed"* ]] && ok || bad "retire printed a secret"

check 0 "status" status demo
called "docker compose ps --format {{.Service}}: {{.Status}}" "status"
[[ "$LAST_OUT" == *"api: Up 2 hours"* && "$LAST_OUT" != *"never-printed"* ]] && ok || bad "status output: $LAST_OUT"
check 0 "status of a service never deployed" status claims
[[ "$LAST_OUT" == *"not deployed yet"* ]] && ok || bad "status claims: $LAST_OUT"
check 0 "restart" restart demo
called "docker compose restart" "restart"
check 0 "restart a service" restart recovery
called "docker compose restart" "restart a service"
check 0 "demo-reset" demo-reset demo
called "docker compose restart reset" "reset"
check 1 "deploy a tag whose tree has no demo template" deploy demo v1.2.3
[[ "$LAST_OUT" == *"has no docker/deployments/demo"* ]] && ok || bad "template: $LAST_OUT"
mv "$TERIAQ_ROOT/src" "$WORK/src-aside"
check 1 "deploy without the read-only clone" deploy demo v1.2.3
[[ "$LAST_OUT" == *"no read-only clone"* ]] && ok || bad "clone: $LAST_OUT"
mv "$WORK/src-aside" "$TERIAQ_ROOT/src"

# backups and the restore drill: no tag, no code, counts and names only
check 2 "backups with a tag" backups demo v1.2.3
check 2 "restore-drill with a code" restore-drill demo "" "$CODE"
untouched "restore-drill with a code"
check 2 "restore-drill of a service never provisioned" restore-drill documentation
check 0 "backups when there are none" backups recovery
[[ "$LAST_OUT" == *'RESULT {"kind": "backups", "keep": 14, "files": []}'* ]] && ok || bad "no backups: $LAST_OUT"
check 1 "restore-drill without a backup" restore-drill recovery
[[ "$LAST_OUT" == *"no backup copy to drill"* ]] && ok || bad "drill without backup: $LAST_OUT"
mkdir -p "$TERIAQ_ROOT/recovery/backups"
echo old >"$TERIAQ_ROOT/recovery/backups/rcm-20261101T000000Z.db"; touch -d "2026-11-01" "$TERIAQ_ROOT/recovery/backups/rcm-20261101T000000Z.db"
echo new >"$TERIAQ_ROOT/recovery/backups/rcm-20261110T000000Z.db"; touch -d "2026-11-10" "$TERIAQ_ROOT/recovery/backups/rcm-20261110T000000Z.db"
check 0 "backups" backups recovery
[[ "$LAST_OUT" == *'"files": [{"name": "rcm-20261110T000000Z.db"'*'{"name": "rcm-20261101T000000Z.db"'* ]] && ok \
  || bad "backups newest first: $LAST_OUT"
check 0 "restore-drill" restore-drill recovery
grep -q -- "docker run --rm --network none --read-only" "$CALLS" && ! grep -q -- " -p " "$CALLS" && ok || bad "throwaway not isolated: $(cat "$CALLS")"
[[ -z "$(ls -d "$TERIAQ_ROOT"/recovery/.drill-* 2>/dev/null)" ]] && ok || bad "the restored copy was left behind"
[[ "$LAST_OUT" == *"drill: ok"* && "$LAST_OUT" == *'"backup": "rcm-20261110T000000Z.db", "ok": true'* ]] && ok || bad "drill: $LAST_OUT"
[[ "$LAST_OUT" == *'"claims": [4, 5]'* && "$LAST_OUT" == *"tables whose count differs from live: 1"* ]] && ok || bad "drill counts: $LAST_OUT"

# purge-org: an organization's tenant id, nothing else; counts only
check 2 "purge-org without a tenant" purge-org recovery
for tenant in "Hospital-A" "hospital a" "hospital-a;id" '$(id)' "-a" "a" "hospital-a-" "../x" "hospital_a$(printf 'x%.0s' {1..70})"; do
  check 2 "purge-org tenant '$tenant'" purge-org recovery "" "" "$tenant"
  untouched "purge-org tenant '$tenant'"
done
check 2 "a tenant on another action" restart recovery "" "" hospital-a
untouched "a tenant on another action"
check 2 "purge-org with a tag" purge-org recovery v1.2.3 "" hospital-a
check 0 "purge-org" purge-org recovery "" "" hospital-a
grep -q "privacy.purge --tenant hospital-a --dry-run" "$CALLS" && grep -q "privacy.purge --tenant hospital-a --confirm hospital-a" "$CALLS" \
  && [[ "$(grep -n "dry-run" "$CALLS" | cut -d: -f1)" -lt "$(grep -n -- "--confirm" "$CALLS" | cut -d: -f1)" ]] && ok || bad "dry run before purge: $(cat "$CALLS")"
[[ "$LAST_OUT" == *"dry run: 4 rows in 2 tables, 2 files"* && "$LAST_OUT" == *"purged: 4 rows in 2 tables; files removed 2, failed 0"* ]] \
  && ok || bad "purge output: $LAST_OUT"
[[ "$LAST_OUT" == *'"host_backups": [{"name": "rcm-20261110T000000Z.db"'* && "$LAST_OUT" == *'"ages_out": "2026-11-24"'* ]] \
  && ok || bad "purge backups: $LAST_OUT"
check 1 "purge-org the deployment refuses" purge-org recovery "" "" hospital-held
[[ "$LAST_OUT" == "refused: the organization is under a retention hold" ]] && ok || bad "refusal: $LAST_OUT"
! grep -q -- "--confirm hospital-held" "$CALLS" && ok || bad "purged after a refused dry run"

# one action at a time per deployment
mkdir -p "$TERIAQ_LOG_DIR"
exec 8>"$TERIAQ_LOG_DIR/.demo.lock"
flock -n 8
check 3 "a second action while one runs" restart demo
untouched "a second action while one runs"
check 0 "another deployment meanwhile" restart recovery
exec 8>&-
check 0 "the same deployment after it" restart demo

echo "teriaq-action: $passed passed, $failed failed"
[[ "$failed" == 0 ]]
