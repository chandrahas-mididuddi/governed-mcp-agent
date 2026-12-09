"""Role-based permission layer.

The policy is a plain YAML file (policies.yaml) mapping each role to
the tools that role may call. The agent checks every tool call against
it before the tool runs; there is no path that skips the check.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

import yaml


class PolicyStore:
    """Loads policies.yaml and answers allow/deny questions about it."""

    def __init__(self, roles: dict[str, list[str]]):
        # Normalise to sets of tool names so lookups are exact matches.
        self._roles: dict[str, set[str]] = {
            role: set(tools) for role, tools in roles.items()
        }

    @classmethod
    def load(cls, path: str | Path | None = None) -> "PolicyStore":
        """Load a policy file. Without a path, look in the usual places:
        GOVERNED_POLICIES, ./policies.yaml, the repo root, then the
        copy shipped inside the package."""
        candidates: list[Path] = []
        if path is not None:
            explicit = Path(path)
            if not explicit.is_file():
                raise FileNotFoundError(f"policies file not found: {explicit}")
            candidates.append(explicit)
        env_path = os.environ.get("GOVERNED_POLICIES")
        if env_path:
            candidates.append(Path(env_path))
        here = Path(__file__).resolve().parent
        candidates.extend(
            [
                Path.cwd() / "policies.yaml",
                here.parent / "policies.yaml",
                here / "policies.yaml",
            ]
        )
        for candidate in candidates:
            if candidate.is_file():
                data = yaml.safe_load(candidate.read_text()) or {}
                return cls(data.get("roles") or {})
        raise FileNotFoundError(
            "policies.yaml not found; checked: "
            + ", ".join(str(c) for c in candidates)
        )

    @classmethod
    def from_dict(cls, roles: dict[str, Iterable[str]]) -> "PolicyStore":
        return cls({role: list(tools) for role, tools in roles.items()})

    @property
    def roles(self) -> list[str]:
        return sorted(self._roles)

    def is_allowed(self, role: str, tool_name: str) -> bool:
        """True only if the role is listed and the tool is in its list."""
        return tool_name in self._roles.get(role, set())

    def allowed_tools(self, role: str) -> list[str]:
        return sorted(self._roles.get(role, set()))
