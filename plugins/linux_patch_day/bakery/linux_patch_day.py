#!/usr/bin/env python3
"""Bakery plugin for the agent plugin linux_patch_day.sh. Uses cmk.bakery.v2_unstable,
Checkmk 2.5."""

from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any, Literal

from cmk.bakery.v2_unstable import OS, BakeryPlugin, FileGenerator, Plugin, PluginConfig
from cmk_addons.plugins.linux_patch_day.rulesets.agent_config import migrate_deployment
from pydantic import BaseModel, model_validator

PLUGIN_FILE = "linux_patch_day.sh"
CONFIG_FILE = "linux_patch_day.cfg"


class Deployment(BaseModel):
    updatecount: int = 10
    exclude_agent: bool = True
    exclude: Sequence[str] = ()
    # No default: the rule always sets it, and a value without it is a rule of
    # version 2.5.0 (synchronous unless it had an interval), see migrate_deployment.
    execution: tuple[Literal["cached"], float] | tuple[Literal["every_call"], None]

    @model_validator(mode="before")
    @classmethod
    def _migrate(cls, value: Any) -> Any:
        """Rules of version 2.5.0 that the ruleset migration has not touched yet."""
        return migrate_deployment(value) if isinstance(value, dict) else value


class Config(BaseModel):
    deployment: tuple[Literal["deploy"], Deployment] | tuple[Literal["do_not_deploy"], None]


def config_lines(deployment: Deployment) -> Iterable[str]:
    """The plugin reads the file line by line. If the file exists, only the packages
    listed in it are excluded: check-mk-agent too only if it is listed."""
    yield f"updatecount={deployment.updatecount}"
    if deployment.exclude_agent:
        yield "exclude=check-mk-agent"
    for prefix in deployment.exclude:
        if prefix.strip():
            yield f"exclude={prefix.strip()}"


def get_linux_patch_day_files(conf: Config) -> FileGenerator:
    if conf.deployment[0] != "deploy":
        return
    deployment = conf.deployment[1]
    yield Plugin(
        base_os=OS.LINUX,
        source=Path(PLUGIN_FILE),
        interval=int(deployment.execution[1]) if deployment.execution[0] == "cached" else None,
    )
    yield PluginConfig(
        base_os=OS.LINUX,
        lines=list(config_lines(deployment)),
        target=Path(CONFIG_FILE),
        include_header=True,
    )


bakery_plugin_linux_patch_day = BakeryPlugin(
    name="linux_patch_day",
    parameter_parser=Config.model_validate,
    default_parameters=None,
    files_function=get_linux_patch_day_files,
)
