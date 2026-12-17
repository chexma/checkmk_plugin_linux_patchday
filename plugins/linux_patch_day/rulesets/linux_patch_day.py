#!/usr/bin/env python3
"""Check parameters for the service "Patchday" of Linux hosts."""

from cmk.rulesets.v1 import Help, Title
from cmk.rulesets.v1.form_specs import (
    DictElement,
    Dictionary,
    InputHint,
    Integer,
    LevelDirection,
    SimpleLevels,
    migrate_to_integer_simple_levels,
)
from cmk.rulesets.v1.rule_specs import CheckParameters, HostCondition, Topic


def _parameter_form() -> Dictionary:
    return Dictionary(
        help_text=Help(
            "Levels on the number of days since the last patch run, i.e. the last package "
            "manager run that upgraded installed packages. Days are counted from midnight "
            "of the patch day. Failed runs do not count. Without a rule the levels are "
            "30 and 90 days."
        ),
        elements={
            "levels": DictElement(
                parameter_form=SimpleLevels[int](
                    title=Title("Days since the last patch run"),
                    level_direction=LevelDirection.UPPER,
                    form_spec_template=Integer(unit_symbol="days"),
                    migrate=migrate_to_integer_simple_levels,
                    prefill_fixed_levels=InputHint(value=(30, 90)),
                ),
            ),
        },
    )


rule_spec_linux_patch_day = CheckParameters(
    name="linux_patch_day",
    title=Title("Linux patch day"),
    topic=Topic.OPERATING_SYSTEM,
    parameter_form=_parameter_form,
    condition=HostCondition(),
)
