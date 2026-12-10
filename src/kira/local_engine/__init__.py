"""Kira Local: llama-server (llama.cpp) downloaded, started and supervised by Kira.

The pieces are independent modules; the service wires them in ``backends/kira_local.py``:

* ``builds``: the pinned llama.cpp build and its per-platform archives (URL, size, SHA-256);
* ``hardware``: GPU probing and the automatic choice of the archive variant;
* ``machine``: the hardware profile Kira Tune plans with (VRAM total and free, RAM total and
  available, physical cores, SSD or HDD), probed without slow tools;
* ``install``: download into the Kira profile (disk check, throttled writes, checksum before
  extraction, cancellation), safe extraction, an atomic swap of the engine folder, and the
  SHA-256 of every installed file, checked again before the engine is first started;
* ``supervisor``: one llama-server process on 127.0.0.1 with a fresh key, bound to the
  service's lifetime, with health wait, bounded log, graceful stop and idle bookkeeping;
* ``gguf``: a reader of GGUF headers that never reads the tensor data;
* ``ollama_models``: the models Ollama keeps on disk, reused through hard links;
* ``plan``: Kira Tune's load plan, the GPU/RAM split of a model computed from its header,
  with the protection that refuses launches that would make the computer swap;
* ``tune``: Kira Tune's trial of nearby configurations, the choice of the fastest and its
  memory in the Kira profile for each model and computer;
* ``launch``: the llama-server options for a model, from the plan and the remembered trial
  (``launch_for``), and the «do not start» error;
* ``trial``: one measured start of a configuration for Kira Tune (fixed prompt, ``timings``).
"""

from kira.domain.contracts import KiraError


class LocalEngineError(KiraError):
    """A Kira Local failure with a stable code and a message meant for the user."""
