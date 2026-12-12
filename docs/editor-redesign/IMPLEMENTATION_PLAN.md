# AI Video Studio: Editor Rebuild Implementation Plan (PySide6 + libmpv)

Status: plan for review. No application code changes. As of 2026-12-12, based on `main` at `8d157a3`.

The Studio screen becomes a non-linear editor with the flow **Generate -> Edit on timeline -> Export**. It is built on PySide6 (Qt) with libmpv for playback. The plan has seven phases (0-6). Phases 0-5 reach MVP parity in an estimated **17-20 developer-weeks** for one full-time developer. Phase 0 is pure refactoring plus a new data model. The current CustomTkinter app stays the shipping UI until Phase 5 ends.

Inputs used:

- The codebase at the commit above (every claim in section 1 has a file:line reference).
- The redesign plan doc "AI Video Studio: Advanced Editor Redesign Plan" (Claude Doc `P6pH4CyNGiqwAyJvNU4gZP`): audit A1-A11, Project v2 sketch, feature specs 6.1-6.5, roadmap, wireframe.
- **Not available:** the Claude Design canvas `R7g3MbX8Z1nxfMn65pVr4m`. Its files returned HTTP 403, it is not in the account's artifact list, and no exported screenshots or HTML reached this session. Section 4 is therefore built from the redesign doc's wireframe, with design tokens marked as placeholders. Section 4.4 lists what must be checked against the canvas.

---

## 1. Current-state findings (verified in code)

### 1.1 Pipeline and timing

| # | Finding | Evidence |
|---|---------|----------|
| F1 | The whole voice + mix + subtitle + export pipeline is one 490-line method on the UI class. It reads widget state directly (`combo_tone`, `seg_voice_mode`, `combo_sub_color`, `slider_bg_vol`, ...). Nothing in it can be called without the Tk widgets. | `src/ui/components/studio_tab.py:3792-4281` |
| F2 | Per-segment WAVs are deleted right after they are mixed. The narration master and the ASS file are deleted after the merge. Nothing can be re-edited after export. Confirms A3. | `studio_tab.py:4084-4087`, `4250-4256` |
| F3 | **All v1 timecodes are whole seconds.** `format_sec_timecode` rounds to `MM:SS` integer seconds. This covers the Gemini output after `polish_script_data`, the manual auto-fit, and the "synced" subtitle times written after mixing. So burned-in subtitles can be up to 0.5 s off the audio they belong to. *Not in the redesign summary.* | `src/utils/script_utils.py:21-24`, `199-207`; `studio_tab.py:4080-4081`, `2088-2105` |
| F4 | Push-after-previous: each segment starts at `max(desired, prev_end + 40 ms)`. | `studio_tab.py:3997`, `4024-4028` |
| F5 | **Correction to the summary.** atempo fitting (cap 1.35x) applies only when overflow is at least 3% and the room is over 1 s. The slot budget comes from the segment's *original* start/end, not from the pushed start. So every push shortens the real room without lowering the budget, and drift builds up down the script. | `studio_tab.py:4031-4040` |
| F6 | Narration that runs past the video end is cut off silently. The master buffer is exactly the video duration and writes are clipped to it. | `studio_tab.py:3888-3890`, `4076-4077` |
| F7 | The mixer *assigns* samples (`=`) rather than summing them. It is mono 24 kHz int32. Resampling uses `np.interp`, which is linear and has no anti-aliasing (VoxCPM output is resampled this way). Each segment is peak-normalised to 28000 on its own. | `studio_tab.py:3888-3891`, `4010-4021`, `4077` |
| F8 | Voice, speed and pitch are global for the run: `eff_speed = speech_speed x tone.rate_mult`. There is no per-segment voice or speed. | `studio_tab.py:3833-3834` |
| F9 | Standard voices run on 6 threads, but `_EDGE_WS_SEM = Semaphore(3)` caps live Edge sockets at 3. Real parallelism is 3. | `studio_tab.py:3930`; `src/services/vocpm_service.py:156`, `639` |
| F10 | `-shortest` on the final mux is safe only because the master is padded to the video length. The single-text fallback path (no segments) has no such padding, so the video can be truncated to the narration length. | `src/services/video_processor.py:502`; `studio_tab.py:4099-4110` |
| F11 | If the HW encoder fails, the CPU retry is built with `use_sidechain=False`. A CPU-fallback export silently loses ducking. | `video_processor.py:535-541` |
| F12 | Stream copy already happens when there is no burn-in and aspect/quality are "original". The new compiler must keep this. | `video_processor.py:467-477`, `519-522` |

### 1.2 Projects, cache and TTS

| # | Finding | Evidence |
|---|---------|----------|
| F13 | `projects.json` is one list written in place (no temp+rename). Matching to an existing record uses `video_path` + duration within 2 s, because the Studio never passes `proj_id`. IDs have one-second resolution (`proj_YYYYmmdd_HHMMSS`). | `src/core/project_manager.py:38-44`, `99-119`; call sites `studio_tab.py:3704`, `4266` |
| F14 | `speed` is never passed to `save_project`, so every stored project has `speed: 1.0`. `voice` holds the Khmer display label (for example `ពិសិដ្ឋ (Piseth - ប្រុស)` or `សំឡេង Clone: name`), not an id. Projects are saved only after script generation or after a successful export. | `studio_tab.py:3704-3714`, `4266-4278`; `project_manager.py:62` |
| F15 | **Refinement of A9.** The cache prunes when it holds more than 180 files and keeps the newest 150 by mtime. Hits are copied with `shutil.copy2`, which keeps the old mtime. So a hit does not refresh an entry, and pruning is first-in-first-out by creation time, not least-recently-used. Often-reused audio is evicted first. | `vocpm_service.py:384-399`, `442`, `464` |
| F16 | The clone cache key includes the reference file's basename + mtime + size. Touching or copying the voice file invalidates every cached take. | `vocpm_service.py:372-378` |
| F17 | `control_instruction` (style) is passed into `_synthesize_local` but never added to the daemon payload. The worker supports `--control` only in CLI mode. The `mode` (local/cloud/auto) setting is stored but never read, and `_synthesize_cloud` is unreachable. | `vocpm_service.py:309`, `735-741`, `780`; `VoxCPM/voxcpm_worker.py:86` |
| F18 | The VoxCPM daemon is not shut down when the app closes. It is only stopped by the engine installer. | `src/ui/main_window.py:155-163`; `src/services/voxcpm_engine_installer.py:312-313` |

### 1.3 Subtitles

| # | Finding | Evidence |
|---|---------|----------|
| F19 | ASS is generated only at export time, into a temp folder. Confirms A6. | `studio_tab.py:4167-4186` |
| F20 | No `WrapStyle` is set, so libass smart-wraps at spaces. Khmer runs without spaces do not wrap; only the chunker keeps lines short. `MarginV` is a fixed pixel value at every resolution. | `video_processor.py:89-99`, `74-80` |
| F21 | Only `KantumruyPro-Regular.ttf` is bundled. The karaoke highlight uses `\b1`, so libass draws a synthetic bold. | `video_processor.py:227`; `assets/fonts/` |
| F22 | SRT and ASS use different chunkers (SRT 18/14 chars, ASS 38/34 chars). The `.srt` cues do not match the burned-in cues. | `video_processor.py:117-177` vs `259-295` |
| F23 | With karaoke off, the whole chunk is drawn in the highlight colour, not white. | `video_processor.py:200-207` |
| F24 | The timecode parser exists in three copies. | `studio_tab.py:3866`, `video_processor.py:15`, `script_utils.py:7` |

### 1.4 Preview, input and media probing

| # | Finding | Evidence |
|---|---------|----------|
| F25 | Preview decodes full-resolution frames with OpenCV, resizes them, and hands them to a Tk image. Audio is a temp WAV trimmed by ffmpeg and played by `afplay` or `winsound`. The two are kept together only by the wall clock. Confirms A7. | `studio_tab.py:2512-2700`; `src/ui/ui_utils.py:275-340` |
| F26 | `probe_video` parses `ffmpeg -i` stderr, because imageio-ffmpeg ships no `ffprobe`. It returns duration, resolution and has_audio only: no fps, rotation, codec or VFR flag. The resolution regex needs 3-4 digit dimensions. | `src/utils/ffmpeg_utils.py:125-186` |
| F27 | Studio shortcuts today: Space, Ctrl+Enter, Ctrl+P, Alt+Up/Down. Main window: Ctrl+1..5, Ctrl+N. Focus in Entry/Text suppresses Space. | `studio_tab.py:134-183`; `main_window.py:79-96` |
| F28 | `khmer_ime.py` is a Windows-only Win32 WndProc hook for Tk Entry/Text. Qt handles IME natively, so it does not carry over. Khmer typing must be re-verified in Qt (task P1-9). | `src/ui/khmer_ime.py:95-150` |
| F29 | Worker threads post UI updates with `self.after(0, ...)`. `log_viewer.append_log` re-posts itself to the main thread correctly. | `studio_tab.py:3944`; `src/ui/components/log_viewer.py:116-123` |

### 1.5 Tests and packaging

| # | Finding | Evidence |
|---|---------|----------|
| F30 | Only two test files exist: `tests/test_paths.py` and `tests/test_voxcpm_engine.py`. CI runs pytest plus `--smoke-test` on `windows-latest` and `macos-15`. | `.github/workflows/ci.yml` |
| F31 | Packaging is already friendly to an extra native library. The spec moves the ffmpeg binary into `binaries` for signing. `sign_and_notarize.sh` signs every Mach-O inside-out. Entitlements include `disable-library-validation`. Inno Setup copies `dist\AIVideoStudio\*` recursively. The DMG targets `LSMinimumSystemVersion 12.0`. | `packaging/AIVideoStudio.spec:71-79`, `185-192`; `packaging/macos/sign_and_notarize.sh:75-87`; `packaging/windows/AIVideoStudio.iss:61` |
| F32 | There is no LICENSE file in the repo. This matters for choosing a libmpv build (risk R3). | repo root |

The rest of the redesign doc's audit (A1, A4, A8, A10, A11) is accurate as written.

---

## 2. Target architecture

### 2.1 Package layout

```
src/
  core/
    timecode.py          # one parser/formatter; int microseconds <-> "MM:SS(.mmm)" (replaces F24)
    timeline.py          # dataclasses Project, Media, Segment, Take, Track, *Clip, Marker; time mapping; pure edit ops
    commands.py          # Command protocol, PatchCommand, CompositeCommand, UndoStack (coalescing, clean index)
    project_store.py     # per-project folder, atomic save, autosave journal, recovery, lock, library index
    migrate_v1.py        # projects.json v1 -> project.json v2 (+ audio recovery from tts_cache)
    project_manager.py   # kept; becomes a thin adapter over the library index for the CTk Library tab
  services/
    media_indexer.py     # probe (extended ffmpeg -i parse), 720p proxy, thumbnail sprite, waveform peaks
    tts_engine.py        # TakeSpec -> tts_hash; wraps VoCPMTTSService; writes project audio/<hash>.wav
    tts_jobs.py          # job queue: Edge lane (3 workers), VoxCPM lane (1), priority, cancel, retry, dedupe
    narration_mixer.py   # numpy mixer moved out of the UI; explicit layout in, master WAV out; incremental regions
    timing.py            # timing policies (fit / push / overlap), overflow detection; v1-compat layout
    subtitle_renderer.py # one cue builder (Khmer-safe chunking) -> ASS writer + SRT writer
    timeline_compiler.py # Project snapshot -> ffmpeg argv (trim/setpts/concat, aspect, ASS, mastering, ducking)
    export_jobs.py       # export queue, progress, cancel, HW -> CPU fallback (keeps ducking, fixes F11)
    video_processor.py   # kept: merge_narration (used by CTk until Phase 5), encoder detection, progress runner
    vocpm_service.py, gemini_service.py, groq_service.py   # kept; small fixes only (F15, F18)
  ui/                    # CustomTkinter app, unchanged except Phase 0 wiring to services
  ui_qt/
    app.py               # QApplication bootstrap, fonts, theme, locale fix for libmpv, single-instance per project
    bridge.py            # service callbacks -> Qt signals; JobRunner on QThreadPool; assert_gui_thread()
    theme/tokens.py, theme/qss.py, theme/icons.py
    player/mpv_widget.py, player/controller.py, player/fallback_player.py, player/preview_graph.py
    timeline/view.py, timeline/scene.py, timeline/items.py, timeline/ruler.py, timeline/snapping.py, timeline/headers.py
    panels/left_panel.py, panels/media.py, panels/script.py, panels/ai.py, panels/voice.py, panels/subtitle.py, panels/export.py
    inspector/segment.py, inspector/video_clip.py, inspector/subtitle.py, inspector/project.py
    editor_window.py, topbar.py, shortcuts.py, dialogs/(export, recovery, relink, new_project, shortcuts_overlay).py
```

Rules:

- `core/` and `services/` never import Tk or Qt. Both UIs use them, and pytest tests them without a display.
- Services take plain dataclasses (settings, project snapshots) and report through callbacks plus a `CancelToken`. They never read widgets or `config_manager` deep inside a job; the caller resolves config into the settings object.
- `ui_qt` widgets never mutate the model directly. They build commands and push them to the `UndoStack`.

### 2.2 Threading model

```mermaid
flowchart LR
  subgraph GUI["GUI thread (Qt event loop)"]
    W[Widgets / QGraphicsItems] -->|commands| U[UndoStack]
    U --> M[(Project model<br/>single writer)]
    M -->|changed signals| W
  end
  subgraph Pool["QThreadPool (cpu-1)"]
    J1[probe / peaks / thumbs]
    J2[ASS render]
    J3[mix region]
  end
  subgraph TTS["tts_jobs threads"]
    E[Edge lane x3]
    V[VoxCPM lane x1] --> D[[VoxCPM daemon process]]
  end
  subgraph Proc["subprocesses"]
    F[[ffmpeg: proxy / export]]
  end
  MPV[[libmpv threads]]
  M -- immutable snapshot --> Pool
  M -- TakeSpec --> TTS
  Pool -- result signal --> GUI
  TTS -- event -> bridge signal --> GUI
  F -- progress via runner thread --> GUI
  MPV -- property/update callbacks -> queued invoke --> GUI
```

- **One writer.** Only the GUI thread mutates the model. Every mutator calls `assert_gui_thread()` in debug builds, and a pytest-qt test checks it.
- **Snapshots out, results in.** Jobs receive a frozen snapshot (`Project.snapshot()`, a deep copy of the relevant parts) and return a result object. The GUI thread applies results as non-undoable "system updates" (take ready, peaks ready, proxy ready).
- **Bridge.** `ui_qt/bridge.py` wraps service callbacks in a `QObject` that emits signals. Cross-thread signals are queued by default, so no widget is ever touched off the GUI thread.
- **TTS lanes.** The Edge lane is a 3-worker executor, matching the existing socket semaphore (F9). The VoxCPM lane has one worker, because the daemon serialises requests behind a lock (`vocpm_service.py:118`). Jobs are de-duplicated by `tts_hash`, so two segments with the same spec share one job.
- **Cancel.** Queued jobs are dropped at once. A running Edge job is allowed to finish, and its result still lands in the take store, since it is valid audio for its hash. A running VoxCPM job cannot be interrupted under the current daemon protocol. Its result is kept the same way, and only "Stop engine" kills the daemon.
- **FFmpeg.** Long jobs (proxy, export) use the existing `_run_ffmpeg_with_progress` pattern: `Popen`, a stderr drain thread, `-progress pipe:1`, cancel by kill (`video_processor.py:327-395`). It moves to `services/ffmpeg_runner.py` with a process-tree kill on Windows. Short jobs (thumbnail sprite, peaks) run in the pool.
- **Shutdown.** On `aboutToQuit`: cancel queues, kill ffmpeg children, `mpv.terminate()`, `shutdown_clone_daemon()` (fixes F18), then a final autosave flush.

### 2.3 VoxCPM daemon

The daemon class stays as it is. Changes:

1. Prewarm when a project whose segments use a clone voice is opened in the editor, not only when the voice mode toggles.
2. Add `control` to the daemon payload behind a flag (F17). It is off by default to keep v1 behaviour; this is open question Q12.
3. Shut the daemon down on app exit.
4. Show daemon state (`not installed` / `loading` / `ready` / `busy n`) in the Voice panel.

---

## 3. Data model: `project.json` v2

### 3.1 Units and conventions

- **Time: integer microseconds** in the model and in JSON. Field names end in `_us`. Integers make split/trim equality and snapping exact. The 1 us resolution is far finer than a 60 fps frame (16 667 us). The UI shows `MM:SS.cc`; `timecode.py` is the only converter.
- **Video edit points snap to frames.** For media with `fps = num/den`, a cut is stored as `round(n * 1e6 * den / num)` for a whole frame index `n`. VFR sources snap to the proxy's CFR grid. The compiler adds a quarter-frame bias so `trim` lands on the intended frame (test T-C4).
- **Audio and subtitle positions** are not frame-snapped. They use 1 ms snapping in the UI.
- **Rates.** fps is stored as a rational `[num, den]`. The narration master is 48 kHz mono float32 in memory and s16 WAV on disk.
- **IDs.** Short, prefixed and unique within a project: `m_`, `s_`, `c_`, `v_`, `t_`, `mk_`. The project id is `proj_` + ULID. v1 ids are kept as they are.
- **Paths.** Media paths are absolute, with `rel_path` stored when the file is inside the project folder. Files inside the project are relative.

### 3.2 Schema

```jsonc
{
  "schema_version": 2,
  "id": "proj_01JF8...",                 // str
  "title": "str",
  "category": "General",                 // str, as today
  "created_at": "2026-12-12T10:00:00+07:00", "updated_at": "...",   // ISO-8601 str
  "app_version": "1.1.0",                // str, writer version
  "generation": {                        // inputs of the last script generation
    "goal": "str", "tone": "str", "provider": "gemini|groq", "model": "str",
    "summary": "str", "title_suggestion": "str"
  },
  "settings": {
    "canvas": {"aspect": "original|16:9|9:16", "w": 1920, "h": 1080},   // int px, output canvas
    "default_voice": {"engine": "edge|voxcpm", "voice_id": "piseth|sreymom|<voice_profile_id>", "label": "str"},
    "default_speed": 1.17,               // float, speech_speed x tone.rate_mult
    "default_pitch": "+0Hz",             // str, Edge prosody
    "timing_policy": "fit|push|overlap", // default for segments
    "max_tempo": 1.35, "min_tempo": 0.85,// float
    "sample_rate": 48000                 // int Hz, narration master
  },
  "media": [{
    "id": "m_1", "path": "/abs/video.mp4", "rel_path": null,
    "fingerprint": {"size": 351000000, "mtime_ns": 0, "head_tail_sha256": "hex"},  // relink + cache validity
    "duration_us": 261000000,
    "video": {"w": 3456, "h": 2164, "fps": [60, 1], "vfr": false, "rotation": 0, "codec": "h264"},
    "audio": {"present": true, "sample_rate": 48000, "channels": 2},
    "derived": {                          // all under cache/, safe to delete and rebuild
      "proxy": "cache/m_1_proxy720.mp4", "thumbs": "cache/m_1_thumbs.jpg",
      "thumbs_interval_us": 1000000, "thumb_size": [160, 90],
      "peaks": "cache/m_1_peaks.npy", "peaks_per_sec": 200
    },
    "status": "ok|missing|indexing|error"
  }],
  "segments": [{                          // content: what is said
    "id": "s_1",
    "text": "str (NFC)",
    "voice": null,                        // null = settings.default_voice, else VoiceRef
    "speed": null, "pitch": null,         // null = project default
    "timing_policy": null,                // null = project default
    "anchor": {"media": "m_1", "src_us": 0},   // where in the SOURCE this line belongs (from Gemini timecodes)
    "last_error": null                    // str | null; status itself is derived (3.4)
  }],
  "takes": {                              // audio store index, key = tts_hash
    "9f2c...": {"file": "audio/9f2c....wav", "duration_us": 5230000, "engine": "edge",
                "voice_id": "piseth", "created_at": "...", "peak_dbfs": -1.2, "authentic": true}
  },
  "timeline": {
    "tracks": [
      {"id": "video", "kind": "video", "locked": false, "hidden": false,
       "clips": [{"id": "c_1", "media": "m_1", "src_in_us": 0, "src_out_us": 62300000, "start_us": 0}]},
      {"id": "orig_audio", "kind": "orig_audio", "linked_to": "video", "gain": 0.15, "muted": false,
       "duck": {"enabled": true, "threshold": 0.025, "ratio": 4.5, "attack_ms": 40, "release_ms": 260}},
      {"id": "voice", "kind": "voice", "muted": false, "locked": false, "gain": 1.0,
       "clips": [{"id": "v_1", "segment": "s_1", "take": "9f2c...", "start_us": 0,
                  "tempo": 1.0, "gain_db": 0.0, "trim_in_us": 0, "trim_out_us": null,
                  "fade_in_us": 15000, "fade_out_us": 15000,
                  "anchor_mode": "video|free"}]},
      {"id": "sub", "kind": "subtitle", "hidden": false,
       "clips": [{"id": "t_1", "segment": "s_1", "linked": true, "start_us": 0, "end_us": 6000000,
                  "text_override": null, "style": "default", "pos_override": null}]}
    ],
    "markers": [{"id": "mk_1", "t_us": 12000000, "label": "str", "color": "accent"}],
    "in_us": null, "out_us": null         // export range
  },
  "subtitle_styles": {
    "default": {"preset": "clean", "font": "Kantumruy Pro", "size_px": 38, "bold_highlight": true,
                "color": "#FFFFFF", "past_color": "#FFFFFFB0", "highlight": "#FFD400",
                "outline_px": 3.5, "shadow_px": 2, "box": false, "box_color": "#120B0996",
                "pos": [0.5, 0.92], "max_chars": 34, "max_words": 3, "lines": 1, "karaoke": true}
  },
  "export": {"quality": "original|1080p|720p", "burn_subs": true, "srt": false,
             "keep_original_audio": true, "voice_boost": 1.0, "hw_accel": "auto|cpu",
             "last_output": "/abs/out.mp4"},
  "ui": {"playhead_us": 0, "zoom_px_per_s": 80.0, "scroll_us": 0, "panel_sizes": {}}  // not part of undo
}
```

The defaults in `subtitle_styles.default` and `orig_audio.duck` are today's values (`video_processor.py:71-98`, `489`), so a migrated project renders the same.

### 3.3 Time mapping

- **Video track.** The video track is an ordered list of clips with no overlaps. Gaps are allowed and render as black plus silence. Timeline length = end of the last video clip.
- **Timeline to source:** `t -> (clip, media, src_us)`, where `src_us = clip.src_in_us + (t - clip.start_us)` when `clip.start_us <= t < clip.start_us + (src_out - src_in)`. Otherwise `t` is in a gap and maps to `None`. Speed is fixed at 1.0 in MVP.
- **Source to timeline:** `(media, src_us) -> [t...]`. There can be several results if the same source range is used twice. Resolution prefers the clip that contained the anchor when it was set; the clip id is kept in a transient hint.
- **Anchored voice clips** (`anchor_mode = "video"`, the default) are positioned by their segment's `anchor`. After any video-track edit, `voice.start_us = source_to_timeline(anchor)`, plus the timing policy's push offset. If the anchor's source time was cut out, the clip becomes **orphaned**. It stays at the cut point, is flagged in the Issues list, and is never deleted automatically.
- **Moving a voice clip by hand** re-anchors it: `anchor.src_us = timeline_to_source(new_start)`. If the new start is in a gap, the clip becomes `anchor_mode = "free"`.
- **Free clips** keep `start_us`. Ripple edits shift them only if they start after the edit point.
- **Linked subtitle clips** take `start_us` and `end_us` from the voice clip's laid-out audio span (start to start + take duration / tempo). Unlinking freezes the current values.
- **Ripple delete `[a, b)`** on the video track removes or trims the clips in the range and shifts later clips by `-(b - a)`. Then anchored voice clips are re-resolved, free clips after `b` are shifted, and markers after `b` are shifted.
- **Split at `t`:** `c -> c1 [src_in, src_in + (t - start))` and `c2 [src_in + (t - start), src_out)`, with `c2` starting at `t`. Both use the frame-snapped `t`.

### 3.4 Segment status (derived, not stored)

| Status | Rule |
|--------|------|
| `draft` | The voice clip has no `take`. |
| `generating` | A job for `spec_hash(segment)` is queued or running. |
| `ready` | `clip.take == spec_hash(segment)` and the take file exists. |
| `stale` | `clip.take` is set but differs from `spec_hash(segment)`, for example after a text, voice or speed change. |
| `error` | The last job failed; `last_error` is set. |
| `overflow` | Laid-out audio is longer than the policy allows (fit needs tempo above `max_tempo`), or it runs past the timeline end (fixes F6). Shown in addition to `ready`. |

`spec_hash = sha256(canonical_json({engine, voice_id, text_nfc, speed (2 dp), pitch, ref_audio_sha256, prompt_text, steps, engine_rev}))[:24]`. The reference audio is hashed by content, not mtime (fixes F16).

Undo therefore needs no TTS awareness. Undoing a text edit restores the old text; the old hash is still in `takes`, so the segment is `ready` again with no synthesis.

### 3.5 On-disk layout and saving

```
DATA_DIR/projects/<id>/
  project.json            # atomic: write project.json.tmp, fsync, os.replace
  project.autosave.json   # written every 5 s while dirty; removed on clean save
  .lock                   # pid + host + timestamp; stale after the pid dies
  audio/<tts_hash>.wav    # immutable takes, 48 kHz mono s16
  cache/                  # proxy, thumbnails, peaks, narration master, preview.edl, preview.ass (deletable)
DATA_DIR/projects.json    # library index (v1 file, kept): one summary per project + "v2": "projects/<id>/project.json"
```

- **Recovery.** On open, if `project.autosave.json` is newer than `project.json`, the editor offers "Restore unsaved changes" (RecoveryDialog).
- **Take garbage collection.** A take is kept while it is referenced by the current state or the undo stack. Otherwise it is kept for 14 days, then removed by "Clean up project" or on open. The global `tts_cache` stays a cache only; a project never depends on it.
- **Portable mode.** Projects go under `<legacy_root>/data/projects/` (as defined in `paths.build_layout`).

### 3.6 v1 -> v2 migration

Runs lazily when a v1 project is opened in the new editor, plus a one-time bulk pass behind a menu action. It is idempotent and copies data; it never deletes v1 data.

1. Back up `projects.json` to `projects.v1.bak.json` once.
2. For each record without a `v2` key: create `projects/<id>/` and keep the v1 id.
3. **Media.** Probe `video_path`. If the file is missing, set `status: "missing"` and keep the path for relinking.
4. **Settings.**
    - `default_voice` comes from the label (F14): text containing `Clone` maps to `voxcpm` + the voice profile matched by name (as at `studio_tab.py:3844-3853`); `ស្រីមុំ` or `sreymom` maps to `edge/sreymom`; anything else to `edge/piseth`.
    - `default_speed = config.speech_speed x tone.rate_mult`, ignoring the stored 1.0 (F14).
    - `default_pitch` comes from the tone preset.
5. **Segments.** Each non-empty v1 segment becomes one segment, with `anchor.src_us = parse(start)`.
6. **Timeline.**
    - Video: one clip `[0, duration]` at 0.
    - Voice: one clip per segment at `parse(start)`.
    - Subtitles: one clip per segment at `[parse(start), parse(end)]`, `linked: true`.
    - `timing_policy: "push"` with `max_tempo: 1.35` reproduces v1 behaviour. The user is told once that the project can switch to `fit`.
7. **Audio recovery.** For each segment, recompute the v1 cache key exactly as `_compute_cache_key` does (`vocpm_service.py:360-382`), with the resolved speed, pitch, ref signature and steps. On a hit in `tts_cache/`, copy the file into `audio/<v2 hash>.wav` and set the take; the segment is then `ready`. On a miss, the segment is `draft`.
8. **Subtitle style** comes from the current config keys (`studio_sub_*`, `config.py:29-35`). **Export settings** come from `studio_vdo_quality`, `studio_aspect_ratio` and `studio_voice_boost`.
9. Write `project.json` atomically, then add `"v2": "projects/<id>/project.json"` to the index record. v1 fields are left alone so the CTk Library and Studio keep working.
10. A failure on one record is logged; that project stays v1 and the others continue.

Reverse direction: the CTk Studio keeps saving v1 records. In Phase 0 it also writes the v2 project for the same id (task P0-12). This keeps the two in step until the CTk Studio is retired.

---

## 4. Design-to-component map

### 4.1 Screens and components

Labels follow the design rule: Khmer with short English technical terms. The labels below are proposals until checked against the canvas. Icons are the existing SVG/PNG set (`src/ui/icons.py`, `assets/icons/`), with no emoji.

| Area | Design element | Qt class (`src/ui_qt/...`) | Notes |
|------|----------------|----------------------------|-------|
| Window | Editor window | `EditorWindow(QMainWindow)` | Central `QSplitter` sets: left / center / inspector, and top / timeline. Sizes are saved in `project.ui` and the app prefs. |
| Top bar | Projects back, title, save state, undo/redo, preset, Export | `TopBar(QWidget)`: `QToolButton`, `InlineTitleEdit(QLineEdit)`, `SaveIndicator(QLabel)`, `QToolButton` x2 bound to `QUndoStack`-style actions, `QComboBox`, `PrimaryButton(QPushButton)` | Save states: `បានរក្សាទុក (Saved)`, `កំពុងរក្សាទុក...`, `មិនទាន់រក្សាទុក`, `Save error`. |
| Left panel | Tabs Media, Script, AI, Voice, Subtitle, Export | `LeftPanel(QWidget)` = vertical `IconTabBar(QTabBar)` + `QStackedWidget` | |
| | Media | `MediaPanel`: `QListView` + `MediaListModel`, import button, indexing `QProgressBar` per item, relink action | Drag-and-drop import. |
| | Script | `ScriptPanel`: search `QLineEdit`, `QListView` + `SegmentListModel` + `SegmentDelegate` (status chip, timecode, elided Khmer text), bulk actions | Double-click or Enter edits in the Inspector. |
| | AI | `AIPanel`: goal `KhmerTextEdit(QPlainTextEdit)`, goal chips, tone `QComboBox`, provider/model, `Generate` | Reuses `build_khmer_script_prompts` unchanged. |
| | Voice | `VoicePanel`: standard/clone `SegmentedControl`, voice list, speed slider, preview button, daemon status | Applies to the default or to selected segments. |
| | Subtitle | `SubtitlePanel`: preset grid (`QListView` icon mode), style controls, `burn`/`SRT` toggles | Preview renders live via mpv. |
| | Export | `ExportPanel`: quality, aspect, ducking, voice boost, range, queue | Opens `ExportDialog` for advanced settings. |
| Center | Player | `MpvWidget(QOpenGLWidget)` with `SubtitleOverlay(QWidget)` on top (drag handle, safe areas) | `FallbackPlayer` when libmpv is missing (5.6). |
| | Transport | `TransportBar`: play/pause, frame step, `TimecodeLabel` (current / total), aspect `QComboBox`, timing policy `QComboBox` | |
| Inspector | Contextual | `InspectorStack(QStackedWidget)`: `SegmentInspector`, `VideoClipInspector`, `SubtitleInspector`, `ProjectInspector`, `MultiSelectInspector` | Changes go through commands; text edits coalesce per focus session. |
| | Segment | `KhmerTextEdit`, `VoiceSelector`, `QDoubleSpinBox` speed, policy, `Regenerate (R)`, `StatusChip`, issue list | |
| Timeline | Toolbar | `TimelineToolbar(QToolBar)`: Select, Split, Delete, Ripple, Snap toggle, zoom `QSlider`, `StaleBadge` + `Generate all` | |
| | Ruler | `RulerWidget(QWidget)` above the view, scroll-synced | Custom paint with tick density by zoom. |
| | Tracks | `TimelineView(QGraphicsView)` + `TimelineScene`; `TrackHeaderWidget` column (name, mute, lock, hide) | Viewport-culled painting. |
| | Clip items | `VideoClipItem`, `VoiceClipItem`, `SubClipItem`, `OrigAudioLaneItem` (`QGraphicsObject`) | Thumbnails from the sprite, waveform from peaks (level of detail), status colour, red hatch for overflow. |
| | Overlays | `PlayheadItem`, `MarkerItem`, `InOutRangeItem`, `SnapGuideItem`, `MarqueeItem` | |
| Dialogs | | `NewProjectDialog` (video -> optional goal/tone/voice -> Generate), `ExportDialog` + `ExportQueuePanel`, `RecoveryDialog`, `RelinkMediaDialog`, `ShortcutsOverlay` (`?`), `Toast` | |
| States | Empty project, indexing, generating script, per-segment status, offline Edge fallback, engine missing, libmpv missing, export running/done/failed | `EmptyState`, `BusyOverlay`, `Toast`, `Banner` | Every state needs a canvas reference (4.4). |

### 4.2 Theme module

- `ui_qt/theme/tokens.py` defines frozen dataclasses: `Colors`, `Space`, `Radius`, `Type`, `Motion`.
- `ui_qt/theme/qss.py` renders one QSS string from the tokens with `string.Template` and also sets a matching `QPalette`.
- `QGraphicsItem`s are not styled by QSS. They read `tokens` directly.
- Switching theme re-applies the QSS and repaints. No widget rebuild is needed, unlike the CTk `reload_theme` (`main_window.py:267`).

| Token group | Placeholder values (replace from the canvas) |
|-------------|----------------------------------------------|
| Surface | `bg.base #0f0f11`, `bg.panel #1b1b1f` (README), `bg.raised`, `bg.input`, `border.subtle`, `border.strong` |
| Text | `text.primary`, `text.secondary` (contrast at least 4.5:1, fixes A11), `text.disabled`, `text.on_accent` |
| Accent | `accent` (blue), `accent.hover`, `accent.pressed`, `focus.ring` |
| Status | `status.draft` grey, `status.stale` yellow, `status.generating` blue, `status.ready` green, `status.error` red, `status.overflow` red hatch (redesign doc section 4) |
| Space | 8 px grid: 4, 8, 12, 16, 24, 32 |
| Radius | 4, 6, 8, 12 (to confirm) |
| Type | UI at least 13 px; scale 12 / 13 / 15 / 18 / 22; weights 400 / 600 |
| Fonts | `Kantumruy Pro` for Khmer and Latin UI; mono for timecodes (`theme.FONT_FAMILY_MONO` equivalent) |

### 4.3 Khmer text

- **Fonts.** Register bundled fonts with `QFontDatabase.addApplicationFont` at startup and fail the smoke test if registration returns -1. Recommendation: also bundle **Kantumruy Pro SemiBold/Bold** (OFL) so the karaoke `\b1` and UI bold use real bold glyphs (F21).
- **Shaping in Qt.** Qt shapes complex scripts with HarfBuzz on all platforms. The test lays out a fixed Khmer sample (coeng stacks, `ៀ`, `ោ`, `ុំ`) with `QTextLayout` and checks two things: the glyph count matches a HarfBuzz reference stored in the test, and the rendered pixmap matches a golden image within tolerance.
- **Shaping in libass.**
    - Export already uses `ass=...:fontsdir=...:shaping=complex` (`video_processor.py:464`).
    - mpv preview sets `sub-ass-shaper=complex`, `sub-fonts-dir=<assets/fonts>` and `embeddedfonts=yes`.
    - The ASS writer sets `WrapStyle: 2` and inserts explicit `\N`, so libass never decides a line break. ffmpeg's libass and libmpv's libass may be different versions, and this keeps both renderers identical.
    - Golden check: test T-S5 in section 7.
- **Input.** Use Qt's native IME (Windows NiDA layout, macOS Khmer input source). Shortcuts are disabled while a text field has focus (5.x shortcut context). `khmer_ime.py` stays for the CTk app only.

### 4.4 Not verified (design canvas unavailable)

These items must be checked against the canvas before Phase 1 UI tasks start:

- Exact colour values, spacing, radii and type scale (the token table above holds placeholders).
- Final left-panel tab set and order, the icons, and whether the Inspector can be collapsed.
- Top-bar contents, in particular what the "Preset" control means: an export preset or a layout preset.
- Timeline track order and heights, clip visuals (thumbnail density, waveform style), status colours and the overflow pattern.
- Empty, loading, error and offline states; the New Project flow screens; the Export dialog and queue design.
- Final Khmer label text for every control.
- Light theme: is there one?

Recommendation: export the canvas artboards as PNG plus the `.dc.html` sources into `docs/editor-redesign/design/` in this PR's branch, so the map can be finalised in review.

---

## 5. libmpv integration

### 5.1 Embedding

- **Render API on both platforms.** `MpvWidget(QOpenGLWidget)` creates `mpv.MPV(vo="libmpv", hwdec="auto-safe", keep_open="yes", hr_seek="yes", ...)`. In `initializeGL` it creates `MpvRenderContext(mpv, "opengl", opengl_init_params={"get_proc_address": ...})` using `QOpenGLContext.currentContext().getProcAddress`.
- **Painting.** `paintGL` calls `render(flip_y=True, opengl_fbo={"fbo": defaultFramebufferObject(), "w":..., "h":...})`.
- **Update callback.** mpv calls it on its own thread. The callback only does `QMetaObject.invokeMethod(self, "update", Qt.QueuedConnection)`.
- **Why the render API.** It is uniform on Windows and macOS, so Qt overlays (subtitle drag handles) can be composited on top. `wid` embedding does not work reliably on macOS with libmpv. On Windows, `wid` embedding stays as a second path, behind a setting, if a GPU driver fails with the GL render path.
- **Locale.** libmpv needs `LC_NUMERIC=C`. Call `locale.setlocale(locale.LC_NUMERIC, "C")` after creating `QApplication`.
- **Properties.** `time-pos`, `pause`, `duration`, `eof-reached` and `estimated-vf-fps` are observed. Callbacks are throttled to about 30 Hz in `PlayerController`, which emits `positionChanged(int us)`.

### 5.2 Proxy playback and seeking

- **Proxy.** `media_indexer` builds a 720p proxy: H.264, `-g 15 -bf 0 -tune fastdecode -crf 23`, AAC 128 kb/s audio, CFR at the source's average fps. It uses `detect_hardware_encoder()` with CPU fallback (`ffmpeg_utils.py:82`). Export always uses the original source.
- **Seek while scrubbing:** `seek <t> absolute+keyframes`, coalesced to one in flight.
- **Seek on release, frame step and arrow keys:** `seek <t> absolute+exact`, plus `frame-step` / `frame-back-step`. With `-g 15`, an exact seek decodes at most 14 frames.
- **Timeline cuts in preview.** The preview plays an **mpv EDL** generated from the video track (`cache/preview.edl`, header `# mpv EDL v0`, one `%len%path,start=S,length=L` line per clip, on the proxy). mpv time then equals timeline time. Gaps use a generated black/silent filler clip (`cache/filler_1s.mp4`, repeated).
- **Reload after an edit.** After an edit the EDL is rewritten and reloaded with `loadfile ... replace start=<playhead>`. While playing, the reload waits for 250 ms of edit idle.

### 5.3 Live subtitles

- `subtitle_renderer` writes `cache/preview.ass` in timeline time, at the export canvas `PlayRes`. This is the same code path as export.
- The player runs `sub-add <file> select` once, then `sub-reload` after each regeneration. Style changes are debounced at 150 ms. Target: under 300 ms from change to visible.
- **Canvas match.** When the export aspect differs from the source (16:9 pad, 9:16 blur-fill), the preview applies the same transform through mpv `vf=lavfi=[...]` at proxy resolution. libass then lays out against the same canvas shape as the export.

### 5.4 A/V sync with narration (preview mixing)

The narration master is mixed in the app and played by mpv as an external audio track. mpv's own clock keeps sync.

1. `narration_mixer` renders `cache/narration_preview.wav` (48 kHz mono) in timeline time from the laid-out voice clips.
2. mpv loads it with `audio-files-append`. A `lavfi-complex` graph matches the export chain:

    ```
    [vid1]null[vo];
    [aid1]volume=<orig_gain>[bg];
    [aid2]asplit[n1][n2];
    [bg][n1]sidechaincompress=threshold=0.025:ratio=4.5:attack=40:release=260[d];
    [d][n2]amix=inputs=2:normalize=0[ao]
    ```

    So the preview ducks the way the export does.
3. **Incremental mixing.** The mixer keeps the master as a float32 array. Regenerating one segment re-renders only the affected sample range and patches the file in place with `np.memmap`; the WAV header size is fixed. Then `audio-reload` runs, with the graph re-set if needed. Swaps are deferred until pause or at most 1 s while playing.
4. **Spike task P1-5b** checks that `audio-reload` with `lavfi-complex` does not glitch for more than 100 ms. The fallback is a full `loadfile` at the current position.

### 5.5 Packaging

| Item | Windows | macOS |
|------|---------|-------|
| Library | `libmpv-2.dll` (x86_64, non-`v3` build so CPUs without AVX2 still work) | `libmpv.2.dylib` plus its dependent dylibs in `Contents/Frameworks` |
| Source | Pinned release archive fetched by `packaging/fetch_libmpv.py` with a SHA256 check, same pattern as `fetch_uv.py` | Built from source in CI with `MACOSX_DEPLOYMENT_TARGET=12.0` (pinned mpv + ffmpeg + libass + harfbuzz + freetype + fribidi; `-Dgpl=false` if LGPL is required, R3). It is cached as a CI artifact keyed by the pin. Homebrew relocation (`dylibbundler`) is the fast spike path, but its bottles target the runner's macOS (15) and break the 12.0 minimum (R2). |
| Spec | `binaries += [(vendor/mpv/libmpv-2.dll, ".")]`. Before `import mpv`, `ui_qt/app.py` calls `os.add_dll_directory(sys._MEIPASS)` | `binaries += [(dylib, "Frameworks")]` with `@rpath` install names checked by `otool -L` in the build script |
| Installer | Inno Setup needs no change: `[Files]` already copies the dist tree recursively (`AIVideoStudio.iss:61`) | `sign_and_notarize.sh` already signs every Mach-O inside-out (`:75-87`); add a `codesign --verify` of each dylib to the build log |
| CI | `release.yml` windows job: fetch step, then smoke test confirms libmpv loads in the installed app | `release.yml` macos job: build-or-restore libmpv, then DMG install smoke test confirms libmpv loads |
| Python | `python-mpv==1.0.8` (verify the lookup name for `libmpv-2.dll` in the spike) | same |

Expected size increase: PySide6-Essentials modules used (QtCore, QtGui, QtWidgets, QtOpenGL, QtOpenGLWidgets, QtSvg, plus QtMultimedia for the fallback) add about 60-90 MB, and libmpv adds 30-60 MB. Phase 1 measures this and reports it in the PR.

### 5.6 Fallback when libmpv fails to load

1. `player/__init__.py` tries `import mpv`. If that raises `OSError`/`ImportError`, the editor uses `FallbackPlayer`, built on QtMultimedia `QMediaPlayer` + `QVideoWidget` (Qt 6's FFmpeg backend). It plays the proxy and narration through two synced `QMediaPlayer`s.
2. Subtitles are drawn by `SubtitleOverlay` with QPainter from the same cue list. A persistent banner says that the preview is approximate (`Preview ប្រហាក់ប្រហែល - libmpv មិនដំណើរការ`). A "Render exact frame" button renders the playhead frame with ffmpeg + ASS.
3. Cuts in the fallback are handled by seeking at clip boundaries. Small gaps are acceptable there.
4. The smoke test fails release builds if libmpv does not load. The fallback is for end-user machines with broken GPU or driver setups, not for shipping without libmpv.

---

## 6. Phased roadmap

Effort is in developer-days (d) for one full-time developer familiar with the codebase. Each task is about one PR. The "Tests" column refers to section 7.

### 6.1 Coexistence and cut-over

- **Phases 0-4:** the CustomTkinter app stays the default and only shipping UI. Phase 0 changes it internally (it uses the new services) without visible changes, except that take WAVs are kept in projects.
- **From Phase 1:** the Qt editor is a **separate process** of the same executable, `AIVideoStudio --editor [--project <id>]`. It is enabled by the config flag `editor_qt_beta` (off by default, toggled in Settings). When the flag is on, the CTk Studio and Library show `បើកក្នុង Editor ថ្មី (Beta)`, which launches the Qt process for the current project.
    - Tk and Qt never share a process; both need the main thread's event loop.
    - Both processes share `DATA_DIR`. `project_store`'s `.lock` blocks double-editing one project.
    - The Qt process treats `config.json` as read-only and keeps its prefs in `editor_prefs.json`.
    - The CTk Library reloads the index when its mtime changes.
- **End of Phase 5 (parity checklist P5-5 passes):** the flag defaults to on, and "Studio" in the CTk sidebar opens the Qt editor. The CTk Studio stays reachable as "Classic Studio" for one release.
- **Phase 6a:** Library, Clone, Settings and Guide move to Qt in that order. Library goes first because it is the projects home of the new editor. When all four are done, the app boots straight into the Qt shell, and `customtkinter`, `opencv-python` and `khmer_ime.py` are removed one release later (6b).

### 6.2 Phase 0: Foundation (no UI change), about 3 weeks

| ID | Task | Files | Acceptance criteria | Tests | Effort |
|----|------|-------|---------------------|-------|--------|
| P0-1 | Test harness | `tests/conftest.py`, `tests/fixtures/` (tiny videos generated by ffmpeg lavfi at session start; Khmer text corpus) | `pytest -q` creates its fixtures on Windows and macOS CI without network access | harness | 1d |
| P0-2 | `core/timecode.py` | new; replace the three parsers (F24) | One parser/formatter; v1 `MM:SS` and `HH:MM:SS(.ms)` round-trip; old call sites delegate to it | T-T1 | 0.5d |
| P0-3 | `core/timeline.py` model + ops | new | Dataclasses, `to_json`/`from_json` with schema validation; split, trim, move, ripple delete, insert gap, re-anchor; time mapping (3.3) | T-T2..T-T6 | 4d |
| P0-4 | `core/commands.py` | new | `PatchCommand` (entity before/after), `Composite`, coalescing by `(kind, targets, session_id)`, limit 200, clean index tells dirty state | T-U1..T-U4 | 2d |
| P0-5 | `core/project_store.py` | new; `paths.py` adds `PROJECTS_DIR` | Atomic save, autosave file, recovery detection, `.lock`, library index read/write with additive fields | T-P1..T-P4 | 3d |
| P0-6 | `core/migrate_v1.py` | new | Algorithm 3.6, audio recovery from `tts_cache`, idempotent, per-record failure isolation | T-M1..T-M5 | 2d |
| P0-7 | `services/tts_engine.py` | new; `vocpm_service.py` small fixes | `TakeSpec -> tts_hash`; writes `audio/<hash>.wav` at 48 kHz mono; cache hit refreshes mtime with `os.utime` (fixes F15) | T-E1..T-E3 | 2d |
| P0-8 | `services/tts_jobs.py` | new | Edge lane x3, VoxCPM lane x1, priority (selected segment first), dedupe by hash, cancel, retry (same retry pattern as `studio_tab.py:3916-3927` and `3977-3990`), event callbacks | T-J1..T-J5 (fake engine) | 3d |
| P0-9 | `services/narration_mixer.py` + `services/timing.py` | new | Explicit `mix(layout) -> master`; `timing.layout_v1()` reproduces F4/F5 exactly for the CTk path; `layout(policy)` for the editor; summing mix with limiter for `overlap` | T-X1..T-X5 (golden vs current code on synthetic tones) | 3d |
| P0-10 | `services/subtitle_renderer.py` | new; `video_processor.generate_ass_file`/`generate_srt_file` become wrappers | One cue builder feeds both writers (fixes F22, behind a parity flag for CTk); `WrapStyle: 2`; byte-identical ASS in compat mode for the existing call | T-S1..T-S4 | 2d |
| P0-11 | `services/export_jobs.py` (v1 job) | new | `NarrationExportJob(settings)` holds the logic of `_execute_voice_and_merge` with no widget access; HW to CPU fallback keeps sidechain (fixes F11) | T-C1 (argv snapshot via injected runner) | 3d |
| P0-12 | Wire the CTk Studio to the services | `studio_tab.py` (pipeline section shrinks from about 490 lines to about 60) | Same output as before on the manual QA script (section 7.4); takes are kept in the project folder; a v2 project is written next to the v1 record; daemon shutdown on exit (fixes F18) | smoke + manual QA | 3d |

Phase 0 exit: CI green; CTk exports match pre-refactor exports. The audio matches within -60 dB residual. The ASS is byte-identical in compat mode.

### 6.3 Phase 1: Qt shell, libmpv player, packaging spike, about 4.5 weeks

| ID | Task | Files | Acceptance criteria | Tests | Effort |
|----|------|-------|---------------------|-------|--------|
| P1-1 | **Packaging spike (first week)** | `packaging/fetch_libmpv.py`, `packaging/macos/build_libmpv.sh`, spec, `build_*.{ps1,sh}`, `release.yml`, `requirements-qt.txt` | A minimal PySide6 window + libmpv playing a lavfi clip is built by CI into a signed Windows installer and a notarized DMG. `--smoke-test` in the *installed* app loads libmpv, plays 1 s headless (`vo=null`, `ao=null`) and reports the version. Size delta is reported. The DMG runs on macOS 12 (R2). | smoke | 5d |
| P1-2 | Entry point + flag | `main.py` (`--editor`), `ui_qt/app.py`, `config.py` (`editor_qt_beta`), CTk launch button | The Qt process starts with or without `--project`; the lock blocks a second editor on the same project; the CTk app is unaffected with the flag off | T-Q1 | 2d |
| P1-3 | Theme module + fonts | `ui_qt/theme/*` | Tokens to QSS + palette; Kantumruy Pro registered; no emoji anywhere; contrast check script over the token pairs | T-K1, T-Q2 | 2d |
| P1-4 | Editor shell layout | `editor_window.py`, `topbar.py`, `panels/left_panel.py`, `inspector/*` stubs | Layout from section 4 with saved splitter sizes; empty-project state; opens a v2 project read-only | T-Q3 | 3d |
| P1-5 | `MpvWidget` + `PlayerController` + transport | `player/*` | Play/pause/seek/frame-step; position signal at 30 Hz; locale fix; GL render on Windows and macOS. **P1-5b spike:** EDL reload and `audio-reload` with `lavfi-complex` (5.4) | T-Q4, perf B1 | 4d |
| P1-6 | `services/media_indexer.py` | new; `ffmpeg_utils.probe_video` extended with fps, rotation, codec, VFR (F26) | Proxy, thumbnail sprite and peaks run as background jobs with progress in the Media panel; derived files are re-used when the fingerprint matches | T-I1..T-I4 | 3d |
| P1-7 | Timeline view, read-only | `timeline/view.py`, `scene.py`, `ruler.py`, `items.py` | Ruler, playhead, all tracks drawn from the model; click and drag to seek; zoom with Ctrl+wheel, slider, `+`/`-`, `Shift+Z` | T-Q5 | 3d |
| P1-8 | Shortcut system (basic) | `shortcuts.py` | `QAction` map with context; Space, J/K/L, arrows, Shift+arrows, `+`/`-`, `Shift+Z`; all disabled while a text field has focus | T-Q6 | 1d |
| P1-9 | Khmer verification in Qt | tests + notes | NiDA typing on Windows and Khmer input on macOS verified in `KhmerTextEdit`; shaping test passes | T-K1, T-K2 | 1d |

### 6.4 Phase 2: Timeline editing + undo/redo, about 3.5 weeks

| ID | Task | Files | Acceptance criteria | Tests | Effort |
|----|------|-------|---------------------|-------|--------|
| P2-1 | Clip items with thumbnails and waveform | `timeline/items.py` | Level-of-detail painting from the sprite and peaks; status colours; overflow hatch; only visible items painted | T-Q7, perf B4 | 3d |
| P2-2 | Move/trim with snapping | `timeline/snapping.py`, items | Snap to playhead, clip edges, markers and segment bounds (N toggles); a ghost preview while dragging; one coalesced command per drag | T-Q8, T-U3 | 4d |
| P2-3 | Split, Delete, Ripple delete | `core/timeline.py` ops, toolbar, shortcuts S, Ctrl/Cmd+B, Delete, Shift+Delete | Frame-snapped cuts; anchored voice and subtitle clips follow (3.3); orphans are flagged | T-T3..T-T6 | 3d |
| P2-4 | Undo/redo + autosave + recovery | `commands.py` wiring, `topbar.py`, `dialogs/recovery.py` | Ctrl/Cmd+Z and Ctrl/Cmd+Shift+Z everywhere; autosave 5 s after the last change; restore offered after a simulated crash | T-U1..T-U4, T-P3 | 2d |
| P2-5 | Markers, In/Out, multi-select, marquee, copy/paste | timeline, shortcuts M, I, O | As specified in the redesign doc 6.1 | T-Q9 | 3d |
| P2-6 | EDL preview of the edited timeline | `player/preview_graph.py` | After any edit the player shows the cut result within 300 ms of edit idle, with the playhead kept | T-Q10 | 2d |
| P2-7 | Track headers | `timeline/headers.py` | Mute, lock, hide; original audio gain and duck on/off, reflected in preview | T-Q11 | 1.5d |
| P2-8 | Performance pass | | 1-hour source, 500 clips: pan and zoom at 60 fps on a mid-range laptop | perf B4 | 1.5d |

### 6.5 Phase 3: Post-generation re-edit + TTS queue, about 3 weeks

| ID | Task | Files | Acceptance criteria | Tests | Effort |
|----|------|-------|---------------------|-------|--------|
| P3-1 | Generate flow in Qt | `panels/ai.py`, `dialogs/new_project.py` | Gemini (or Groq text-only) generates segments, voice clips and subtitle clips in one undoable command; prompts unchanged | T-G1 (mocked service) | 2d |
| P3-2 | Script panel + Segment Inspector | `panels/script.py`, `inspector/segment.py` | Edit text in Khmer; selection syncs with the timeline; search; Enter edits, Esc leaves | T-Q12 | 3d |
| P3-3 | Status machine + queue UI | bridge, `StaleBadge`, `R`, `Generate all` | Text edit makes the segment stale at once; R regenerates the selection; the badge counts stale segments; per-segment voice and speed; cancel | T-J*, T-Q13, perf B2 | 3d |
| P3-4 | Timing policies + overflow | `services/timing.py`, Inspector, Issues list | fit / push / overlap per project and per segment; never silent; past-end overflow flagged (fixes F5, F6) | T-X3..T-X5 | 3d |
| P3-5 | Narration preview mixing | `narration_mixer` incremental, `player/preview_graph.py` | Regenerated audio is audible in preview without a playhead jump; ducking in preview matches export | T-X6, perf B2 | 3d |
| P3-6 | Segment split, merge, insert, delete | `core/timeline.py`, commands | Split text at the cursor; merge neighbours; takes are re-used where the hash matches | T-T7 | 2d |

### 6.6 Phase 4: Subtitle studio, about 2 weeks

| ID | Task | Files | Acceptance criteria | Tests | Effort |
|----|------|-------|---------------------|-------|--------|
| P4-1 | Live ASS in mpv | `player/*`, `subtitle_renderer` | `sub-add` once, `sub-reload` on change; style change visible in under 300 ms | perf B3 | 2d |
| P4-2 | Styles + presets | `panels/subtitle.py`, `inspector/subtitle.py` | Presets Clean, Bold Yellow, Box Pill, TikTok Center, Karaoke, plus custom; style changes are undoable commands | T-S1..T-S3 | 3d |
| P4-3 | Drag position + safe areas | `player/subtitle_overlay` | Position saved as a fraction of the canvas and emitted as `\an2\pos(x,y)`; 9:16 and 16:9 safe-area guides | T-Q14 | 2d |
| P4-4 | Unlink text/timing, SRT import/export | renderer, Script panel | A subtitle can differ from the narration; SRT round-trips | T-S4 | 2d |
| P4-5 | WYSIWYG golden test + Edge word-timing spike | tests, `vocpm_service` (flag) | mpv frame vs ffmpeg frame SSIM at least 0.98; report on enabling `wordBoundaryEnabled` for km-KH karaoke timing (Q11) | T-S5 | 1d |

### 6.7 Phase 5: Export compiler + polish, about 2.5 weeks

| ID | Task | Files | Acceptance criteria | Tests | Effort |
|----|------|-------|---------------------|-------|--------|
| P5-1 | `timeline_compiler.py` | new | Video clips become `trim`/`atrim` + `setpts`/`asetpts` + `concat`; gaps become `color`/`anullsrc`; aspect, scale, ASS; narration master + mastering chain + sidechain identical to `video_processor.py:481-494`; stream copy when one full-length clip, no burn-in, original canvas (keeps F12) | T-C1..T-C5 | 4d |
| P5-2 | Export dialog + queue | `dialogs/export.py`, `services/export_jobs.py` | Queue several exports; progress, cancel, notification; HW to CPU fallback with ducking kept | T-C6 | 3d |
| P5-3 | Quick preview + I/O range | compiler | 540p `ultrafast` preview render; export only `[in, out)` | T-C7 | 1d |
| P5-4 | Hardening + performance | | Crash and recovery drills; budgets B1-B5 met; log rotation for the editor | perf | 2d |
| P5-5 | Parity checklist + cut-over | docs, flag default | Every CTk Studio feature is reachable in the editor (checklist in the PR); flag defaults to on; `docs/BUILDING.md` and README updated | manual | 2d |

### 6.8 Phase 6: Advanced (after MVP)

- **6a: Qt port of the other tabs,** in order Library (1.5 w), Settings (1.5 w), Clone (1.5 w), Guide (0.5 w).
- **6b: Remove CustomTkinter, OpenCV and `khmer_ime.py`.**
- **Features:** multi-clip import, BGM track, text and image overlays, zoom and pan for screen recordings, transitions, auto-cut silence, AI rewrite per segment (shorter / simpler / translate, as suggestions to accept), templates, word-level karaoke from Edge word boundaries (if the P4-5 spike succeeds).

### 6.9 Effort summary

| Phase | Weeks |
|-------|------:|
| 0 Foundation | 3.0 |
| 1 Shell + player + packaging | 4.5 |
| 2 Timeline editing | 3.5 |
| 3 Re-edit + TTS queue | 3.0 |
| 4 Subtitle studio | 2.0 |
| 5 Export + polish | 2.5 |
| **MVP total** | **18.5** (range 17-20) |

### 6.10 Dependencies (to add in the phases named; none added now)

| Package | Version (PyPI, checked 2026-12-12) | Phase | Note |
|---------|------------------------------------|-------|------|
| `PySide6-Essentials` | 6.12.1 (Python >=3.10,<3.16) | 1 | Use Essentials, not the `PySide6` meta-package, to leave out Addons (WebEngine, 3D, Charts). LGPLv3. |
| `python-mpv` | 1.0.8 | 1 | ctypes binding with the render API. Check its licence terms against R3. |
| libmpv (native) | mpv 0.38 or newer (client API 2.x), exact build pinned by hash in the fetch/build scripts | 1 | Not on PyPI. See 5.5. |
| `pytest-qt` | 4.5.0 | 1 (test only) | Runs with `QT_QPA_PLATFORM=offscreen` in CI. |
| `pytest` | 9.2.0 | already in `requirements-build.txt` | |
| `numpy` | already present | 0 | mixer, peaks |

Not recommended now: `av` (PyAV 19.0.2), because ffmpeg plus libmpv already cover probing and decoding; `hypothesis`, an optional later addition for property tests of timeline ops.

---

## 7. Testing strategy

### 7.1 Unit tests (pytest, no display)

| ID | Area | What is checked |
|----|------|-----------------|
| T-T1 | timecode | v1 strings, ms precision, round-trips, bad input gives 0 like v1 |
| T-T2 | time mapping | timeline to source and back across clips, gaps, reused source ranges |
| T-T3 | split | frame snapping at 24/25/29.97/30/60 fps; total duration unchanged |
| T-T4 | trim | limits at media bounds and neighbours; no overlaps on the video track |
| T-T5 | ripple delete | later clips shift; anchored voice clips re-resolve; orphans flagged; markers shift |
| T-T6 | move/re-anchor | manual voice move updates the anchor; moving into a gap makes the clip free |
| T-T7 | segment split/merge | take re-use by hash |
| T-U1..U4 | commands | do/undo/redo round-trips equal the original JSON; drag coalescing; limit 200; clean index |
| T-P1..P4 | project store | atomic write under simulated crash (kill between write and replace); autosave/recovery; lock staleness; index additive fields |
| T-M1..M5 | migration | real-shape v1 records (Khmer labels, `MM:SS`, missing video, clone voice); audio recovery hit/miss; idempotency; per-record isolation; CTk can still read the index |
| T-E1..E3 | tts_engine | hash stability and sensitivity; ref audio hashed by content; cache mtime refresh |
| T-J1..J5 | tts_jobs | lanes, priority, dedupe, cancel queued vs running, retry, events in order |
| T-X1..X6 | mixer/timing | golden equality with the current mixer for `layout_v1`; fit/push/overlap; overflow and past-end; summing + limiter; incremental region equals full re-mix |
| T-S1..S4 | subtitles | Khmer cluster-safe breaking (never splits a coeng stack; word hints honoured); ASS snapshot for each preset; SRT and ASS share cues; SRT round-trip |
| T-C1..C7 | compiler | snapshot of the ffmpeg argv and filter graph for: single clip copy, cuts, gaps, 9:16, 16:9 + 720p, no original audio, HW to CPU fallback, I/O range, preview render. Plus one real ffmpeg run on a 3 s lavfi fixture to check duration and stream layout. |
| T-I1..I4 | indexer | probe parsing on recorded `ffmpeg -i` outputs (rotation, VFR, 2-digit sizes); proxy fingerprint re-use |
| T-G1 | generation | mocked Gemini JSON to segments + clips; prompt text unchanged (snapshot of `build_khmer_script_prompts`) |

### 7.2 Widget tests (pytest-qt, offscreen)

- **T-Q1..Q14:** app boot and lock; theme applied; shell layout; player controller with a fake mpv (signals, throttling); timeline seek and zoom; shortcut context (Space in a text field types a space); clip drag produces one command; ripple via keyboard; marquee selection; EDL rewrite on edit; header toggles; Script/Inspector sync; stale to generating to ready on a fake queue; subtitle drag to `\pos`.
- **T-K1, T-K2:** Khmer shaping golden; `KhmerTextEdit` keeps composed input.
- **Thread check:** a test that fails if a model mutator runs off the GUI thread.
- **GL tests:** they need a real GL context, so they are marked `gl` and run on macOS CI and in local runs.

### 7.3 Smoke test changes (`src/smoke_test.py`)

- Add `src.core.timeline`, `commands`, `project_store`, `migrate_v1` and the new services to `REQUIRED_MODULES`.
- When PySide6 is present: import `src.ui_qt.app` without showing a window. Register Kantumruy Pro (fail on -1). Load libmpv, play `av://lavfi:testsrc=d=1` with `vo=null`, `ao=null`, and report `mpv-version` and the libass version.
- Render a one-line Khmer ASS over a lavfi frame with the bundled ffmpeg (checks libass and fonts in the frozen build).
- Release builds fail if libmpv or the font fails. Source CI without libmpv reports "skipped".

### 7.4 Manual QA script (Phase 0 parity and each phase exit)

A checklist in `docs/editor-redesign/QA.md` (added in P0-12):

1. A 4-minute 3456x2164 screen recording with Gemini script, Piseth, and burn-in karaoke yellow at 16:9.
2. The same with a clone voice.
3. 9:16 with box style.
4. No original audio.
5. HW encoder forced to fail.
6. Cancel at each stage.
7. Reopen the project from the Library.

### 7.5 Performance budgets

| ID | Budget | How it is measured |
|----|--------|--------------------|
| B1 | Scrub at 30 fps or better on the proxy of a 3456x2164 source | Automated scrub loop (60 seeks/s, keyframe mode) for 10 s; mpv `estimated-vf-fps` and `frame-drop-count`; run on an M-series Mac and a mid-range Windows laptop (record the models) |
| B2 | Single-segment regenerate under 5 s with Edge TTS, from R to audible in preview | Timer from command to `audio-reload` done, median of 10 runs, 20-word Khmer segment |
| B3 | Subtitle style change visible in under 300 ms | Timer from the style command to `sub-reload` returning, plus one rendered frame |
| B4 | Timeline pan and zoom at 60 fps with 500 clips | `QElapsedTimer` around `paintEvent`; budget 16 ms |
| B5 | Export of a 4-minute 1080p video in under 1.5x realtime on a HW encoder; open project in under 1 s | Wall clock |

---

## 8. Risks and open questions

Each item ends with a recommendation. Decisions marked **(before Phase 0)** block the start.

| # | Question or risk | Options | Recommendation |
|---|------------------|---------|----------------|
| Q1 **(before Phase 0)** | The design canvas could not be read (4.4). | Share it with this account, or export PNG + HTML to `docs/editor-redesign/design/` | Export the files into the repo so the design and the plan live together; the section 4 map gets finalised in this PR. |
| Q2 **(before Phase 0)** | Time unit in the model and in JSON | int microseconds, or float seconds | **int microseconds** (3.1). Exact equality for split/snap; the JSON stays readable through `_us` names. |
| Q3 **(before Phase 0)** | Project location | `DATA_DIR/projects/<id>/`, next to the source video, or a user-chosen folder | **`DATA_DIR/projects/<id>/`** for MVP, consistent with the per-user data layout (`paths.py`). Add "Export project package (.zip)" in Phase 6. |
| Q4 **(before Phase 0)** | Default timing policy for new projects | fit (atempo up to 1.35, then overflow shown), push, or overlap | **fit**, with visible overflow. Migrated v1 projects keep **push** for identical output. |
| Q5 **(before Phase 0)** | Narration master format | 48 kHz mono + keep per-segment peak normalisation, or switch to loudness (LUFS) normalisation | **48 kHz, keep peak normalisation** for parity in Phase 0; offer loudness normalisation as a project option in Phase 5. |
| Q6 | Coexistence model | separate Qt process launched from CTk (6.1), or a boot-time UI switch | **Separate process.** Users keep Library, Clone and Settings while the editor matures. |
| R1 | Rewrite risk and schedule slip | | Phase 0 ships value on its own (kept takes, fixed cache, fixed ducking fallback). Each later phase ends in a usable beta behind the flag. |
| R2 / Q7 | macOS minimum version vs the libmpv build. Homebrew dylibs built on the macos-15 runner need macOS 15, but the app declares 12.0 (`AIVideoStudio.spec:192`). | build libmpv from source with deployment target 12.0, or raise `LSMinimumSystemVersion` to 14/15 | **Build from source, pinned and CI-cached,** to keep macOS 12+. Raise the minimum only if the build proves too costly in the P1-1 spike. |
| R3 / Q8 | Licensing. There is no LICENSE file (F32). Common Windows libmpv builds are GPL; PySide6 is LGPLv3. | ship GPL builds (requires a GPL-compatible app licence), or build LGPL (`-Dgpl=false`) libmpv on both platforms | Decide the app's licence first. If the app is not GPL, **build LGPL libmpv on both platforms** (the Windows build moves into the same CI build script) and add a third-party notices file. |
| Q9 | Intel Mac support | arm64 only for the editor beta, or also x86_64 | **arm64 only** for the beta. x86_64 later through the existing `build_intel` manual input. |
| Q10 | Media probing without ffprobe (F26) | extend `ffmpeg -i` parsing, ship ffprobe, or probe through libmpv | **Extend `ffmpeg -i` parsing** (fps, rotation, VFR from `-vf vfrdet` on a 10 s sample), with tests on recorded outputs. No new binary. |
| Q11 | Karaoke timing from Edge word boundaries (currently `wordBoundaryEnabled: false`, `vocpm_service.py:584`) | keep proportional timing, or try real word timings | **Spike in P4-5.** Keep proportional timing unless km-KH boundaries prove reliable. |
| Q12 | `control_instruction` never reaches VoxCPM; the `mode` setting and cloud path are dead code (F17) | wire, remove, or leave | **Leave as is in Phase 0** (no behaviour change). Decide in Phase 3 whether style instructions should affect clones. |
| Q13 | Bold Khmer font for karaoke and UI (F21) | bundle Kantumruy Pro SemiBold/Bold (OFL), or keep faux bold | **Bundle the real weights** (about 200 KB). |
| Q14 | Undo history across sessions | persist, or session-only | **Session-only.** Autosave and recovery cover crashes. |
| R4 | libass version drift between ffmpeg (export) and libmpv (preview) | | `WrapStyle: 2` with explicit breaks, plus golden test T-S5 on every release build. |
| R5 | `audio-reload` with `lavfi-complex` may glitch | | Spike P1-5b; fallback is a full `loadfile` at the playhead, swapped at pause. |
| R6 | Bundle size grows by about 90-150 MB | | Use Essentials only and exclude unused Qt plugins in the spec; report in P1-1. Acceptable? |
| R7 | VoxCPM is slow and sequential | | Queue with per-clip progress; editing continues while it runs; results are never discarded. |
| R8 | Timeline time mapping bugs corrupt user edits | | Pure-function ops with extensive tests (T-T*), schema validation on every save, autosave plus a backup of the last good `project.json`. |
