#!/usr/bin/env python3
"""Check, build, install, publish and sync this project.

examples:
  python compiler.py check
  python compiler.py compile --clean
  python compiler.py install
  python compiler.py publish --dry-run
  python compiler.py pull --check
"""
import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as ElementTree
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
APP_ID = "moe.nyarchlinux.catgirldownloader"


def run(*command, **options):
    return subprocess.run(command, cwd=ROOT, text=True, capture_output=True, **options)


def git(*args):
    result = run("git", *args)
    if result.returncode:
        raise SystemExit(f"git {' '.join(args)} failed:\n{result.stderr.strip()}")
    return result.stdout.strip()


def project():
    return json.loads((ROOT / "project.json").read_text())


def repository():
    """owner/name from the origin remote, else project.json."""
    url = run("git", "remote", "get-url", "origin").stdout.strip()
    match = re.search(r"github\.com[:/]+([\w.-]+/[\w.-]+?)(?:\.git)?/?$", url)
    return match.group(1) if match else project().get("repository", "")


def updater():
    """The app's own updater module, so install and update share one code path."""
    spec = importlib.util.spec_from_file_location("updater", ROOT / "src" / "updater.py")
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(module)
    return module


def source_files():
    listed = run("git", "ls-files", "-co", "--exclude-standard")
    names = listed.stdout.splitlines() if not listed.returncode else \
        [str(p.relative_to(ROOT)) for p in ROOT.rglob("*") if p.is_file() and "build" not in p.parts]
    return [ROOT / n for n in names if (ROOT / n).is_file()]


def check():
    errors = []

    def report(ok, text, fix="", critical=True):
        print(f"[{'ok' if ok else 'error' if critical else 'warn'}] {text}" + ("" if ok or not fix else f"\n       fix: {fix}"))
        if not ok and critical:
            errors.append(text)

    files = source_files()
    broken = []
    for path in files:
        try:
            if path.suffix == ".py":
                compile(path.read_bytes(), str(path), "exec")
            elif path.suffix in (".ui", ".xml") or path.name.endswith(".xml.in"):
                ElementTree.parse(path)
            elif path.suffix == ".json":
                json.loads(path.read_text())
        except (SyntaxError, ValueError, ElementTree.ParseError) as error:
            broken.append(f"{path.relative_to(ROOT)}: {error}")
    report(not broken, "Python, XML and JSON syntax" + "".join("\n       " + b for b in broken))

    for tool in ("git", "meson", "ninja", "glib-compile-resources", "msgfmt"):
        report(bool(shutil.which(tool)), f"tool {tool}",
               "sudo pacman -S --needed git meson ninja glib2-devel gettext")
    probe = ("import gi,requests; gi.require_version('Gtk','4.0'); gi.require_version('Adw','1');"
             "from gi.repository import Gtk,Adw")
    result = run(sys.executable, "-c", probe)
    report(result.returncode == 0, "Python 3.10+, requests, GTK 4 and libadwaita"
           if result.returncode == 0 else result.stderr.strip().splitlines()[-1],
           "sudo pacman -S --needed python-gobject python-requests gtk4 libadwaita")

    if shutil.which("glib-compile-resources") and result.returncode == 0:
        with tempfile.TemporaryDirectory() as temp:
            os.symlink(ROOT / "src", Path(temp) / "catgirldownloader")
            built = run("glib-compile-resources", "--sourcedir=src", f"--target={temp}/app.gresource",
                        "src/catgirldownloader.gresource.xml")
            modules = [p.stem for p in (ROOT / "src").glob("*.py") if p.stem != "__init__"]
            code = (f"import sys,importlib,gi; sys.path.insert(0,{temp!r}); gi.require_version('Gtk','4.0');"
                    f"gi.require_version('Adw','1'); from gi.repository import Gio;"
                    f"Gio.Resource.load({temp + '/app.gresource'!r})._register();"
                    f"[importlib.import_module('catgirldownloader.'+m) for m in {modules!r}]")
            imported = run(sys.executable, "-B", "-c", code) if not built.returncode else built
        report(imported.returncode == 0, "all modules import" if imported.returncode == 0
               else "imports\n" + imported.stderr[-2000:])

    listed = (ROOT / "src" / "meson.build").read_text()
    missing = [p.name for p in (ROOT / "src").glob("*.py") if f"'{p.name}'" not in listed]
    report(not missing, f"every module is listed in src/meson.build {missing or ''}")
    for node in ElementTree.parse(ROOT / "src" / "catgirldownloader.gresource.xml").iter("file"):
        report((ROOT / "src" / node.text).is_file(), f"resource {node.text}")
    for module, ui in (("window.py", "window.ui"), ("preferenceswindow.py", "preferences.ui")):
        names = re.findall(r'Template\.Child\("(\w+)"\)', (ROOT / "src" / module).read_text())
        text = (ROOT / "data" / "ui" / ui).read_text()
        absent = [n for n in names if f'id="{n}"' not in text]
        report(not absent, f"widget ids of {ui} {absent or ''}")

    version = project()["version"]
    meson = re.search(r"version: '([^']+)'", (ROOT / "meson.build").read_text()).group(1)
    log = re.search(r"^## (\S+)", (ROOT / "CHANGELOG.md").read_text(), re.M)
    report(version == meson and log and log.group(1) == version,
           f"versions match (project {version}, meson {meson}, changelog {log and log.group(1)})",
           "use one version in project.json, meson.build and CHANGELOG.md")

    secret = re.compile(r"dbru_[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,}")
    leaks = [str(p.relative_to(ROOT)) for p in files
             if secret.search(p.read_text(errors="ignore"))]
    report(not leaks, f"no API keys or tokens in the project {leaks or ''}", "remove the secret")
    report(bool(repository()), "update repository is known",
           "add a GitHub origin remote or set repository in project.json", critical=False)
    if shutil.which("pyflakes"):
        result = run("pyflakes", "src", "tests", "compiler.py")
        report(not result.stdout, "pyflakes\n" + result.stdout.strip(), critical=False)

    if not os.environ.get("CATGIRL_IN_TESTS"):
        result = run(sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests",
                     env=dict(os.environ, CATGIRL_IN_TESTS="1"))
        report(result.returncode == 0, "tests" if result.returncode == 0 else
               "tests\n" + result.stderr[-3000:])
    print(f"\n{len(errors)} error(s)")
    return 1 if errors else 0


def compile_bundle(clean=False):
    """Build with meson, then pack the application into build/dist."""
    if clean:
        shutil.rmtree(BUILD, ignore_errors=True)
    elif (BUILD / "bundle").exists():
        shutil.rmtree(BUILD / "bundle")
    if check():
        raise SystemExit("Fix the errors above first.")
    meson, stage = BUILD / "meson", BUILD / "stage"
    shutil.rmtree(stage, ignore_errors=True)
    setup = ["meson", "setup", str(meson), "--prefix=/usr"]
    for command in (setup + (["--reconfigure"] if meson.exists() else []),
                    ["meson", "compile", "-C", str(meson)],
                    ["meson", "install", "-C", str(meson), "--destdir", str(stage)]):
        result = run(*command)
        if result.returncode:
            raise SystemExit(f"{' '.join(command)}\n{result.stdout[-3000:]}{result.stderr[-2000:]}")

    bundle, share = BUILD / "bundle", stage / "usr" / "share"
    bundle.mkdir(parents=True)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(share / "catgirldownloader" / "catgirldownloader", bundle / "catgirldownloader", ignore=ignore)
    shutil.copy(share / "catgirldownloader" / "catgirldownloader.gresource", bundle)
    for name in ("applications", "icons", "locale"):
        if (share / name).is_dir():
            shutil.copytree(share / name, bundle / "share" / name, ignore=shutil.ignore_patterns("*.cache"))

    update, version = updater(), project()["version"]
    files = {p.relative_to(bundle).as_posix(): update.sha256(p)
             for p in sorted(bundle.rglob("*")) if p.is_file()}
    manifest = {"version": version, "repository": repository(),
                "commit": run("git", "rev-parse", "HEAD").stdout.strip(),
                "min_python": "3.10", "min_gtk": "4.10", "min_adw": "1.4", "files": files}
    (bundle / "manifest.json").write_text(json.dumps(manifest, indent=1))
    dist = BUILD / "dist"
    dist.mkdir(exist_ok=True)
    archive = dist / f"{update.NAME}-{version}.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for path in sorted(bundle.iterdir()):
            tar.add(path, arcname=path.name)
    Path(f"{archive}.sha256").write_text(f"{update.sha256(archive)}  {archive.name}\n")
    print(f"Built {archive.relative_to(ROOT)}")
    return archive


def paths():
    home = Path.home()
    data = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    return data, home / ".local" / "bin" / "catgirldownloader", data / "applications" / f"{APP_ID}.desktop"


def install():
    for manager, command in (("pacman package", ["pacman", "-Q", "catgirldownloader"]),
                             ("Flatpak", ["flatpak", "info", APP_ID])):
        if shutil.which(command[0]) and not run(*command).returncode:
            print(f"Found the {manager}. It stays installed. This copy takes its place in the app menu.")
    archive = compile_bundle()
    data, launcher, desktop = paths()
    update = updater()
    root = data / update.NAME
    version = update.install(str(archive), str(root))
    current = root / "current"
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.write_text((ROOT / "packaging" / "launcher.py").read_text().replace('"@ROOT@"', repr(str(root))))
    launcher.chmod(0o755)
    desktop.parent.mkdir(parents=True, exist_ok=True)
    entry = (current / "share" / "applications" / f"{APP_ID}.desktop").read_text()
    entry = re.sub(r"^Exec=.*$", lambda _: f'Exec="{launcher}"', entry, flags=re.M)
    desktop.write_text(re.sub(r"^(DBusActivatable|TryExec)=.*\n", "", entry, flags=re.M))
    if (current / "share" / "icons").is_dir():
        shutil.copytree(current / "share" / "icons", data / "icons", dirs_exist_ok=True)
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "catgirldownloader" / "config.json"
    flatpak = Path.home() / ".var" / "app" / APP_ID / "config" / "catgirldownloader" / "config.json"
    if flatpak.is_file() and not config.exists():
        config.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(flatpak, config)
    print(f"Installed {version}. Close any open Catgirl Downloader, then start it from the app menu.")


def uninstall():
    data, launcher, desktop = paths()
    launcher.unlink(missing_ok=True)
    desktop.unlink(missing_ok=True)
    shutil.rmtree(data / updater().NAME, ignore_errors=True)
    print("Removed. Settings and bookmarks are kept. The system package works as before.")


def github_api(method, url, token, **options):
    import requests
    response = requests.request(method, url, timeout=60, headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
        **options.pop("headers", {})}, **options)
    if response.status_code >= 300:
        raise SystemExit(f"GitHub {response.status_code}: {response.text[:300]}")
    return response.json()


def publish(dry_run, notes_file):
    version, repo = project()["version"], repository()
    tag = f"v{version}"
    if not repo:
        raise SystemExit("No repository. Add a GitHub origin remote first.")
    if git("status", "--porcelain"):
        raise SystemExit("Commit or stash your changes before publishing.")
    archive = compile_bundle(clean=True)
    if notes_file:
        notes = Path(notes_file).read_text()
    else:
        section = re.search(rf"^## {re.escape(version)}.*?\n(.*?)(?=^## |\Z)",
                            (ROOT / "CHANGELOG.md").read_text(), re.M | re.S)
        notes = section.group(1).strip() if section else git("log", "-10", "--format=- %s")
    assets = [archive, Path(f"{archive}.sha256")]
    gh = shutil.which("gh") and not run("gh", "auth", "status").returncode
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    method = "gh CLI session" if gh else "token from the environment" if token else "none"
    print(f"\nRepository: {repo}\nTag: {tag}\nAuthentication: {method}\n"
          f"Assets: {', '.join(a.name for a in assets)}\nNotes:\n{notes}\n")
    if dry_run:
        print("Dry run. Nothing was sent to GitHub.")
        return
    if method == "none":
        raise SystemExit("Run `gh auth login`, or set GH_TOKEN or GITHUB_TOKEN.")
    if not run("git", "branch", "-r", "--contains", "HEAD").stdout.strip():
        raise SystemExit("Push your commits first: git push -u origin HEAD")
    if input(f"Type {tag} to publish: ").strip() != tag:
        raise SystemExit("Cancelled.")
    head = git("rev-parse", "HEAD")
    if gh:
        with tempfile.NamedTemporaryFile("w", suffix=".md") as file:
            file.write(notes)
            file.flush()
            result = run("gh", "release", "create", tag, *map(str, assets), "--repo", repo,
                         "--target", head, "--title", tag, "--notes-file", file.name)
        if result.returncode:
            raise SystemExit(result.stderr.strip())
    else:
        api = os.environ.get("CATGIRL_GITHUB_API", "https://api.github.com")
        release = github_api("POST", f"{api}/repos/{repo}/releases", token, json={
            "tag_name": tag, "target_commitish": head, "name": tag, "body": notes, "draft": True})
        for asset in assets:  # stays a draft until every file is up
            github_api("POST", release["upload_url"].split("{")[0], token, params={"name": asset.name},
                       data=asset.read_bytes(), headers={"Content-Type": "application/octet-stream"})
        github_api("PATCH", f"{api}/repos/{repo}/releases/{release['id']}", token, json={"draft": False})
    print(f"Published {tag}.")


def pull(check_only, strategy):
    git("fetch", "--prune")
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    remote = run("git", "rev-parse", "--abbrev-ref", "@{upstream}")
    if remote.returncode:
        raise SystemExit(f"{branch} has no remote branch. Run: git push -u origin {branch}")
    upstream = remote.stdout.strip()
    ahead, behind = map(int, git("rev-list", "--left-right", "--count", f"HEAD...{upstream}").split())
    dirty = git("status", "--porcelain")
    print(f"Branch: {branch}\nRemote: {upstream}\nAhead {ahead}, behind {behind}")
    if behind:
        print("Incoming:\n" + git("log", "--format=  %h %an: %s", f"HEAD..{upstream}"))
    print("Uncommitted changes:\n" + dirty if dirty else "No uncommitted changes.")
    if check_only or not behind:
        return
    if not strategy:
        print("ff: fast forward only\nrebase: replay your commits on top\nmerge: merge commit")
        strategy = input("Choose ff, rebase, merge or cancel: ").strip()
    commands = {"ff": ["merge", "--ff-only"], "rebase": ["rebase"], "merge": ["merge", "--no-edit"]}
    if strategy not in commands:
        raise SystemExit("Cancelled.")
    stashed = False
    if dirty:
        if input("Stash your changes, pull, then restore them? [y/N] ").strip().lower() != "y":
            raise SystemExit("Cancelled. Nothing changed.")
        git("stash", "push", "--include-untracked")
        stashed = True
    result = run("git", *commands[strategy], upstream)
    if result.returncode:
        hint = "Your stash is kept. Restore it with: git stash pop" if stashed else ""
        undo = "git rebase --abort" if strategy == "rebase" else "git merge --abort"
        raise SystemExit(f"{result.stdout}{result.stderr}\nResolve conflicts or run: {undo}\n{hint}")
    if stashed and run("git", "stash", "pop").returncode:
        raise SystemExit("Pulled. Restoring hit a conflict. Your changes stay in `git stash list`.")
    print("Up to date.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="validate and test the project")
    build = commands.add_parser("compile", help="build build/dist/*.tar.gz")
    build.add_argument("--clean", action="store_true", help="delete build/ first")
    commands.add_parser("install", help="build and install for your user")
    commands.add_parser("uninstall", help="remove the user install")
    release = commands.add_parser("publish", help="create a GitHub release")
    release.add_argument("--dry-run", action="store_true")
    release.add_argument("--notes", help="file with release notes")
    sync = commands.add_parser("pull", help="sync with GitHub without losing work")
    sync.add_argument("--check", action="store_true", help="show status only")
    sync.add_argument("--strategy", choices=("ff", "rebase", "merge"))
    args = parser.parse_args(argv)
    if args.command == "check":
        return check()
    if args.command == "compile":
        compile_bundle(args.clean)
    elif args.command == "publish":
        publish(args.dry_run, args.notes)
    elif args.command == "pull":
        pull(args.check, args.strategy)
    else:
        {"install": install, "uninstall": uninstall}[args.command]()
    return 0


if __name__ == "__main__":
    sys.exit(main())
