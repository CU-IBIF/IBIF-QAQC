"""Entry point of the packaged program (SHR-09).

The hub starts parts of itself as ``sys.executable -m module``. Inside a package
that is this program, so it answers to ``-m`` the way Python does. Started
without anything, by a double click, it opens the hub.
"""

import multiprocessing
import runpy
import sys


def main() -> None:
    multiprocessing.freeze_support()
    if sys.argv[1:2] == ["-m"]:
        module = sys.argv[2]
        sys.argv = [module, *sys.argv[3:]]
        runpy.run_module(module, run_name="__main__", alter_sys=True)
        return
    from ibifqa.cli import main as command_line

    raise SystemExit(command_line(sys.argv[1:] or ["app"]))


if __name__ == "__main__":
    main()
