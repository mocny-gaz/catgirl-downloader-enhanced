"""Updates the per-user install from GitHub Releases. No GTK here.

Layout: <root>/versions/<version>-<hash>, with "current" and "previous" symlinks."""
import hashlib
import json
import os
import re
import shutil
import sys
import tarfile
import tempfile

import requests

NAME = "catgirl-downloader-enhanced"
MAX_SIZE = 50 * 1024 * 1024
APP_DIR = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


class UpdateError(Exception):
    pass


def manifest(folder=APP_DIR):
    try:
        with open(os.path.join(folder, "manifest.json"), encoding="utf-8") as file:
            return json.load(file)
    except (OSError, ValueError):
        return None


def default_root():
    data = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(data, NAME)


def install_root(app_dir=APP_DIR):
    """Root of the per-user install this code runs from, or None."""
    versions = os.path.dirname(os.path.realpath(app_dir))
    root = os.path.dirname(versions)
    return root if os.path.basename(versions) == "versions" \
        and os.path.islink(os.path.join(root, "current")) else None


def version_key(version):
    return tuple((list(map(int, re.findall(r"\d+", version))) + [0, 0, 0])[:3])


def _get(url, **kwargs):
    try:
        response = requests.get(url, headers={"User-Agent": NAME}, timeout=20, **kwargs)
    except requests.RequestException:
        raise UpdateError("Cannot reach GitHub. Check your connection.") from None
    if response.status_code in (403, 429):
        raise UpdateError("GitHub rate limit reached. Try again later.")
    if response.status_code == 404:
        raise UpdateError("The repository or release file was not found.")
    if response.status_code != 200:
        raise UpdateError(f"GitHub returned error {response.status_code}.")
    return response


def latest_release(repository):
    """Newest published release that carries this app's archive and a checksum."""
    api = os.environ.get("CATGIRL_GITHUB_API", "https://api.github.com")
    best = None
    for release in _get(f"{api}/repos/{repository}/releases", params={"per_page": 30}).json():
        version = release.get("tag_name", "").lstrip("v")
        if release.get("draft") or release.get("prerelease") \
                or not re.fullmatch(r"\d+(\.\d+){0,2}", version):
            continue
        assets = {a["name"]: a for a in release.get("assets", [])}
        name = f"{NAME}-{version}.tar.gz"
        asset, checksum = assets.get(name), assets.get(name + ".sha256")
        if not asset or not (checksum or str(asset.get("digest")).startswith("sha256:")):
            continue
        if not best or version_key(version) > version_key(best["version"]):
            best = {"version": version, "url": asset["browser_download_url"],
                    "size": asset.get("size"), "digest": asset.get("digest"),
                    "checksum_url": checksum and checksum["browser_download_url"],
                    "notes": release.get("body") or ""}
    return best


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def download(release, folder, progress=None):
    expected = []
    if str(release.get("digest")).startswith("sha256:"):
        expected.append(release["digest"][7:])
    if release.get("checksum_url"):
        expected.append((_get(release["checksum_url"]).text.split() or ["missing"])[0])
    if not expected:
        raise UpdateError("The release has no checksum.")
    handle, part = tempfile.mkstemp(suffix=".part", dir=folder)
    size, total = 0, release.get("size")
    try:
        with os.fdopen(handle, "wb") as file, _get(release["url"], stream=True) as response:
            for block in response.iter_content(65536):
                size += len(block)
                if size > MAX_SIZE:
                    raise UpdateError("The download is larger than expected.")
                file.write(block)
                if progress and total:
                    progress(min(size / total, 1.0))
        if total and size != total:
            raise UpdateError("The download is incomplete. Nothing changed.")
        if any(sha256(part) != value.lower() for value in expected):
            raise UpdateError("Checksum mismatch. Nothing changed.")
    except requests.RequestException:
        os.remove(part)
        raise UpdateError("The download was interrupted. Nothing changed.") from None
    except BaseException:
        os.remove(part)
        raise
    return part


def _extract(archive, folder):
    try:
        with tarfile.open(archive, "r:gz") as tar:
            members = tar.getmembers()
            for member in members:
                if not (member.isfile() or member.isdir()) or os.path.isabs(member.name) \
                        or ".." in member.name.split("/"):
                    raise UpdateError(f"Unsafe entry in the archive: {member.name}")
            if sum(m.size for m in members) > MAX_SIZE:
                raise UpdateError("The archive is larger than expected.")
            options = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
            tar.extractall(folder, members, **options)
    except (tarfile.TarError, EOFError, OSError) as error:
        raise UpdateError(f"The archive is damaged: {error}") from None


def verify(folder):
    """Check the manifest, every hash and the Python syntax. Runs none of the new code."""
    info = manifest(folder)
    if not info or not isinstance(info.get("files"), dict) \
            or not re.fullmatch(r"\d+(\.\d+){0,2}", str(info.get("version"))):
        raise UpdateError("The archive has no valid manifest.")
    found = {os.path.relpath(os.path.join(base, f), folder)
             for base, _, files in os.walk(folder) for f in files}
    if found - {"manifest.json"} != set(info["files"]):
        raise UpdateError("The archive contents do not match the manifest.")
    if not {"catgirldownloader/main.py", "catgirldownloader.gresource"} <= found:
        raise UpdateError("The archive is not a complete application.")
    for name, digest in info["files"].items():
        path = os.path.join(folder, name)
        if sha256(path) != digest:
            raise UpdateError(f"Damaged file in the update: {name}")
        if name.endswith(".py"):
            try:
                with open(path, "rb") as file:
                    compile(file.read(), name, "exec")
            except (SyntaxError, ValueError):
                raise UpdateError(f"Broken Python file in the update: {name}") from None
    return info


def check_requirements(info, runtime):
    for key, have in dict(runtime or {}, python=sys.version_info[:2]).items():
        need = info.get(f"min_{key}")
        if need and version_key(".".join(map(str, have))) < version_key(need):
            raise UpdateError(f"This release needs {key} {need} or newer.")


def _link(root, name, target):
    temporary = os.path.join(root, f".{name}.tmp")
    if os.path.lexists(temporary):
        os.remove(temporary)
    os.symlink(target, temporary)
    os.replace(temporary, os.path.join(root, name))  # atomic


def _target(root, name):
    path = os.path.join(root, name)
    return os.readlink(path) if os.path.islink(path) else None


def install(archive, root, version=None, runtime=None):
    """Unpack, verify and activate. The active version changes only on full success."""
    versions = os.path.join(root, "versions")
    os.makedirs(versions, exist_ok=True)
    staging = tempfile.mkdtemp(prefix=".staging-", dir=versions)
    try:
        _extract(archive, staging)
        info = verify(staging)
        if version and info["version"] != version:
            raise UpdateError("The archive version differs from the release.")
        check_requirements(info, runtime)
        name = f"{info['version']}-{sha256(archive)[:8]}"
        if not os.path.isdir(os.path.join(versions, name)):
            os.chmod(staging, 0o755)
            os.replace(staging, os.path.join(versions, name))
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    new, old = os.path.join("versions", name), _target(root, "current")
    if old != new:
        if old:
            _link(root, "previous", old)
        _link(root, "current", new)
    keep = {os.path.basename(_target(root, n) or "") for n in ("current", "previous")}
    for entry in os.listdir(versions):
        if entry not in keep:
            shutil.rmtree(os.path.join(versions, entry), ignore_errors=True)
    return info["version"]


def previous_version(root):
    info = manifest(os.path.join(root, "previous"))
    return info and info.get("version")


def rollback(root):
    old, current = _target(root, "previous"), _target(root, "current")
    version = previous_version(root)
    if not (old and current and version):
        raise UpdateError("No previous version to restore.")
    _link(root, "current", old)
    _link(root, "previous", current)
    return version


def mark_started():
    """Tell the launcher this version reached its window."""
    marker = os.environ.pop("CATGIRL_STARTING_MARKER", None)
    if marker and os.path.exists(marker):
        os.remove(marker)
