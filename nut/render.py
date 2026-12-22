#!/usr/bin/env python3
"""Stage a private set of single-host NUT configs. Never touch /etc or services."""
import argparse
from pathlib import Path
import secrets
import sys

EXAMPLES = Path(__file__).resolve().parent / "examples"
FILES = ("nut.conf", "ups.conf", "upsd.conf", "upsd.users", "upsmon.conf")
TOKEN = "@MONITOR_PASSWORD@"


def render(directory):
    password = secrets.token_hex(32)
    contents = {}
    for name in FILES:
        text = (EXAMPLES / (name + ".example")).read_text(encoding="utf-8")
        expected = 1 if name in ("upsd.users", "upsmon.conf") else 0
        if text.count(TOKEN) != expected:
            raise ValueError(f"Unexpected number of password placeholders in {name}.example")
        contents[name] = text.replace(TOKEN, password)

    directory.mkdir(mode=0o700)
    for name, text in contents.items():
        with (directory / name).open("x", encoding="utf-8") as file:
            (directory / name).chmod(0o600)
            file.write(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", default=Path("nut-config"),
                        help="new private output directory (default ./nut-config)")
    output = parser.parse_args().directory
    try:
        render(output)
    except FileExistsError:
        sys.exit("Destination exists. Choose a new directory to avoid overwriting credentials.")
    except (OSError, ValueError) as error:
        sys.exit(str(error))
    print(f"Private configuration written to {output}. Keep it out of Git.")
