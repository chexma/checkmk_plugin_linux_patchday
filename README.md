# Checkmk plugin: Linux patch day

Shows how many days ago a Linux server was last patched, and alerts if
that is too long ago. Linux counterpart of `windows_patch_day`: same service
name `Patchday`, same summary text, same metric `days`.

```
Patchday  Last updates installed at 12 Dec 2026 - updates shown since 03 Sep 2026
          - 14 updates installed - 0 updates with problems, Newest Update: 5.0 d
```

Checkmk 2.5 only (agent bakery API v2). Supported hosts: Ubuntu 18.04 and
later, SLES 15/16, Red Hat Enterprise Linux and Oracle Linux 8 to 10.

Tested on real servers: Ubuntu 18.04, 22.04, 24.04, 26.04 and Oracle Linux
9.9. Version 2.5.8 is tested in Docker on Ubuntu 18.04, 20.04, 22.04, 24.04,
26.04, Oracle Linux 8, 9, 10, SLES 15.7, 16.0 and openSUSE Leap 15.6, 16.0
(real package manager runs: update, install that upgrades a dependency,
downgrade, dnf-automatic, deleted logs).

## What counts as a patch run

An **update run** of the package manager that upgraded at least one installed
package. Installing a package does not count, even if it pulls in a newer
version of an installed library (`dnf install net-snmp-utils` upgrading
`net-snmp-libs`, for example); neither does a downgrade.

| System | Source | Update runs |
|---|---|---|
| Debian, Ubuntu | `/var/log/apt/history.log` and its archives | `upgrade`, `full-upgrade`, `dist-upgrade`, `safe-upgrade`, `install --only-upgrade` (apt, apt-get, aptitude); unattended-upgrades; runs without a command line (update-manager, PackageKit) |
| SUSE | `/var/log/zypp/history` and its archives | `zypper up`, `update`, `patch`, `dup`, `dist-upgrade`; patches installed with `zypper in -t patch` or `patch:<name>` (SUSE Manager); updates by YaST or PackageKit |
| RHEL, Oracle Linux | `/var/lib/dnf/history.sqlite` (dnf 4) | `dnf`/`yum` `upgrade`, `update`, `upgrade-minimal`, `distro-sync` and their aliases; transactions without a command line (dnf-automatic, PackageKit, Cockpit) |

Details:

- apt and dnf find the command anywhere after the options
  (`apt-get -o Dpkg::Options::=--force-confold -y dist-upgrade`,
  `dnf -x kernel* upgrade`). zypper takes the first word after the options,
  because `zypper in patch` installs the package `patch`.
- On SUSE an ordinary `zypper in` can complete a security patch (the patch
  goes from `needed` to `applied`); that alone is no patch run.
- dnf installs kernels side by side: within an update run, the install of a
  kernel package whose name was installed before counts as upgrade.
- apt: a run with `Error:` is a failed run; dnf: the state of the transaction
  and its items (failed, aborted, succeeded with errors).
- Packages can be excluded by name prefix; `check-mk-agent` is excluded by
  default.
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
runs for the time it covers; older runs come from the state file, also a
run that started in the same second as the first entry of a new log. As long
as neither the history nor the configuration changed, the plugin only prints
the state file. Deleting the state file makes it read all archives again.

## Updating from older versions

2.5.7 (apt, dnf) and 2.5.8 (zypper) count runs by their command. The first
run of the new agent plugin replaces the old state file and reads the
history again: on dnf hosts everything comes back from the database, on apt
and SUSE hosts from all log archives. Runs older than the oldest archive are
dropped (default logrotate settings: apt keeps 12 months, zypp up to 5
years). Installs that were counted before disappear from the list, so the
age of a host can grow after the update.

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
pytest tests               # the Bash plugin against a fake root, check, rules, bakery
.devcontainer/build.sh     # MKP from ./package
```

## License

GPLv2
