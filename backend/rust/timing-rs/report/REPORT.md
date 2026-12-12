## `timing-rs` in Rust

![timing-rs report card](card.svg)

| | |
| --- | --- |
| Unit | `app/timing.py` (Python) |
| Comparison | exact |
| Recorded cases matched | 249 / 249 |
| Speedup, call included | 16x (geometric mean) |
| Fallback to the original | 0.0% (0 of 249 recorded cases) |
| Switched on | on |
| End state | bindings: the bindings stay as public API: version and document them |

| Function | Cases | Original per call | Rust per call | Speedup |
| --- | ---: | ---: | ---: | ---: |
| `subtitle_pages` | 249 | 43.2 µs | 2.7 µs | 16x |

### Kept in Python

| Export | Where | Reason |
| --- | --- | --- |
| `plain_with_offsets` | `app/timing.py:17` | kept on request |
| `normalized` | `app/timing.py:31` | kept on request |
| `display_cues` | `app/timing.py:74` | kept on request |
| `map_tokens` | `app/timing.py:96` | kept on request |
| `timing_quality` | `app/timing.py:131` | kept on request |
| `split_aligned` | `app/timing.py:173` | kept on request |
| `translation_parts` | `app/timing.py:225` | kept on request |
| `deduplicate_overlap` | `app/timing.py:252` | kept on request |
| `renderable_timing` | `app/timing.py:267` | kept on request |
| `trim_duplicate_prefix` | `app/timing.py:283` | kept on request |

Measured with `rust-anything report` on AMD EPYC 9V74 80-Core Processor, 9 cores, Linux: `diff` replays every recorded case, `bench` times them on both sides as callers call them. Reproduce: `rust-anything diff` and `rust-anything bench` in the crate folder.
