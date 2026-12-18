#!/usr/bin/env python3
"""HW/SW inventory node "Software > Operating system > Patchday".

The same definition ships with windows_patch_day: both write the same path, and
the GUI uses the first definition it finds, so keep both files identical.
cmk.inventory_ui.v1_unstable is new in Checkmk 2.5 and may still change.
"""

import time

from cmk.inventory_ui.v1_unstable import Label, Node, NumberField, Title


def _render_date_time(value: int | float) -> Label | str:
    # local time of the Checkmk server, German format
    return time.strftime("%d.%m.%Y %H:%M:%S", time.localtime(value))


node_software_os_patchday = Node(
    name="software_os_patchday",
    path=["software", "os", "patchday"],
    title=Title("Patchday"),
    attributes={
        "last_update": NumberField(Title("Last successful update"), render=_render_date_time),
    },
)
