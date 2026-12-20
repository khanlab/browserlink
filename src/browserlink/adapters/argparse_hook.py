"""Runs inside the app's Python, not the helper's: written as ``sitecustomize.py``
to a temporary folder on PYTHONPATH while the helper runs ``APP --help`` (see
app_options.py). When the app prints its help, its argparse options are also
written as JSON to $BROWSERLINK_OPTIONS_FILE.

Standard library only, and Python 3.6+, since the app may be in an old container.
"""

import argparse
import json
import os
import sys

FORMAT = 1


def _plain(v):
    """A default or choice as JSON: numbers, strings and lists of them."""
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, (list, tuple, set)):
        return [_plain(x) for x in v]
    return str(v)


def _help(parser, action):
    try:
        return " ".join(parser._get_formatter()._expand_help(action).split())
    except Exception:
        return " ".join(str(action.help or "").split())


def _option(parser, group, action):
    default = action.default
    return {
        "flags": list(action.option_strings),
        "dest": action.dest,
        "group": group.title or "",
        "class": type(action).__name__,
        "nargs": action.nargs,
        "type": getattr(action.type, "__name__", None),
        "choices": None
        if action.choices is None
        else [str(_plain(c)) for c in action.choices],
        "default": None if default == argparse.SUPPRESS else _plain(default),
        "required": bool(action.required),
        "metavar": _plain(action.metavar),
        "help": _help(parser, action),
        "hidden": action.help == argparse.SUPPRESS,
    }


def _version(package):
    try:
        from importlib import metadata

        return metadata.version(package)
    except Exception:
        return None


def dump(parser, path):
    data = {
        "format": FORMAT,
        "prog": parser.prog,
        "description": parser.description,
        "python": sys.version.split()[0],
        "snakemake": _version("snakemake"),
        "options": [
            _option(parser, g, a)
            for g in parser._action_groups
            for a in g._group_actions
        ],
    }
    with open(path, "w") as f:
        json.dump(data, f)


def install(path):
    original = argparse.ArgumentParser.print_help

    def print_help(self, file=None):
        try:
            dump(self, path)
        except Exception as e:  # never break the app's own --help
            sys.stderr.write(f"browserlink: could not read the options: {e!r}\n")
        return original(self, file)

    argparse.ArgumentParser.print_help = print_help


if os.environ.get("BROWSERLINK_OPTIONS_FILE"):
    install(os.environ["BROWSERLINK_OPTIONS_FILE"])
