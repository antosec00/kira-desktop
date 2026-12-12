"""Kira Tune tries configurations near the plan, keeps the fastest and remembers it safely."""

from datetime import UTC, datetime
import json

from local_engine_samples import MODEL, pc, qwen_like
import pytest

from kira.local_engine.machine import GIB
from kira.local_engine.plan import layout_from_headers, plan_launch, with_overrides
from kira.local_engine.supervisor import build_command
from kira.local_engine.tune import (TUNE_SLACK, Measurement, TuneRecord, TuneResult, TuneStore, apply_record,
                                    candidates, choose_best, model_fingerprint, run_tune)


@pytest.fixture(scope="module")
def qwen():
    return layout_from_headers(qwen_like())


@pytest.fixture(scope="module")
def owner_plan(qwen):
    return plan_launch(qwen, MODEL, pc(12, 40), 65536)


def test_candidates_are_near_the_plan_and_pass_the_ram_check(qwen, owner_plan):
    trial = candidates(owner_plan, qwen, pc(12, 40))
    labels = [candidate.label for candidate in trial]
    assert labels[0] == "plan" and trial[0].launch == owner_plan.launch
    assert 3 <= len(trial) <= 4 and len(set(labels)) == len(labels)
    base = owner_plan.launch.n_cpu_moe
    by_label = {candidate.label: candidate for candidate in trial}
    # The plan fills the VRAM to the margin: two more expert layers would exceed it by more than
    # the trial's slack, so they are not tried.
    more, _ = with_overrides(owner_plan, qwen, pc(12, 40), n_cpu_moe=base - 2)
    assert more.vram_needed > more.vram_budget + TUNE_SLACK and "more_experts_on_gpu" not in by_label
    assert by_label["fewer_experts_on_gpu"].n_cpu_moe == base + 2
    # The plan already takes the big micro-batch: the trial tries 512, with as many experts on the GPU.
    assert owner_plan.estimate.ubatch == 1024
    smaller = by_label["ubatch_512"]
    assert smaller.ubatch == 512 and smaller.n_cpu_moe <= base
    assert (smaller.launch.ubatch_size, smaller.launch.batch_size, smaller.launch.extra) == (512, 2048, ())
    for candidate in trial:
        assert candidate.estimate.fits_ram and candidate.launch.ctx_size == 65536
        build_command(MODEL, candidate.launch, 1)  # every option is accepted by the supervisor


def test_no_candidates_when_the_plan_must_not_start(qwen):
    plan = plan_launch(qwen, MODEL, pc(12, 32, 8), 65536)
    assert not plan.can_start and candidates(plan, qwen, pc(12, 32, 8)) == []


def test_cpu_only_candidates_vary_the_micro_batch(qwen):
    hardware = pc(None, 64, 60)
    plan = plan_launch(qwen, MODEL, hardware, 32768)
    trial = candidates(plan, qwen, hardware)
    assert [candidate.label for candidate in trial] == ["plan", "ubatch_1024", "ubatch_256"]
    assert all(candidate.launch.n_gpu_layers == 0 for candidate in trial)


async def test_run_tune_keeps_the_fastest_and_survives_failures(qwen, owner_plan):
    trial = candidates(owner_plan, qwen, pc(12, 40))
    speeds = {"plan": 20.0, "more_experts_on_gpu": None, "fewer_experts_on_gpu": 18.0, "ubatch_512": 24.0}
    seen = []

    async def measure(candidate):
        seen.append(candidate.label)
        speed = speeds[candidate.label]
        if speed is None:
            return Measurement(ok=False, error="out_of_memory")
        return Measurement(ok=True, generation_tps=speed, prompt_tps=100.0, seconds=30.0)

    result = await run_tune(trial, measure)
    assert seen == [candidate.label for candidate in trial]
    assert result.best.label == "ubatch_512" and result.best_measurement.generation_tps == 24.0
    assert not result.stopped_early and len(result.results) == len(trial)


async def test_run_tune_records_a_crashing_measure_and_goes_on(qwen, owner_plan):
    trial = candidates(owner_plan, qwen, pc(12, 40))[:2]

    async def measure(candidate):
        if candidate.label == "plan":
            raise RuntimeError("llama-server died")
        return Measurement(ok=True, generation_tps=10.0)

    result = await run_tune(trial, measure)
    assert result.results[0][1].error == "measure_failed"
    assert result.best is trial[1]


async def test_run_tune_stops_when_the_time_budget_would_be_exceeded(qwen, owner_plan):
    trial = candidates(owner_plan, qwen, pc(12, 40))
    now = [0.0]

    async def measure(candidate):
        now[0] += 50.0
        return Measurement(ok=True, generation_tps=10.0)

    result = await run_tune(trial, measure, budget_seconds=120.0, clock=lambda: now[0])
    assert result.stopped_early and len(result.results) == 2
    assert result.results[0][1].seconds == 50.0


def test_choose_best_prefers_prompt_speed_among_near_ties(qwen, owner_plan):
    a, b, c = candidates(owner_plan, qwen, pc(12, 40))[:3]
    results = [(a, Measurement(True, 20.0, 300.0)), (b, Measurement(True, 20.4, 200.0)),
               (c, Measurement(True, 19.0, 900.0))]
    assert choose_best(results)[0] is a  # 20.0 is within 3% of 20.4 and reads prompts faster
    assert choose_best([(a, Measurement(False, error="timeout"))]) is None
    same = [(a, Measurement(True, 20.0, 300.0)), (b, Measurement(True, 20.0, 300.0))]
    assert choose_best(same)[0] is a
    # Measured on a real llama-server b13120: within 3% is noise, the plan stays.
    noise = [(a, Measurement(True, 103.45, 272.92)), (b, Measurement(True, 102.3, 269.59)),
             (c, Measurement(True, 101.95, 274.93))]
    assert choose_best(noise)[0] is a
    # Writing as fast and reading clearly faster wins; writing clearly faster always wins.
    assert choose_best([(a, Measurement(True, 20.0, 300.0)), (b, Measurement(True, 19.8, 340.0))])[0] is b
    assert choose_best([(a, Measurement(True, 20.0, 300.0)), (b, Measurement(True, 21.0, 100.0))])[0] is b


def _record(plan, **changes):
    values = {"model": "m1", "machine": "pc1", "engine": "b13120", "context": plan.context,
              "n_cpu_moe": plan.launch.n_cpu_moe + 2, "ubatch": 512, "gpu_layers": plan.estimate.gpu_layers,
              "generation_tps": 25.0, "prompt_tps": 400.0, "label": "fewer_experts_on_gpu",
              "tuned_at": "2026-12-09T20:00:00+00:00"}
    values.update(changes)
    return TuneRecord(**values)


def test_store_remembers_one_record_per_model_machine_engine_and_context(tmp_path, owner_plan):
    store = TuneStore(tmp_path / "local-engine" / "tune.json")
    assert store.load() == [] and store.get("m1", "pc1", "b13120", 65536) is None
    record = _record(owner_plan)
    store.put(record)
    store.put(_record(owner_plan, generation_tps=26.0))
    store.put(_record(owner_plan, context=262144))
    assert store.get("m1", "pc1", "b13120", 65536).generation_tps == 26.0
    assert store.get("m1", "pc1", "b13121", 65536) is None  # a new engine build tunes again
    data = json.loads(store.path.read_text())
    assert data["format"] == 1 and len(data["records"]) == 2
    assert set(data["records"][0]) == {"model", "machine", "engine", "context", "n_cpu_moe", "ubatch",
                                       "gpu_layers", "generation_tps", "prompt_tps", "label", "tuned_at"}
    assert store.forget("m1", "other-pc") == 0
    assert store.forget("m1") == 2 and store.load() == []


def test_store_ignores_broken_or_hostile_files(tmp_path, owner_plan):
    path = tmp_path / "tune.json"
    store = TuneStore(path)
    for content in ("{not json", json.dumps({"format": 99, "records": []}), json.dumps([1, 2]),
                    json.dumps({"format": 1, "records": [{"model": "m"}, {**_record(owner_plan).to_dict(),
                                                                          "ubatch": -1}]})):
        path.write_text(content)
        assert store.load() == []
    path.write_text(" " * (300 * 1024))
    assert store.load() == []


def test_record_from_result_and_fingerprints(qwen, owner_plan):
    trial = candidates(owner_plan, qwen, pc(12, 40))
    result = TuneResult(trial[1], Measurement(True, 22.0, 350.0), ((trial[1], Measurement(True, 22.0, 350.0)),))
    record = TuneRecord.from_result(result, model="m1", machine="pc1", engine="b13120",
                                    now=datetime(2026, 12, 9, 21, 0, tzinfo=UTC))
    assert record.n_cpu_moe == trial[1].n_cpu_moe and record.tuned_at == "2026-12-09T21:00:00+00:00"
    assert TuneRecord.from_dict(record.to_dict()) == record
    assert TuneRecord.from_result(TuneResult(None, None, ()), model="m", machine="p", engine="e") is None
    headers = qwen_like()
    assert model_fingerprint(headers, [1, 2]) == model_fingerprint(headers, [1, 2])
    assert model_fingerprint(headers, [1, 2]) != model_fingerprint(headers, [1, 3])
    assert model_fingerprint(headers, digests=["sha256:a"]) != model_fingerprint(headers, digests=["sha256:b"])


def test_apply_record_reuses_a_safe_configuration_only(qwen, owner_plan):
    hardware = pc(12, 40)
    tuned = apply_record(owner_plan, qwen, hardware, _record(owner_plan))
    assert tuned.launch.n_cpu_moe == owner_plan.launch.n_cpu_moe + 2
    assert tuned.warnings[-1].code == "tuned_config"
    assert apply_record(owner_plan, qwen, hardware, None) is owner_plan
    assert apply_record(owner_plan, qwen, hardware, _record(owner_plan, context=262144)) is owner_plan
    # Today the RAM is fuller: a record that moves experts to RAM no longer passes the check.
    busy = pc(12, 40, 12.0)
    plan_now = plan_launch(qwen, MODEL, busy, 65536)
    assert plan_now.can_start
    more_ram = _record(plan_now, n_cpu_moe=40)
    skipped = apply_record(plan_now, qwen, busy, more_ram)
    assert skipped.launch == plan_now.launch and skipped.warnings[-1].code == "tuned_config_skipped"
    assert plan_now.estimate.ram_available == 12 * GIB
