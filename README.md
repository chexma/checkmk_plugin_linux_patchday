# Checkmk plugin: Linux patch day

Shows how many days ago a Linux server was last patched, and alerts if
that is too long ago. Linux counterpart of `windows_patch_day`: same service
name `Patchday`, same summary text, same metric `days`.

```
Patchday  Last updates installed at 12 Dec 2026 - updates shown since 03 Sep 2026
          - 14 updates installed - 0 updates with problems, Newest Update: 5.0 d
```

Checkmk 2.5 only (agent bakery API v2). Supported hosts: Ubuntu 18.04 and
later, SLES 15/16, Red Hat Enterprise Linux and Oracle Linux 8 to 10. Tested
on real servers: Ubuntu 18.04, 22.04, 24.04, 26.04 and Oracle Linux 9.9.

## What counts as a patch run

A run of the package manager that upgraded at least one installed package.

| System | Source | Patch run |
|---|---|---|
| Debian, Ubuntu | `/var/log/apt/history.log` and its archives | block with `Upgrade:` whose command is `upgrade`/`full-upgrade`/`dist-upgrade`/`safe-upgrade`/`--only-upgrade`, `unattended-upgrade`, or missing (update-manager, PackageKit); `Error:` = failed; `apt install` pulling in a newer dependency does not count |
| SUSE | `/var/log/zypp/history` and its archives | `install` lines after a `zypper up/update/patch/dup/dist-upgrade`, after `zypper in -t patch`/`patch:<name>` (SUSE Manager) that applied a patch, or of a package installed before or with an applied patch if the run is no zypper command (YaST, PackageKit); `zypper in` pulling in a newer dependency (even if that completes a patch) or a downgrade does not count |
| RHEL, Oracle Linux | `/var/lib/dnf/history.sqlite` | transaction of `dnf upgrade/update/upgrade-minimal/distro-sync` or without a command (dnf-automatic, PackageKit, Cockpit) with an upgrade or obsolete, or the install of a kernel package whose name was installed before; `dnf install` pulling in a newer dependency does not count |

- Pure installs do not count. Packages can be excluded by name prefix;
  `check-mk-agent` is excluded by default.
- `unattended-upgrades` splits a run into many small ones: runs with the
  same command at most 30 minutes apart are one run.
- Failed or aborted runs are listed as "updates with problems", but **do not
  reset the age** (unlike `windows_patch_day`): a server whose nightly update
  always fails does not stay OK.
- No history at all: the plugin estimates the last patch run once from the
  newest package in the package database and keeps that date until the first
  real patch run, so a server that is never patched still ages.

## HW/SW inventory

In addition to the service, the date and time of the last successful patch
run (the run the age counts from) goes into the inventory, in an own node
*Software > Operating system > Patchday*, attribute *Last Update*
(path `software.os.patchday`, key `last_update`). It is stored as text in the
local time of the Checkmk server, so exports and the REST API show it as it
is. The format is set with the rule **Linux patch day inventory** (Setup >
HW/SW inventory rules):

| Format | Example |
|---|---|
| ISO (default) | `2026-12-31 23:59:59` |
| German | `31.12.2026 23:59:59` |
| US | `12/31/2026 23:59:59` |
| British | `31/12/2026 23:59:59` |

Views sort the column as text: chronologically only with ISO, the default. Hosts without a
successful run get no entry.

The package ships the view **Patchday of Linux hosts** (Monitor > HW/SW
Inventory): host, operating system, kernel version, kernel architecture and
last update, sorted by the date. The column *Last Update* (and its filter) can
also be used in own views. windows_patch_day 2.3.11 writes the same node for
Windows hosts.

## Rotated and deleted logs

The agent plugin keeps the known runs in
`$MK_VARDIR/linux_patch_day.state` (usually
`/var/lib/check_mk_agent/linux_patch_day.state`). The log replaces the known
runs for the time it covers; older runs come from the state file. As long as
neither the history nor the configuration changed, the plugin only prints the
state file. Deleting the state file makes it read all archives again.

## Installation

1. Install the MKP (Setup > Extension packages).
2. Agent bakery: rule **Linux patch day** (Setup > Agents > Agent rules),
   bake and deploy. By default the plugin reports the newest 10 runs and runs
   asynchronously with a cache of one hour. Without the bakery copy
   `~/local/lib/python3/cmk_addons/plugins/linux_patch_day/agents/linux_patch_day.sh`
   to `/usr/lib/check_mk_agent/plugins/` on the host.
3. Service discovery on the hosts: service `Patchday`.
4. Optional: check parameters rule **Linux patch day** for other levels
   (default WARN at 30, CRIT at 90 days).

## Agent plugin

`linux_patch_day.sh` is Bash like the agent itself. Only for dnf it runs a
short embedded Python block (`/usr/libexec/platform-python` or
`/usr/bin/python3`, which dnf needs anyway) to read the history database
read-only. Configuration `$MK_CONFDIR/linux_patch_day.cfg`, written by the
bakery, read line by line:

```
updatecount=10          # runs to report; the last successful one is always added
exclude=check-mk-agent  # package name prefix, may be repeated
```

Without the file `check-mk-agent` is excluded; with the file only the
prefixes listed in it.

Output:

```
<<<linux_patch_day:sep(124)>>>
info|dnf|ok|
update|1797041422|2|87|dnf -y update
baseline|1790000000
```

`update`: start (epoch), result (2 Succeeded, 3 Succeeded with Errors,
4 Failed, 5 Aborted, as in `windows_patch_day`), upgraded packages, command.
`baseline` only while there is no successful run.

## Development

Developed in the devcontainer of
[checkmk-plugin-template](https://github.com/chexma/checkmk-plugin-template)
(Checkmk site in the container, workspace bind-mounted into it).

```bash
.devcontainer/ci.sh        # black, isort, flake8, pytest, cmk-validate-plugins
pytest                     # tests/: the Bash plugin against a fake root, check, rules, bakery
.devcontainer/build.sh     # MKP from ./package
```

## License

GPLv2
