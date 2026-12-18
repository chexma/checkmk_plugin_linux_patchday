#!/usr/bin/env python3
"""Tests for section, check and rules of linux_patch_day (all names are fictional)."""

import datetime
from pathlib import Path

import pytest
from cmk.agent_based.v2 import Attributes, Metric, Result, Service, State
from cmk.bakery.v2_unstable import OS, Plugin, PluginConfig
from cmk.inventory_ui.v1_unstable import TextField
from cmk_addons.plugins.linux_patch_day.agent_based import linux_patch_day as plugin
from cmk_addons.plugins.linux_patch_day.agent_based.linux_patch_day import (
    Section,
    Update,
    check_linux_patch_day,
    discover_linux_patch_day,
    inventory_linux_patch_day,
    parse_linux_patch_day,
)
from cmk_addons.plugins.linux_patch_day.bakery.linux_patch_day import (
    Config,
    Deployment,
    bakery_plugin_linux_patch_day,
    get_linux_patch_day_files,
)

DEFAULT_PARAMS = plugin.check_plugin_linux_patch_day.check_default_parameters


def epoch(text: str) -> int:
    """Epoch of a local time 'YYYY-MM-DD HH:MM', the check shows local times."""
    return int(datetime.datetime.strptime(text, "%Y-%m-%d %H:%M").timestamp())


AGENT_OUTPUT = f"""\
info|dnf|ok|
update|{epoch("2026-12-12 03:10")}|2|87|dnf -y update
update|{epoch("2026-12-05 02:00")}|4|3|dnf -y update
update|{epoch("2026-11-20 02:00")}|3|1|dnf upgrade curl
update|{epoch("2026-09-03 08:30")}|2|1|dnf upgrade openssl
"""


def parse(text: str) -> Section | None:
    return parse_linux_patch_day([line.split("|") for line in text.splitlines()])


@pytest.fixture(name="today", autouse=True)
def _today(monkeypatch):
    monkeypatch.setattr(plugin, "_today", lambda: datetime.date(2026, 12, 17))


def check(section, params=None):
    return list(check_linux_patch_day({**DEFAULT_PARAMS, **(params or {})}, section))


def test_parse():
    section = parse(AGENT_OUTPUT)
    assert section.package_manager == "dnf"
    assert section.status == "ok"
    assert section.baseline is None
    assert section.updates[0] == Update(epoch("2026-12-12 03:10"), 2, 87, "dnf -y update")
    assert len(section.updates) == 4


def test_parse_ignores_broken_lines():
    section = parse("info|apt|ok|\nupdate|x|2|1|a\nupdate|1|2\nbaseline|y\nfoo|bar\n")
    assert section.updates == [] and section.baseline is None


def test_parse_without_info_line():
    assert parse("") is None


def test_parse_keeps_pipes_in_message():
    assert parse("info|apt|error|cannot read a|b\n").message == "cannot read a|b"


def test_discovery():
    assert list(discover_linux_patch_day(parse(AGENT_OUTPUT))) == [Service()]


def test_check_summary_details_and_metric():
    result, age_result, metric = check(parse(AGENT_OUTPUT))
    assert result.state is State.OK
    assert result.summary == (
        "Last updates installed at 12 Dec 2026 - updates shown since 03 Sep 2026"
        " - 2 updates installed - 2 updates with problems"
    )
    assert result.details.splitlines() == [
        "Problem updates",
        "12/05/2026 02:00:00 - Failed - 3 packages upgraded (dnf -y update)",
        "11/20/2026 02:00:00 - Succeeded with Errors - 1 package upgraded (dnf upgrade curl)",
        "",
        "Succeeded updates",
        "12/12/2026 03:10:00 - Succeeded - 87 packages upgraded (dnf -y update)",
        "09/03/2026 08:30:00 - Succeeded - 1 package upgraded (dnf upgrade openssl)",
        "",
        "Source: dnf",
    ]
    assert age_result == Result(state=State.OK, summary="Newest Update: 5.0 d")
    assert metric == Metric("days", 5.0, levels=(30.0, 90.0))


def test_failed_runs_do_not_reset_the_age():
    section = parse(
        f"info|apt|ok|\nupdate|{epoch('2026-12-16 23:59')}|4|5|apt-get upgrade\n"
        f"update|{epoch('2026-10-01 00:01')}|2|5|apt-get upgrade\n"
    )
    result, age_result, metric = check(section)
    assert result.summary.startswith("Last updates installed at 01 Oct 2026")
    assert age_result.state is State.WARN
    assert metric.value == 77


def test_succeeded_with_errors_resets_the_age():
    section = parse(f"info|dnf|ok|\nupdate|{epoch('2026-12-16 10:00')}|3|5|dnf update\n")
    _result, _age, metric = check(section)
    assert metric.value == 1


@pytest.mark.parametrize(
    "levels, state",
    [
        (("fixed", (3, 10)), State.WARN),
        (("fixed", (2, 4)), State.CRIT),
        (("no_levels", None), State.OK),
    ],
)
def test_levels(levels, state):
    _result, age_result, _metric = check(parse(AGENT_OUTPUT), {"levels": levels})
    assert age_result.state is state


def test_age_counts_from_midnight_of_the_patch_day():
    section = parse(f"info|apt|ok|\nupdate|{epoch('2026-12-16 23:59')}|2|1|apt-get upgrade\n")
    assert check(section)[2].value == 1
    section = parse(f"info|apt|ok|\nupdate|{epoch('2026-12-17 00:01')}|2|1|apt-get upgrade\n")
    assert check(section)[2].value == 0


def test_baseline_only():
    section = parse(f"info|apt|ok|\nbaseline|{epoch('2026-07-01 10:00')}\n")
    result, age_result, metric = check(section)
    assert result == Result(
        state=State.OK,
        summary="No update recorded - package database last changed at 01 Jul 2026",
        details="Source: apt",
    )
    assert age_result.state is State.CRIT
    assert metric.value == 169


def test_baseline_with_failed_runs():
    section = parse(
        f"info|apt|ok|\nupdate|{epoch('2026-12-01 03:00')}|4|2|apt-get upgrade\n"
        f"baseline|{epoch('2026-07-01 10:00')}\n"
    )
    result, _age, metric = check(section)
    assert result.summary == (
        "No update recorded - package database last changed at 01 Jul 2026"
        " - 1 updates with problems"
    )
    assert "12/01/2026 03:00:00 - Failed - 2 packages upgraded" in result.details
    assert metric.value == 169


def test_nothing_known():
    assert check(parse("info|zypp|ok|\n")) == [
        Result(
            state=State.UNKNOWN,
            summary="No patch run recorded and no package database found",
            details="Source: zypp",
        )
    ]


def test_only_failed_runs_without_baseline():
    section = parse(f"info|apt|ok|\nupdate|{epoch('2026-12-01 03:00')}|4|2|apt-get upgrade\n")
    (result,) = check(section)
    assert result.state is State.UNKNOWN
    assert result.summary == "No successful update recorded - 1 updates with problems"


def test_unreadable_source_without_known_state():
    (result,) = check(parse("info|dnf|error|cannot read /var/lib/dnf/history.sqlite\n"))
    assert result.state is State.UNKNOWN
    assert result.summary == (
        "Cannot read the package history: cannot read /var/lib/dnf/history.sqlite"
    )


def test_unreadable_source_with_known_state():
    section = parse(AGENT_OUTPUT.replace("info|dnf|ok|", "info|dnf|error|cannot read db"))
    result, age_result, _metric = check(section)
    assert result.state is State.OK
    assert result.details.endswith(
        "Source: dnf\nThe package history could not be read, this is the last known state:"
        " cannot read db"
    )
    assert age_result.state is State.OK


def test_note_from_agent_is_shown_in_details():
    section = parse(AGENT_OUTPUT.replace("info|dnf|ok|", "info|dnf|ok|cannot write state file"))
    result = check(section)[0]
    assert result.state is State.OK
    assert result.details.endswith("Source: dnf\nNote: cannot write state file")


def test_empty_command_is_not_shown():
    section = parse(f"info|zypp|ok|\nupdate|{epoch('2026-12-16 10:00')}|2|1|\n")
    assert "1 package upgraded\n" in check(section)[0].details + "\n"


def test_check_ruleset_form():
    from cmk_addons.plugins.linux_patch_day.rulesets import linux_patch_day as ruleset

    rule = ruleset.rule_spec_linux_patch_day
    assert rule.name == plugin.check_plugin_linux_patch_day.check_ruleset_name
    form = rule.parameter_form()
    assert form.elements["levels"].parameter_form.prefill_fixed_levels.value == (30, 90)
    assert DEFAULT_PARAMS == {"levels": ("fixed", (30, 90))}


# ---------------------------------------------------------------- inventory


PATCHDAY_PATH = ["software", "os", "patchday"]


INVENTORY_DEFAULTS = plugin.inventory_plugin_linux_patch_day.inventory_default_parameters


def inventory(section, params=None):
    return list(inventory_linux_patch_day({**INVENTORY_DEFAULTS, **(params or {})}, section))


def test_inventory_has_only_the_last_successful_run():
    # newest run failed, the one before succeeded with errors
    section = parse(
        f"info|dnf|ok|\nupdate|{epoch('2026-12-16 03:00')}|4|2|dnf update\n"
        f"update|{epoch('2026-12-10 03:00')}|3|2|dnf update\n"
        f"update|{epoch('2026-12-01 03:00')}|2|2|dnf update\n"
    )
    assert inventory(section) == [
        Attributes(
            path=PATCHDAY_PATH,
            inventory_attributes={"last_update": "2026-12-10 03:00:00"},
        )
    ]


@pytest.mark.parametrize(
    "date_format, text",
    [
        ("german", "10.12.2026 15:04:05"),
        ("iso", "2026-12-10 15:04:05"),
        ("us", "12/10/2026 15:04:05"),
        ("british", "10/12/2026 15:04:05"),
        ("unknown", "2026-12-10 15:04:05"),
    ],
)
def test_inventory_date_formats(date_format, text):
    stamp = epoch("2026-12-10 15:04") + 5
    section = parse(f"info|apt|ok|\nupdate|{stamp}|2|1|apt-get upgrade\n")
    (attributes,) = inventory(section, {"date_format": date_format})
    assert attributes.inventory_attributes == {"last_update": text}


def test_inventory_default_is_iso():
    assert INVENTORY_DEFAULTS == {"date_format": "iso"}


def test_inventory_ruleset_offers_all_formats():
    from cmk_addons.plugins.linux_patch_day.rulesets import inventory as inventory_rules

    rule = inventory_rules.rule_spec_linux_patch_day_inventory
    assert rule.name == plugin.inventory_plugin_linux_patch_day.inventory_ruleset_name
    choice = rule.parameter_form().elements["date_format"].parameter_form
    assert {e.name for e in choice.elements} == set(plugin.DATE_FORMATS)
    assert choice.prefill.value == "iso"


@pytest.mark.parametrize(
    "output",
    [
        "info|apt|ok|\n",
        f"info|apt|ok|\nbaseline|{epoch('2026-07-01 10:00')}\n",
        f"info|apt|ok|\nupdate|{epoch('2026-12-01 03:00')}|4|2|apt-get upgrade\n",
        "info|dnf|error|cannot read db\n",
    ],
)
def test_no_inventory_without_successful_run(output):
    # neither the estimate nor failed runs are a patch run
    assert inventory(parse(output)) == []


def test_nothing_written_to_the_builtin_os_node():
    section = parse(f"info|apt|ok|\nupdate|{epoch('2026-12-10 03:00')}|2|1|apt-get upgrade\n")
    assert all(list(a.path) == PATCHDAY_PATH for a in inventory(section))


# ------------------------------------------------------------- inventory_ui


def _builtin_node_paths():
    # namespace packages without __init__.py: walk the directories instead of pkgutil
    import importlib

    import cmk.plugins

    paths = set()
    for root in map(Path, cmk.plugins.__path__):
        for file in sorted(root.glob("*/inventory_ui/*.py")):
            if file.name.startswith("_"):
                continue
            module = importlib.import_module(
                f"cmk.plugins.{file.parent.parent.name}.inventory_ui.{file.stem}"
            )
            for name, value in vars(module).items():
                if name.startswith("node_"):
                    paths.add(tuple(value.path))
    return paths


def test_patchday_node():
    from cmk_addons.plugins.linux_patch_day.inventory_ui import patchday

    node = patchday.node_software_os_patchday
    assert list(node.path) == PATCHDAY_PATH
    assert set(node.attributes) == {"last_update"}
    field = node.attributes["last_update"]
    assert isinstance(field, TextField)  # the plugins store formatted text
    assert field.title.localize(lambda x: x) == "Last Update"


def test_patchday_node_is_not_a_builtin_node():
    # the GUI keeps only the first node per path: never redefine a Checkmk node
    builtin = _builtin_node_paths()
    assert ("software", "os") in builtin  # the scan works
    assert tuple(PATCHDAY_PATH) not in builtin


def test_only_the_patchday_node_is_defined():
    ui_dir = Path(plugin.__file__).parent.parent / "inventory_ui"
    assert sorted(p.name for p in ui_dir.glob("*.py")) == ["patchday.py"]


# ------------------------------------------------------------------- bakery


def test_bakery_deploys_plugin_and_config():
    conf = Config.model_validate(
        {
            "deployment": (
                "deploy",
                {
                    "updatecount": 20,
                    "exclude_agent": True,
                    "exclude": [" linux-", ""],
                    "execution": ("cached", 7200.0),
                },
            )
        }
    )
    assert list(get_linux_patch_day_files(conf)) == [
        Plugin(base_os=OS.LINUX, source=Path("linux_patch_day.sh"), interval=7200),
        PluginConfig(
            base_os=OS.LINUX,
            lines=["updatecount=20", "exclude=check-mk-agent", "exclude=linux-"],
            target=Path("linux_patch_day.cfg"),
            include_header=True,
        ),
    ]


def test_bakery_synchronous_without_exclusions():
    conf = Config.model_validate(
        {
            "deployment": (
                "deploy",
                {"updatecount": 30, "exclude_agent": False, "execution": ("every_call", None)},
            )
        }
    )
    plugin_file, config = get_linux_patch_day_files(conf)
    assert plugin_file.interval is None
    assert config.lines == ["updatecount=30"]


def test_bakery_defaults():
    # what the rule form stores with its prefills
    defaults = {"updatecount": 10, "exclude_agent": True, "execution": ("cached", 3600.0)}
    plugin_file, config = get_linux_patch_day_files(
        Config.model_validate({"deployment": ("deploy", defaults)})
    )
    assert plugin_file.interval == 3600
    assert config.lines == ["updatecount=10", "exclude=check-mk-agent"]


@pytest.mark.parametrize(
    "old, execution",
    [
        ({"updatecount": 30, "exclude_agent": True}, ("every_call", None)),
        ({"updatecount": 30, "exclude_agent": True, "interval": 1800.0}, ("cached", 1800.0)),
    ],
)
def test_rules_of_version_2_5_0_keep_their_behaviour(old, execution):
    from cmk_addons.plugins.linux_patch_day.rulesets.agent_config import migrate_deployment

    new = migrate_deployment(old)
    assert new["execution"] == execution and "interval" not in new
    assert migrate_deployment(new) == new
    # the bakery copes with rules the migration did not touch yet
    deployment = Config.model_validate({"deployment": ("deploy", old)}).deployment[1]
    assert deployment.execution == execution


def test_bakery_do_not_deploy():
    conf = Config.model_validate({"deployment": ("do_not_deploy", None)})
    assert list(get_linux_patch_day_files(conf)) == []


def test_bakery_rule_form_matches_bakery_config():
    from cmk_addons.plugins.linux_patch_day.rulesets import agent_config

    rule = agent_config.rule_spec_linux_patch_day_bakery
    assert rule.name == bakery_plugin_linux_patch_day.name
    deploy = rule.parameter_form().elements["deployment"].parameter_form.elements[0]
    assert set(deploy.parameter_form.elements) == set(Deployment.model_fields)
    elements = deploy.parameter_form.elements
    assert elements["exclude_agent"].parameter_form.prefill.value
    assert (
        elements["updatecount"].parameter_form.prefill.value
        == Deployment.model_fields["updatecount"].default
        == 10
    )
    execution = elements["execution"].parameter_form
    assert execution.prefill.value == "cached"
    assert execution.elements[0].parameter_form.prefill.value == 3600.0
