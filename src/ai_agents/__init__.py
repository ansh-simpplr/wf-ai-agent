"""Filesystem-backed agent registry.

All agents subclass ``RegisteredAgent`` and live in ``agent.py`` within
their folder.  Discovery scans ``src/ai_agents/<team>/*/meta.yaml``, loads
the agent class, and populates ``AGENT_REGISTRY``.
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys
from types import ModuleType
from typing import Any

import yaml
from simpplr_agent_runtime import AgentMeta, RegisteredAgent, TeamMeta

from ai_agents.base import StandardCrewMixin
from ai_agents.discovery_constants import AGENTS_ROOT

AGENT_REGISTRY: dict[str, RegisteredAgent] = {}


def _load_module(module_name: str, file_path: pathlib.Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        module_name,
        file_path,
        submodule_search_locations=[str(file_path.parent)],
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to load module from {file_path}")
    module = importlib.util.module_from_spec(spec)
    if "." in module_name:
        package = module_name.rsplit(".", 1)[0]
        module.__package__ = package
        _ensure_parent_packages(package, file_path.parent)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _ensure_parent_packages(dotted_path: str, leaf_dir: pathlib.Path) -> None:
    """Register stub parent packages in ``sys.modules`` so relative imports work."""
    parts = dotted_path.split(".")
    root_dir = leaf_dir
    for _ in range(len(parts)):
        root_dir = root_dir.parent

    for i in range(1, len(parts) + 1):
        partial = ".".join(parts[:i])
        if partial not in sys.modules:
            pkg_dir = root_dir / pathlib.Path(*parts[:i])
            pkg = ModuleType(partial)
            pkg.__path__ = [str(pkg_dir)]
            pkg.__package__ = partial
            sys.modules[partial] = pkg


def _find_subclass(module: ModuleType, base_type: type) -> type:
    for attr in vars(module).values():
        if (
            isinstance(attr, type)
            and issubclass(attr, base_type)
            and attr is not base_type
        ):
            return attr
    raise ValueError(f"No {base_type.__name__} subclass found in {module.__file__}")


def _load_team_meta(team_dir: pathlib.Path) -> TeamMeta:
    team_path = team_dir / "team.yaml"
    if not team_path.exists():
        raise ValueError(f"Missing team.yaml for team folder {team_dir.name}")
    with team_path.open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle) or {}
    return TeamMeta.model_validate(raw)


def _load_meta(agent_dir: pathlib.Path) -> AgentMeta:
    meta_path = agent_dir / "meta.yaml"
    if not meta_path.exists():
        raise ValueError(f"Missing meta.yaml for agent folder {agent_dir.name}")
    with meta_path.open("r", encoding="utf-8") as handle:
        raw_meta = yaml.safe_load(handle) or {}
    meta = AgentMeta.model_validate(raw_meta)
    if agent_dir.name != meta.agent_name:
        raise ValueError(
            f"Agent folder '{agent_dir.name}' must match meta.agent_name '{meta.agent_name}'"
        )
    return meta


def _load_crew_class(agent_dir: pathlib.Path, agent_name: str) -> type | None:
    """Load the CrewAI crew class from ``crew.py`` if it exists."""
    crew_file = agent_dir / "crew.py"
    if not crew_file.exists():
        return None
    try:
        rel = agent_dir.relative_to(AGENTS_ROOT.parent)
        module_name = ".".join(rel.parts) + ".crew"
    except ValueError:
        module_name = ".".join(
            ("agents", agent_dir.parent.name, agent_dir.name, "crew")
        )
    mod = _load_module(module_name, crew_file)
    return _find_subclass(mod, StandardCrewMixin)


def _instantiate_agent(
    agent_dir: pathlib.Path,
    meta: AgentMeta,
    team: TeamMeta | None = None,
) -> RegisteredAgent:
    agent_file = agent_dir / "agent.py"
    if not agent_file.exists():
        raise ValueError(f"Missing agent.py for agent {meta.agent_name}")
    try:
        rel = agent_dir.relative_to(AGENTS_ROOT.parent)
        module_name = ".".join(rel.parts) + ".agent"
    except ValueError:
        module_name = ".".join(
            ("agents", agent_dir.parent.name, agent_dir.name, "agent")
        )
    module = _load_module(module_name, agent_file)
    agent_cls = _find_subclass(module, RegisteredAgent)
    agent: RegisteredAgent[Any, Any] = agent_cls(meta=meta, team=team)  # type: ignore[assignment]
    agent.crew_class = _load_crew_class(agent_dir, meta.agent_name)
    return agent


def discover_agents(
    agents_dir: pathlib.Path | None = None,
) -> dict[str, RegisteredAgent]:
    """Scan team/agent subdirectories and return a validated registry.

    Supports both flat (team/agent) and nested (team/category/agent)
    directory layouts.  Directories starting with ``_`` are skipped at
    the child and grandchild levels (e.g. ``_shared``).
    """

    agents_dir = agents_dir or pathlib.Path(__file__).parent
    registry: dict[str, RegisteredAgent] = {}
    seen_paths: set[str] = set()

    for team_dir in sorted(agents_dir.iterdir()):
        if not team_dir.is_dir() or team_dir.name.startswith("__"):
            continue
        team_yaml = team_dir / "team.yaml"
        if not team_yaml.exists():
            continue

        team_meta = _load_team_meta(team_dir)

        def _register_agent(agent_dir: pathlib.Path) -> None:
            meta = _load_meta(agent_dir)
            if meta.agent_name in registry:
                raise ValueError(f"Duplicate agent_name detected: {meta.agent_name}")
            if meta.path in seen_paths:
                raise ValueError(f"Duplicate route path detected: {meta.path}")
            registry[meta.agent_name] = _instantiate_agent(agent_dir, meta, team_meta)
            seen_paths.add(meta.path)

        for child_dir in sorted(team_dir.iterdir()):
            if not child_dir.is_dir() or child_dir.name.startswith("_"):
                continue
            if (child_dir / "meta.yaml").exists():
                _register_agent(child_dir)
            else:
                for agent_dir in sorted(child_dir.iterdir()):
                    if not agent_dir.is_dir() or agent_dir.name.startswith("_"):
                        continue
                    if (agent_dir / "meta.yaml").exists():
                        _register_agent(agent_dir)

    if agents_dir == pathlib.Path(__file__).parent:
        AGENT_REGISTRY.clear()
        AGENT_REGISTRY.update(registry)

    return registry


def get_agent(agent_name: str) -> RegisteredAgent:
    """Return the registered agent for *agent_name*."""

    return AGENT_REGISTRY[agent_name]


try:
    discover_agents()
except (ImportError, ModuleNotFoundError, FileNotFoundError, ValueError, OSError):
    import logging as _logging

    _logging.getLogger(__name__).warning(
        "agent_discovery_failed_at_import — AGENT_REGISTRY will be empty until"
        " discover_agents() succeeds",
        exc_info=True,
    )

__all__ = ["AGENT_REGISTRY", "discover_agents", "get_agent"]
