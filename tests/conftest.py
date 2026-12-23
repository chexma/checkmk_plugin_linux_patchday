#!/usr/bin/env python3
"""Fixtures for running the Bash agent plugin against a fake root directory."""

import bz2
import gzip
import lzma
import os
import sqlite3
import subprocess
import sys
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

import pytest

PLUGIN = Path(__file__).parent.parent / "plugins/linux_patch_day/agents/linux_patch_day.sh"
DNF_SCHEMA = Path(__file__).parent / "data/dnf4_create_tables.sql"

# Stand-ins for decompressors the devcontainer lacks; real hosts have them.
_SHIM = """#!{python}
import sys, {module}
sys.stdout.buffer.write({module}.decompress(open(sys.argv[-1], "rb").read()))
"""


@dataclass
class Run:
    """Result of one agent run, split into the line types of the section."""

    stdout: str
    stderr: str
    info: list[str] = field(default_factory=list)
    updates: list[list[str]] = field(default_factory=list)
    baseline: list[str] | None = None


class FakeHost:
    """A directory tree that the agent plugin sees as / (LINUX_PATCH_DAY_ROOT)."""

    def __init__(self, base: Path):
        self.root = base / "root"
        self.vardir = base / "var"
        self.confdir = base / "conf"
        self.bindir = base / "bin"
        for path in (self.root, self.vardir, self.confdir, self.bindir):
            path.mkdir()
        for name, module in (("xz", "lzma"), ("bzip2", "bz2")):
            self.tool(name, _SHIM.format(python=sys.executable, module=module))
        # dnf systems bring their own Python
        (self.root / "usr/libexec").mkdir(parents=True)
        (self.root / "usr/libexec/platform-python").symlink_to(sys.executable)
        self.databases: list[DnfHistory] = []

    @property
    def state(self) -> Path:
        return self.vardir / "linux_patch_day.state"

    @property
    def config(self) -> Path:
        return self.confdir / "linux_patch_day.cfg"

    def os_release(self, os_id: str, id_like: str = "") -> None:
        self.write("/etc/os-release", f'NAME="Test"\nID="{os_id}"\nID_LIKE="{id_like}"\n')

    def write(self, path: str, content: str | bytes, mtime: float | None = None) -> Path:
        target = self.root / path.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, str):
            content = textwrap.dedent(content).encode()
        if target.suffix == ".gz":
            content = gzip.compress(content)
        elif target.suffix == ".xz":
            content = lzma.compress(content)
        elif target.suffix == ".bz2":
            content = bz2.compress(content)
        target.write_bytes(content)
        if mtime is not None:
            os.utime(target, (mtime, mtime))
        return target

    def tool(self, name: str, script: str) -> None:
        path = self.bindir / name
        path.write_text(script)
        path.chmod(0o755)

    def dnf_db(self) -> "DnfHistory":
        self.databases.append(DnfHistory(self.root / "var/lib/dnf/history.sqlite"))
        return self.databases[-1]

    def run(self) -> Run:
        env = {
            "PATH": f"{self.bindir}:/usr/bin:/bin",
            "TZ": "UTC",
            "LC_ALL": "C",
            "MK_VARDIR": str(self.vardir),
            "MK_CONFDIR": str(self.confdir),
            "LINUX_PATCH_DAY_ROOT": str(self.root),
        }
        proc = subprocess.run(
            ["bash", str(PLUGIN)], env=env, capture_output=True, text=True, check=True
        )
        run = Run(proc.stdout, proc.stderr)
        lines = proc.stdout.splitlines()
        if lines:
            assert lines[0] == "<<<linux_patch_day:sep(124)>>>"
        for line in lines[1:]:
            kind, *fields = line.split("|")
            if kind == "info":
                run.info = fields
            elif kind == "update":
                run.updates.append(fields)
            elif kind == "baseline":
                run.baseline = fields
            else:
                raise AssertionError(f"unexpected line {line!r}")
        return run


class DnfHistory:
    """dnf 4 history database with the upstream schema."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.con = sqlite3.connect(path)
        schema = DNF_SCHEMA.read_text()
        self.con.executescript(schema[schema.index("(") + 1 : schema.rindex(")")])
        self.items: dict[str, int] = {}
        self.versions = 0

    def transaction(self, begin, cmdline, items, state=1, end=None, item_state=1):
        """items: (name, action) pairs"""
        cur = self.con.execute(
            "INSERT INTO trans (dt_begin, dt_end, releasever, user_id, cmdline, state)"
            " VALUES (?, ?, '9', 0, ?, ?)",
            (begin, begin + 60 if end is None else end, cmdline, state),
        )
        trans_id = cur.lastrowid
        for name, action in items:
            self.versions += 1
            version = str(self.versions)
            item_id = self.con.execute("INSERT INTO item (item_type) VALUES (1)").lastrowid
            self.con.execute(
                "INSERT INTO rpm VALUES (?, ?, 0, ?, '1.el9', 'x86_64')",
                (item_id, name, version),
            )
            self.items[name] = item_id
            self.con.execute(
                "INSERT INTO trans_item (trans_id, item_id, action, reason, state)"
                " VALUES (?, ?, ?, 1, ?)",
                (trans_id, item_id, action, item_state),
            )
        self.con.commit()
        return trans_id


@pytest.fixture(name="host")
def _host(tmp_path):
    host = FakeHost(tmp_path)
    yield host
    for database in host.databases:
        database.con.close()
