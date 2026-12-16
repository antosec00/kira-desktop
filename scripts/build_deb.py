#!/usr/bin/env python3
"""Build a self-contained .deb dependency tree from the committed hash lock.

No root privileges or system Python package modifications. Python itself and
system display libraries are provided by Ubuntu 24.04 packages.

Two editions, one installed at a time with the same profile: ``desktop`` (the window and
Kira Terminal, /opt/kira-desktop) and ``terminal`` (Kira Terminal alone, /opt/kira-terminal,
without PySide6, shiboken6 and playwright and without any graphics library).
"""

import argparse
import csv
import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
HOMEPAGE = "https://github.com/antosec00/kira-desktop"
# The hicolor sizes of the packaged icon (src/kira/ui/icon.py THEME_SIZES).
ICON_THEME_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
DEPENDS = (
    "python3 (>= 3.12), python3 (<< 3.13), libc6 (>= 2.39), libstdc++6, libgcc-s1, "
    "libglib2.0-0t64, libegl1, libgl1, libopengl0, libfontconfig1, libdbus-1-3, "
    "libgssapi-krb5-2, libharfbuzz0b, "
    "libxkbcommon0, libxkbcommon-x11-0, libxcb-cursor0, libxcb-icccm4, libxcb-image0, "
    "libxcb-keysyms1, libxcb-render-util0, libxcb-xinerama0, libxcb-xkb1, "
    "libxcb-shape0, libxcb-randr0, libxcb-sync1, libxcb-render0, libxcb-shm0, "
    "libx11-xcb1, libxcb1, libx11-6, libxext6, libwayland-client0, "
    "libwayland-cursor0, libwayland-egl1, xdg-utils, "
    "libnss3, libnspr4, libatk1.0-0t64, libatk-bridge2.0-0t64, libatspi2.0-0t64, "
    "libcups2t64, libdrm2, libgbm1, libxcomposite1, libxdamage1, libxfixes3, "
    "libxrandr2, libasound2t64, libcairo2, libpango-1.0-0, xvfb, libxtst6"
)
# Kira Terminal alone: Python, the C library and the GCC runtime its compiled wheels load
# (wasmtime, pydantic-core, jiter, cryptography), and the system's root certificates, which
# the Claude API library trusts (truststore). Nothing graphical.
TERMINAL_DEPENDS = "python3 (>= 3.12), python3 (<< 3.13), libc6 (>= 2.39), libgcc-s1, ca-certificates"
# Useful, not needed: bubblewrap confines commands where Landlock is not available. git (the
# projects' changes and @git) is only suggested: on Ubuntu it recommends ssh-client, which
# recommends xauth and the X11 libraries, and Kira Terminal brings nothing graphical.
TERMINAL_RECOMMENDS = "bubblewrap"
TERMINAL_SUGGESTS = "git"
#: The Python distributions only the window uses; the Terminal edition leaves them out, with
#: whatever only they need.
WINDOW_ONLY_DISTRIBUTIONS = ("pyside6-essentials", "shiboken6", "playwright")
#: License texts in packaging/licenses that cover Qt and PySide6 only.
WINDOW_ONLY_LICENSES = ("GPL-3.0-only.txt", "LGPL-3.0-only.txt", "Qt-GPL-exception-1.0.txt")
#: License texts of the native libraries in one system's wheels (Pillow): each package keeps
#: the ones of its own system and leaves out the other's.
OTHER_SYSTEM_LICENSES = {"linux": ("*-windows-wheels.txt",), "windows": ("*-linux-wheels.txt",)}


def license_patterns(edition: str, system: str) -> tuple[str, ...]:
    """The files of packaging/licenses that a package of ``edition`` for ``system`` leaves out."""
    window = WINDOW_ONLY_LICENSES if edition == "terminal" else ()
    return (*window, *OTHER_SYSTEM_LICENSES[system])


@dataclass(frozen=True)
class Edition:
    name: str
    package: str
    conflicts: str
    #: /usr/bin commands: (name, launcher arguments before the person's own).
    commands: tuple[tuple[str, str], ...]
    #: packaging/<entry>.desktop files placed in the applications menu.
    menu: tuple[str, ...]
    summary: str

    @property
    def title(self) -> str:
        return "Kira Desktop" if self.name == "desktop" else "Kira Terminal"

    @property
    def root(self) -> str:
        return f"/opt/{self.package}"

    @property
    def documentation(self) -> str:
        return f"usr/share/doc/{self.package}"


EDITIONS = {
    # `kira-desktop` opens the window, `kira` Kira Terminal: the same launcher and subcommands.
    "desktop": Edition("desktop", "kira-desktop", "kira-terminal",
                       (("kira-desktop", ""), ("kira", " --kira-entry=terminal")),
                       # «Kira Terminal» in the desktop's menu: `kira` in a terminal the desktop opens.
                       ("kira-desktop", "kira-terminal"),
                       "Native desktop harness for AI projects, chats, tools and agents"),
    "terminal": Edition("terminal", "kira-terminal", "kira-desktop",
                        (("kira", " --kira-entry=terminal"),), ("kira-terminal",),
                        "Kira Terminal: AI projects, chats, tools and agents in the terminal"),
}


def run(*args: str) -> None:
    subprocess.run(args, cwd=ROOT, check=True)


def _normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def requirement_blocks(text: str) -> tuple[str, list[tuple[str, str, set[str]]]]:
    """The header and the (name, text, required-by) blocks of an exported requirements lock."""
    header: list[str] = []
    blocks: list[tuple[str, list[str]]] = []
    for line in text.splitlines(keepends=True):
        if line[:1].isalnum():
            blocks.append((_normalized(re.split(r"[=<>!~ ;\[]", line, maxsplit=1)[0]), [line]))
        elif blocks:
            blocks[-1][1].append(line)
        else:
            header.append(line)
    parsed = []
    for name, lines in blocks:
        via: set[str] = set()
        comments = [line.strip().lstrip("#").strip() for line in lines if line.strip().startswith("#")]
        for comment in comments:
            words = comment.split()
            if words[:1] == ["via"]:
                via.update(_normalized(word) for word in words[1:])
            elif len(words) == 1:
                via.add(_normalized(words[0]))
        parsed.append((name, "".join(lines), via))
    return "".join(header), parsed


def window_only_distributions(text: str) -> set[str]:
    """PySide6, shiboken6, playwright and what only they require, read from the lock's «via»."""
    _, blocks = requirement_blocks(text)
    names = {name for name, _, _ in blocks}
    missing = [name for name in WINDOW_ONLY_DISTRIBUTIONS if name not in names]
    if missing:
        raise RuntimeError("The runtime lock no longer has " + ", ".join(missing) +
                           ": review WINDOW_ONLY_DISTRIBUTIONS")
    removed = set(WINDOW_ONLY_DISTRIBUTIONS)
    changed = True
    while changed:
        changed = False
        for name, _, via in blocks:
            if name not in removed and via and via <= removed:
                removed.add(name)
                changed = True
    return removed


def terminal_requirements(text: str) -> str:
    """The Terminal edition's hash lock: the runtime lock without what only the window needs."""
    header, blocks = requirement_blocks(text)
    removed = window_only_distributions(text)
    kept = "".join(block for name, block, _ in blocks if name not in removed)
    note = ("# Kira Terminal: packaging/requirements.lock.txt without "
            + ", ".join(sorted(removed)) + " (scripts/build_deb.py).\n")
    return header + note + kept


def open_dependencies(requirements: str, lock: dict | None = None) -> list[str]:
    """Dependencies of the distributions in ``requirements`` that ``requirements`` lacks.

    Read from uv.lock, extras included; only distributions of the full runtime lock count
    (the others never apply to an installed Kira, for example emscripten's). Empty when the
    set is closed.
    """
    lock = lock or tomllib.loads((ROOT / "uv.lock").read_text())
    full = {name for name, _, _ in requirement_blocks((ROOT / "packaging/requirements.lock.txt").read_text())[1]}
    present = {name for name, _, _ in requirement_blocks(requirements)[1]}
    packages = {_normalized(package["name"]): package for package in lock["package"]}
    project = _normalized(tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["name"])
    roots = [dependency for dependency in packages[project].get("dependencies", [])
             if _normalized(dependency["name"]) not in WINDOW_ONLY_DISTRIBUTIONS]
    problems = []

    def requires(dependencies: list[dict], by: str) -> None:
        for dependency in dependencies:
            name = _normalized(dependency["name"])
            if name in full and name not in present:
                problems.append(f"{by} needs {name}")
            for extra in dependency.get("extra", []):
                optional = packages.get(name, {}).get("optional-dependencies", {}).get(extra, [])
                requires(optional, f"{name}[{extra}]")

    requires(roots, project)
    for name in sorted(present):
        requires(packages[name].get("dependencies", []), name)
    return sorted(set(problems))


def edition_requirements(edition: Edition, exported: Path, target: Path) -> Path:
    """The requirements this edition installs, written to ``target`` (the export itself for the Desktop)."""
    if edition.name == "desktop":
        if exported != target:
            shutil.copy2(exported, target)
        return target
    text = terminal_requirements(exported.read_text())
    problems = open_dependencies(text)
    if problems:
        raise RuntimeError("The Terminal edition's dependencies are not closed: " + "; ".join(problems))
    target.write_text(text)
    return target


def remove_local_install_provenance(library: Path) -> None:
    """Do not distribute the wheel installer's private builder path (PEP 610)."""
    for direct_url in library.glob("*.dist-info/direct_url.json"):
        provenance = json.loads(direct_url.read_text())
        if not str(provenance.get("url", "")).startswith("file:"):
            continue
        record = direct_url.parent / "RECORD"
        if record.exists():
            with record.open(newline="") as stream:
                rows = list(csv.reader(stream))
            relative = direct_url.relative_to(library).as_posix()
            with record.open("w", newline="") as stream:
                csv.writer(stream).writerows(row for row in rows if row and row[0] != relative)
        direct_url.unlink()


def documentation_placements(package: str = "kira-desktop") -> dict[str, str]:
    """Ship the documentation with its repository layout so relative links keep working."""
    sources = ["README.md", "README.it.md", "CONTRIBUTING.md", "CONTRIBUTING.it.md",
               "SECURITY.md", "SECURITY.it.md", "CODE_OF_CONDUCT.md", "CODE_OF_CONDUCT.it.md",
               "LICENSE", "docs/README.md"]
    for folder, pattern in (("docs/it", "*.md"), ("docs/en", "*.md"),
                            ("docs/images", "*.png"), ("docs/images", "*.gif")):
        sources += sorted(path.relative_to(ROOT).as_posix() for path in (ROOT / folder).glob(pattern))
    missing = [name for name in sources if not (ROOT / name).is_file()]
    if missing:
        raise SystemExit("Missing documentation: " + ", ".join(missing))
    return {name: f"usr/share/doc/{package}/{name}" for name in sources}


def icon_placements() -> list[tuple[str, str]]:
    """Kira's icon in the hicolor theme (the .desktop files name it kira-desktop) and in pixmaps.

    The sizes up to 256 pixels are rendered from the icon picture by
    scripts/render_installer_images.py and committed; the 512-pixel size is the picture.
    """
    picture = "src/kira/ui/assets/kira-icon.png"
    placements = [(picture, "usr/share/pixmaps/kira-desktop.png")]
    for size in ICON_THEME_SIZES:
        source = picture if size == 512 else f"packaging/icons/hicolor/{size}x{size}/apps/kira-desktop.png"
        placements.append((source, f"usr/share/icons/hicolor/{size}x{size}/apps/kira-desktop.png"))
    return placements


def copy_placements(stage: Path, placements: list[tuple[str, str]]) -> None:
    for source, target in placements:
        target_path = stage / target
        target_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / source, target_path)


def service_unit(edition: Edition) -> str:
    """kira-desktop.service for this edition: one unit name, the launcher of its own root."""
    text = (ROOT / "packaging/kira-desktop.service").read_text()
    values = {"@NAME@": edition.title, "@ROOT@": edition.root, "@DOC@": "/" + edition.documentation}
    for marker, value in values.items():
        if marker not in text:
            raise RuntimeError(f"packaging/kira-desktop.service lacks {marker}")
        text = text.replace(marker, value)
    return text


def place_application(stage: Path, edition: Edition, library: Path, requirements: Path) -> None:
    """Everything outside lib/: launcher, edition, commands, menu, unit, documentation, licenses."""
    destination = stage / edition.root.lstrip("/")
    shutil.copy2(ROOT / "packaging/launcher.py", destination / "launcher.py")
    # The single word the application reads to know which edition it is.
    (destination / "edition").write_text(edition.name)
    (stage / "usr/bin").mkdir(parents=True)
    for name, entry in edition.commands:
        binary = stage / "usr/bin" / name
        binary.write_text(f'#!/bin/sh\nexec /usr/bin/python3 -I {edition.root}/launcher.py{entry} "$@"\n')
        binary.chmod(0o755)
    unit = stage / "usr/lib/systemd/user/kira-desktop.service"
    unit.parent.mkdir(parents=True)
    unit.write_text(service_unit(edition))
    documentation = edition.documentation
    placements = {f"packaging/{entry}.desktop": f"usr/share/applications/{entry}.desktop"
                  for entry in edition.menu}
    placements["LICENSE"] = f"{documentation}/copyright"
    placements.update(documentation_placements(edition.package))
    copy_placements(stage, [*placements.items(), *icon_placements()])
    shutil.copy2(requirements, stage / documentation / "requirements.lock.txt")
    licenses = stage / documentation / "licenses"
    shutil.copytree(ROOT / "packaging/licenses", licenses,
                    ignore=shutil.ignore_patterns(*license_patterns(edition.name, "linux")))
    dependencies = sorted(
        ({"name": dist.metadata["Name"], "version": dist.version,
          "license": dist.metadata.get("License-Expression") or dist.metadata.get("License"),
          "homepage": dist.metadata.get("Home-page")}
         for dist in importlib.metadata.distributions(path=[str(library)])),
        key=lambda entry: (entry["name"] or "").lower(),
    )
    (stage / documentation / "dependencies.json").write_text(json.dumps(dependencies, indent=2) + "\n")


def check_library(edition: Edition, library: Path) -> None:
    """The Terminal edition holds nothing of the window's libraries."""
    if edition.name != "terminal":
        return
    present = {_normalized(dist.metadata["Name"]) for dist in importlib.metadata.distributions(path=[str(library)])}
    leftovers = sorted(present & set(WINDOW_ONLY_DISTRIBUTIONS))
    folders = [name for name in ("PySide6", "shiboken6", "playwright", "greenlet") if (library / name).exists()]
    if leftovers or folders:
        raise RuntimeError(f"The Terminal edition installed {leftovers or folders}")


def control_text(edition: Edition, size: int, depends: str, extra: str, description: str) -> str:
    """DEBIAN/control. The two editions conflict with and replace each other (Debian policy 7.6.2):
    installing one removes the other, kira-desktop 0.46 and earlier included."""
    recommends = (f"Recommends: {TERMINAL_RECOMMENDS}\nSuggests: {TERMINAL_SUGGESTS}\n"
                  if edition.name == "terminal" else "")
    return (f"Package: {edition.package}\nVersion: {VERSION}\nArchitecture: amd64\n"
            "Maintainer: antosec00 <antosec00@gmail.com>\n"
            f"Installed-Size: {size}\nDepends: {depends}\n{recommends}"
            f"Conflicts: {edition.conflicts}\nReplaces: {edition.conflicts}\n"
            f"Section: devel\nPriority: optional\nHomepage: {HOMEPAGE}\n{extra}"
            f"Description: {edition.summary}\n {description}\n")


def normalize_stage(stage: Path, epoch: int) -> None:
    """Give every staged path the same modes and timestamp on any builder."""
    for path in [*stage.rglob("*"), stage]:
        if not path.is_symlink():
            executable = path.is_dir() or path.stat().st_mode & 0o111
            path.chmod(0o755 if executable else 0o644)
        os.utime(path, (epoch, epoch), follow_symlinks=False)


def record_checksum(sums: Path, artifact: Path, digest: str) -> None:
    """Write or replace this artifact's line in SHA256SUMS, keeping the other edition's."""
    lines = [line for line in (sums.read_text().splitlines() if sums.exists() else [])
             if line.split("  ", 1)[-1] != artifact.name]
    sums.write_text("".join(f"{line}\n" for line in sorted([*lines, f"{digest}  {artifact.name}"],
                                                         key=lambda line: line.split("  ", 1)[-1])))


def build(edition: Edition) -> None:
    if sys.version_info[:2] != (3, 12):
        raise SystemExit("Build with Ubuntu 24.04 /usr/bin/python3 (3.12)")
    # A developer's own uv configuration (for example another index) must not apply.
    os.environ["UV_NO_CONFIG"] = "1"
    stage = ROOT / ("build/deb" if edition.name == "desktop" else f"build/deb-{edition.name}")
    if stage.exists():
        shutil.rmtree(stage)
    dest = stage / edition.root.lstrip("/")
    lib = dest / "lib"
    lib.mkdir(parents=True)
    run("uv", "export", "--frozen", "--no-dev", "--no-emit-project", "--format",
        "requirements-txt", "-o", "packaging/requirements.lock.txt", "--quiet")
    requirements = edition_requirements(edition, ROOT / "packaging/requirements.lock.txt",
                                        ROOT / f"build/requirements.{edition.name}.lock.txt")
    run("uv", "pip", "install", "--python", "/usr/bin/python3", "--target", str(lib),
        "--require-hashes", "--only-binary", ":all:", "--link-mode", "copy",
        "-r", str(requirements))
    # Build the wheel with the same hash-locked build backend as the resolute target.
    build_environment = ROOT / "build/deb-build-env"
    run("uv", "venv", "--python", "/usr/bin/python3", "--clear", str(build_environment))
    build_python = str(build_environment / "bin/python")
    run("uv", "pip", "install", "--python", build_python, "--require-hashes", "--only-binary",
        ":all:", "--requirement", "packaging/resolute/build-requirements.lock.txt")
    run("uv", "build", "--wheel", "--no-build-isolation", "--python", build_python,
        "--out-dir", "build/wheels")
    wheel = ROOT / f"build/wheels/kira_desktop-{VERSION}-py3-none-any.whl"
    run("uv", "pip", "install", "--python", "/usr/bin/python3", "--target", str(lib),
        "--no-deps", "--link-mode", "copy", str(wheel))
    remove_local_install_provenance(lib)
    check_library(edition, lib)
    # Do not ship tools whose generated shebang points to the builder machine.
    shutil.rmtree(lib / "bin", ignore_errors=True)
    for cache in lib.rglob("__pycache__"):
        shutil.rmtree(cache)
    place_application(stage, edition, lib, requirements)
    control = stage / "DEBIAN"
    control.mkdir()
    size = sum(p.stat().st_size for p in stage.rglob("*") if p.is_file()) // 1024
    depends = DEPENDS if edition.name == "desktop" else TERMINAL_DEPENDS
    description = ("Python 3.12 and bundled Qt 6.11.3, Ubuntu 24.04 LTS baseline."
                   if edition.name == "desktop" else
                   "Python 3.12, no window and no graphics libraries, Ubuntu 24.04 LTS baseline.")
    (control / "control").write_text(control_text(edition, size, depends, "", description))
    # No maintainer scripts: installs/upgrades/removals never touch active work or user data.
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    artifact = dist / f"{edition.package}_{VERSION}_amd64.deb"
    epoch = int(os.environ.setdefault("SOURCE_DATE_EPOCH", "1791417600"))
    normalize_stage(stage, epoch)
    temporary = artifact.with_suffix(".deb.building")
    run("dpkg-deb", "--root-owner-group", "-Zxz", "-z3", "--build", str(stage), str(temporary))
    temporary.replace(artifact)
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    record_checksum(dist / "SHA256SUMS", artifact, digest)
    print(f"Built {artifact} ({artifact.stat().st_size / 1024**2:.1f} MiB)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("noble", "resolute"), default="noble")
    parser.add_argument("--edition", choices=tuple(EDITIONS), default="desktop")
    arguments = parser.parse_args()
    if arguments.target == "resolute":
        subprocess.run([sys.executable, str(ROOT / "packaging/resolute/build.py"),
                        "--edition", arguments.edition], check=True)
    else:
        build(EDITIONS[arguments.edition])
