"""Check that both packages have the same version, and that it matches a tag.

    python scripts/check_versions.py [vX.Y.Z]

Prints the version. Used by the release workflow before building.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import tomllib

ROOT = Path(__file__).resolve().parents[1]


def versions() -> dict[str, str]:
    core = re.search(
        r'^__version__ = "([^"]+)"',
        (ROOT / "src/browserlink/__init__.py").read_text(),
        re.M,
    ).group(1)
    plugin_toml = ROOT / "plugins/snakemake-logger-plugin-browserlink/pyproject.toml"
    plugin = tomllib.loads(plugin_toml.read_text())["project"]["version"]
    return {"browserlink": core, "snakemake-logger-plugin-browserlink": plugin}


def main(argv: list[str]) -> int:
    v = versions()
    if len(set(v.values())) != 1:
        print(f"versions differ: {v}", file=sys.stderr)
        return 1
    version = next(iter(v.values()))
    if argv and argv[0].removeprefix("v") != version:
        print(f"tag {argv[0]} but the packages are {version}", file=sys.stderr)
        return 1
    print(version)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
