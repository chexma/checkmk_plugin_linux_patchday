#!/usr/bin/env bash
# Run the agent plugin linux_patch_day.sh on real distributions in Docker.
# Needs Docker, so it runs on the host (Mac), not in the devcontainer.
#
#   tools/test-distros.sh                 # all images below
#   tools/test-distros.sh ubuntu:24.04    # only the given images
#
# For each image: plugin output before and after a real package upgrade, the
# fast path (state file only), output after deleting the logs (must keep the
# runs), runtime with and without state file. Also prints what the open
# assumptions depend on: ID/ID_LIKE, dnf database path, archive formats.
set -Eeuo pipefail

cd "$(dirname "$0")/.."
AGENTS_DIR="$PWD/plugins/linux_patch_day/agents"

# Not listed: Ubuntu (18.04, 22.04, 24.04, 26.04 verified on real servers,
# 20.04 assumed in between) and Oracle Linux 9 (9.9 verified). Give them as
# arguments to test them anyway.
IMAGES=(
    oraclelinux:8
    oraclelinux:10
    registry.suse.com/bci/bci-base:15.7
    registry.suse.com/bci/bci-base:16.0
)
[[ $# -gt 0 ]] && IMAGES=("$@")

# Runs inside the container as root
read -r -d '' SCENARIO <<'EOF' || true
set -u
P=/plugin/linux_patch_day.sh
export MK_VARDIR=/tmp/mk/var MK_CONFDIR=/tmp/mk/conf
mkdir -p "$MK_VARDIR" "$MK_CONFDIR"

updates() { bash "$P" | grep '^update|' | sort; }
elapsed() {
    local start end
    start=$(date +%s%N); bash "$P" >/dev/null; end=$(date +%s%N)
    echo "$(( (end - start) / 1000000 )) ms"
}

echo "--- os-release"
grep -E '^(ID|ID_LIKE|VERSION_ID)=' /etc/os-release
command -v awk >/dev/null || echo "NOTE: no awk in the image"
command -v zypper >/dev/null && ! command -v awk >/dev/null && zypper -n -q in gawk >/dev/null

echo "--- before upgrade"
bash "$P"

echo "--- upgrade"
if command -v apt-get >/dev/null; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get -qq update && apt-get -y -qq upgrade >/dev/null
    LOGS="/var/log/apt/history.log*"
elif command -v zypper >/dev/null; then
    zypper -n -q up >/dev/null
    LOGS="/var/log/zypp/history*"
else
    dnf -y -q upgrade >/dev/null
    LOGS=""
    ls -l /var/lib/dnf/
fi
ls -l /var/log/apt /var/log/zypp 2>/dev/null

echo "--- after upgrade (no state file yet: $(elapsed))"
rm -f "$MK_VARDIR/linux_patch_day.state"
bash "$P"
after=$(updates)
echo "fast path: $(elapsed)"

result=PASS
[ -n "$after" ] || { echo "NOTE: no patch run found (image already up to date?)"; result=CHECK; }

if [ -n "$LOGS" ]; then
    echo "--- after deleting the logs"
    rm -f $LOGS
    bash "$P"
    [ "$(updates)" = "$after" ] || { echo "FAIL: runs lost after deleting the logs"; result=FAIL; }
fi

[ "$(bash "$P" | sed -n 2p | cut -d'|' -f3)" = ok ] || { echo "FAIL: status not ok"; result=FAIL; }
echo "RESULT $result"
EOF

summary=()
for image in "${IMAGES[@]}"; do
    echo "=================== $image"
    out=$(docker run --rm -i -v "$AGENTS_DIR:/plugin:ro" "$image" bash -s <<<"$SCENARIO" 2>&1) || true
    echo "$out"
    summary+=("$image: $(grep -o 'RESULT .*' <<<"$out" || echo 'RESULT ERROR')")
done

echo "=================== summary"
printf '%s\n' "${summary[@]}"
