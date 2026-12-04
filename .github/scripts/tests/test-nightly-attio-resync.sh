#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
SCRIPT="$SCRIPT_DIR/../nightly-attio-resync.sh"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

cat > "$TMP/aws" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$*" >> "${AWS_CALLS_FILE:?}"
case "$1 $2" in
  "ssm describe-instance-information") printf 'Online\n' ;;
  "ssm send-command") printf 'cmd-123\n' ;;
  "ssm get-command-invocation")
    if [[ "$*" == *"--query Status"* ]]; then printf '%s\n' "${STUB_STATUS:-Success}";
    elif [[ "$*" == *"StandardOutputContent"* ]]; then printf '%s\n' "${STUB_STDOUT:-sync output}";
    else printf 'sync error\n'; fi
    ;;
esac
EOF
chmod +x "$TMP/aws"

export PATH="$TMP:$PATH"
export AWS_CALLS_FILE="$TMP/calls"
export NIGHTLY_SYNC_SLEEP=0

"$SCRIPT" i-123 42 /wusool/prod/toolkit

grep -q 'ssm describe-instance-information' "$AWS_CALLS_FILE"
grep -q 'ssm send-command' "$AWS_CALLS_FILE"
grep -q 'CloudWatchOutput' "$AWS_CALLS_FILE"
grep -q 'memory' "$AWS_CALLS_FILE"
grep -q 'toolkit-nightly-attio-resync' "$AWS_CALLS_FILE"
grep -q 'executionTimeout' "$AWS_CALLS_FILE"
grep -q 'timeout-seconds 120' "$AWS_CALLS_FILE"

# The app container is located by Compose label, never by exact container name
# -- the name carries a project/index suffix and silently matched nothing for
# ten nights (2026-09-03 to 2026-09-12).
grep -q 'com.docker.compose.service=toolkit' "$AWS_CALLS_FILE"
! grep -qF 'name=^/toolkit$' "$AWS_CALLS_FILE"

# A core gap above threshold fails the run and says so, so the notify step can name it.
GAP_OUTPUT="$TMP/github_output"
export STUB_STATUS=Failed STUB_STDOUT='{"passed": false}'
if GITHUB_OUTPUT="$GAP_OUTPUT" "$SCRIPT" i-123 43 /wusool/prod/toolkit; then
  echo 'a failed core gap run must fail the script' >&2
  exit 1
fi
grep -q 'core_gap=true' "$GAP_OUTPUT"
unset STUB_STATUS STUB_STDOUT

echo 'nightly workflow orchestration test passed'
