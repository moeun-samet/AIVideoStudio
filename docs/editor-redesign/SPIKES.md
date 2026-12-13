# Spike results

Measurements taken while building the editor. Each one names the plan item it checks.

## P1-5b: EDL reload and narration swap (plan 5.2, 5.4, risk R5)

Our libmpv build (mpv 0.42.0, FFmpeg n9.1, LGPL), Apple M-series, `vo=null`, `ao=null`. The source is a 20 s 3456x2164 clip, played from the 720p proxy that `media_indexer.proxy_argv` makes. The scripts live outside the repo; the steps below repeat them.

| Check | Result |
|-------|--------|
| Exact seek (`absolute+exact`), 6 targets | 36-76 ms to `playback-restart` |
| EDL reload at the playhead while playing (`loadfile edl://... start=<pos>`) | 48-115 ms to the first frame, 5 runs |
| `audio-reload <narration aid>` with `lavfi-complex` set | The command succeeds, but mpv adds the reloaded file as a **new, unselected** track (aid 3, 4, 5...). The graph keeps reading the old `[aid2]`. **The narration is not swapped.** |
| `audio-add <file>`, then set `lavfi-complex` to read the new aid | The new track is used. Clock behaviour was unclear with `ao=null`: in one of three swaps, `audio-pts` drifted 11 s from `time-pos`. Not safe to rely on yet. |
| Fallback: `loadfile` at the playhead | 87 ms, tracks and graph rebuilt cleanly |

**Decision for 5.4:** swapping the narration through `audio-reload` does not work with `lavfi-complex`. Until the narration preview is built (Phase 3), plan on the fallback: rewrite the narration file, then `loadfile` at the playhead (about 50-115 ms, the same path as an EDL reload). Re-pointing the graph with `audio-add` + `lavfi-complex` is the candidate to measure again with a real audio output, since `ao=null` gives no audible glitch figure. The 100 ms glitch budget still needs that measurement.

## B1: scrubbing on the proxy (plan 8.4)

Same setup. A timer asks `PlayerController.seek(..., exact=False)` 62 times a second for 10 s, as a fast drag would. The controller keeps one keyframe seek in flight and sends the latest waiting target when mpv reports `playback-restart`.

| Variant | Seeks landed per second |
|---------|-------------------------|
| Waiting target sent at the next 33 ms tick (first version) | about 26 (raw loop, below the 30 target) |
| Waiting target sent on `playback-restart` (merged version) | **45** |

Median keyframe seek is 25 ms (p95 33 ms). `vo=null` leaves out the GL upload and draw, so the on-screen figure, and the Windows mid-range laptop B1 names, are still to be measured (P5-4).
