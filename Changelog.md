# Changelog

All notable changes to this plugin. Versions match `version` in `package`
and the release tags `v<version>`.

## [Unreleased]

## [2.5.0] - 2026-12-17

First version.

- Agent plugin `linux_patch_day.sh` for apt (Ubuntu 20.04+), zypper (SLES
  15/16) and dnf 4 (RHEL, Oracle Linux 8-10): patch runs are runs that
  upgraded installed packages, with a state file on the host for rotated or
  deleted logs and a frozen estimate for hosts without history
- Check `Patchday` with the summary and metric `days` of `windows_patch_day`;
  failed runs do not reset the age; levels rule, default 30/90 days
- Agent bakery rule and plugin (bakery API v2)
