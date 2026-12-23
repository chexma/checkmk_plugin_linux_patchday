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


def test_apt_install_with_upgraded_dependency_does_not_count(apt):
    apt.write(
        "/var/log/apt/history.log",
        apt_block(
            "2026-12-01 03:00:00",
            install="tool:amd64 (2.0)",
            upgrade="libtool1:amd64 (1.0, 2.0)",
            cmd="apt install -y tool",
        ),
    )
    assert apt.run().updates == []


@pytest.mark.parametrize(
    "cmd",
    [
        "",
        "apt upgrade",
        "apt full-upgrade -y",
        "apt-get -o Dpkg::Options::=--force-confold -y dist-upgrade",
        "aptitude safe-upgrade",
        "apt-get install --only-upgrade curl",
        "/usr/bin/unattended-upgrade",
    ],
)
def test_apt_update_commands_and_no_command_count(apt, cmd):
    apt.write(
        "/var/log/apt/history.log",
        apt_block("2026-12-01 03:00:00", upgrade="curl:amd64 (1, 2)", cmd=cmd),
    )
    assert [u[:3] for u in apt.run().updates] == [[str(ts("2026-12-01 03:00:00")), "2", "1"]]


def test_apt_old_state_file_is_rebuilt(apt):
    t1, t2 = "2026-11-01 03:00:00", "2026-11-15 03:00:00"
    apt.write("/var/log/apt/history.log.1", apt_block(t1, upgrade="a:amd64 (1, 2)"))
    apt.write(
        "/var/log/apt/history.log",
        apt_block(t2, install="b:amd64 (1)", upgrade="c:amd64 (1, 2)", cmd="apt install b"),
    )
    # written by 2.5.6 after both runs: the fast path would print it unchanged
    apt.state.parent.mkdir(parents=True, exist_ok=True)
    apt.state.write_text(
        f"# linux_patch_day state 1\nupdate|{ts(t2)}|2|1|apt install b\n"
        f"update|{ts(t1)}|2|1|apt-get -y upgrade\n"
    )
    age(apt, "/var/log/apt/history.log", "/var/log/apt/history.log.1")
    assert [u[0] for u in apt.run().updates] == [str(ts(t1))]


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


def test_default_updatecount_is_10(apt):
    apt.config.unlink(missing_ok=True)
    apt.write(
        "/var/log/apt/history.log",
        "".join(
            apt_block(f"2026-12-{day:02} 03:00:00", upgrade="a (1, 2)") for day in range(1, 13)
        ),
    )
    assert len(apt.run().updates) == 10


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


def test_zypp_install_with_upgraded_dependency_does_not_count(zypp):
    t1, t2, t3 = "2026-12-01 03:00:00", "2026-12-05 03:00:00", "2026-12-06 03:00:00"
    zypp.write(
        "/var/log/zypp/history",
        zypp_command(t1, ["zypper", "in", "libcurl4"])
        + zypp_install(t1, "libcurl4", "8.0")
        + zypp_command(t2, ["zypper", "in", "curl"])
        + zypp_install(t2, "libcurl4", "8.1")
        + zypp_install(t2, "curl", "8.1")
        + zypp_command(t3, ["zypper", "-n", "in", "--oldpackage", "libcurl4=8.0"])
        + zypp_install(t3, "libcurl4", "8.0"),
    )
    assert zypp.run().updates == []


def test_zypp_install_completing_a_patch_does_not_count(zypp):
    # seen on Leap 16.0: the newer libcurl4 marks a security patch as applied
    t1, t2 = "2026-12-01 03:00:00", "2026-12-05 03:00:00"
    zypp.write(
        "/var/log/zypp/history",
        zypp_command(t1, ["zypper", "in", "libcurl4"])
        + zypp_install(t1, "libcurl4", "8.0")
        + zypp_command(t2, ["zypper", "-n", "in", "curl"])
        + zypp_install(t2, "libcurl4", "8.1")
        + zypp_install(t2, "curl", "8.1")
        + zypp_patch(t2, "openSUSE-2026-1"),
    )
    assert zypp.run().updates == []


@pytest.mark.parametrize(
    "args",
    [
        ["-t", "patch", "SUSE-2026-1"],
        ["--type=patch", "SUSE-2026-1"],
        ["--type", "patch", "SUSE-2026-1"],
        ["patch:SUSE-2026-1"],
    ],
)
def test_zypp_patch_install_counts(zypp, args):
    t1 = "2026-12-01 03:00:00"
    zypp.write(
        "/var/log/zypp/history",
        zypp_command(t1, ["zypper", "--non-interactive", "in"] + args)
        + zypp_install(t1, "openssl-3")
        + zypp_patch(t1, "SUSE-2026-1"),
    )
    assert [u[:3] for u in zypp.run().updates] == [[str(ts(t1)), "2", "1"]]


def test_zypp_patch_applied_by_yast_counts(zypp):
    t1 = "2026-12-01 03:00:00"
    zypp.write(
        "/var/log/zypp/history",
        zypp_command(t1, ["/usr/lib/YaST2/bin/y2start", "online_update"])
        + zypp_install(t1, "openssl-3")
        + zypp_patch(t1, "SUSE-2026-1"),
    )
    assert [u[:3] for u in zypp.run().updates] == [[str(ts(t1)), "2", "1"]]


def test_zypp_package_named_patch_is_no_update(zypp):
    t1, t2 = "2026-12-01 03:00:00", "2026-12-05 03:00:00"
    zypp.write(
        "/var/log/zypp/history",
        zypp_command(t1, ["zypper", "in", "patch"])
        + zypp_install(t1, "patch", "2.7")
        + zypp_command(t2, ["zypper", "in", "patch"])
        + zypp_install(t2, "patch", "2.8"),
    )
    assert zypp.run().updates == []


# libzypp writes a command line for every program that changes packages
@pytest.mark.parametrize(
    "command", [["/usr/lib/YaST2/bin/y2start", "online_update"], ["/usr/libexec/packagekitd"]]
)
def test_zypp_known_package_counts_without_zypper(zypp, command):
    t1, t2 = "2026-12-01 03:00:00", "2026-12-05 03:00:00"
    zypp.write(
        "/var/log/zypp/history",
        zypp_command(t1, ["zypper", "in", "htop"])
        + zypp_install(t1, "htop", "1.0")
        + zypp_command(t2, command)
        + zypp_install(t2, "htop", "1.1")
        + zypp_install(t2, "nano"),
    )
    assert [u[:3] for u in zypp.run().updates] == [[str(ts(t2)), "2", "1"]]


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


def test_dnf_install_with_upgraded_dependency_does_not_count(dnf):
    db = dnf.dnf_db()
    t1, t2 = ts("2026-12-01 03:00:00"), ts("2026-12-02 03:00:00")
    db.transaction(t1, "-y update", [("libs", UPGRADE), ("libs", UPGRADED)])
    db.transaction(
        t2, "install -y tool tool-utils", [("tool", INSTALL), ("libs", UPGRADE), ("libs", UPGRADED)]
    )
    assert dnf.run().updates == [[str(t1), "2", "1", "dnf -y update"]]


@pytest.mark.parametrize(
    "cmdline",
    [
        "",
        "-x kernel* upgrade",
        "upgrade-minimal --security",
        "distro-sync",
        "up",
        "--refresh update",
    ],
)
def test_dnf_update_commands_and_empty_command_count(dnf, cmdline):
    db = dnf.dnf_db()
    t1 = ts("2026-12-01 03:00:00")
    db.transaction(t1, cmdline, [("a", UPGRADE), ("a", UPGRADED)])
    assert [u[:3] for u in dnf.run().updates] == [[str(t1), "2", "1"]]


@pytest.mark.parametrize("cmdline", ["reinstall a", "history undo 4", "swap a b", "-y install a"])
def test_dnf_other_commands_do_not_count(dnf, cmdline):
    db = dnf.dnf_db()
    db.transaction(ts("2026-12-01 03:00:00"), cmdline, [("a", UPGRADE), ("a", UPGRADED)])
    assert dnf.run().updates == []


def test_dnf_old_state_file_is_rebuilt(dnf):
    db = dnf.dnf_db()
    t1, t2 = ts("2026-12-01 03:00:00"), ts("2026-12-02 03:00:00")
    db.transaction(t1, "update", [("a", UPGRADE)])
    db.transaction(t2, "install b", [("b", INSTALL), ("a", UPGRADE)])
    # written by 2.5.6, newer than the database: without the new header the fast path
    # would print it unchanged
    dnf.state.parent.mkdir(parents=True, exist_ok=True)
    dnf.state.write_text(
        f"# linux_patch_day state 1\nupdate|{t2}|2|1|dnf install b\nupdate|{t1}|2|1|dnf update\n"
    )
    age(dnf, "/var/lib/dnf/history.sqlite")
    assert [u[0] for u in dnf.run().updates] == [str(t1)]
    assert dnf.state.read_text().splitlines()[0] == "# linux_patch_day state 2"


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


# --------------------------------------------- state file, fast path, baseline

STATE_HEADER = "# linux_patch_day state 2"
T1, T2, T3 = "2026-11-01 03:00:00", "2026-11-15 03:00:00", "2026-12-01 03:00:00"


def age(host, *paths, mtime=None):
    """Set the mtime of files below the root, and of their directories."""
    mtime = ts("2026-01-01 00:00:00") if mtime is None else mtime
    for path in paths:
        target = host.root / path.lstrip("/")
        os.utime(target, (mtime, mtime))
        os.utime(target.parent, (mtime, mtime))


def test_state_file_is_written(apt):
    apt.write("/var/log/apt/history.log", apt_block(T1, upgrade="a (1, 2)"))
    before = time.time()
    apt.run()
    lines = apt.state.read_text().splitlines()
    assert lines[0] == STATE_HEADER
    assert lines[1:] == [f"update|{ts(T1)}|2|1|apt-get -y upgrade"]
    assert before - 1 <= apt.state.stat().st_mtime <= time.time()
    assert not list(apt.vardir.glob("linux_patch_day.state.*"))


def test_fast_path_outputs_state_file_only(apt):
    apt.write("/var/log/apt/history.log", apt_block(T1, upgrade="a (1, 2)"))
    age(apt, "/var/log/apt/history.log")
    first = apt.run()
    # changed, but not newer than the state file: not read again
    apt.write("/var/log/apt/history.log", apt_block(T2, upgrade="b (1, 2)"))
    age(apt, "/var/log/apt/history.log")
    assert apt.run().stdout == first.stdout
    # newer: read again
    apt.write("/var/log/apt/history.log", apt_block(T3, upgrade="c (1, 2)"))
    assert [u[0] for u in apt.run().updates] == [str(ts(T3)), str(ts(T1))]


def test_deleted_log_keeps_known_runs(apt):
    apt.write("/var/log/apt/history.log", apt_block(T1, upgrade="a (1, 2)"))
    apt.run()
    (apt.root / "var/log/apt/history.log").unlink()
    run = apt.run()
    assert [u[0] for u in run.updates] == [str(ts(T1))]
    # a new log after the deletion adds to the known runs
    apt.write("/var/log/apt/history.log", apt_block(T2, upgrade="b (1, 2)"))
    assert [u[0] for u in apt.run().updates] == [str(ts(T2)), str(ts(T1))]


def test_empty_log_keeps_known_runs(apt):
    apt.write("/var/log/apt/history.log", apt_block(T1, upgrade="a (1, 2)"))
    apt.run()
    apt.write("/var/log/apt/history.log", "")
    assert [u[0] for u in apt.run().updates] == [str(ts(T1))]


def test_rotated_log_keeps_known_runs(apt):
    apt.write(
        "/var/log/apt/history.log",
        apt_block(T1, upgrade="a (1, 2)") + apt_block(T2, upgrade="b (1, 2)"),
    )
    apt.run()
    # logrotate: history.log -> history.log.1.gz, older archives drop out
    log = apt.root / "var/log/apt/history.log"
    apt.write("/var/log/apt/history.log.1.gz", log.read_text())
    log.unlink()
    assert [u[0] for u in apt.run().updates] == [str(ts(T2)), str(ts(T1))]
    (apt.root / "var/log/apt/history.log.1.gz").unlink()
    apt.write("/var/log/apt/history.log", apt_block(T3, upgrade="c (1, 2)"))
    assert [u[0] for u in apt.run().updates] == [str(ts(T3)), str(ts(T2)), str(ts(T1))]


def test_log_replaces_known_runs_in_the_time_it_covers(apt):
    cmd = "/usr/bin/unattended-upgrade"
    apt.write("/var/log/apt/history.log", apt_block(T3, upgrade="a (1, 2)", cmd=cmd))
    apt.run()
    apt.write(
        "/var/log/apt/history.log",
        apt_block(T3, upgrade="a (1, 2)", cmd=cmd)
        + apt_block("2026-12-01 03:05:00", upgrade="b (1, 2)", cmd=cmd),
    )
    assert apt.run().updates == [[str(ts(T3)), "2", "2", cmd]]


def _three_archives(apt):
    apt.write(
        "/var/log/apt/history.log.2.gz",
        apt_block(T1, upgrade="a (1, 2)"),
        mtime=ts("2026-11-02 00:00:00"),
    )
    apt.write(
        "/var/log/apt/history.log.1.gz",
        apt_block(T2, upgrade="b (1, 2)"),
        mtime=ts("2026-11-16 00:00:00"),
    )
    apt.write("/var/log/apt/history.log", apt_block(T3, upgrade="c (1, 2)"))


def test_known_run_in_the_first_second_of_a_new_log_is_kept(zypp):
    # seen on Leap 16.0: zypper up, log deleted, the next zypper run in the same second
    t1 = "2026-12-01 03:00:00"
    zypp.write("/var/log/zypp/history", zypp_command(t1, ["zypper", "up"]) + zypp_install(t1, "a"))
    zypp.run()
    zypp.write(
        "/var/log/zypp/history",
        zypp_command(t1, ["zypper", "rm", "b"]) + f"{t1}|remove |b|1|x86_64|root@srv01|\n",
    )
    assert zypp.run().updates == [[str(ts(t1)), "2", "1", "zypper up"]]


def test_known_run_still_in_the_log_is_not_doubled(zypp):
    t1 = "2026-12-01 03:00:00"
    zypp.write("/var/log/zypp/history", zypp_command(t1, ["zypper", "up"]) + zypp_install(t1, "a"))
    zypp.run()
    age(zypp, "/var/log/zypp/history")
    zypp.write(
        "/var/log/zypp/history",
        zypp_command(t1, ["zypper", "up"]) + zypp_install(t1, "a") + zypp_install(t1, "b"),
    )
    assert zypp.run().updates == [[str(ts(t1)), "2", "2", "zypper up"]]


def test_only_youngest_archive_is_read_with_a_state_file(apt):
    apt.state.write_text(STATE_HEADER + "\n")
    os.utime(apt.state, (0, 0))
    _three_archives(apt)
    assert [u[0] for u in apt.run().updates] == [str(ts(T3)), str(ts(T2))]


def test_changed_config_reads_all_archives(apt):
    apt.state.write_text(STATE_HEADER + "\n")
    os.utime(apt.state, (0, 0))
    apt.config.write_text("updatecount=10\n")
    _three_archives(apt)
    assert [u[0] for u in apt.run().updates] == [str(ts(T3)), str(ts(T2)), str(ts(T1))]


def test_defective_state_file_is_replaced(apt):
    apt.state.write_text("garbage\n\x00\x01|||\n")
    _three_archives(apt)
    assert len(apt.run().updates) == 3
    assert apt.state.read_text().splitlines()[0] == STATE_HEADER


def test_invalid_lines_in_state_file_are_dropped(apt):
    apt.state.write_text(
        STATE_HEADER
        + f"\nupdate|{ts(T1)}|2|1|ok\nupdate|x|2|1|bad\nupdate|1|2\nbaseline|y\nnonsense\n"
    )
    os.utime(apt.state, (0, 0))
    apt.write("/var/log/apt/history.log", "")
    run = apt.run()
    assert run.updates == [[str(ts(T1)), "2", "1", "ok"]]
    assert run.baseline is None


def test_state_file_not_writable(apt):
    if os.geteuid() == 0:
        pytest.skip("root writes everything")
    apt.write("/var/log/apt/history.log", apt_block(T1, upgrade="a (1, 2)"))
    apt.vardir.chmod(0o555)
    try:
        run = apt.run()
    finally:
        apt.vardir.chmod(0o755)
    assert run.info[:2] == ["apt", "ok"]
    assert "state" in run.info[2]
    assert [u[0] for u in run.updates] == [str(ts(T1))]


def test_error_keeps_state_file(apt):
    if os.geteuid() == 0:
        pytest.skip("root reads everything")
    log = apt.write("/var/log/apt/history.log", apt_block(T1, upgrade="a (1, 2)"))
    apt.run()
    content = apt.state.read_text()
    log.chmod(0)
    os.utime(log, None)
    run = apt.run()
    assert run.info[1] == "error"
    assert [u[0] for u in run.updates] == [str(ts(T1))]
    assert apt.state.read_text() == content


def test_baseline_from_dpkg_is_frozen_until_first_run(apt):
    apt.write("/var/lib/dpkg/info/bash.list", "", mtime=ts("2026-06-01 10:00:00"))
    apt.write("/var/lib/dpkg/info/curl:amd64.list", "", mtime=ts("2026-07-01 10:00:00"))
    apt.write("/var/lib/dpkg/info/check-mk-agent.list", "", mtime=ts("2026-08-01 10:00:00"))
    apt.write("/var/log/apt/history.log", apt_block(T1, install="htop (1)"))
    run = apt.run()
    assert run.updates == []
    assert run.baseline == [str(ts("2026-07-01 10:00:00"))]
    # a package installed later does not move the estimate
    apt.write("/var/lib/dpkg/info/htop.list", "")
    apt.write("/var/log/apt/history.log", apt_block(T2, install="htop (1)"))
    assert apt.run().baseline == [str(ts("2026-07-01 10:00:00"))]
    # failed runs neither
    apt.write("/var/log/apt/history.log", apt_block(T2, upgrade="a (1, 2)", error="x"))
    assert apt.run().baseline == [str(ts("2026-07-01 10:00:00"))]
    # the first real run replaces it
    apt.write("/var/log/apt/history.log", apt_block(T3, upgrade="a (1, 2)"))
    run = apt.run()
    assert run.baseline is None
    assert "baseline" not in apt.state.read_text()


def test_baseline_from_rpm(dnf):
    dnf.tool(
        "rpm",
        "#!/bin/sh\nprintf '%s\\n' '1780000000 bash' '1790000000 glibc'"
        " '1799999999 check-mk-agent'\n",
    )
    assert dnf.run().baseline == ["1790000000"]


def test_no_baseline_without_package_database(zypp):
    run = zypp.run()
    assert run.updates == []
    assert run.baseline is None


def test_dnf_write_ahead_log_counts_as_change(dnf):
    db = dnf.dnf_db()
    db.transaction(ts(T1), "update", [("a", UPGRADE)])
    dnf.run()
    db.transaction(ts(T2), "update", [("b", UPGRADE)])
    age(dnf, "/var/lib/dnf/history.sqlite")
    assert [u[0] for u in dnf.run().updates] == [str(ts(T1))]
    dnf.write("/var/lib/dnf/history.sqlite-wal", "")
    assert [u[0] for u in dnf.run().updates] == [str(ts(T2)), str(ts(T1))]
