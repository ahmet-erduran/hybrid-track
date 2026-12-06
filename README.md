# hybrid-track — compute-budgeted single-object tracking for microcontrollers

> **Status: work in progress — still in the testing phase.** So far the tracker has only been evaluated offline on
> recorded benchmark video (OTB2015); it has not yet been tried in a real-world setting with a live camera.
> On-board timing for the 64×64 build is also still being measured.

A class-agnostic single-object tracker designed for microcontroller budgets (STM32 Cortex-M), with a
Python research prototype, a dependency-free C port, and on-board / hardware-in-the-loop validation.
The target is marked once in the first frame; the tracker works on a fixed 64×64 normalized window
and only spends extra computation when it is actually needed.

**Headline result (held-out, pre-registered test set, 49 OTB2015 sequences, ~39k frames, run once):**

| Tracker | AUC | Success | P@20 | mean kOps/frame | worst frame (kOps) |
|---|---|---|---|---|---|
| **core** (this repo) | **0.422** | 0.460 | 0.583 | **973** | **3,639** |
| MOSSE + grid re-search | 0.417 | 0.455 | 0.571 | 1,933 | 16,531 |
| OpenCV MOSSE | 0.29 | 0.30 | 0.39 | – | – |
| OpenCV KCF | 0.31 | 0.31 | 0.40 | – | – |
| OpenCV CSRT | 0.54 | 0.64 | 0.80 | – | – |

- `core − OpenCV MOSSE` = **+0.131 ± 0.037** AUC, `core − OpenCV KCF` = **+0.113 ± 0.034**
  (paired per-sequence differences ± standard error; core is better on ~33 of 49 sequences).
- Same accuracy as MOSSE with grid re-detection (+0.005 ± 0.010) at **~2× fewer operations on average**
  and **4.5× cheaper worst-case frames**.
- CSRT remains more accurate (−0.119 ± 0.028) but is far too heavy for a microcontroller.
- The C port reproduces the Python reference exactly (same AUC on all 49 sequences, double and float builds).

Operation counts come from an explicit cost model, not from wall-clock time; they are meant for
comparing designs. Real timing is measured with the C port (see below).

## How it works

| Tier | What it does | When |
|---|---|---|
| 0 | SAD search of the template's central block within ±2 px | Small frame-to-frame change; at most 10 frames in a row |
| 1 | MOSSE correlation filter on a normalized 64×64 grayscale window | When tier 0 is not confident |
| 2 | Budgeted spiral re-search around the prediction (max. 4 windows per frame) | When the correlation peak quality is low / target lost |

The final `core` configuration was reached by ablation: every component was kept or removed based on
**paired AUC differences ± standard error** over 40 development sequences (rule: < ~2 SE = noise).
Kalman filtering and per-frame scale estimation were removed because they did not help; the cheap
tier 0 and budgeted re-search were kept because they cut cost without hurting accuracy.

## Evaluation protocol

OTB2015 was split into three disjoint sets to avoid tuning on the test data:

1. **Tuning set** (12 hard sequences) — initial design.
2. **Validation set** (28 sequences) — never used for tuning. Several design choices that looked good on
   the tuning set (e.g. an "anchor" re-detection mode) **did not hold** here and were dropped.
3. **Test set** (49 remaining sequences) — hypotheses written down before running, evaluated once,
   no parameter changed afterwards.

Negative results are reported too: image-based ego-motion estimation, gradient features, and an
anchor-filter lost-state mode either hurt or were within noise. Full lab notes (in Turkish), including
every intermediate table: [`docs/NOTES_tr.md`](docs/NOTES_tr.md).

## C port (`c/`)

- No dynamic memory, no external dependencies (own 64-point radix-2 FFT), 8-bit grayscale input.
- One source, two builds: `HT_DOUBLE` (bit-for-bit parity with Python) and `float` (for the MCU).
- Frame-by-frame parity test: within 10⁻⁶ px of Python and the same tier on every frame.
- Optimizations (real-input FFT, cached filter, separable sampling) gave **1.9× speed-up** and
  **−26% RAM** without changing a single result.

| Metric (float build, desktop i7, single core) | Value |
|---|---|
| Mean time per frame | ~211 µs |
| Tier 0 / 1 / 2 | 52 / 247 / 697 µs |
| Total RAM (state + tables, excluding the camera frame) | **~107 KB** |

```c
static ht_tracker trk;                                   /* ~92 KB, static */
ht_frame f = { pixels, HT_FMT_U8, width, height, stride };
ht_init(&trk, &f, box);                                  /* mark the target once */
ht_box b = ht_update(&trk, &f, &info);                   /* every frame */
```

### On-board validation
- `c/port/`: camera-less benchmark for STM32 — test frames and PC-computed expected results are
  embedded in flash; the board times each frame with the DWT cycle counter and checks the result.
  Host build: 0.000 px position error, 0 tier mismatches.
- `hil_host.py`: hardware-in-the-loop test on an **STM32F401 (Black Pill)** — frames from a webcam or
  video are streamed over USB as 160×120 grayscale; the board runs a 32×32-window build (~47 KB RAM)
  and returns the box and cycle count, which are compared against a PC copy of the same C code.
  Without a board: `python hil_host.py --loopback`.

On-board timing for the 64×64 build has not been published yet; it is the next measurement.

## Repository layout

| Path | Content |
|---|---|
| `hybrid_track/blocks.py` | MOSSE, fovea (normalized window), log-polar alignment, Kalman |
| `hybrid_track/trackers.py` | Tiered tracker and all compared configurations (`make("core")`) |
| `hybrid_track/ops.py` | Operation counter (cost model) |
| `hybrid_track/synth.py` | Synthetic sequences with known ground truth |
| `hybrid_track/real.py` | OTB loader |
| `hybrid_track/ctrack.py` | Python binding for the C library |
| `run_benchmark.py` / `run_real.py` / `run_reference.py` | Synthetic benchmark / OTB benchmark / OpenCV reference trackers |
| `c/` | C library, benchmark, MSVC build script, STM32 port |
| `results_*.csv` | Raw results behind every table |
| `tests/` | Unit tests and C/Python parity tests |

## Running

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -v
python run_benchmark.py                                   # synthetic sequences
python run_real.py --data data/otb_test --configs core,mosse --out results_test.csv
```

Data: OTB2015 sequences from the Hugging Face mirror `xche32/OTB2015`, placed under `data/otb*/`
(not included in this repository). The OpenCV reference (`run_reference.py`) runs in a separate
environment with `opencv-contrib-python`. The C library is built with `c\build.bat` (MSVC).

## Known limitations

- Operation counts are a model, not a measurement; MCU timing must be measured on the board.
- The base appearance model (raw grayscale MOSSE) is the main bottleneck; most failures are
  position drift while the target is still visible.
- Tier 2 has no learned verifier; long occlusions remain weak.
- Benchmark variance is high: small parameter changes move individual sequences chaotically, so
  only paired, multi-sequence comparisons are used for decisions.

## Author

Ahmet Can Erduran — Computer Engineering, Kırıkkale University · aahmeterduran@gmail.com
