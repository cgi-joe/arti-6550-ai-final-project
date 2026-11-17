"""Find Linxicon's server-function IDs by name in the client bundles.

IDs are content hashes that change on every redeploy; the names do not. Each
function is registered in a bundle as, e.g.,
`Tt=Y("b797…"),Wt=Se(Tt,"submit-linxicon-practice-word")`, where the wrapper
names are minified and vary between bundles.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable

REQUIRED = frozenset({
    "linxicon-game",
    "submit-linxicon-practice-word",
    "submit-linxicon-daily-word",
    "new-linxicon-practice",
    "retry-linxicon-practice",
    "update-semantics",
})

_ASSET = re.compile(r'/_build/assets/[\w.-]+\.js')
_REGISTRATION = re.compile(
    r'(?:\b([\w$]+)=)?[\w$]+\("([0-9a-f]{64})"\)[,;]\s*'
    r'(?:(?:const|let|var)\s+)?(?:[\w$]+=)?[\w$]+\(([\w$]+),"([a-z][a-z0-9-]*)"\)'
)


class DiscoveryError(Exception):
    """A required server function was not found: the site has probably changed."""


def asset_paths(html: str) -> list[str]:
    return sorted(set(_ASSET.findall(html)))


def registrations(js: str) -> dict[str, str]:
    """Map server-function name → ID for every registration in one bundle."""
    out: dict[str, str] = {}
    for m in _REGISTRATION.finditer(js):
        var, fn_id, ref, name = m.groups()
        if var is not None and var != ref:
            continue  # the name is registered against a different hash
        out[name] = fn_id
    return out


def discover(page_html: str, fetch: Callable[[str], str],
             required: Iterable[str] = REQUIRED) -> dict[str, str]:
    """Return name → ID for all server functions in the page's bundles.

    `fetch` takes an asset path and returns its text. Raises DiscoveryError if
    any `required` name is missing or registered with two different IDs.
    """
    found: dict[str, str] = {}
    for path in asset_paths(page_html):
        for name, fn_id in registrations(fetch(path)).items():
            if found.setdefault(name, fn_id) != fn_id:
                raise DiscoveryError(f"{name} registered with two IDs")
    missing = sorted(set(required) - found.keys())
    if missing:
        raise DiscoveryError(f"server functions not found in bundles: {', '.join(missing)}")
    return found
