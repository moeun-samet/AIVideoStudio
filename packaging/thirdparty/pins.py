"""Read packaging/thirdparty/pins.toml for the shell build scripts.

    python pins.py <name> <field>     prints one value (url, tag, commit, submodules)
    python pins.py --names            prints the source names in build order
"""
import sys
import tomllib
from pathlib import Path

PINS = Path(__file__).with_name("pins.toml")


def load():
    return tomllib.loads(PINS.read_text(encoding="utf-8"))


def main(argv):
    pins = load()
    if argv[1:] == ["--names"]:
        print("\n".join(pins))
        return 0
    if len(argv) != 3 or argv[1] not in pins:
        print(__doc__, file=sys.stderr)
        return 2
    value = pins[argv[1]].get(argv[2], "")
    print(str(value).lower() if isinstance(value, bool) else value)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
