"""Reuse models already downloaded by Ollama, without copying them.

Ollama keeps a manifest per model name and content-addressed blobs. Kira reads the
manifest, the small params blob and only the header of each GGUF layer, then prepares
hard links in the Kira profile with the file names llama.cpp expects for split models
(``<name>-00001-of-00002.gguf`` …). Nothing under Ollama's folder is created or changed;
a model on another volume is refused, never copied.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import errno
import json
import os
from pathlib import Path
import re
import sys
from typing import Any

from kira.domain.paths import Paths
from kira.local_engine import LocalEngineError
from kira.local_engine.gguf import GgufHeader, read_header

MODEL_MEDIA = "application/vnd.ollama.image.model"
PROJECTOR_MEDIA = "application/vnd.ollama.image.projector"
PARAMS_MEDIA = "application/vnd.ollama.image.params"
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_PARAMS_BYTES = 64 * 1024
MAX_LISTED_MODELS = 500
DEFAULT_HOSTS = {"manifests-v2": "ollama.com", "manifests": "registry.ollama.ai"}
_PART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_DIGEST = re.compile(r"^sha256:([0-9a-f]{64})$")
_LINK_NAME = re.compile(r"[^a-z0-9._-]+")


@dataclass(frozen=True)
class ModelName:
    host: str | None
    namespace: str
    model: str
    tag: str

    @classmethod
    def parse(cls, name: str) -> "ModelName":
        """``[host/][namespace/]model[:tag]``, as Ollama names models."""
        text = name.strip()
        tag = "latest"
        last = text.rsplit("/", 1)[-1]
        if ":" in last:
            text, tag = text.rsplit(":", 1)
        parts = text.split("/")
        if len(parts) == 1:
            host, namespace, model = None, "library", parts[0]
        elif len(parts) == 2:
            host, namespace, model = None, parts[0], parts[1]
        elif len(parts) == 3:
            host, namespace, model = parts
        else:
            raise LocalEngineError("OLLAMA_MODEL_NAME", f"Not an Ollama model name: {name!r}")
        for part in (namespace, model, tag) if host is None else (host, namespace, model, tag):
            if not _PART.match(part) or part in (".", ".."):
                raise LocalEngineError("OLLAMA_MODEL_NAME", f"Not an Ollama model name: {name!r}")
        return cls(host, namespace, model, tag)

    def display(self) -> str:
        text = self.model if self.namespace == "library" and not self.host else f"{self.namespace}/{self.model}"
        if self.host:
            text = f"{self.host}/{text}"
        return text if self.tag == "latest" else f"{text}:{self.tag}"


@dataclass(frozen=True)
class GgufLayer:
    path: Path
    digest: str
    size: int
    header: GgufHeader


@dataclass
class OllamaModel:
    """What llama-server needs from an Ollama model."""
    name: str
    manifest: Path
    root: Path
    layers: list[GgufLayer]
    """Model GGUF pieces, ordered by ``split.no``."""
    projector: Path | None
    params: dict[str, Any] = field(default_factory=dict)

    @property
    def main(self) -> GgufHeader:
        return self.layers[0].header

    @property
    def num_ctx(self) -> int | None:
        value = self.params.get("num_ctx")
        return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None

    @property
    def total_bytes(self) -> int:
        return sum(layer.size for layer in self.layers)

    def summary(self) -> dict[str, Any]:
        return {"name": self.name, "pieces": [{"size": layer.size, "split_no": layer.header.split_no,
                                              "tensors": layer.header.tensor_count} for layer in self.layers],
                "projector": self.projector is not None, "params": self.params, **self.main.summary()}


def ollama_models_roots() -> list[Path]:
    """Where Ollama may keep its models, most specific first (``OLLAMA_MODELS`` wins)."""
    override = os.environ.get("OLLAMA_MODELS")
    if override:
        return [Path(override).expanduser()]
    roots = [Path.home() / ".ollama" / "models"]
    if sys.platform == "win32":
        profile = os.environ.get("USERPROFILE")
        if profile:
            roots.insert(0, Path(profile) / ".ollama" / "models")
    else:
        # The Linux service installed by Ollama's script runs as its own user.
        roots.append(Path("/usr/share/ollama/.ollama/models"))
    unique: list[Path] = []
    for root in roots:
        if root not in unique:
            unique.append(root)
    return unique


def _child(directory: Path, name: str) -> Path | None:
    """``directory/name``, falling back to a case-insensitive match as Ollama allows."""
    exact = directory / name
    if exact.exists():
        return exact
    try:
        for entry in directory.iterdir():
            if entry.name.lower() == name.lower():
                return entry
    except OSError:
        pass
    return None


def find_manifest(name: str, roots: list[Path] | None = None) -> tuple[Path, Path]:
    """Return ``(models root, manifest path)`` for an Ollama model name.

    Recent Ollama versions keep manifests in ``manifests-v2/<host>/…``, older ones in
    ``manifests/registry.ollama.ai/…``; both are searched in every root.
    """
    parsed = ModelName.parse(name)
    for root in roots if roots is not None else ollama_models_roots():
        for folder, default_host in DEFAULT_HOSTS.items():
            current: Path | None = root / folder
            for part in (parsed.host or default_host, parsed.namespace, parsed.model, parsed.tag):
                if current is None or not current.is_dir():
                    current = None
                    break
                current = _child(current, part)
            if current is not None and current.is_file():
                return root, current
    raise LocalEngineError("OLLAMA_MODEL_NOT_FOUND",
                           f"Ollama has no model named {parsed.display()} on this computer")


def _entries(directory: Path, *, files: bool) -> list[Path]:
    try:
        return sorted(entry for entry in directory.iterdir()
                      if not entry.is_symlink() and (entry.is_file() if files else entry.is_dir()))
    except OSError:
        return []


def list_models(roots: list[Path] | None = None) -> list[str]:
    """The names of the models Ollama keeps on this computer, from its manifests alone.

    Ollama does not need to run. Names come back as Ollama shows them (``qwen:7b``,
    ``user/model``), once each, whatever the folder layout; whether a model can run
    with llama-server is checked when it is loaded.
    """
    names: dict[str, str] = {}
    for root in roots if roots is not None else ollama_models_roots():
        for folder, default_host in DEFAULT_HOSTS.items():
            for host in _entries(root / folder, files=False):
                for namespace in _entries(host, files=False):
                    for model in _entries(namespace, files=False):
                        for tag in _entries(model, files=True):
                            parts = (host.name, namespace.name, model.name, tag.name)
                            if not all(_PART.match(part) and part not in (".", "..") for part in parts):
                                continue
                            own_host = None if host.name.lower() == default_host else host.name
                            name = ModelName(own_host, namespace.name, model.name, tag.name).display()
                            names.setdefault(name.lower(), name)
                            if len(names) >= MAX_LISTED_MODELS:
                                return sorted(names.values(), key=str.lower)
    return sorted(names.values(), key=str.lower)


def _blob(root: Path, digest: Any) -> Path:
    match = _DIGEST.match(digest) if isinstance(digest, str) else None
    if not match:
        raise LocalEngineError("OLLAMA_MANIFEST_INVALID", "The Ollama manifest has an invalid layer digest")
    return root / "blobs" / f"sha256-{match.group(1)}"


def _read_small(path: Path, limit: int) -> bytes:
    with open(path, "rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise LocalEngineError("OLLAMA_MANIFEST_INVALID", f"{path.name} is larger than expected")
    return data


def load_model(name: str, roots: list[Path] | None = None) -> OllamaModel:
    """Read an Ollama model's manifest, params and GGUF headers (never the weights)."""
    root, manifest_path = find_manifest(name, roots)
    try:
        manifest = json.loads(_read_small(manifest_path, MAX_MANIFEST_BYTES))
    except (OSError, ValueError) as exc:
        raise LocalEngineError("OLLAMA_MANIFEST_INVALID", f"Cannot read the Ollama manifest of {name}") from exc
    entries = manifest.get("layers") if isinstance(manifest, dict) else None
    if not isinstance(entries, list):
        raise LocalEngineError("OLLAMA_MANIFEST_INVALID", f"The Ollama manifest of {name} has no layers")
    layers: list[GgufLayer] = []
    projector: Path | None = None
    params: dict[str, Any] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        media = entry.get("mediaType")
        if media not in (MODEL_MEDIA, PROJECTOR_MEDIA, PARAMS_MEDIA):
            continue
        blob = _blob(root, entry.get("digest"))
        if not blob.is_file():
            if media == PARAMS_MEDIA:
                continue
            raise LocalEngineError("OLLAMA_BLOB_MISSING",
                                   f"A file of the Ollama model {name} is missing; pull it again in Ollama")
        if media == MODEL_MEDIA:
            size = blob.stat().st_size
            layers.append(GgufLayer(blob, str(entry["digest"]), size, read_header(blob, with_tensors=True)))
        elif media == PROJECTOR_MEDIA:
            projector = blob
        else:
            try:
                value = json.loads(_read_small(blob, MAX_PARAMS_BYTES))
            except (OSError, ValueError):
                value = None
            if isinstance(value, dict):
                params = value
    if not layers:
        raise LocalEngineError("OLLAMA_MODEL_UNSUPPORTED", f"The Ollama model {name} has no GGUF weights")
    layers.sort(key=lambda layer: layer.header.split_no)
    count = layers[0].header.split_count
    if [layer.header.split_no for layer in layers] != list(range(count)) or any(
            layer.header.split_count != count for layer in layers):
        raise LocalEngineError("OLLAMA_MODEL_UNSUPPORTED",
                               f"The pieces of the Ollama model {name} do not form one complete GGUF model")
    if not layers[0].header.architecture:
        raise LocalEngineError("OLLAMA_MODEL_UNSUPPORTED", f"The Ollama model {name} has no architecture")
    return OllamaModel(name, manifest_path, root, layers, projector, params)


@dataclass(frozen=True)
class LinkedModel:
    """Hard links prepared for llama-server; ``model`` is the path to pass to ``--model``."""
    directory: Path
    pieces: tuple[Path, ...]
    projector: Path | None

    @property
    def model(self) -> Path:
        return self.pieces[0]


def models_dir(paths: Paths) -> Path:
    return paths.data / "local-engine" / "models"


def link_name(name: str) -> str:
    """A stable file-name stem for a model name (``library/qwen:7b`` → ``qwen-7b``)."""
    parsed = ModelName.parse(name)
    base = parsed.model if parsed.tag == "latest" else f"{parsed.model}-{parsed.tag}"
    if parsed.namespace != "library":
        base = f"{parsed.namespace}-{base}"
    return _LINK_NAME.sub("-", base.lower()).strip("-.") or "model"


def _same_volume(source: Path, directory: Path) -> bool:
    return source.stat().st_dev == directory.stat().st_dev


def _link(source: Path, target: Path) -> None:
    if target.exists() or target.is_symlink():
        try:
            if not target.is_symlink() and os.path.samefile(source, target):
                return
        except OSError:
            pass
        target.unlink()
    try:
        os.link(source, target)
    except OSError as exc:
        # EXDEV on POSIX; ERROR_NOT_SAME_DEVICE (17) on Windows.
        if exc.errno == errno.EXDEV or getattr(exc, "winerror", None) == 17:
            raise LocalEngineError("LOCAL_MODEL_OTHER_VOLUME", _OTHER_VOLUME) from exc
        if exc.errno in (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP) or getattr(exc, "winerror", None) == 1:
            raise LocalEngineError("LOCAL_MODEL_NO_HARD_LINKS",
                                   "The disk of the Kira profile does not support hard links, so Kira "
                                   "cannot reuse the Ollama model without copying it") from exc
        raise LocalEngineError("LOCAL_MODEL_LINK_FAILED", f"Cannot link the Ollama model file: {exc}") from exc


_OTHER_VOLUME = ("The Ollama model is on a different disk than the Kira profile. Kira reuses Ollama "
                 "models through hard links, which only work on the same disk, and does not copy "
                 "them in silence: move the Ollama models folder (OLLAMA_MODELS) or the Kira profile "
                 "to the same disk")


def link_model(model: OllamaModel, paths: Paths) -> LinkedModel:
    """Prepare hard links to the Ollama blobs with the file names llama.cpp expects.

    Existing links to the same files are kept; stale names in the model folder are removed.
    """
    stem = link_name(model.name)
    directory = models_dir(paths) / stem
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    sources = [layer.path for layer in model.layers] + ([model.projector] if model.projector else [])
    for source in sources:
        if not _same_volume(source, directory):
            raise LocalEngineError("LOCAL_MODEL_OTHER_VOLUME", _OTHER_VOLUME)
    count = len(model.layers)
    if count == 1:
        names = [f"{stem}.gguf"]
    else:
        names = [f"{stem}-{index + 1:05d}-of-{count:05d}.gguf" for index in range(count)]
    pieces = []
    for layer, file_name in zip(model.layers, names):
        target = directory / file_name
        _link(layer.path, target)
        pieces.append(target)
    projector = None
    if model.projector:
        projector = directory / f"mmproj-{stem}.gguf"
        _link(model.projector, projector)
    keep = {path.name for path in pieces} | ({projector.name} if projector else set())
    for entry in directory.iterdir():
        if entry.name not in keep and entry.suffix == ".gguf" and (entry.is_file() or entry.is_symlink()):
            entry.unlink()
    return LinkedModel(directory, tuple(pieces), projector)


def unlink_model(name: str, paths: Paths) -> bool:
    """Remove Kira's links for a model. Ollama's own files are untouched.

    While a link exists the disk space of the model stays in use even if the model is
    removed from Ollama; the next round must call this when the user removes it.
    """
    directory = models_dir(paths) / link_name(name)
    if not directory.is_dir() or directory.is_symlink():
        return False
    for entry in directory.iterdir():
        if entry.is_file() or entry.is_symlink():
            entry.unlink()
    directory.rmdir()
    return True
