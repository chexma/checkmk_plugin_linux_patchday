#!/usr/bin/env python3
"""HW/SW inventory view of the last patch run. Uses cmk.inventory_ui.v1_unstable,
Checkmk 2.5."""

from cmk.inventory_ui.v1_unstable import Node, TextField, Title

node_linux_patch_day = Node(
    name="linux_patch_day",
    path=["software", "os", "patch_day"],
    title=Title("Patch day"),
    attributes={
        # text in the format of the rule "Linux patch day inventory" (default German)
        "last_successful": TextField(Title("Last successful patch run")),
    },
)
