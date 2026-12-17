#!/usr/bin/env python3
"""HW/SW inventory view of the last patch run. Uses cmk.inventory_ui.v1_unstable,
Checkmk 2.5."""

import time

from cmk.inventory_ui.v1_unstable import Label, Node, NumberField, Title


def _render_date(value: int | float) -> Label | str:
    # as the built-in "Install date" of the operating system
    return time.strftime("%Y-%m-%d", time.localtime(value))


node_linux_patch_day = Node(
    name="linux_patch_day",
    path=["software", "os", "patch_day"],
    title=Title("Patch day"),
    attributes={
        "last_successful": NumberField(Title("Last successful patch run"), render=_render_date),
    },
)
