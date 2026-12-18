# Changelog

All notable changes to this plugin. Versions match `version` in `package`
and the release tags `v<version>`.

## [Unreleased]

## [2.5.5] - 2026-12-18

- HW/SW inventory: the attribute in the node Patchday is titled "Last Update"
  again (was "Last successful update" in 2.5.4); key and value unchanged

## [2.5.4] - 2026-12-18

- HW/SW inventory: the last successful patch run moves into an own node
  Software > Operating system > Patchday ("Last successful update"), stored
  as epoch and shown as date and time (31.12.2026 23:59:59, server time), so
  it can be used as a sortable column and filter in views. The attribute
  "Last Update" in Operating system is gone
- New view "Patchday of Linux hosts" (Monitor > HW/SW Inventory)
- The rule "Linux patch day inventory" (date format) is gone: the GUI renders
  the date. Existing rules of it can be deleted

## [2.5.3] - 2026-12-18

- HW/SW inventory: the last successful patch run moves directly into
  Software > Operating system (key `last_update`, shown as "Last Update");
  the sub-node "Patch day" and its display definition are gone. Views or
  filters on the old attribute need the new one

## [2.5.2] - 2026-12-18

- HW/SW inventory: the last successful patch run is stored as readable date
  and time instead of epoch, by default German (31.12.2026 23:59:59). New
  rule "Linux patch day inventory" for ISO, US or British format

## [2.5.1] - 2026-12-17

- HW/SW inventory: date of the last successful patch run below
  Software > Operating system > Patch day
- Defaults: 10 patch runs instead of 30 (bakery rule and agent plugin
  without configuration)
- Bakery rule: new setting "Execution", by default asynchronous with a
  cache of one hour; "Run on every agent call" switches it off. Rules of
  2.5.0 keep their behaviour (with a cache interval asynchronous, without
  it synchronous)

## [2.5.0] - 2026-12-17

First version.

- Agent plugin `linux_patch_day.sh` for apt (Ubuntu 20.04+), zypper (SLES
  15/16) and dnf 4 (RHEL, Oracle Linux 8-10): patch runs are runs that
  upgraded installed packages, with a state file on the host for rotated or
  deleted logs and a frozen estimate for hosts without history
- Check `Patchday` with the summary and metric `days` of `windows_patch_day`;
  failed runs do not reset the age; levels rule, default 30/90 days
- Agent bakery rule and plugin (bakery API v2)
