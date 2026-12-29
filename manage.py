#!/usr/bin/env python
import os
import sys
from pathlib import Path


def default_settings_module() -> str:
    """Use Docker dev settings inside containers, host-local settings outside."""
    if Path("/.dockerenv").exists() or os.environ.get("CONTAINER"):
        return "config.settings.dev"
    return "config.settings.local"


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", default_settings_module())
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
