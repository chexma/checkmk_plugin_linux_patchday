#!/usr/bin/env python3
"""Parameters of the HW/SW inventory entry "Last successful patch run"."""

from cmk.rulesets.v1 import Help, Title
from cmk.rulesets.v1.form_specs import (
    DefaultValue,
    DictElement,
    Dictionary,
    SingleChoice,
    SingleChoiceElement,
)
from cmk.rulesets.v1.rule_specs import InventoryParameters, Topic


def _parameter_form() -> Dictionary:
    return Dictionary(
        help_text=Help(
            "Format of the date and time of the last successful patch run in the HW/SW "
            "inventory (Software > Operating system > Last Update). The time is the "
            "local time of the Checkmk server. Without a rule the German format is "
            "used. Only the ISO format sorts chronologically as text."
        ),
        elements={
            "date_format": DictElement(
                parameter_form=SingleChoice(
                    title=Title("Date format"),
                    elements=[
                        SingleChoiceElement(
                            name="german", title=Title("German: 31.12.2026 23:59:59")
                        ),
                        SingleChoiceElement(name="iso", title=Title("ISO: 2026-12-31 23:59:59")),
                        SingleChoiceElement(name="us", title=Title("US: 12/31/2026 23:59:59")),
                        SingleChoiceElement(
                            name="british", title=Title("British: 31/12/2026 23:59:59")
                        ),
                    ],
                    prefill=DefaultValue("german"),
                ),
                required=True,
            ),
        },
    )


rule_spec_linux_patch_day_inventory = InventoryParameters(
    name="linux_patch_day_inventory",
    title=Title("Linux patch day inventory"),
    topic=Topic.OPERATING_SYSTEM,
    parameter_form=_parameter_form,
)
