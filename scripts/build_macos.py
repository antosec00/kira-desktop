"""Build the Apple Silicon preview from a locked, relocatable Python distribution."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import plistlib
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / "packaging"
MAC = PACKAGING / "macos"
LOCK = PACKAGING / "requirements.lock.txt"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
APP = "Kira Desktop"
IDENTIFIER = "com.kiradesktop.KiraDesktop"
MINIMUM = "15.0"
DMG_NAME = f"kira-desktop_{VERSION}_macos_arm64_preview.dmg"
RELEASE = "20261215"
PYTHON = "3.12.16"
ARCHIVE = f"cpython-{PYTHON}+{RELEASE}-aarch64-apple-darwin-pgo+lto-full.tar.zst"
SHA256 = "048c169011966390a1532ff083434b22a8e2fbbf8d70d8a315f4ed1b65152ba2"
URL = ("https://github.com/astral-sh/python-build-standalone/releases/download/"
       f"{RELEASE}/" + ARCHIVE.replace("+", "%2B"))
FAT = {bytes.fromhex(v) for v in ("cafebabe", "cafebabf", "bebafeca", "bfbafeca")}
MACH = FAT | {bytes.fromhex(v) for v in ("cffaedfe", "feedfacf", "cefaedfe", "feedface")}


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(*args: str | Path) -> None:
    subprocess.run(args, check=True)


def runtime_archive(cache: Path) -> Path:
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / ARCHIVE
    if not target.is_file():
        with tempfile.TemporaryDirectory(dir=cache) as work:
            part = Path(work) / ARCHIVE
            with urllib.request.urlopen(URL, timeout=120) as response, part.open("wb") as stream:
                shutil.copyfileobj(response, stream)
            if digest(part) != SHA256:
                raise ValueError("Invalid CPython download")
            part.replace(target)
    if digest(target) != SHA256:
        raise ValueError("Invalid CPython archive in cache")
    return target


def unpack_runtime(archive: Path, work: Path, contents: Path) -> Path:
    if digest(archive) != SHA256:
        raise ValueError("Refusing an unverified CPython archive")
    import zstandard

    prefixes = ("python/install/include/python3.12/", "python/install/lib/python3.12/", "python/licenses/")
    ignored = {"site-packages", "ensurepip", "tkinter", "idlelib", "turtledemo",
               "test", "__pycache__", "config-3.12-darwin"}
    with archive.open("rb") as source, zstandard.ZstdDecompressor().stream_reader(source) as stream:
        with tarfile.open(fileobj=stream, mode="r|") as files:
            for entry in files:
                name = entry.name
                if not entry.isfile() or not (name.startswith(prefixes)
                        or name == "python/install/lib/libpython3.12.dylib"):
                    continue
                if ignored.intersection(Path(name).parts) or Path(name).name.startswith("_tkinter."):
                    continue
                files.extract(entry, path=work, filter="data")
    prefix = work / "python/install"
    resources = contents / "Resources"
    (resources / "python/lib").mkdir(parents=True)
    (contents / "Frameworks").mkdir()
    (prefix / "lib/python3.12").rename(resources / "python/lib/python3.12")
    (prefix / "lib/libpython3.12.dylib").rename(contents / "Frameworks/libpython3.12.dylib")
    (work / "python/licenses").rename(resources / "licenses")
    return prefix / "include/python3.12"


# System privacy prompts are independent of Kira's per-project permissions.
# These describe access when requested. They neither request nor grant it.
FOLDER_PURPOSES = {
    "NSDesktopFolderUsageDescription": (
        "Kira usa la Scrivania per aprire i progetti e i file che scegli.",
        "Kira uses your Desktop to open projects and files you choose."),
    "NSDocumentsFolderUsageDescription": (
        "Kira accede ai progetti e ai file che scegli in Documenti.",
        "Kira accesses projects and files you choose in Documents."),
    "NSDownloadsFolderUsageDescription": (
        "Kira usa Download per i file che scegli di aprire o salvare.",
        "Kira uses Downloads for files you choose to open or save."),
    "NSNetworkVolumesUsageDescription": (
        "Kira accede ai progetti e ai file che scegli su un volume di rete.",
        "Kira accesses projects and files you choose on a network volume."),
    "NSRemovableVolumesUsageDescription": (
        "Kira accede ai progetti e ai file che scegli su un disco esterno.",
        "Kira accesses projects and files you choose on an external drive."),
}


def localize_prompts(resources: Path) -> None:
    for index, language in enumerate(("it", "en")):
        folder = resources / (language + ".lproj")
        folder.mkdir(exist_ok=True)
        strings = {key: pair[index] for key, pair in FOLDER_PURPOSES.items()}
        (folder / "InfoPlist.strings").write_bytes(plistlib.dumps(strings))


def info_plist() -> dict[str, object]:
    return {
        "CFBundleIdentifier": IDENTIFIER, "CFBundleName": APP, "CFBundleDisplayName": APP,
        "CFBundleExecutable": APP, "CFBundleIconFile": "Kira.icns", "CFBundlePackageType": "APPL",
        "CFBundleInfoDictionaryVersion": "6.0", "CFBundleVersion": VERSION,
        "CFBundleShortVersionString": VERSION, "CFBundleDevelopmentRegion": "it",
        "CFBundleLocalizations": ["it", "en"], "LSMinimumSystemVersion": MINIMUM,
        "LSApplicationCategoryType": "public.app-category.productivity",
        **{key: pair[0] for key, pair in FOLDER_PURPOSES.items()},
        "NSHighResolutionCapable": True, "NSSupportsAutomaticGraphicsSwitching": True,
    }


def launchers(contents: Path, include: Path) -> None:
    (contents / "MacOS").mkdir()
    for name in (APP, "kira-python"):
        flags = ["-DKIRA_INTERPRETER"] if name == "kira-python" else []
        run("xcrun", "clang", "-arch", "arm64", "-mmacosx-version-min=" + MINIMUM, "-O2",
            "-Wall", "-Wextra", *flags, "-I", include, MAC / "launcher.c",
            "-L", contents / "Frameworks", "-lpython3.12", "-Wl,-rpath,@executable_path/../Frameworks",
            "-o", contents / "MacOS" / name)


def make_icon(resources: Path, work: Path) -> None:
    folder = work / "Kira.iconset"
    folder.mkdir()
    for size in (16, 32, 128, 256, 512):
        for factor in (1, 2):
            width = size * factor
            suffix = "@2x" if factor == 2 else ""
            png = folder / f"icon_{size}x{size}{suffix}.png"
            if width <= 256:
                source = PACKAGING / f"icons/hicolor/{width}x{width}/apps/kira-desktop.png"
            else:
                source = ROOT / "src/kira/ui/assets/kira-icon.png"
            if width == 1024:
                run("/usr/bin/sips", "-z", "1024", "1024", source, "--out", png)
            else:
                shutil.copyfile(source, png)
    run("/usr/bin/iconutil", "-c", "icns", folder, "-o", resources / "Kira.icns")


def wheels(library: Path) -> None:
    run("uv", "pip", "install", "--no-deps", "--require-hashes", "--only-binary=:all:",
        "--python-version", "3.12", "--python-platform", "aarch64-apple-darwin",
        "--link-mode", "copy", "--target", library, "-r", LOCK)
    prune_wheels(library)
    deps = sorted((dist.metadata["Name"], dist.version)
                  for dist in importlib.metadata.distributions(path=[str(library)]))
    (library.parent / "dependencies.json").write_text(json.dumps(deps, indent=2) + "\n")


def prune_wheels(library: Path) -> None:
    """Drop wrappers, build outputs and pre-existing caches from the wheels."""
    for cache in list(library.rglob("__pycache__")):
        if cache.is_dir():
            shutil.rmtree(cache)
    # Generated command wrappers contain absolute paths to the build machine.
    if (library / "bin").is_dir():
        shutil.rmtree(library / "bin")
    (library / ".lock").unlink(missing_ok=True)
    for path in library.glob("*.dist-info/uv_cache.json"):
        path.unlink()
    for pattern in ("*.app", "doc", "include", "glue", "typesystems", "scripts", "Qt/libexec"):
        for path in (library / "PySide6").glob(pattern):
            shutil.rmtree(path)
    for name in ("qmllint", "qmlformat", "lupdate", "qmlls", "svgtoqml"):
        (library / "PySide6" / name).unlink(missing_ok=True)
    for path in library.rglob("objects-*"):
        if path.is_dir() and "PySide6" in path.parts:
            shutil.rmtree(path)
    for path in library.rglob("*.a"):
        path.unlink()


def app_files(resources: Path) -> None:
    library = resources / "lib"
    # The source tree is public. Do not copy virtual environments, caches or untracked profiles.
    listing = subprocess.check_output(["git", "ls-files", "-z", "--", "src/kira"], cwd=ROOT)
    for raw in listing.split(b"\0"):
        if not raw:
            continue
        source = ROOT / os.fsdecode(raw)
        if source.is_symlink() or not source.is_file():
            raise ValueError(f"Unexpected source entry {source.name}")
        target = library / source.relative_to(ROOT / "src")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    (resources / "edition").write_text("desktop\n")
    shutil.copyfile(PACKAGING / "launcher.py", resources / "launcher.py")
    shutil.copyfile(LOCK, resources / LOCK.name)
    shutil.copyfile(ROOT / "LICENSE", resources / "licenses/Kira.txt")
    for text in (PACKAGING / "licenses").glob("*.txt"):
        # The macOS Pillow wheel includes its own complete license file.
        if not text.name.startswith("Pillow-"):
            shutil.copyfile(text, resources / "licenses" / text.name)


def normalize_frameworks(library: Path) -> list[Path]:
    """Restore versioned macOS framework links flattened in the Qt wheels."""
    frameworks = sorted((library / "PySide6/Qt/lib").glob("*.framework"))
    if not frameworks:
        raise ValueError("Missing Qt frameworks")
    for frame in frameworks:
        version = frame / "Versions/A"
        if not (version / frame.stem).is_file() or not (version / "Resources/Info.plist").is_file():
            raise ValueError(f"Incomplete framework {frame.name}")
        (frame / "Versions/Current").symlink_to("A")
        for name in ("Resources", frame.stem):
            dest = frame / name
            if dest.is_dir():
                # PySide6 duplicates resource files at both levels.
                shutil.copytree(dest, version / name, dirs_exist_ok=True)
                shutil.rmtree(dest)
            dest.symlink_to(Path("Versions/Current") / name)
    return frameworks


def sign_and_thin(app: Path, frameworks: list[Path]) -> None:
    # Development-only ad hoc signatures, from the inside out. Keep the
    # wheel's layout so @loader_path and Qt's plugin/QML resolution still work.
    libraries = {f / "Versions/A" / f.stem for f in frameworks}
    primary = app / "Contents/MacOS" / APP
    binaries = []
    for path in sorted(app.rglob("*")):
        if path.is_symlink():
            if not path.resolve(strict=True).is_relative_to(app):
                raise ValueError(f"Link leaves application: {path.name}")
            continue
        if path.is_dir():
            path.chmod(0o755)
            continue
        with path.open("rb") as stream:
            magic = stream.read(4)
        if magic in MACH:
            if magic in FAT:
                thin = path.with_name(path.name + ".arm64")
                run("lipo", path, "-thin", "arm64", "-output", thin)
                thin.replace(path)
            if path not in libraries and path != primary:
                binaries.append(path)
        path.chmod(0o755 if magic in MACH or path.stat().st_mode & stat.S_IXUSR else 0o644)
    for target in [*binaries, *frameworks, app]:
        run("codesign", "--force", "--sign", "-", "--timestamp=none", target)
    run("codesign", "--verify", "--deep", "--strict", "--verbose=2", app)


def build() -> Path:
    from dmgbuild import build_dmg

    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise RuntimeError("Run on a macOS Apple Silicon host")
    archive = runtime_archive(ROOT / "build/downloads")
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="kira-build-", dir=dist) as directory:
        work = Path(directory)
        app = work / f"{APP}.app"
        contents = app / "Contents"
        resources = contents / "Resources"
        resources.mkdir(parents=True)
        (contents / "Info.plist").write_bytes(plistlib.dumps(info_plist()))
        localize_prompts(resources)
        include = unpack_runtime(archive, work, contents)
        launchers(contents, include)
        make_icon(resources, work)
        wheels(resources / "lib")
        app_files(resources)
        frames = normalize_frameworks(resources / "lib")
        sign_and_thin(app, frames)
        background = work / "install.tiff"
        run("xcrun", "swift", MAC / "background.swift", background)
        dmg = work / DMG_NAME
        build_dmg(str(dmg), APP, settings={
            "format": "UDZO", "filesystem": "HFS+", "files": [str(app)],
            "symlinks": {"Applications": "/Applications"}, "icon": str(resources / "Kira.icns"),
            "background": str(background), "window_rect": ((120, 120), (660, 354)),
            "icon_locations": {app.name: (167, 209), "Applications": (493, 209)},
            # Do not let Finder flags modify the signed application on the image.
            "icon_size": 108, "text_size": 14,
            "shrink": False,
        })
        run("hdiutil", "verify", dmg)
        return dmg.replace(dist / DMG_NAME)


if __name__ == "__main__":
    output = build()
    print(f"{digest(output)}  {output.name}")
