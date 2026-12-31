"""Upscaling on your computer with Real-ESRGAN (ncnn, Vulkan). No GTK here."""
import hashlib
import os
import shutil
import subprocess
import tempfile
import zipfile

from .net import session

PRESETS = {"720p": 720, "1080p": 1080, "1440p": 1440, "4K": 2160}  # the shorter side
MODELS = ("Fast", "Best")
BINARY = "realesrgan-ncnn-vulkan"
# Official build by the Real-ESRGAN authors (xinntao), pinned by checksum.
URL = ("https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/"
       "realesrgan-ncnn-vulkan-20220424-ubuntu.zip")
SHA256 = "e5aa6eb131234b87c0c51f82b89390f5e3e642b7b70f2b9bbe95b6a285a40c96"
MAX_PIXELS = 120_000_000  # of the upscaled image, so very long pictures cannot fill memory


class UpscaleError(Exception):
    pass


def folder():
    data = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(data, "catgirl-downloader-enhanced", "upscaler")


def binary():
    path = os.environ.get("CATGIRL_UPSCALER") or os.path.join(folder(), BINARY)
    return path if os.access(path, os.X_OK) else None


def needed(width, height, preset):
    return preset in PRESETS and min(width, height) < PRESETS[preset]


def output_size(width, height, preset):
    scale = PRESETS[preset] / min(width, height)
    return round(width * scale), round(height * scale)


def run(source, result, width, height, preset, model):
    """Upscale the PNG `source` into `result`. One pass, at most 4 times larger."""
    tool = binary()
    if not tool:
        raise UpscaleError("Install the upscaler first, in Settings")
    if model == "Best":
        name, factor = "realesrgan-x4plus-anime", 4
    else:
        name = "realesr-animevideov3"
        factor = max(2, min(4, -(-PRESETS[preset] // min(width, height))))
    if width * height * factor * factor > MAX_PIXELS:
        raise UpscaleError("This image is too long to upscale")
    command = [tool, "-i", source, "-o", result, "-n", name, "-s", str(factor), "-f", "png",
               "-m", os.path.join(os.path.dirname(tool), "models")]
    done = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=600)
    if done.returncode or not os.path.getsize(result if os.path.exists(result) else os.devnull):
        print(done.stderr[-500:])
        raise UpscaleError("Upscaling failed. It needs a graphics driver with Vulkan")


def install(progress=None):
    """Download the official package, check it and unpack only the program and anime models."""
    target = folder()
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with tempfile.TemporaryDirectory(dir=os.path.dirname(target)) as temporary:
        archive, digest, size = os.path.join(temporary, "package.zip"), hashlib.sha256(), 0
        with session.get(URL, stream=True, timeout=60) as response, open(archive, "wb") as file:
            response.raise_for_status()
            total = int(response.headers.get("Content-Length") or 0)
            for block in response.iter_content(1 << 16):
                file.write(block)
                digest.update(block)
                size += len(block)
                if progress and total:
                    progress(size / total)
        if digest.hexdigest() != SHA256:
            raise UpscaleError("The download does not match its checksum. Nothing was installed")
        staging = os.path.join(temporary, "upscaler")
        with zipfile.ZipFile(archive) as package:
            for name in package.namelist():
                if name == BINARY or (name.startswith("models/") and "anime" in name
                                      and name.count("/") == 1 and ".." not in name):
                    package.extract(name, staging)
        os.chmod(os.path.join(staging, BINARY), 0o755)
        shutil.rmtree(target, ignore_errors=True)
        os.replace(staging, target)
