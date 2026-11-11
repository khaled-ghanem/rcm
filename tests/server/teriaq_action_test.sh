#!/usr/bin/env bash
# Argument checks of scripts/server/teriaq-action, with bash only: docker, git and rsync are stubs on PATH that only
# record their calls, so nothing here touches Docker or a server. Run: bash tests/server/teriaq_action_test.sh
# (tests/unit/server/test_teriaq_action_script.py runs it under pytest).
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="$HERE/../../scripts/server/teriaq-action"
WORK="$(mktemp -d)"
trap 'rm -rf -- "$WORK"' EXIT
export TERIAQ_ROOT="$WORK/srv" TERIAQ_LOG_DIR="$WORK/logs" TERIAQ_READY_SECONDS=5
CALLS="$WORK/calls"
mkdir -p "$WORK/bin" "$TERIAQ_ROOT/demo/app/docker/deployments/demo" "$TERIAQ_ROOT/other/app/docker/deployments/other" \
  "$TERIAQ_ROOT/src" "$TERIAQ_ROOT/bin"
for name in demo other; do
  printf 'RCM_JWT_SECRET=never-printed-%s\n' "$name" >"$TERIAQ_ROOT/$name/compose.env"
  : >"$TERIAQ_ROOT/$name/app/docker/deployments/$name/compose.yml"
done
for tool in docker git rsync; do
  printf '#!/usr/bin/env bash\necho "%s $*" >>"%s"\n[[ "$*" == "compose ps"* ]] && echo "api: Up 2 hours"\nexit 0\n' \
    "$tool" "$CALLS" >"$WORK/bin/$tool"
  chmod +x "$WORK/bin/$tool"
done
export PATH="$WORK/bin:$PATH"

passed=0 failed=0
check() {  # expected exit code, a name, the arguments
  local want="$1" name="$2"
  shift 2
  : >"$CALLS"
  local out code
  out="$(bash "$SCRIPT" "$@" 2>&1)"
  code=$?
  if [[ "$code" == "$want" ]]; then
    passed=$((passed + 1))
  else
    failed=$((failed + 1))
    echo "FAIL $name: exit $code, wanted $want: $out"
  fi
  LAST_OUT="$out"
}
untouched() {  # a refusal never reaches docker, git or rsync
  if [[ -s "$CALLS" ]]; then failed=$((failed + 1)); echo "FAIL $1 called: $(cat "$CALLS")"; else passed=$((passed + 1)); fi
}

check 2 "no arguments"
untouched "no arguments"
check 2 "one argument" status
check 2 "four arguments" deploy demo v1.2.3 extra
check 2 "an unknown action" rm demo
untouched "an unknown action"
check 2 "a command in the action" "status;id" demo
untouched "a command in the action"
check 2 "a shell command as the action" "bash -c id" demo
for bad in Demo "../etc" "demo/../other" "demo;id" '$(id)' a "$(printf 'x%.0s' {1..32})" "-demo" "demo " "" src bin; do
  check 2 "deployment '$bad'" status "$bad"
  untouched "deployment '$bad'"
done
check 2 "a deployment that is not a folder" status missing
untouched "a deployment that is not a folder"
check 2 "deploy without a tag" deploy demo
for tag in v1.2 1.2.3 "v1.2.3;id" "v1.2.3 " "v1.2.3-rc1" "v01.2.x" "main" "\$(id)" "v1.2.3
id"; do
  check 2 "deploy tag '$tag'" deploy demo "$tag"
  untouched "deploy tag '$tag'"
done
check 2 "a tag on another action" restart demo v1.2.3
untouched "a tag on another action"
check 2 "demo-reset off the demo" demo-reset other
untouched "demo-reset off the demo"

check 0 "status" status demo
grep -q "^docker compose ps" "$CALLS" && passed=$((passed + 1)) || { failed=$((failed + 1)); echo "FAIL status: no compose ps"; }
[[ "$LAST_OUT" == *"api: Up 2 hours"* && "$LAST_OUT" != *"never-printed"* ]] && passed=$((passed + 1)) \
  || { failed=$((failed + 1)); echo "FAIL status output: $LAST_OUT"; }
check 0 "restart" restart demo
grep -q "^docker compose restart$" "$CALLS" && passed=$((passed + 1)) || { failed=$((failed + 1)); echo "FAIL restart: $(cat "$CALLS")"; }
check 0 "demo-reset" demo-reset demo
grep -q "^docker compose restart reset$" "$CALLS" && passed=$((passed + 1)) || { failed=$((failed + 1)); echo "FAIL reset: $(cat "$CALLS")"; }
check 1 "deploy without the read-only clone" deploy demo v1.2.3
[[ "$LAST_OUT" == *"no read-only clone"* ]] && passed=$((passed + 1)) || { failed=$((failed + 1)); echo "FAIL clone: $LAST_OUT"; }

# one action at a time per deployment
mkdir -p "$TERIAQ_LOG_DIR"
exec 8>"$TERIAQ_LOG_DIR/.demo.lock"
flock -n 8
check 3 "a second action while one runs" restart demo
untouched "a second action while one runs"
check 0 "another deployment meanwhile" restart other
exec 8>&-
check 0 "the same deployment after it" restart demo

echo "teriaq-action: $passed passed, $failed failed"
[[ "$failed" == 0 ]]
