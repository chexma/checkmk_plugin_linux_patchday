# Changelog

All notable changes to this plugin. Versions match `version` in `package`
and the release tags `v<version>`.

## [Unreleased]

## [2.5.8] - 2026-12-23

- zypper: a `zypper install` that pulls in a newer version of an installed
  package (even if that completes a security patch), or a downgrade with
  `--oldpackage`, no longer counts as patch run. Counted are `up`, `update`,
  `patch`, `dup`, `dist-upgrade`, patches installed with `zypper in -t patch`
  or `patch:<name>` (SUSE Manager), and updates by YaST or PackageKit. The
  state file of SUSE hosts is rebuilt once from all zypp history archives
- A known run that started in the same second as the first entry of a new
  or rotated history log was dropped from the state file. It is kept now,
  unless the log has it itself

## [2.5.7] - 2026-12-23

- dnf: only update commands (`upgrade`, `update`, `upgrade-minimal`,
  `distro-sync` and their aliases) and transactions without a command
  (dnf-automatic, PackageKit, Cockpit) count as patch runs. Before, a
  `dnf install` that pulled in a newer dependency counted too. The state file
  of dnf hosts is rebuilt once from the dnf database
- apt: the same, only `upgrade`, `full-upgrade`, `dist-upgrade`,
  `safe-upgrade`, `--only-upgrade`, unattended-upgrades and runs without a
  command (update-manager, PackageKit) count. The state file of apt hosts is
  rebuilt once from all apt history archives; runs older than the oldest
  archive are dropped

## [2.5.6] - 2026-12-18

- HW/SW inventory: Patchday > Last Update is stored as text instead of epoch,
  so exports and the REST API show the date as it is. New rule "Linux patch
  day inventory" for the format: ISO (default, `2026-12-31 23:59:59`), German,
  US or British. Views sort the column as text, chronologically only with ISO.
  Hosts inventoried with 2.5.4/2.5.5 keep the epoch until their next
  inventory run; until then views sorted by this column fail with an error
- View "Patchday of Linux hosts": columns kernel version and kernel
  architecture added, version removed (it is in the table Operating system)

## [2.5.5] - 2026-12-18

First version.

- Agent plugin `linux_patch_day.sh` for apt (Ubuntu 18.04+), zypper (SLES
  15/16) and dnf 4 (RHEL, Oracle Linux 8-10): patch runs are runs that
  upgraded installed packages, with a state file on the host for rotated or
  deleted logs and a frozen estimate for hosts without history
- Check `Patchday` with the summary and metric `days` of `windows_patch_day`;
  failed runs do not reset the age; levels rule, default 30/90 days
- Agent bakery rule and plugin (bakery API v2): newest 10 runs, excluded
  package prefixes, by default asynchronous with a cache of one hour
- HW/SW inventory: date and time of the last successful patch run in the
  node Software > Operating system > Patchday ("Last Update"), sortable and
  filterable in views
- View "Patchday of Linux hosts" (Monitor > HW/SW Inventory)
- Tested on real servers: Ubuntu 18.04, 22.04, 24.04, 26.04 and Oracle
  Linux 9.9
