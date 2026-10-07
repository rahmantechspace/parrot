"""`python -m parrot` / the `parrot` command / the packaged app entry point."""

import sys


def main() -> int:
    from parrot.app import main as run
    return run()


if __name__ == "__main__":
    sys.exit(main())
