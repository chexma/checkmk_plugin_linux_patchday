#!/usr/bin/env python3
"""Tests for the agent plugin linux_patch_day.sh (all names are fictional)."""

import calendar
import os
import time

import pytest


def ts(text: str) -> int:
    """Epoch of a UTC time 'YYYY-MM-DD HH:MM:SS' (the tests run the plugin with TZ=UTC)."""
    return calendar.timegm(time.strptime(text, "%Y-%m-%d %H:%M:%S"))


def apt_block(start, upgrade="", install="", cmd="apt-get -y upgrade", error=""):
    lines = [f"Start-Date: {start.replace(' ', '  ')}"]
    if cmd:
        lines.append(f"Commandline: {cmd}")
    if install:
        lines.append(f"Install: {install}")
    if upgrade:
        lines.append(f"Upgrade: {upgrade}")
    if error:
        lines.append(f"Error: {error}")
    lines.append(f"End-Date: {start.replace(' ', '  ')}")
    return "\n" + "\n".join(lines) + "\n"


# ---------------------------------------------------------------------- apt


@pytest.fixture(name="apt")
def _apt(host):
    host.os_release("ubuntu", "debian")
    return host


def test_unknown_system_gives_no_output(host):
    host.os_release("gentoo")
    assert host.run().stdout == ""


def test_apt_upgrade(apt):
    apt.write(
        "/var/log/apt/history.log",
        apt_block(
            "2026-12-01 03:10:22",
            upgrade="libssl3:amd64 (3.0.2-1, 3.0.2-2), openssl:amd64 (3.0.2-1, 3.0.2-2)",
        ),
    )
    run = apt.run()
    assert run.info == ["apt", "ok", ""]
    assert run.updates == [[str(ts("2026-12-01 03:10:22")), "2", "2", "apt-get -y upgrade"]]
    assert run.baseline is None


def test_apt_pure_install_does_not_count(apt):
    apt.write(
        "/var/log/apt/history.log",
        apt_block("2026-12-01 03:10:22", install="htop:amd64 (3.0.5-7)", cmd="apt install htop"),
    )
    assert apt.run().updates == []


def test_apt_excluded_packages_do_not_count(apt):
    apt.config.write_text("updatecount=30\nexclude=check-mk-agent\nexclude=linux-\n")
    apt.write(
        "/var/log/apt/history.log",
        apt_block("2026-12-01 03:00:00", upgrade="check-mk-agent:amd64 (2.4.0, 2.5.0)")
        + apt_block(
            "2026-12-02 03:00:00",
            upgrade="linux-image-generic:amd64 (1, 2), linux-headers-generic:amd64 (1, 2)",
        )
        + apt_block(
            "2026-12-03 03:00:00",
            upgrade="linux-image-generic:amd64 (2, 3), curl:amd64 (7.1, 7.2)",
        ),
    )
    assert apt.run().updates == [[str(ts("2026-12-03 03:00:00")), "2", "1", "apt-get -y upgrade"]]


def test_apt_check_mk_agent_is_excluded_without_config(apt):
    apt.write(
        "/var/log/apt/history.log",
        apt_block("2026-12-01 03:00:00", upgrade="check-mk-agent:amd64 (2.4.0, 2.5.0)"),
    )
    assert apt.run().updates == []


def test_apt_error_is_a_failed_run(apt):
    apt.write(
        "/var/log/apt/history.log",
        apt_block(
            "2026-12-01 03:00:00",
            upgrade="curl:amd64 (7.1, 7.2)",
            error="Sub-process /usr/bin/dpkg returned an error code (1)",
        ),
    )
    assert apt.run().updates == [[str(ts("2026-12-01 03:00:00")), "4", "1", "apt-get -y upgrade"]]


def test_apt_unattended_upgrades_pieces_are_merged(apt):
    cmd = "/usr/bin/unattended-upgrade"
    apt.write(
        "/var/log/apt/history.log",
        apt_block("2026-12-01 06:10:00", upgrade="a:amd64 (1, 2)", cmd=cmd)
        + apt_block("2026-12-01 06:12:00", upgrade="b:amd64 (1, 2), c:amd64 (1, 2)", cmd=cmd)
        + apt_block("2026-12-01 06:40:00", upgrade="d:amd64 (1, 2)", cmd=cmd)
        # more than 30 minutes after the previous piece: a new run
        + apt_block("2026-12-01 07:20:00", upgrade="e:amd64 (1, 2)", cmd=cmd),
    )
    assert apt.run().updates == [
        [str(ts("2026-12-01 07:20:00")), "2", "1", cmd],
        [str(ts("2026-12-01 06:10:00")), "2", "4", cmd],
    ]


def test_apt_command_is_shortened_and_pipe_replaced(apt):
    cmd = "apt-get upgrade | tee /tmp/x " + "y" * 200
    apt.write(
        "/var/log/apt/history.log",
        apt_block("2026-12-01 03:00:00", upgrade="curl:amd64 (1, 2)", cmd=cmd),
    )
    (update,) = apt.run().updates
    assert update[3] == cmd.replace("|", "/")[:100]


def test_apt_reads_compressed_archives(apt):
    apt.write(
        "/var/log/apt/history.log.2.gz",
        apt_block("2026-10-01 03:00:00", upgrade="a:amd64 (1, 2)"),
        mtime=ts("2026-11-01 00:00:00"),
    )
    apt.write(
        "/var/log/apt/history.log.1.xz",
        apt_block("2026-11-01 03:00:00", upgrade="b:amd64 (1, 2)"),
        mtime=ts("2026-12-01 00:00:00"),
    )
    apt.write(
        "/var/log/apt/history.log",
        apt_block("2026-12-01 03:00:00", upgrade="c:amd64 (1, 2)"),
    )
    assert [u[0] for u in apt.run().updates] == [
        str(ts("2026-12-01 03:00:00")),
        str(ts("2026-11-01 03:00:00")),
        str(ts("2026-10-01 03:00:00")),
    ]


def test_updatecount_keeps_newest_and_last_success(apt):
    apt.config.write_text("updatecount=2\n")
    apt.write(
        "/var/log/apt/history.log",
        apt_block("2026-12-01 03:00:00", upgrade="a:amd64 (1, 2)")
        + apt_block("2026-12-02 03:00:00", upgrade="b:amd64 (1, 2)", error="boom")
        + apt_block("2026-12-03 03:00:00", upgrade="c:amd64 (1, 2)", error="boom")
        + apt_block("2026-12-04 03:00:00", upgrade="d:amd64 (1, 2)", error="boom"),
    )
    assert [(u[0], u[1]) for u in apt.run().updates] == [
        (str(ts("2026-12-04 03:00:00")), "4"),
        (str(ts("2026-12-03 03:00:00")), "4"),
        (str(ts("2026-12-01 03:00:00")), "2"),
    ]


def test_apt_unreadable_log_is_reported(apt):
    if os.geteuid() == 0:
        pytest.skip("root reads everything")
    log = apt.write(
        "/var/log/apt/history.log", apt_block("2026-12-01 03:00:00", upgrade="a (1, 2)")
    )
    log.chmod(0)
    run = apt.run()
    assert run.info[:2] == ["apt", "error"]
    assert "history.log" in run.info[2]
    assert run.updates == []


def test_os_without_os_release_is_detected_by_its_tools(host):
    host.write("/usr/bin/apt-get", "")
    host.write("/var/log/apt/history.log", apt_block("2026-12-01 03:00:00", upgrade="a (1, 2)"))
    assert host.run().info[0] == "apt"


# --------------------------------------------------------------------- zypp


def zypp_command(time_, args, user="root@srv01"):
    quoted = " ".join(f"'{a}'" for a in args)
    return f"{time_}|command|{user}|{quoted}|\n"


def zypp_install(time_, name, version="1.0-1.1"):
    return f"{time_}|install|{name}|{version}|x86_64||repo-update|0123abcd|\n"


def zypp_patch(time_, name, old="needed", new="applied"):
    return f"{time_}|patch  |{name}|1|noarch|repo-update|moderate|security|{old}|{new}|\n"


@pytest.fixture(name="zypp")
def _zypp(host):
    host.os_release("sles", "suse")
    return host


def test_zypp_update_subcommands_count(zypp):
    t1, t2, t3 = "2026-12-01 03:00:00", "2026-12-02 03:00:00", "2026-12-03 03:00:00"
    zypp.write(
        "/var/log/zypp/history",
        "# 2026-12-01 03:00:00 some comment\n"
        + zypp_command(t1, ["/usr/bin/zypper", "-n", "up"])
        + zypp_install(t1, "curl")
        + zypp_install(t1, "libcurl4")
        + zypp_command(t2, ["zypper", "--non-interactive", "patch"])
        + zypp_install(t2, "vim")
        + zypp_command(t3, ["zypper", "dup"])
        + zypp_install(t3, "glibc"),
    )
    run = zypp.run()
    assert run.info == ["zypp", "ok", ""]
    assert run.updates == [
        [str(ts(t3)), "2", "1", "zypper dup"],
        [str(ts(t2)), "2", "1", "zypper --non-interactive patch"],
        [str(ts(t1)), "2", "2", "/usr/bin/zypper -n up"],
    ]


def test_zypp_install_of_new_package_does_not_count(zypp):
    t1 = "2026-12-01 03:00:00"
    zypp.write(
        "/var/log/zypp/history",
        zypp_command(t1, ["zypper", "in", "htop"]) + zypp_install(t1, "htop"),
    )
    assert zypp.run().updates == []


def test_zypp_install_of_known_package_counts(zypp):
    t1, t2 = "2026-12-01 03:00:00", "2026-12-05 03:00:00"
    zypp.write(
        "/var/log/zypp/history",
        zypp_command(t1, ["zypper", "in", "htop"])
        + zypp_install(t1, "htop", "1.0")
        + zypp_command(t2, ["zypper", "in", "htop", "nano"])
        + zypp_install(t2, "htop", "1.1")
        + zypp_install(t2, "nano"),
    )
    assert zypp.run().updates == [[str(ts(t2)), "2", "1", "zypper in htop nano"]]


def test_zypp_applied_patch_counts(zypp):
    # e.g. a patch installed by SUSE Manager with "zypper in -t patch"
    t1 = "2026-12-01 03:00:00"
    zypp.write(
        "/var/log/zypp/history",
        zypp_command(t1, ["zypper", "-n", "in", "-t", "patch", "SUSE-2026-1"])
        + zypp_install(t1, "openssl-3")
        + zypp_patch(t1, "SUSE-2026-1"),
    )
    assert zypp.run().updates == [[str(ts(t1)), "2", "1", "zypper -n in -t patch SUSE-2026-1"]]


def test_zypp_excluded_packages_and_removals(zypp):
    t1, t2 = "2026-12-01 03:00:00", "2026-12-02 03:00:00"
    zypp.write(
        "/var/log/zypp/history",
        zypp_command(t1, ["zypper", "up"])
        + zypp_install(t1, "check-mk-agent")
        + zypp_command(t2, ["zypper", "rm", "vim"])
        + f"{t2}|remove |vim|9.1|x86_64|root@srv01|\n",
    )
    assert zypp.run().updates == []


def test_zypp_missing_history_reads_dateext_archives(zypp):
    # logrotate with "nocreate": after rotation there is no current file
    t1, t2 = "2026-10-01 03:00:00", "2026-11-01 03:00:00"
    zypp.write(
        "/var/log/zypp/history-20261015.xz",
        zypp_command(t1, ["zypper", "up"]) + zypp_install(t1, "a"),
        mtime=ts("2026-10-15 00:00:00"),
    )
    zypp.write(
        "/var/log/zypp/history-20261115.bz2",
        zypp_command(t2, ["zypper", "up"]) + zypp_install(t2, "b"),
        mtime=ts("2026-11-15 00:00:00"),
    )
    assert [u[0] for u in zypp.run().updates] == [str(ts(t2)), str(ts(t1))]


def test_opensuse_is_zypp(host):
    host.os_release("opensuse-leap", "suse opensuse")
    assert host.run().info[0] == "zypp"


# ---------------------------------------------------------------------- dnf

INSTALL, OBSOLETE, UPGRADE, UPGRADED = 1, 4, 6, 7


@pytest.fixture(name="dnf")
def _dnf(host):
    host.os_release("rhel", "fedora")
    return host


def test_dnf_upgrade_install_and_obsolete(dnf):
    db = dnf.dnf_db()
    t1, t2, t3 = ts("2026-12-01 03:00:00"), ts("2026-12-02 03:00:00"), ts("2026-12-03 03:00:00")
    db.transaction(t1, "install htop", [("htop", INSTALL)])
    db.transaction(t2, "-y update", [("curl", UPGRADE), ("curl", UPGRADED), ("new", OBSOLETE)])
    db.transaction(t3, "upgrade htop", [("htop", UPGRADE), ("check-mk-agent", UPGRADE)])
    run = dnf.run()
    assert run.info == ["dnf", "ok", ""]
    assert run.updates == [
        [str(t3), "2", "1", "dnf upgrade htop"],
        [str(t2), "2", "2", "dnf -y update"],
    ]


def test_dnf_kernel_install_counts_if_kernel_was_there(dnf):
    db = dnf.dnf_db()
    t1, t2, t3 = ts("2026-12-01 03:00:00"), ts("2026-12-02 03:00:00"), ts("2026-12-03 03:00:00")
    db.transaction(t1, "install kernel-devel", [("kernel-devel", INSTALL)])
    db.transaction(t2, "update kernel", [("kernel-core", INSTALL), ("kernel-devel", INSTALL)])
    db.transaction(t3, "update kernel", [("kernel-core", INSTALL)])
    assert dnf.run().updates == [
        [str(t3), "2", "1", "dnf update kernel"],
        [str(t2), "2", "1", "dnf update kernel"],
    ]


def test_dnf_failed_and_partial_transactions(dnf):
    db = dnf.dnf_db()
    t1, t2, t3 = ts("2026-12-01 03:00:00"), ts("2026-12-02 03:00:00"), ts("2026-12-03 03:00:00")
    db.transaction(t1, "update", [("a", UPGRADE)], state=2)
    db.transaction(t2, "update", [("b", UPGRADE)], item_state=2)
    db.transaction(t3, "update", [("c", UPGRADE)], state=0)
    assert [u[1] for u in dnf.run().updates] == ["5", "3", "4"]


def test_dnf_without_python_is_an_error(dnf):
    dnf.dnf_db().transaction(ts("2026-12-01 03:00:00"), "update", [("a", UPGRADE)])
    (dnf.root / "usr/libexec/platform-python").unlink()
    run = dnf.run()
    assert run.info[:2] == ["dnf", "error"]
    assert "python" in run.info[2].lower()


def test_dnf_broken_database_is_an_error(dnf):
    dnf.write("/var/lib/dnf/history.sqlite", "this is not a database")
    run = dnf.run()
    assert run.info[:2] == ["dnf", "error"]
    assert run.updates == []


def test_dnf_without_database_is_ok(dnf):
    run = dnf.run()
    assert run.info == ["dnf", "ok", ""]
    assert run.updates == []


@pytest.mark.parametrize("os_id", ["ol", "rocky", "almalinux", "centos"])
def test_rhel_like_systems_are_dnf(host, os_id):
    host.os_release(os_id, "fedora")
    assert host.run().info[0] == "dnf"
