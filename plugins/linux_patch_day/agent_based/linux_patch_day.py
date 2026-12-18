#!/usr/bin/env python3
"""Days since the last patch run of a Linux host (service "Patchday").

Linux counterpart of windows_patch_day, with the same service name, summary
and metric.

<<<linux_patch_day:sep(124)>>>
info|dnf|ok|
update|1797041422|2|87|dnf -y update
baseline|1790000000

info: package manager, ok/error, message. update: start of the run (epoch),
result (2 Succeeded, 3 Succeeded with Errors, 4 Failed, 5 Aborted), number of
upgraded packages, command. baseline: estimated date of the last patch run,
only sent while there is no successful run.
"""

import datetime
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from cmk.agent_based.v2 import (
    AgentSection,
    Attributes,
    CheckPlugin,
    CheckResult,
    DiscoveryResult,
    InventoryPlugin,
    InventoryResult,
    Result,
    Service,
    State,
    StringTable,
    check_levels,
)

RESULTS = {
    2: "Succeeded",
    3: "Succeeded with Errors",
    4: "Failed",
    5: "Aborted",
}
# Runs that upgraded packages; failed and aborted runs do not reset the age
PATCHED = {2, 3}
DEFAULT_LEVELS = ("fixed", (30, 90))


@dataclass(frozen=True)
class Update:
    epoch: int
    result: int
    count: int
    command: str


@dataclass
class Section:
    package_manager: str
    status: str
    message: str
    updates: list[Update] = field(default_factory=list)
    baseline: int | None = None


def parse_linux_patch_day(string_table: StringTable) -> Section | None:
    section = None
    updates: list[Update] = []
    baseline = None
    for line in string_table:
        match line:
            case ["info", package_manager, status, *message]:
                section = Section(package_manager, status, "|".join(message))
            case ["update", epoch, result, count, *command] if (
                epoch.isdigit() and result.isdigit() and count.isdigit()
            ):
                updates.append(Update(int(epoch), int(result), int(count), "|".join(command)))
            case ["baseline", epoch] if epoch.isdigit():
                baseline = int(epoch)
    if section is None:
        return None
    section.updates = sorted(updates, key=lambda u: u.epoch, reverse=True)
    section.baseline = baseline
    return section


agent_section_linux_patch_day = AgentSection(
    name="linux_patch_day",
    parse_function=parse_linux_patch_day,
)


def discover_linux_patch_day(section: Section) -> DiscoveryResult:
    yield Service()


def _today() -> datetime.date:
    return datetime.date.today()


def _local(epoch: int) -> datetime.datetime:
    return datetime.datetime.fromtimestamp(epoch)


def _day(epoch: int) -> str:
    return _local(epoch).strftime("%d %b %Y")


def _line(update: Update) -> str:
    packages = "package" if update.count == 1 else "packages"
    text = (
        f"{_local(update.epoch).strftime('%m/%d/%Y %H:%M:%S')}"
        f" - {RESULTS.get(update.result, f'Result {update.result}')}"
        f" - {update.count} {packages} upgraded"
    )
    return f"{text} ({update.command})" if update.command else text


def _details(section: Section, problems: list[Update], succeeded: list[Update]) -> str:
    blocks = []
    if section.updates:
        blocks.append("\n".join(["Problem updates", *map(_line, problems)]))
        blocks.append("\n".join(["Succeeded updates", *map(_line, succeeded)]))
    footer = [f"Source: {section.package_manager}"]
    if section.status != "ok":
        footer.append(
            f"The package history could not be read, this is the last known state: "
            f"{section.message}"
        )
    elif section.message:
        footer.append(f"Note: {section.message}")
    blocks.append("\n".join(footer))
    return "\n\n".join(blocks)


def check_linux_patch_day(params: Mapping[str, Any], section: Section) -> CheckResult:
    if section.status != "ok" and not section.updates and section.baseline is None:
        yield Result(
            state=State.UNKNOWN,
            summary=f"Cannot read the package history: {section.message}",
        )
        return

    succeeded = [u for u in section.updates if u.result == 2]
    problems = [u for u in section.updates if u.result != 2]
    patched = [u.epoch for u in section.updates if u.result in PATCHED]
    details = _details(section, problems, succeeded)

    if patched:
        reference = max(patched)
        summary = (
            f"Last updates installed at {_day(reference)}"
            f" - updates shown since {_day(min(u.epoch for u in section.updates))}"
            f" - {len(succeeded)} updates installed - {len(problems)} updates with problems"
        )
    elif section.baseline is not None:
        reference = section.baseline
        summary = f"No update recorded - package database last changed at {_day(reference)}"
        if problems:
            summary += f" - {len(problems)} updates with problems"
    else:
        summary = (
            f"No successful update recorded - {len(problems)} updates with problems"
            if problems
            else "No patch run recorded and no package database found"
        )
        yield Result(state=State.UNKNOWN, summary=summary, details=details)
        return

    yield Result(state=State.OK, summary=summary, details=details)
    # Whole days since midnight of the patch day, as in windows_patch_day
    age = (_today() - _local(reference).date()).days
    yield from check_levels(
        age,
        levels_upper=params.get("levels", DEFAULT_LEVELS),
        metric_name="days",
        label="Newest Update",
        render_func=lambda v: f"{v:.1f} d",
    )


check_plugin_linux_patch_day = CheckPlugin(
    name="linux_patch_day",
    service_name="Patchday",
    discovery_function=discover_linux_patch_day,
    check_function=check_linux_patch_day,
    check_default_parameters={"levels": DEFAULT_LEVELS},
    check_ruleset_name="linux_patch_day",
)


# Date formats of the inventory entry (rule "Linux patch day inventory"). Numbers
# only: month names would depend on the locale of the Checkmk server.
DATE_FORMATS = {
    "german": "%d.%m.%Y %H:%M:%S",
    "iso": "%Y-%m-%d %H:%M:%S",
    "us": "%m/%d/%Y %H:%M:%S",
    "british": "%d/%m/%Y %H:%M:%S",
}
DEFAULT_DATE_FORMAT = "german"


def inventory_linux_patch_day(params: Mapping[str, Any], section: Section) -> InventoryResult:
    """Only the start of the last run that upgraded packages (the same run the age
    of the service counts from); nothing for the estimate or failed runs. Stored as
    readable text in the local time of the Checkmk server, in the format of the
    rule, so exports and the inventory API show it as it is."""
    patched = [u.epoch for u in section.updates if u.result in PATCHED]
    if not patched:
        return
    date_format = DATE_FORMATS.get(
        str(params.get("date_format")), DATE_FORMATS[DEFAULT_DATE_FORMAT]
    )
    # Directly in the built-in node "Operating system", next to vendor and type. The
    # key must not be one that built-in plugins write there (they would overwrite
    # each other); without a display hint the GUI titles it "Last Update".
    yield Attributes(
        path=["software", "os"],
        inventory_attributes={"last_update": _local(max(patched)).strftime(date_format)},
    )


inventory_plugin_linux_patch_day = InventoryPlugin(
    name="linux_patch_day",
    inventory_function=inventory_linux_patch_day,
    inventory_default_parameters={"date_format": DEFAULT_DATE_FORMAT},
    inventory_ruleset_name="linux_patch_day_inventory",
)
