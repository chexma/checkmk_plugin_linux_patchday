#!/usr/bin/env python3
"""Agent bakery rule for the agent plugin linux_patch_day.sh."""

from cmk.rulesets.v1 import Help, Label, Message, Title
from cmk.rulesets.v1.form_specs import (
    BooleanChoice,
    CascadingSingleChoice,
    CascadingSingleChoiceElement,
    DefaultValue,
    DictElement,
    Dictionary,
    FixedValue,
    Integer,
    List,
    String,
    TimeMagnitude,
    TimeSpan,
    validators,
)
from cmk.rulesets.v1.rule_specs import AgentConfig, Topic


def migrate_deployment(value: object) -> dict:
    """Version 2.5.0 had an optional "interval" instead of "execution": rules without
    it ran the plugin synchronously and keep doing so."""
    if not isinstance(value, dict):
        raise TypeError(value)
    if "execution" in value:
        return value
    value = dict(value)
    interval = value.pop("interval", None)
    value["execution"] = ("cached", float(interval)) if interval else ("every_call", None)
    return value


def _deployment_form() -> Dictionary:
    return Dictionary(
        migrate=migrate_deployment,
        elements={
            "updatecount": DictElement(
                parameter_form=Integer(
                    title=Title("Number of patch runs to report"),
                    help_text=Help(
                        "The newest runs are reported and shown in the service details. "
                        "The last successful run is always included."
                    ),
                    prefill=DefaultValue(10),
                    custom_validate=(validators.NumberInRange(min_value=1, max_value=1000),),
                ),
                required=True,
            ),
            "exclude_agent": DictElement(
                parameter_form=BooleanChoice(
                    label=Label("Ignore upgrades of the Checkmk agent (check-mk-agent)"),
                    help_text=Help(
                        "An agent update, e.g. by the agent updater, is not patching the "
                        "operating system."
                    ),
                    prefill=DefaultValue(True),
                ),
                required=True,
            ),
            "exclude": DictElement(
                parameter_form=List(
                    title=Title("Other packages to ignore (prefix match)"),
                    help_text=Help(
                        "Upgrades of packages whose name starts with one of these entries "
                        "do not count. A run that upgraded only ignored packages is not a "
                        "patch run."
                    ),
                    element_template=String(
                        custom_validate=(
                            validators.LengthInRange(min_value=1),
                            validators.MatchRegex(
                                r"^\S+$", error_msg=Message("Package names contain no spaces.")
                            ),
                        ),
                    ),
                    add_element_label=Label("Add package"),
                ),
            ),
            "execution": DictElement(
                parameter_form=CascadingSingleChoice(
                    title=Title("Execution"),
                    help_text=Help(
                        "Asynchronously the plugin runs in the background and its output "
                        "is reused for the given time. Synchronously it runs on every agent "
                        "call; it is fast anyway, because it only prints its state file as "
                        "long as the package history does not change."
                    ),
                    elements=[
                        CascadingSingleChoiceElement(
                            name="cached",
                            title=Title("Run asynchronously and cache the result"),
                            parameter_form=TimeSpan(
                                label=Label("Cache for"),
                                displayed_magnitudes=[TimeMagnitude.HOUR, TimeMagnitude.MINUTE],
                                prefill=DefaultValue(3600.0),
                                custom_validate=(validators.NumberInRange(min_value=60.0),),
                            ),
                        ),
                        CascadingSingleChoiceElement(
                            name="every_call",
                            title=Title("Run on every agent call"),
                            parameter_form=FixedValue(value=None),
                        ),
                    ],
                    prefill=DefaultValue("cached"),
                ),
                required=True,
            ),
        },
    )


def _parameter_form() -> Dictionary:
    return Dictionary(
        help_text=Help(
            "Deploys the agent plugin <tt>linux_patch_day.sh</tt> to Linux hosts. It reports "
            "the package manager runs that upgraded installed packages (apt on Debian and "
            "Ubuntu, zypper on SUSE, dnf on Red Hat and Oracle Linux) for the service "
            "<tt>Patchday</tt>."
        ),
        elements={
            "deployment": DictElement(
                parameter_form=CascadingSingleChoice(
                    title=Title("Deployment"),
                    elements=[
                        CascadingSingleChoiceElement(
                            name="deploy",
                            title=Title("Deploy the plugin"),
                            parameter_form=_deployment_form(),
                        ),
                        CascadingSingleChoiceElement(
                            name="do_not_deploy",
                            title=Title("Do not deploy the plugin"),
                            parameter_form=FixedValue(value=None),
                        ),
                    ],
                    prefill=DefaultValue("deploy"),
                ),
                required=True,
            ),
        },
    )


rule_spec_linux_patch_day_bakery = AgentConfig(
    name="linux_patch_day",
    title=Title("Linux patch day"),
    topic=Topic.OPERATING_SYSTEM,
    parameter_form=_parameter_form,
)
