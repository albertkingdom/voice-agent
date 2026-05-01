# Local Model (vLLM-Omni) Findings

## Conclusion

A single ~24 GiB GPU cannot reliably run the vLLM-Omni 3-stage pipeline for Qwen2.5-Omni.

---

## What Was Tried

### Attempt 1 — Qwen/Qwen2.5-Omni-7B (AWQ)
**Failure:** Each stage loads ~16.74 GiB. Three stages on a 24 GiB GPU is impossible.

### Attempt 2 — Qwen/Qwen2.5-Omni-3B (AWQ)
**Failure:** AWQ weight keys (`qweight/scales/zeros`) are incompatible with vLLM-Omni's internal `qwen2_old.py` loader, causing `KeyError: 'layers.0.mlp.down_proj.weight'`.

### Attempt 3 — Qwen/Qwen2.5-Omni-3B (non-quantized, BF16/FP16)
**Failure:** GPU memory too tight to pass vLLM's dual-check initialization for all 3 stages simultaneously.

---

## Root Cause

vLLM-Omni's 3-stage pipeline (thinker / talker / code2wav) runs as three separate OS processes. Each process initializes independently and is unaware of how much VRAM the others occupy.

Each process's memory peak is far larger than the model itself due to profiling spikes:

| Stage | Role | Model size | Actual peak |
|-------|------|-----------|-------------|
| 0 | thinker | 8.84 GiB | ~9.32 GiB |
| 1 | talker | 8.84 GiB | ~19.3 GiB (encoder profiling spike) |
| 2 | code2wav | 8.84 GiB | ~11.55 GiB |

vLLM's `gpu_memory_utilization` parameter has two conflicting checks per stage:

1. **Startup check** (before model load): `free_GPU ≥ gpu_util × total` → util must be *small enough*
2. **KV cache check** (after profiling): `gpu_util × total − process_peak ≥ 0` → util must be *large enough*

By the time Stage 2 starts, Stage 0 + Stage 1 have already claimed memory, leaving only **11.62 GiB** free. Stage 2's peak is ~11.55 GiB, so the valid `gpu_memory_utilization` window is only **[0.4814, 0.4844]** — a ~30 MiB margin that is too fragile to rely on due to CUDA allocator fragmentation across processes.

Additionally, reducing `gpu_memory_utilization` of earlier stages to free more space for Stage 2 has poor efficiency: lowering Stage 0 from 0.45 → 0.43 (which should free ~480 MiB of KV cache) only made ~80 MiB more visible to Stage 2 at startup, likely due to PyTorch caching allocator behavior across CUDA contexts.

---

## Alternatives

| Option | Notes |
|--------|-------|
| **Hosted API** | DashScope (Qwen-Omni API), OpenAI Realtime API, etc. No GPU required. |
| **Multi-GPU** | Stage config supports per-stage `devices:` assignment. Stage 1 especially needs its own GPU due to the 19.3 GiB spike. |
| **Larger GPU** | 40 GiB+ recommended (e.g. A100, H100, RTX 6000 Ada). |
