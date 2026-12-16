#!/usr/bin/env python3
"""Build the Python 3.14 application target inside a pinned Ubuntu 26.04 container."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import runpy
import shutil
import subprocess
import sys
import tempfile
import tomllib
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RECIPE = ROOT / "packaging/resolute"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
BUILDER = "kira-app-builder:resolute-0.1"


def run(*arguments: str, capture: bool = False) -> str:
    result = subprocess.run(arguments, cwd=ROOT, check=True, text=True,
                            stdout=subprocess.PIPE if capture else None)
    return result.stdout if capture else ""


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def dependencies(edition: str = "desktop") -> str:
    noble_build = runpy.run_path(str(ROOT / "scripts/build_deb.py"))
    noble = noble_build["DEPENDS"] if edition == "desktop" else noble_build["TERMINAL_DEPENDS"]
    old = "python3 (>= 3.12), python3 (<< 3.13), libc6 (>= 2.39)"
    if not noble.startswith(old):
        raise RuntimeError("The shared runtime dependency contract changed; review Resolute")
    resolute = noble.replace(old, "python3 (>= 3.14), python3 (<< 3.15), libc6 (>= 2.43)")
    # The window's text needs fonts; Kira Terminal draws none.
    return resolute + ", fonts-noto-core" if edition == "desktop" else resolute


def require_platform() -> None:
    release = platform.freedesktop_os_release()
    if (sys.version_info[:2] != (3, 14) or release.get("ID") != "ubuntu"
            or release.get("VERSION_ID") != "26.04" or platform.machine() != "x86_64"):
        raise RuntimeError("Resolute packaging requires Ubuntu 26.04 amd64 / Python 3.14 "
                           "inside its disposable builder")


def build_inside(edition_name: str = "desktop") -> None:
    require_platform()
    noble = runpy.run_path(str(ROOT / "scripts/build_deb.py"))
    edition = noble["EDITIONS"][edition_name]
    # Given by build() outside the container: the built commit's time (scripts/build_deb.py).
    epoch = noble["source_date_epoch"]()
    os.environ["SOURCE_DATE_EPOCH"] = str(epoch)
    build = Path("/build")
    output = Path("/dist")
    stage = build / ("deb" if edition.name == "desktop" else f"deb-{edition.name}")
    if stage.exists():
        shutil.rmtree(stage)
    destination = stage / edition.root.lstrip("/")
    library = destination / "lib"
    library.mkdir(parents=True)
    exported = build / "requirements.lock.txt"
    run("uv", "export", "--frozen", "--no-dev", "--no-emit-project", "--format",
        "requirements-txt", "--output-file", str(exported), "--quiet")
    requirements = noble["edition_requirements"](edition, exported,
                                                 build / f"requirements.{edition.name}.lock.txt")
    run("uv", "pip", "install", "--python", "/usr/bin/python3", "--target", str(library),
        "--require-hashes", "--only-binary", ":all:", "--link-mode", "copy",
        "--requirement", str(requirements))

    build_environment = build / "build-env"
    run("uv", "venv", "--python", "/usr/bin/python3", "--clear", str(build_environment))
    build_python = str(build_environment / "bin/python")
    run("uv", "pip", "install", "--python", build_python, "--require-hashes",
        "--only-binary", ":all:", "--requirement", str(RECIPE / "build-requirements.lock.txt"))
    run("uv", "build", "--wheel", "--no-build-isolation", "--python", build_python,
        "--out-dir", str(build / "wheels"))
    wheel = build / f"wheels/kira_desktop-{VERSION}-py3-none-any.whl"
    run("uv", "pip", "install", "--python", "/usr/bin/python3", "--target", str(library),
        "--no-deps", "--link-mode", "copy", str(wheel))
    noble["remove_local_install_provenance"](library)
    noble["check_library"](edition, library)
    shutil.rmtree(library / "bin", ignore_errors=True)
    for cache in library.rglob("__pycache__"):
        shutil.rmtree(cache)
    noble["compile_bytecode"](library, edition.root)
    noble["place_application"](stage, edition, library, requirements)
    documentation = stage / edition.documentation
    installed = json.loads((documentation / "dependencies.json").read_text())
    target = {"target": "resolute", "ubuntu": "26.04", "python": "3.14",
              "app_version": VERSION, "ipc_version": 1, "edition": edition.name,
              "source_lock_sha256": digest(ROOT / "uv.lock")}
    (documentation / "target.json").write_text(json.dumps(target, indent=2) + "\n")
    control = stage / "DEBIAN"
    control.mkdir()
    noble["package_scripts"](stage, edition)
    size = sum(path.stat().st_size for path in stage.rglob("*") if path.is_file()) // 1024
    description = ("Python 3.14 and bundled Qt 6.11.3, Ubuntu 26.04 LTS target."
                   if edition.name == "desktop" else
                   "Python 3.14, no window and no graphics libraries, Ubuntu 26.04 LTS target.")
    (control / "control").write_text(noble["control_text"](
        edition, size, dependencies(edition.name), "X-Kira-Target: resolute\n", description))
    noble["normalize_stage"](stage, epoch)
    artifact = output / f"{edition.package}_{VERSION}_amd64.deb"
    temporary = artifact.with_suffix(".deb.building")
    run("dpkg-deb", "--root-owner-group", "-Zxz", "-z3", "--build", str(stage), str(temporary))
    temporary.replace(artifact)
    artifact_hash = digest(artifact)
    noble["record_checksum"](output / "SHA256SUMS", artifact, artifact_hash)
    qt_version = None
    if edition.name == "desktop":
        sys.path.insert(0, str(library))
        from PySide6.QtCore import qVersion
        qt_version = qVersion()
    report = {
        **target, "built_at": datetime.now(UTC).isoformat(), "python_version": sys.version,
        "qt_version": qt_version, "platform": platform.freedesktop_os_release(),
        "recipe": json.loads((RECIPE / "source.json").read_text()),
        "builder_image_id": os.environ["KIRA_BUILDER_IMAGE_ID"],
        "source_date_epoch": epoch, "artifact": artifact.name,
        "artifact_sha256": artifact_hash, "artifact_bytes": artifact.stat().st_size,
        "wheel_sha256": digest(wheel), "requirements_sha256": digest(requirements),
        "build_requirements_sha256": digest(RECIPE / "build-requirements.lock.txt"),
        "pyproject_sha256": digest(ROOT / "pyproject.toml"), "dependencies": installed,
        "builder_packages": run("dpkg-query", "-W", "--showformat=${Package}\t${Version}\n",
                                capture=True).splitlines(),
    }
    (output / f"{edition.package}-{VERSION}-build.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"Built {artifact}: {artifact_hash}", flush=True)


def container_command(root: Path, image_id: str, edition: str = "desktop", epoch: int | None = None) -> list[str]:
    """Keep the checkout read-only and restrict writable binds to this target."""
    if epoch is None:
        epoch = runpy.run_path(str(ROOT / "scripts/build_deb.py"))["source_date_epoch"]()
    return ["docker", "run", "--rm", "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--read-only", "--user", f"{os.getuid()}:{os.getgid()}",
            "--tmpfs", "/tmp:rw,mode=1777,size=1g",
            "--mount", f"type=bind,src={root},dst=/workspace,readonly",
            "--mount", f"type=bind,src={root / 'build/targets/resolute'},dst=/build",
            "--mount", f"type=bind,src={root / 'dist/resolute'},dst=/dist",
            "--env", "UV_CACHE_DIR=/build/uv-cache",
            "--env", f"KIRA_BUILDER_IMAGE_ID={image_id}",
            "--env", f"SOURCE_DATE_EPOCH={epoch}",
            image_id, "/usr/bin/python3", "/workspace/packaging/resolute/build.py", "--inside",
            "--edition", edition]


def build(edition: str = "desktop") -> None:
    if shutil.which("docker") is None:
        raise RuntimeError("Docker is required; no host installation will be attempted")
    recipe = json.loads((RECIPE / "source.json").read_text())
    (ROOT / "build/targets/resolute").mkdir(parents=True, exist_ok=True)
    (ROOT / "dist/resolute").mkdir(parents=True, exist_ok=True)
    # A mutable tag can be replaced by another checkout between build and run.
    # Bind both execution and provenance to the ID returned by this exact build.
    with tempfile.TemporaryDirectory(prefix=".builder-", dir=ROOT / "build/targets/resolute") as tmp:
        iidfile = Path(tmp) / "image-id"
        run("docker", "build", "--progress=plain", "--iidfile", str(iidfile),
            "--build-arg", f"BASE_IMAGE={recipe['base_image']}",
            "--build-arg", f"UV_IMAGE={recipe['uv_image']}", "--tag", BUILDER, str(RECIPE))
        image_id = iidfile.read_text().strip()
        if (not image_id.startswith("sha256:") or len(image_id) != 71
                or any(character not in "0123456789abcdef" for character in image_id[7:])):
            raise RuntimeError("Docker did not return a valid immutable builder image ID")
    epoch = runpy.run_path(str(ROOT / "scripts/build_deb.py"))["source_date_epoch"]()
    run(*container_command(ROOT, image_id, edition, epoch))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inside", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--edition", choices=("desktop", "terminal"), default="desktop")
    args = parser.parse_args()
    build_inside(args.edition) if args.inside else build(args.edition)
