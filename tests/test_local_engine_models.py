"""Kira Local reads GGUF headers and reuses Ollama models through hard links, never copies."""

import errno
import json
import os
from pathlib import Path
import struct

import pytest

from kira.domain.paths import Paths
from kira.local_engine import LocalEngineError
from kira.local_engine import ollama_models
from kira.local_engine.gguf import ArrayInfo, read_header
from kira.local_engine.ollama_models import (ModelName, find_manifest, link_model, link_name, load_model,
                                              unlink_model)


def _string(text: str) -> bytes:
    data = text.encode()
    return struct.pack("<Q", len(data)) + data


def _value(value) -> tuple[int, bytes]:
    if isinstance(value, bool):
        return 7, struct.pack("<?", value)
    if isinstance(value, int):
        return 4, struct.pack("<I", value)
    if isinstance(value, float):
        return 6, struct.pack("<f", value)
    if isinstance(value, str):
        return 8, _string(value)
    if isinstance(value, list):
        item_type = 8 if value and isinstance(value[0], str) else 4
        body = b"".join(_value(item)[1] for item in value)
        return 9, struct.pack("<IQ", item_type, len(value)) + body
    raise TypeError(value)


def gguf_bytes(metadata: dict, tensors: list[str], padding: int = 0) -> bytes:
    out = b"GGUF" + struct.pack("<IQQ", 3, len(tensors), len(metadata))
    for key, value in metadata.items():
        value_type, body = _value(value)
        out += _string(key) + struct.pack("<I", value_type) + body
    for name in tensors:
        out += _string(name) + struct.pack("<I", 2) + struct.pack("<QQ", 16, 4) + struct.pack("<IQ", 8, 0)
    return out + b"\0" * padding


def test_header_reader_reads_planning_values_and_skips_long_arrays(tmp_path):
    vocabulary = [f"tok{i}" for i in range(500)]
    path = tmp_path / "model.gguf"
    path.write_bytes(gguf_bytes({
        "general.architecture": "qwen4exp", "general.name": "Synthetic", "qwen4exp.context_length": 1048576,
        "qwen4exp.block_count": 41, "qwen4exp.expert_count": 256, "qwen4exp.expert_used_count": 8,
        "qwen4exp.nextn_predict_layers": 1, "split.count": 2, "split.no": 0,
        "tokenizer.ggml.tokens": vocabulary, "general.flag": True,
    }, ["blk.0.attn_q.weight", "output.weight"], padding=4096))
    header = read_header(path)
    assert header.summary() == {
        "architecture": "qwen4exp", "name": "Synthetic", "split_count": 2, "split_no": 0,
        "context_length": 1048576, "block_count": 41, "expert_count": 256, "expert_used_count": 8,
        "nextn_predict_layers": 1, "file_type": None, "tensor_count": 2}
    assert header.metadata["tokenizer.ggml.tokens"] == ArrayInfo(8, 500)
    assert [tensor.name for tensor in header.tensors] == ["blk.0.attn_q.weight", "output.weight"]
    assert header.header_bytes < path.stat().st_size


@pytest.mark.parametrize("data, code", [
    (b"NOPE" + b"\0" * 32, "GGUF_INVALID"),
    (b"GGUF" + struct.pack("<IQQ", 3, 0, 1) + struct.pack("<Q", 1 << 40), "GGUF_INVALID"),
    (b"GGUF" + struct.pack("<IQQ", 3, 0, 2), "GGUF_TRUNCATED"),
    (b"GGUF" + struct.pack("<IQQ", 9, 0, 0), "GGUF_UNSUPPORTED"),
])
def test_header_reader_rejects_hostile_or_broken_files(tmp_path, data, code):
    path = tmp_path / "bad.gguf"
    path.write_bytes(data)
    with pytest.raises(LocalEngineError) as error:
        read_header(path)
    assert error.value.code == code


def _paths(tmp_path: Path) -> Paths:
    return Paths(*(tmp_path / "kira" / part for part in ("config", "data", "state", "runtime")))


def _ollama(tmp_path: Path, *, folder="manifests-v2", host="ollama.com", name="qwen4-35b-iq2s",
            params=b'{"num_ctx":65536}', missing_projector=False) -> Path:
    root = tmp_path / "ollama" / "models"
    blobs = root / "blobs"
    blobs.mkdir(parents=True)
    layers = []

    def blob(media: str, data: bytes, digest: str) -> None:
        (blobs / f"sha256-{digest}").write_bytes(data)
        layers.append({"mediaType": media, "digest": f"sha256:{digest}", "size": len(data)})

    # The manifest lists the second piece first: order comes from split.no, not the manifest.
    blob(ollama_models.MODEL_MEDIA, gguf_bytes({"split.count": 2, "split.no": 1, "split.tensors.count": 2},
                                               ["per_layer_token_embd.weight"], 64), "b" * 64)
    blob(ollama_models.MODEL_MEDIA, gguf_bytes({"general.architecture": "qwen4exp", "split.count": 2,
                                                "split.no": 0, "qwen4exp.block_count": 41},
                                               ["blk.0.attn_q.weight"], 64), "a" * 64)
    if not missing_projector:
        blob(ollama_models.PROJECTOR_MEDIA, gguf_bytes({"general.architecture": "clip"}, []), "c" * 64)
    blob(ollama_models.PARAMS_MEDIA, params, "d" * 64)
    layers.append({"mediaType": "application/vnd.ollama.image.license", "digest": "sha256:" + "e" * 64})
    manifest = root / folder / host / "library" / name / "latest"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"schemaVersion": 2, "layers": layers}))
    return root


def test_name_parsing_follows_ollama_and_refuses_paths():
    assert ModelName.parse("qwen4-35b-iq2s") == ModelName(None, "library", "qwen4-35b-iq2s", "latest")
    assert ModelName.parse("orcarouter/Qwen4:q4") == ModelName(None, "orcarouter", "Qwen4", "q4")
    assert ModelName.parse("ollama.com/library/x:1b").host == "ollama.com"
    for bad in ("../x", "a/../../b", "/etc/passwd", "a/b/c/d", "x:../y", ""):
        with pytest.raises(LocalEngineError):
            ModelName.parse(bad)
    assert link_name("orcarouter/Qwen4-35B:Q4_K_M") == "orcarouter-qwen4-35b-q4_k_m"


@pytest.mark.parametrize("folder, host", [("manifests-v2", "ollama.com"), ("manifests", "registry.ollama.ai")])
def test_manifest_is_found_in_new_and_old_layouts(tmp_path, folder, host):
    root = _ollama(tmp_path, folder=folder, host=host)
    assert find_manifest("QWEN4-35b-iq2s:latest", [tmp_path / "elsewhere", root])[0] == root
    with pytest.raises(LocalEngineError) as error:
        find_manifest("other-model", [root])
    assert error.value.code == "OLLAMA_MODEL_NOT_FOUND"


def test_ollama_models_environment_overrides_the_default_root(tmp_path, monkeypatch):
    monkeypatch.setenv("OLLAMA_MODELS", str(tmp_path / "custom"))
    assert ollama_models.ollama_models_roots() == [tmp_path / "custom"]
    monkeypatch.delenv("OLLAMA_MODELS")
    assert Path.home() / ".ollama" / "models" in ollama_models.ollama_models_roots()


def test_model_pieces_are_ordered_and_hard_linked_with_llama_cpp_names(tmp_path):
    root = _ollama(tmp_path)
    before = sorted((path.relative_to(root), path.stat().st_mtime_ns) for path in root.rglob("*"))
    model = load_model("qwen4-35b-iq2s", [root])
    assert [layer.header.split_no for layer in model.layers] == [0, 1]
    assert model.main.architecture == "qwen4exp" and model.num_ctx == 65536
    assert model.layers[1].header.tensors[0].name == "per_layer_token_embd.weight"
    linked = link_model(model, _paths(tmp_path))
    assert [path.name for path in linked.pieces] == ["qwen4-35b-iq2s-00001-of-00002.gguf",
                                                     "qwen4-35b-iq2s-00002-of-00002.gguf"]
    assert linked.model == linked.pieces[0]
    assert os.path.samefile(linked.pieces[0], root / "blobs" / ("sha256-" + "a" * 64))
    assert os.path.samefile(linked.projector, root / "blobs" / ("sha256-" + "c" * 64))
    assert not any(path.is_symlink() for path in linked.directory.iterdir())
    # Linking again is idempotent and Ollama's folder is never changed.
    (linked.directory / "stale-00001-of-00009.gguf").write_bytes(b"x")
    assert link_model(model, _paths(tmp_path)) == linked
    assert not (linked.directory / "stale-00001-of-00009.gguf").exists()
    assert sorted((path.relative_to(root), path.stat().st_mtime_ns) for path in root.rglob("*")) == before
    assert unlink_model("qwen4-35b-iq2s", _paths(tmp_path))
    assert (root / "blobs" / ("sha256-" + "a" * 64)).exists()


def test_incomplete_or_broken_models_are_refused(tmp_path):
    root = _ollama(tmp_path, params=b"not json")
    assert load_model("qwen4-35b-iq2s", [root]).params == {}
    (root / "blobs" / ("sha256-" + "b" * 64)).unlink()
    with pytest.raises(LocalEngineError) as error:
        load_model("qwen4-35b-iq2s", [root])
    assert error.value.code == "OLLAMA_BLOB_MISSING"


def test_a_model_on_another_volume_is_refused_not_copied(tmp_path, monkeypatch):
    model = load_model("qwen4-35b-iq2s", [_ollama(tmp_path)])
    monkeypatch.setattr(ollama_models, "_same_volume", lambda source, directory: False)
    with pytest.raises(LocalEngineError) as error:
        link_model(model, _paths(tmp_path))
    assert error.value.code == "LOCAL_MODEL_OTHER_VOLUME"
    assert "does not copy" in str(error.value)
    assert not list((ollama_models.models_dir(_paths(tmp_path))).rglob("*.gguf"))


def test_a_cross_device_link_error_is_explained(tmp_path, monkeypatch):
    model = load_model("qwen4-35b-iq2s", [_ollama(tmp_path)])

    def refuse(source, target):
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    monkeypatch.setattr(ollama_models.os, "link", refuse)
    with pytest.raises(LocalEngineError) as error:
        link_model(model, _paths(tmp_path))
    assert error.value.code == "LOCAL_MODEL_OTHER_VOLUME"


def test_models_are_listed_from_the_manifests_without_ollama(tmp_path):
    root = _ollama(tmp_path)
    _ollama(tmp_path / "old", folder="manifests", host="registry.ollama.ai", name="Gemma4")
    other = root / "manifests-v2" / "hf.co" / "user" / "model" / "q4"
    other.parent.mkdir(parents=True)
    other.write_text("{}")
    (root / "manifests-v2" / "ollama.com" / "library" / "bad name").mkdir()
    roots = [root, tmp_path / "old" / "ollama" / "models", tmp_path / "missing"]
    assert ollama_models.list_models(roots) == ["Gemma4", "hf.co/user/model:q4", "qwen4-35b-iq2s"]
    assert ollama_models.list_models([tmp_path / "missing"]) == []


def _model(tmp_path, *, experts=256, lookup=True, num_ctx=b'{"num_ctx":65536}', trained=262144, attention=False):
    root = tmp_path / "ollama" / "models"
    blobs = root / "blobs"
    blobs.mkdir(parents=True)
    metadata = {"general.architecture": "qwen4exp", "qwen4exp.block_count": 41,
                "qwen4exp.context_length": trained}
    if attention:  # a small KV cache: 2 KV heads of 128 values per layer
        metadata.update({"qwen4exp.embedding_length": 2048, "qwen4exp.attention.head_count": 16,
                         "qwen4exp.attention.head_count_kv": 2, "qwen4exp.attention.key_length": 128})
    if experts:
        metadata["qwen4exp.expert_count"] = experts
    tensors = ["blk.0.attn_q.weight"] + (["per_layer_token_embd.weight"] if lookup else [])
    (blobs / ("sha256-" + "a" * 64)).write_bytes(gguf_bytes(metadata, tensors, 64))
    (blobs / ("sha256-" + "d" * 64)).write_bytes(num_ctx)
    manifest = root / "manifests-v2" / "ollama.com" / "library" / "m" / "latest"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"layers": [
        {"mediaType": ollama_models.MODEL_MEDIA, "digest": "sha256:" + "a" * 64},
        {"mediaType": ollama_models.PARAMS_MEDIA, "digest": "sha256:" + "d" * 64}]}))
    model = load_model("m", [root])
    return model, link_model(model, _paths(tmp_path))


def _pc(ram_available_gib: float = 30, *, cores: int | None = 8):
    from kira.local_engine.machine import GIB, DiskInfo, GpuMemory, HardwareProfile

    return HardwareProfile("windows", (GpuMemory("NVIDIA GeForce RTX 3060", "nvidia", 12 * GIB, 11 * GIB),),
                           40 * GIB, int(ram_available_gib * GIB), cores, 16, DiskInfo("ssd", "sata"))


def test_launch_follows_kira_tunes_plan_and_keeps_the_lookup_table_in_ram(tmp_path):
    from kira.local_engine.launch import launch_for, planned_context

    model, linked = _model(tmp_path, attention=True)
    planned = launch_for(model, linked, _pc(), None, accelerator="cuda")
    launch = planned.launch
    assert planned.can_start and planned.context_source == "ollama_modelfile" and planned.record is None
    assert launch.model == linked.model and launch.alias == "m" and launch.ctx_size == 65536
    # Everything fits in 12 GB: every layer and the output on the GPU, the look-up table in RAM, and
    # the big micro-batch costs nothing.
    assert launch.n_gpu_layers == 42 and launch.n_cpu_moe is None
    assert launch.override_tensor == ("per_layer_token_embd=CPU",)
    assert (launch.cache_type, launch.flash_attn, launch.threads) == ("q8_0", "on", 8)
    assert (launch.ubatch_size, launch.batch_size, launch.fit) == (1024, 2048, "off")
    assert planned.plan.launch == launch and planned.hardware.gpus
    # The chat's choice wins; the trained context is the ceiling.
    asked = launch_for(model, linked, _pc(), 32768, accelerator="cuda")
    assert asked.launch.ctx_size == 32768 and asked.context_source == "ollama_requested_num_ctx"
    assert "context_reduced" not in [note.code for note in asked.plan.warnings]
    assert planned_context(model, 1_048_576) == (262144, "ollama_requested_num_ctx")
    # The CPU engine plans without the GPU, even when the computer has one.
    cpu = launch_for(model, linked, _pc(), None, accelerator="cpu")
    assert cpu.hardware.gpus == () and "cpu_only" in [note.code for note in cpu.plan.warnings]
    assert (cpu.launch.n_gpu_layers, cpu.launch.n_cpu_moe) == (0, None)


def test_launch_reuses_the_remembered_trial_and_refuses_when_the_ram_is_short(tmp_path):
    from kira.local_engine.launch import LocalPlanRefused, launch_for, model_key, planned_context
    from kira.local_engine.tune import TuneRecord, TuneStore

    model, linked = _model(tmp_path, experts=0, lookup=False, num_ctx=b"{}", trained=8192)
    assert planned_context(model)[1] == "kira_local_default"
    store = TuneStore(tmp_path / "tune.json")
    first = launch_for(model, linked, _pc(), None, accelerator="vulkan", store=store)
    assert first.launch.ctx_size == 8192 and first.record is None and first.model_key == model_key(model)
    assert first.launch.ubatch_size == 1024
    store.put(TuneRecord(first.model_key, first.hardware.fingerprint(), "b13120", 8192, None, 512,
                         first.plan.estimate.gpu_layers, 30.0, 400.0, "ubatch_512", "2026-12-09T10:00:00+00:00"))
    tuned = launch_for(model, linked, _pc(), None, accelerator="vulkan", store=store)
    assert tuned.record is not None and tuned.launch.ubatch_size == 512
    assert "tuned_config" in [note.code for note in tuned.plan.warnings]
    # Another build of the engine has not been measured: the plan is used as computed.
    other = launch_for(model, linked, _pc(), None, accelerator="vulkan", store=store, engine="b99999")
    assert other.record is None and other.launch.ubatch_size == 1024
    # Too little free RAM: the plan says «do not start», with the numbers; nothing is raised here.
    refused = launch_for(model, linked, _pc(1.0), None, accelerator="vulkan", store=store)
    assert not refused.can_start and refused.record is None
    data = refused.plan.to_dict()
    assert data["blockers"][0]["code"] == "ram_insufficient"
    error = LocalPlanRefused("m", data)
    assert error.code == "LOCAL_PLAN_REFUSED" and error.plan == data
    assert "did not start m" in str(error) and "1.0 GB" in str(error) and "GB of RAM" in str(error)
