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

## Q11: Edge word boundaries for karaoke timing (P4-5)

edge-tts 7.4.2, `Communicate(text, voice, boundary="WordBoundary")`, December 2026. A generic sample sentence, not user text: "សួស្តីអ្នកទាំងអស់គ្នា ថ្ងៃនេះយើងរៀនពីរបៀបធ្វើវីដេអូ។" (one space, between the two phrases). English control: "Hello everyone, today we learn how to make a video."

| Voice | Text | Boundary events | Audio |
|-------|------|-----------------|-------|
| en-US-EmmaMultilingualNeural | English | 10, one per word (offset and duration in 100 ns ticks) | 18.3 kB |
| km-KH-PisethNeural | plain Khmer | **2**, one per space-separated phrase: 0.14 s + 1.21 s, 1.44 s + 2.04 s | 26.4 kB |
| km-KH-PisethNeural | words joined with U+200B (zero-width space) | **10**, one per word, monotonic, no overlaps | 28.2 kB (+7 %) |
| km-KH-SreymomNeural | plain Khmer | 2, same phrases (0.10 s + 1.28 s, 1.41 s + 2.10 s) | 26.8 kB |
| km-KH-SreymomNeural | U+200B / plain, WordBoundary | the service closed the connection before audio in 2 of 3 requests (SentenceBoundary requests succeeded) | |

Findings:

- Edge only reports a boundary where the text has a break character. Khmer is written without spaces between words, so plain Khmer gives **phrase** timing, not word timing.
- Inserting U+200B between words makes Edge time each word. But it also changes the reading: the sample got 7 % longer, with small pauses at the joins. Doing this needs a Khmer word segmenter (none is a dependency today: no `khmer-nltk`, no ICU), and it changes what the voice sounds like.
- Asking for word boundaries made the Sreymom voice drop connections more often in this sample. Any use needs the retry path that `vocpm_service` already has for Edge.

**Decision:**
- Word-level karaoke stays out of v2 (plan 7.8).
- Today's karaoke highlights one piece at a time and splits the cue's time across pieces by character count (`subtitle_cues.Cue.word_spans`).
- Plain-text Edge boundaries line up with space-separated pieces. So a cheap later step is to store those offsets on the take and use them in place of the character-count split. The voice is unchanged, and no segmenter is needed.
- True word-level karaoke would need three things, measured on real scripts first:
  1. A segmenter.
  2. A listening test of U+200B against plain text for both voices.
  3. Per-word offsets stored on the take.
