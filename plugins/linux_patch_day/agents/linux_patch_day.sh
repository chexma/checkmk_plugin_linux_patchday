#!/bin/bash
# Checkmk agent plugin linux_patch_day: the patch runs of a Linux host.
#
# A patch run is a package manager run that upgraded at least one installed
# package (pure installs do not count). Sources: apt history (Debian, Ubuntu),
# zypp history (SUSE), dnf history database (RHEL, Oracle Linux).
#
# Configuration $MK_CONFDIR/linux_patch_day.cfg (read line by line, never
# sourced):
#   updatecount=10       number of runs to report
#   exclude=<prefix>     packages to ignore, may be repeated. Without the file
#                        check-mk-agent is excluded.
#
# Output (times as epoch, result codes as in windows_patch_day:
# 2 Succeeded, 3 Succeeded with Errors, 4 Failed, 5 Aborted):
#   <<<linux_patch_day:sep(124)>>>
#   info|<apt|zypp|dnf>|<ok|error>|<message>
#   update|<epoch>|<result>|<upgraded packages>|<command>
#   baseline|<epoch>     only without a successful run: estimated date of the
#                        last patch run (newest package), frozen once made
#
# The runs are also kept in $MK_VARDIR/linux_patch_day.state, so they survive
# rotated or deleted logs. If no source changed since that file was written,
# only the file is printed.
#
# LINUX_PATCH_DAY_ROOT is a path prefix for tests only.

export LC_ALL=C

ROOT="${LINUX_PATCH_DAY_ROOT:-}"
MK_CONFDIR="${MK_CONFDIR:-/etc/check_mk}"
CONFIG_FILE="$MK_CONFDIR/linux_patch_day.cfg"

UPDATECOUNT=10
EXCLUDES=""
MESSAGES=""
STATUS="ok"

# Two runs with the same command at most this far apart are one run
# (unattended-upgrades splits its runs into many small ones).
MERGE_GAP=1800

note() {
    MESSAGES="${MESSAGES:+$MESSAGES; }$1"
}

fail() {
    STATUS="error"
    note "$1"
}

read_config() {
    local line key value have_config=""
    if [ -r "$CONFIG_FILE" ]; then
        have_config=1
        while IFS= read -r line || [ -n "$line" ]; do
            line="${line%$'\r'}"
            key="${line%%=*}"
            value="${line#*=}"
            [ "$key" = "$line" ] && continue
            case "$key" in
                updatecount)
                    case "$value" in
                        '' | *[!0-9]*) ;;
                        *) UPDATECOUNT=$((10#$value)) ;;
                    esac
                    ;;
                exclude)
                    value="${value//[[:space:]]/}"
                    [ -n "$value" ] && EXCLUDES="$EXCLUDES $value"
                    ;;
            esac
        done <"$CONFIG_FILE"
    fi
    [ -z "$have_config" ] && EXCLUDES="check-mk-agent"
    [ "$UPDATECOUNT" -lt 1 ] && UPDATECOUNT=1
}

detect_package_manager() {
    local os_id="" id_like="" word
    if [ -r "$ROOT/etc/os-release" ]; then
        os_id=$(sed -n 's/^ID=["'\'']\{0,1\}\([^"'\'']*\).*/\1/p' "$ROOT/etc/os-release")
        id_like=$(sed -n 's/^ID_LIKE=["'\'']\{0,1\}\([^"'\'']*\).*/\1/p' "$ROOT/etc/os-release")
    fi
    for word in $os_id $id_like; do
        case "$word" in
            debian | ubuntu) echo apt && return ;;
            suse | sles | sled | opensuse*) echo zypp && return ;;
            rhel | fedora | centos | ol | rocky | almalinux) echo dnf && return ;;
        esac
    done
    if [ -e "$ROOT/usr/bin/dnf" ] || [ -e "$ROOT/var/lib/dnf/history.sqlite" ]; then
        echo dnf
    elif [ -e "$ROOT/usr/bin/zypper" ] || [ -d "$ROOT/var/log/zypp" ]; then
        echo zypp
    elif [ -e "$ROOT/usr/bin/apt-get" ] || [ -d "$ROOT/var/log/apt" ]; then
        echo apt
    fi
}

# Rotated copies of a log, oldest first: <log>.1, <log>.2.gz, <log>-20261201.xz, ...
archives() {
    local log="$1" file
    for file in "$log".* "$log"-*; do
        [ -f "$file" ] && printf '%s %s\n' "$(stat -c %Y "$file")" "$file"
    done | sort -n | cut -d' ' -f2-
}

# Print a (possibly compressed) log file
read_log() {
    local file="$1" tool
    case "$file" in
        *.gz) tool=gzip ;;
        *.xz) tool=xz ;;
        *.bz2) tool=bzip2 ;;
        *.zst) tool=zstd ;;
        *)
            cat -- "$file"
            return
            ;;
    esac
    if command -v "$tool" >/dev/null 2>&1; then
        "$tool" -dc -- "$file"
    else
        note "cannot read $file: $tool is missing"
    fi
}

# The current log and its archives, oldest first; with "all" all archives,
# otherwise only the youngest. Fails if the current log is not readable.
read_logs() {
    local log="$1" which="$2" files file
    files=$(archives "$log")
    [ "$which" = all ] || files=$(printf '%s\n' "$files" | tail -n 1)
    if [ -e "$log" ] && [ ! -r "$log" ]; then
        fail "cannot read $log"
        return 1
    fi
    for file in $files "$log"; do
        [ -r "$file" ] && read_log "$file"
    done
    return 0
}

# Local log times (YYYY-MM-DD HH:MM:SS in field 2) to epoch, with one call of date
to_epoch() {
    local records epochs
    records=$(cat)
    [ -n "$records" ] || return 0
    epochs=$(printf '%s\n' "$records" | cut -d'|' -f2 | date -f - +%s) || return 1
    printf '%s\n' "$records" | awk -F'|' -v epochs="$epochs" '
        BEGIN { n = split(epochs, e, "\n") }
        { $2 = e[NR]; out = $1; for (i = 2; i <= NF; i++) out = out "|" $i; print out }'
}

# Shared awk code: excluded(name), clean(command)
AWK_LIB='
function excluded(name,    i, n, p) {
    n = split(EXCLUDES, p, " ")
    for (i = 1; i <= n; i++)
        if (index(name, p[i]) == 1) return 1
    return 0
}
function clean(cmd) {
    gsub(/\|/, "/", cmd)
    gsub(/[\t\r]/, " ", cmd)
    return substr(cmd, 1, 100)
}
function valid_time(t) {
    return t ~ /^[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9]$/
}
'

# apt history: one block per apt run, from Start-Date to End-Date. A block
# counts with upgraded packages if its command is an update: upgrade,
# full-upgrade, dist-upgrade, safe-upgrade or --only-upgrade (as any word, as
# option values can come first), unattended-upgrade, or no command at all
# (update-manager, PackageKit and other python-apt tools write none). An
# "apt install" that pulls in a newer dependency is no patch run.
# Prints run|<local time>|<result>|<count>|<command> and cover|<local time>.
parse_apt() {
    awk -v EXCLUDES="$EXCLUDES" "$AWK_LIB"'
    function updating(cmd,    w, n, i, prog) {
        n = split(cmd, w, " ")
        if (n == 0) return 1
        prog = w[1]; sub(/.*\//, "", prog)
        if (prog ~ /^unattended-upgrades?$/) return 1
        for (i = 2; i <= n; i++)
            if (w[i] ~ /^(upgrade|full-upgrade|dist-upgrade|safe-upgrade|--only-upgrade)$/)
                return 1
        return 0
    }
    function flush() {
        if (start != "" && count > 0 && updating(cmd))
            print "run|" start "|" result "|" count "|" clean(cmd)
        start = ""; count = 0
    }
    /^Start-Date: / {
        flush()
        t = substr($0, 13); gsub(/  +/, " ", t)
        if (!valid_time(t)) next
        start = t; cmd = ""; result = 2
        if (cover == "") { cover = t; print "cover|" t }
        next
    }
    start == "" { next }
    /^Commandline: / { cmd = substr($0, 14); next }
    /^Error: / { result = 4; next }
    /^Upgrade: / {
        s = substr($0, 10)
        gsub(/ \([^)]*\)/, "", s)
        n = split(s, pkgs, ", ")
        for (i = 1; i <= n; i++) {
            name = pkgs[i]; sub(/:.*/, "", name); gsub(/ /, "", name)
            if (name != "" && !excluded(name)) count++
        }
        next
    }
    END { flush() }'
}

# zypp history: zypp logs upgrades as "install" too. A block starts with a
# "command" line; one of its installs counts if the zypper subcommand updates
# (up, update, patch, dup, dist-upgrade), if the command installs patches
# (-t patch, patch:<name>, as SUSE Manager does) and one went from needed to
# applied, or if the run is no zypper command (YaST, PackageKit, no command
# line) and the package was installed before or a patch was applied. A
# "zypper in" that pulls in a newer dependency (and so may complete a patch),
# or a downgrade, is no patch run. The subcommand is the first word after the
# options, not any word: "zypper in patch" installs the package patch.
parse_zypp() {
    awk -F'|' -v EXCLUDES="$EXCLUDES" "$AWK_LIB"'
    function flush(    i, c) {
        c = 0
        for (i = 1; i <= n; i++)
            if ((updating || (patched && (patches || !zypper)) || (known[i] && !zypper)) &&
                !excluded(names[i])) c++
        if (n && c > 0) print "run|" start "|2|" c "|" clean(cmd)
        n = 0; updating = 0; patched = 0; patches = 0; zypper = 0; start = ""; cmd = ""
    }
    /^#/ || !valid_time($1) { next }
    {
        action = $2; gsub(/ /, "", action)
        if (cover == "") { cover = $1; print "cover|" $1 }
    }
    action == "command" {
        flush()
        start = $1; cmd = $4; gsub(/\047/, "", cmd)
        w = split(cmd, words, " ")
        prog = words[1]; sub(/.*\//, "", prog); zypper = (prog == "zypper")
        for (i = 2; i <= w; i++)
            if (words[i] ~ /^(-tpatch|--type=patch|patch:.+)$/ ||
                (words[i] ~ /^(-t|--type)$/ && words[i + 1] == "patch")) patches = 1
        for (i = 2; i <= w; i++) {
            if (words[i] ~ /^-/) continue
            updating = (words[i] ~ /^(up|update|patch|dup|dist-upgrade)$/)
            break
        }
        next
    }
    action == "install" {
        if (start == "") start = $1
        n++; names[n] = $3; known[n] = ($3 in seen); seen[$3] = 1
        next
    }
    action == "remove" { seen[$3] = 1; next }
    action == "patch" && $9 == "needed" && $10 == "applied" { patched = 1 }
    END { flush() }'
}

# dnf 4 history database, read directly (dnf itself loads too much). A
# transaction counts if its command is an update command (as with zypp: an
# install that pulls in a newer dependency is no patch run) or empty
# (dnf-automatic, PackageKit, Cockpit), and if it has an upgrade (action 6) or
# obsolete (4), or an install (1) of a kernel package whose name was in an
# earlier transaction: kernels are installed side by side. The command may be
# any word that is no option, as option values (-x pkg) can come before it.
# Prints run|<epoch>|... and cover|<epoch>.
# Python 3.6 (RHEL 8 platform-python) compatible; no single quotes in here.
DNF_PY='
import sqlite3, sys
db, excludes = sys.argv[1], sys.argv[2].split()
UPDATE_COMMANDS = {
    "update", "upgrade", "up", "update-to", "upgrade-to", "localupdate",
    "update-minimal", "upgrade-minimal", "up-min",
    "distro-sync", "distrosync", "distribution-synchronization", "dsync",
}
con = sqlite3.connect("file:" + db + "?mode=ro", uri=True)
rows = con.execute(
    "SELECT t.id, t.dt_begin, t.state, t.cmdline, ti.action, ti.state, r.name"
    " FROM trans t JOIN trans_item ti ON ti.trans_id = t.id"
    " JOIN rpm r ON r.item_id = ti.item_id ORDER BY t.id, ti.id"
).fetchall()
first = con.execute("SELECT MIN(dt_begin) FROM trans").fetchone()[0]
if first is not None:
    print("cover|%d" % first)
seen, current = set(), None


def flush(run):
    tid, begin, tstate, cmdline, count, item_error, names = run
    seen.update(names)
    words = [w for w in (cmdline or "").split() if not w.startswith("-")]
    if count == 0 or (words and not UPDATE_COMMANDS.intersection(words)):
        return
    if tstate == 1:
        result = 3 if item_error else 2
    elif tstate == 2:
        result = 4
    else:
        result = 5
    cmd = ("dnf " + (cmdline or "")).strip().replace("|", "/")
    cmd = " ".join(cmd.split())[:100]
    print("run|%d|%d|%d|%s" % (begin, result, count, cmd))


for tid, begin, tstate, cmdline, action, istate, name in rows:
    if current is None or current[0] != tid:
        if current is not None:
            flush(current)
        current = [tid, begin, tstate, cmdline, 0, False, set()]
    current[6].add(name)
    kernel = action == 1 and name.startswith("kernel") and name in seen
    if (action in (4, 6) or kernel) and not any(name.startswith(p) for p in excludes):
        current[4] += 1
        current[5] = current[5] or istate == 2
if current is not None:
    flush(current)
'

read_dnf() {
    local db="$1" python=""
    [ -e "$db" ] || return 0
    if [ ! -r "$db" ]; then
        fail "cannot read $db"
        return 1
    fi
    for python in "$ROOT/usr/libexec/platform-python" "$ROOT/usr/bin/python3" ""; do
        [ -x "$python" ] && break
    done
    if [ -z "$python" ]; then
        fail "no Python found to read $db (platform-python or python3)"
        return 1
    fi
    if ! "$python" -I -S -c "$DNF_PY" "$db" "$EXCLUDES" 2>"$WORK/error"; then
        fail "cannot read $db: $(tail -n 1 "$WORK/error")"
        return 1
    fi
}

# Merge pieces of one run, then keep the newest UPDATECOUNT runs and the last
# successful one. Input: run|epoch|result|count|command (any order).
finish_runs() {
    sort -t'|' -k2,2n | awk -F'|' -v gap="$MERGE_GAP" '
        $1 != "run" { next }
        n && $5 == cmd[n] && $2 - last <= gap {
            count[n] += $4; if ($3 > result[n]) result[n] = $3; last = $2; next
        }
        { n++; epoch[n] = $2; result[n] = $3; count[n] = $4; cmd[n] = $5; last = $2 }
        END { for (i = 1; i <= n; i++) print epoch[i] "|" result[i] "|" count[i] "|" cmd[i] }' |
        sort -t'|' -k1,1nr | awk -F'|' -v max="$UPDATECOUNT" '
        NR <= max { print; if ($2 <= 3) success = 1; next }
        !success && $2 <= 3 { print; success = 1 }'
}

# Valid lines of the state file (update|epoch|result|count|command,
# baseline|epoch); nothing if its first line is not the header.
read_state() {
    [ -r "$STATE_FILE" ] || return 1
    [ "$(head -n 1 "$STATE_FILE" 2>/dev/null)" = "$STATE_HEADER" ] || return 1
    awk -F'|' '
        $1 == "update" && NF >= 5 && $2 ~ /^[0-9]+$/ && $3 ~ /^[2-5]$/ && $4 ~ /^[0-9]+$/
        $1 == "baseline" && NF == 2 && $2 ~ /^[0-9]+$/' "$STATE_FILE"
}

# Did a source change since the state file was written?
sources_changed() {
    local file
    for file in "$@" "$CONFIG_FILE"; do
        [ "$file" -nt "$STATE_FILE" ] && return 0
    done
    return 1
}

# Estimate of the last patch run if there is no history: the newest package
# in the package database (without excluded packages).
estimate_baseline() {
    case "$1" in
        apt)
            [ -d "$ROOT/var/lib/dpkg/info" ] || return 0
            find "$ROOT/var/lib/dpkg/info" -maxdepth 1 -name '*.list' -printf '%T@ %f\n' 2>/dev/null |
                sed 's/\.[0-9]* / /; s/\.list$//; s/:[^:]*$//'
            ;;
        *)
            command -v rpm >/dev/null 2>&1 || return 0
            rpm ${ROOT:+--root "$ROOT"} -qa --qf '%{INSTALLTIME} %{NAME}\n' 2>/dev/null
            ;;
    esac | awk -v EXCLUDES="$EXCLUDES" "$AWK_LIB"'
        $1 ~ /^[0-9]+$/ && !excluded($2) && $1 > max { max = $1 }
        END { if (max) print max }'
}

write_state() {
    local tmp
    mkdir -p "$MK_VARDIR" 2>/dev/null
    if tmp=$(mktemp "$STATE_FILE.XXXXXX" 2>/dev/null) &&
        { echo "$STATE_HEADER" && cat; } >"$tmp" &&
        touch -d "@$START" "$tmp" && mv -f "$tmp" "$STATE_FILE"; then
        return 0
    fi
    [ -n "$tmp" ] && rm -f "$tmp"
    note "cannot write state file $STATE_FILE"
}

# Known runs older than the time the log covers, plus the runs from the log.
# A known run in the first second of the log is kept if the log does not have
# it (same start and command): a new log can start in the second a run began.
combine() {
    local cover
    cover=$(awk -F'|' '$1 == "cover" && (min == "" || $2 < min) { min = $2 } END { print min }' \
        "$WORK/runs")
    {
        grep '^run|' "$WORK/runs"
        awk -F'|' -v cover="$cover" '
            FILENAME == ARGV[1] { if ($1 == "run") logged[$2 "|" $5] = 1; next }
            $1 == "update" && (cover == "" || $2 < cover ||
                ($2 == cover && !(($2 "|" $5) in logged))) { sub(/^update/, "run"); print }' \
            "$WORK/runs" "$WORK/state"
    } | finish_runs
}

main() {
    local pm which=youngest baseline=""
    local -a sources
    pm=$(detect_package_manager)
    [ -n "$pm" ] || exit 0
    read_config

    MK_VARDIR="${MK_VARDIR:-/var/lib/check_mk_agent}"
    STATE_FILE="$MK_VARDIR/linux_patch_day.state"
    # Runs are counted by command since 2.5.7 (dnf, apt) and 2.5.8 (zypp): a
    # new header drops the old runs once, they are read again from the dnf
    # database or all archives of the apt or zypp history
    STATE_HEADER="# linux_patch_day state 2"
    START=$(date +%s)
    WORK=$(mktemp -d "${TMPDIR:-/tmp}/linux_patch_day.XXXXXX") || exit 1
    trap 'rm -rf "$WORK"' EXIT

    case "$pm" in
        apt) sources=("$ROOT/var/log/apt/history.log" "$ROOT/var/log/apt") ;;
        zypp) sources=("$ROOT/var/log/zypp/history" "$ROOT/var/log/zypp") ;;
        dnf) sources=("$ROOT/var/lib/dnf/history.sqlite" "$ROOT/var/lib/dnf/history.sqlite-wal") ;;
    esac

    echo "<<<linux_patch_day:sep(124)>>>"
    if read_state >"$WORK/state"; then
        if ! sources_changed "${sources[@]}"; then
            echo "info|$pm|ok|"
            cat "$WORK/state"
            return 0
        fi
        [ "$CONFIG_FILE" -nt "$STATE_FILE" ] && which=all
    else
        : >"$WORK/state"
        which=all
    fi

    # Functions that call note/fail run in this shell, with their output in files
    : >"$WORK/runs"
    case "$pm" in
        apt)
            read_logs "${sources[0]}" "$which" >"$WORK/log" &&
                parse_apt <"$WORK/log" | to_epoch >"$WORK/runs"
            ;;
        zypp)
            read_logs "${sources[0]}" "$which" >"$WORK/log" &&
                parse_zypp <"$WORK/log" | to_epoch >"$WORK/runs"
            ;;
        dnf)
            read_dnf "${sources[0]}" >"$WORK/runs"
            ;;
    esac

    if [ "$STATUS" = ok ]; then
        combine | sed 's/^/update|/' >"$WORK/new"
        # The estimate is made once and kept until the first successful run
        if ! awk -F'|' '$3 <= 3 { found = 1 } END { exit !found }' "$WORK/new"; then
            baseline=$(sed -n 's/^baseline|//p' "$WORK/state" | head -n 1)
            [ -n "$baseline" ] || baseline=$(estimate_baseline "$pm")
            [ -n "$baseline" ] && echo "baseline|$baseline" >>"$WORK/new"
        fi
        write_state <"$WORK/new"
    else
        cp "$WORK/state" "$WORK/new"
    fi

    echo "info|$pm|$STATUS|${MESSAGES//|//}"
    cat "$WORK/new"
}

main "$@"
