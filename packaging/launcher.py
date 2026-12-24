#!/usr/bin/python3
"""Starts the per-user install. Restores the previous version if a new one fails to start."""
import os
import signal
import sys

ROOT = "@ROOT@"
CURRENT, PREVIOUS = os.path.join(ROOT, "current"), os.path.join(ROOT, "previous")
MARKER = os.path.join(ROOT, "starting")


def swap():
    if not os.path.isdir(PREVIOUS):
        return False
    targets = os.readlink(CURRENT), os.readlink(PREVIOUS)
    for link, target in zip((CURRENT, PREVIOUS), reversed(targets)):
        temporary = link + ".tmp"
        if os.path.lexists(temporary):
            os.remove(temporary)
        os.symlink(target, temporary)
        os.replace(temporary, link)
    return True


def main():
    if sys.argv[1:] == ["--rollback"]:
        return 0 if swap() else "No previous version to restore."
    name = os.path.basename(os.path.realpath(CURRENT))
    try:
        with open(MARKER) as file:
            last, count = file.read().split()
    except (OSError, ValueError):
        last, count = "", "0"
    failures = int(count) if last == name else 0
    if failures >= 2 and swap():  # two starts never reached the window
        print("Restored the previous version after two failed starts.", file=sys.stderr)
        name, failures = os.path.basename(os.path.realpath(CURRENT)), 0
    with open(MARKER, "w") as file:
        file.write(f"{name} {failures + 1}")
    os.environ["CATGIRL_STARTING_MARKER"] = MARKER

    app = os.path.realpath(CURRENT)
    sys.path.insert(1, app)
    sys.dont_write_bytecode = True
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    import gettext
    gettext.install("catgirldownloader", os.path.join(app, "share", "locale"))
    from gi.repository import Gio
    Gio.Resource.load(os.path.join(app, "catgirldownloader.gresource"))._register()
    from catgirldownloader import main as application, updater
    return application.main(updater.manifest(app)["version"])


if __name__ == "__main__":
    sys.exit(main())
