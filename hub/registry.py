"""Tool registry: `tools.toml` is the single source of truth for what the hub hosts
and who can see it."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

VISIBILITIES = ("public", "unlisted", "private")
KINDS = ("dash", "container", "external")
STATUSES = ("live", "beta", "wip", "archived")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")


class RegistryError(ValueError):
    pass


@dataclass(frozen=True)
class Tool:
    slug: str
    title: str
    description: str = ""
    kind: str = "dash"
    visibility: str = "public"
    status: str = "live"
    tags: tuple[str, ...] = field(default_factory=tuple)
    thumbnail: str = ""
    url: str = ""  # for container/external tools
    module: str = ""  # for dash tools; defaults to hub.dash_tools.<slug with _>
    featured: bool = False

    @property
    def path_prefix(self) -> str | None:
        """URL prefix served by the hub itself (None for tools hosted elsewhere)."""
        return f"/tools/{self.slug}/" if self.kind == "dash" else None

    @property
    def href(self) -> str:
        return self.path_prefix or self.url

    @property
    def is_external(self) -> bool:
        return self.kind == "external"

    @property
    def dash_module(self) -> str:
        return self.module or f"hub.dash_tools.{self.slug.replace('-', '_')}"


class Registry:
    def __init__(self, tools: list[Tool]):
        self._tools = tools
        self._by_slug = {t.slug: t for t in tools}

    def __iter__(self):
        return iter(self._tools)

    def get(self, slug: str) -> Tool | None:
        return self._by_slug.get(slug)

    def of_kind(self, kind: str) -> list[Tool]:
        return [t for t in self._tools if t.kind == kind]

    def gallery(self, owner: bool = False, tag: str | None = None) -> list[Tool]:
        """Public tools for everyone; the owner also sees unlisted and private ones."""
        allowed = VISIBILITIES if owner else ("public",)
        tools = [t for t in self._tools if t.visibility in allowed]
        if tag:
            tools = [t for t in tools if tag in t.tags]
        return tools

    def featured(self, owner: bool = False) -> list[Tool]:
        return [t for t in self.gallery(owner) if t.featured]

    def tags(self, owner: bool = False) -> list[str]:
        return sorted({tag for t in self.gallery(owner) for tag in t.tags})

    def prefixes(self, *visibilities: str) -> tuple[str, ...]:
        return tuple(
            t.path_prefix for t in self._tools if t.visibility in visibilities and t.path_prefix
        )


def _parse_tool(raw: dict, index: int) -> Tool:
    where = f"tools.toml entry #{index + 1}"
    try:
        slug, title = raw["slug"], raw["title"]
    except KeyError as exc:
        raise RegistryError(f"{where}: missing required key {exc}") from None
    if not SLUG_RE.match(slug):
        raise RegistryError(f"{where}: invalid slug {slug!r} (lowercase letters, digits, dashes)")
    tool = Tool(
        slug=slug,
        title=title,
        description=raw.get("description", ""),
        kind=raw.get("kind", "dash"),
        visibility=raw.get("visibility", "public"),
        status=raw.get("status", "live"),
        tags=tuple(raw.get("tags", ())),
        thumbnail=raw.get("thumbnail", ""),
        url=raw.get("url", ""),
        module=raw.get("module", ""),
        featured=bool(raw.get("featured", False)),
    )
    for attr, allowed in (("kind", KINDS), ("visibility", VISIBILITIES), ("status", STATUSES)):
        if getattr(tool, attr) not in allowed:
            raise RegistryError(f"{where} ({slug}): {attr} must be one of {allowed}")
    if tool.kind in ("container", "external") and not tool.url:
        raise RegistryError(f"{where} ({slug}): kind={tool.kind!r} requires a url")
    return tool


def load_registry(path: str | Path) -> Registry:
    path = Path(path)
    if not path.exists():
        raise RegistryError(f"Tool registry not found: {path}")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    tools = [_parse_tool(raw, i) for i, raw in enumerate(data.get("tool", []))]
    slugs = [t.slug for t in tools]
    dupes = {s for s in slugs if slugs.count(s) > 1}
    if dupes:
        raise RegistryError(f"Duplicate tool slugs: {sorted(dupes)}")
    return Registry(tools)
