# AI Video Studio: Editor Rebuild Implementation Plan (PySide6 + libmpv)

Status: **approved**, revision 2.1 (revision 2 approved 2026-12-12; 2.1 records the answers to Q15-Q17). No application code changes; this PR adds this document, the design artboards and a LICENSE file only. As of 2026-12-12, based on `main` at `8d157a3`.

The Studio screen becomes a non-linear editor with the flow **Generate -> Edit on timeline -> Export**. It is built on PySide6 (Qt) with libmpv for playback. The plan has eight phases:

- **Phase 0a** ships quick fixes and licence compliance on the current CustomTkinter app.
- **Phase 0** is refactoring plus the new data model.
- **Phases 1-5** build the editor to parity.
- **Phase 6** is later work.

Phases 0a-5 take an estimated **22 developer-weeks** (range 20-24) for one full-time developer. Compared with revision 1, this adds Phase 0a and the LGPL builds of libmpv and our own FFmpeg. The CustomTkinter app stays the shipping UI until Phase 5 ends.

Inputs used:

- The codebase at the commit above. Every claim in section 1 has a file:line reference.
- The redesign plan doc "AI Video Studio: Advanced Editor Redesign Plan" (Claude Doc `P6pH4CyNGiqwAyJvNU4gZP`).
- The approved design, exported as static HTML mockups (1440x900) in [`design/`](design/index.html). The editor screens are `editor-01` to `editor-08`, plus `editor-components.html`. The `option-a-*` and `option-b-*` files are earlier explorations and are not the source of truth. No PNG exports are in the folder; the HTML was used directly.
- Decisions from the plan review on 2026-12-12 (section 9.1).

---

## 1. Current-state findings (verified in code)

### 1.1 Pipeline and timing

| # | Finding | Evidence |
|---|---------|----------|
| F1 | The whole voice + mix + subtitle + export pipeline is one 490-line method on the UI class. It reads widget state directly (`combo_tone`, `seg_voice_mode`, `combo_sub_color`, `slider_bg_vol`, ...). Nothing in it can be called without the Tk widgets. | `src/ui/components/studio_tab.py:3792-4281` |
| F2 | Per-segment WAVs are deleted right after they are mixed. The narration master and the ASS file are deleted after the merge. Nothing can be re-edited after export. | `studio_tab.py:4084-4087`, `4250-4256` |
| F3 | **All v1 timecodes are whole seconds.** `format_sec_timecode` rounds to `MM:SS` integer seconds. This covers the Gemini output after `polish_script_data`, the manual auto-fit, and the "synced" subtitle times written after mixing. Burned-in subtitles can be up to 0.5 s off their audio. *Fixed in 0a-2.* | `src/utils/script_utils.py:21-24`, `199-207`; `studio_tab.py:4080-4081`, `2088-2105` |
| F4 | Push-after-previous: each segment starts at `max(desired, prev_end + 40 ms)`. | `studio_tab.py:3997`, `4024-4028` |
| F5 | atempo fitting (cap 1.35x) applies only when overflow is at least 3% and the room is over 1 s. The slot budget comes from the segment's *original* start/end, not from the pushed start, so drift builds up down the script. *Fixed in 0a-3.* | `studio_tab.py:4031-4040` |
| F6 | Narration that runs past the video end is cut off silently. The master buffer is exactly the video duration and writes are clipped to it. *Fixed in 0a-4.* | `studio_tab.py:3888-3890`, `4076-4077` |
| F7 | The mixer *assigns* samples (`=`) rather than summing them. It is mono 24 kHz int32. Resampling uses `np.interp`, which is linear with no anti-aliasing. Each segment is peak-normalised to 28000 on its own. | `studio_tab.py:3888-3891`, `4010-4021`, `4077` |
| F8 | Voice, speed and pitch are global for the run: `eff_speed = speech_speed x tone.rate_mult`. | `studio_tab.py:3833-3834` |
| F9 | Standard voices run on 6 threads, but `_EDGE_WS_SEM = Semaphore(3)` caps live Edge sockets at 3. Real parallelism is 3. | `studio_tab.py:3930`; `src/services/vocpm_service.py:156`, `639` |
| F10 | `-shortest` on the final mux is safe only because the master is padded to the video length. The single-text fallback path (no segments) has no such padding. | `src/services/video_processor.py:502`; `studio_tab.py:4099-4110` |
| F11 | If the HW encoder fails, the CPU retry is built with `use_sidechain=False`, so a CPU-fallback export silently loses ducking. *Fixed in 0a-6.* | `video_processor.py:535-541` |
| F12 | Stream copy already happens when there is no burn-in and aspect/quality are "original". The new compiler keeps this. | `video_processor.py:467-477`, `519-522` |

### 1.2 Projects, cache and TTS

| # | Finding | Evidence |
|---|---------|----------|
| F13 | `projects.json` is one list written in place (no temp+rename). Records are matched by `video_path` + duration within 2 s, because the Studio never passes `proj_id`. IDs have one-second resolution. | `src/core/project_manager.py:38-44`, `99-119`; call sites `studio_tab.py:3704`, `4266` |
| F14 | `speed` is never passed to `save_project`, so every stored project has `speed: 1.0`. `voice` holds the Khmer display label, not an id. *Fixed in 0a-8.* | `studio_tab.py:3704-3714`, `4266-4278`; `project_manager.py:62` |
| F15 | The cache prunes when it holds more than 180 files and keeps the newest 150 by mtime. Hits are copied with `shutil.copy2`, which keeps the old mtime, so pruning is first-in-first-out by creation time, not least-recently-used. *Fixed in 0a-5.* | `vocpm_service.py:384-399`, `442`, `464` |
| F16 | The clone cache key includes the reference file's basename + mtime + size. Touching or copying the voice file invalidates every cached take. | `vocpm_service.py:372-378` |
| F17 | `control_instruction` (style) never reaches the daemon payload; the worker supports `--control` only in CLI mode. The `mode` setting is never read, and `_synthesize_cloud` is unreachable. | `vocpm_service.py:309`, `735-741`, `780`; `VoxCPM/voxcpm_worker.py:86` |
| F18 | The VoxCPM daemon is not shut down when the app closes. *Fixed in 0a-9.* | `src/ui/main_window.py:155-163`; `src/services/voxcpm_engine_installer.py:312-313` |

### 1.3 Subtitles

| # | Finding | Evidence |
|---|---------|----------|
| F19 | ASS is generated only at export time, into a temp folder. | `studio_tab.py:4167-4186` |
| F20 | No `WrapStyle` is set, so libass smart-wraps at spaces; Khmer runs without spaces do not wrap. `MarginV` is a fixed pixel value at every resolution. | `video_processor.py:89-99`, `74-80` |
| F21 | Only `KantumruyPro-Regular.ttf` is bundled. The karaoke highlight uses `\b1`, so libass draws a synthetic bold. | `video_processor.py:227`; `assets/fonts/` |
| F22 | SRT and ASS use different chunkers (SRT 18/14 chars, ASS 38/34 chars), so the `.srt` cues do not match the burned-in cues. *Fixed in 0a-7.* | `video_processor.py:117-177` vs `259-295` |
| F23 | With karaoke off, the whole chunk is drawn in the highlight colour, not white. | `video_processor.py:200-207` |
| F24 | The timecode parser exists in three copies. | `studio_tab.py:3866`, `video_processor.py:15`, `script_utils.py:7` |

### 1.4 Preview, input and media probing

| # | Finding | Evidence |
|---|---------|----------|
| F25 | Preview decodes full-resolution frames with OpenCV into a Tk image. Audio is an ffmpeg-trimmed temp WAV played by `afplay` or `winsound`, kept in step only by the wall clock. | `studio_tab.py:2512-2700`; `src/ui/ui_utils.py:275-340` |
| F26 | `probe_video` parses `ffmpeg -i` stderr, because no `ffprobe` is shipped. It returns duration, resolution and has_audio only. | `src/utils/ffmpeg_utils.py:125-186` |
| F27 | Studio shortcuts today: Space, Ctrl+Enter, Ctrl+P, Alt+Up/Down. Main window: Ctrl+1..5, Ctrl+N. | `studio_tab.py:134-183`; `main_window.py:79-96` |
| F28 | `khmer_ime.py` is a Windows-only Win32 hook for Tk; Qt handles IME natively. | `src/ui/khmer_ime.py:95-150` |
| F29 | Worker threads post UI updates with `self.after(0, ...)`; `log_viewer.append_log` re-posts itself to the main thread. | `studio_tab.py:3944`; `src/ui/components/log_viewer.py:116-123` |

### 1.5 Tests, packaging and licences

| # | Finding | Evidence |
|---|---------|----------|
| F30 | Only two test files exist. CI runs pytest plus `--smoke-test` on `windows-latest` and `macos-15`. | `tests/`; `.github/workflows/ci.yml` |
| F31 | Packaging handles extra native libraries well:<br>• the spec moves ffmpeg into `binaries` so it is signed<br>• `sign_and_notarize.sh` signs every Mach-O inside-out<br>• Inno Setup copies the dist tree recursively<br>• the macOS minimum is 12.0 | `packaging/AIVideoStudio.spec:71-79`, `185-192`; `packaging/macos/sign_and_notarize.sh:75-87`; `packaging/windows/AIVideoStudio.iss:61` |
| F32 | There was no LICENSE file. *Added in this PR.* | repo root |
| F33 | The FFmpeg we ship is the imageio-ffmpeg binary, a **GPL build**: `--enable-gpl --enable-libx264 --enable-libx265 ...`, version 9.0 on macOS arm64. It runs as a separate process, which is allowed. GPL then requires its licence text and its exact corresponding source, and neither is shipped or tracked today. | `ffmpeg -version` of `imageio_ffmpeg/binaries/ffmpeg-macos-aarch64-v9.0`; `AIVideoStudio.spec:71-79` |
| F34 | `edge-tts` is `LGPL-3.0-only AND MIT`. PyInstaller puts it into the compressed PYZ archive, so users cannot replace it. `certifi` is MPL-2.0. No third-party notices are shipped in the installer, the DMG or the app. | PyPI metadata; `AIVideoStudio.spec:65-69`, `107` |
| F35 | The repository is public, so GitHub Release assets can host the exact third-party sources we must offer. | `gh repo view` |

---

## 2. Target architecture

### 2.1 Package layout

```
src/
  core/
    timecode.py          # one parser/formatter; int microseconds <-> "MM:SS.cc" (replaces F24)
    timeline.py          # dataclasses Project, Media, Segment, Take, Track, *Clip, Marker; time mapping; pure edit ops
    commands.py          # Command protocol, PatchCommand, CompositeCommand, UndoStack (coalescing, clean index)
    project_store.py     # per-project folder, atomic save, autosave, recovery, lock, library index
    migrate_v1.py        # projects.json v1 -> project.json v2 (+ audio recovery from tts_cache)
    project_manager.py   # kept; thin adapter over the library index for the CTk Library tab
  services/
    narration_layout.py  # pure layout maths (from Phase 0a); grows into the timing policies
    subtitle_cues.py     # one Khmer-safe cue builder for ASS and SRT (from Phase 0a)
    media_indexer.py     # probe, 720p proxy, thumbnail sprite, waveform peaks, relink matching
    tts_engine.py        # TakeSpec -> tts_hash; wraps VoCPMTTSService; writes audio/<hash>.wav
    tts_jobs.py          # job queue: Edge lane (3), VoxCPM lane (1), priority, cancel, retry, dedupe
    narration_mixer.py   # numpy mixer moved out of the UI; incremental regions
    subtitle_renderer.py # ASS + SRT writers over subtitle_cues, styles from the model
    timeline_compiler.py # Project snapshot -> ffmpeg argv (trim/setpts/concat, aspect, ASS, mastering, ducking)
    export_jobs.py       # export runner, progress, cancel, HW -> CPU fallback that keeps ducking
    ffmpeg_runner.py     # Popen + progress + cancel + process-tree kill (from video_processor)
    video_processor.py, vocpm_service.py, gemini_service.py, groq_service.py   # kept
  ui/                    # CustomTkinter app (Phase 0a fixes; Phase 0 wiring to services)
  ui_qt/
    app.py, bridge.py, editor_window.py, topbar.py, shortcuts.py, toasts.py
    theme/tokens.py, theme/qss.py, theme/fonts.py, theme/icons.py
    player/mpv_widget.py, player/controller.py, player/preview_graph.py, player/subtitle_overlay.py, player/fallback_player.py
    timeline/view.py, scene.py, items.py, ruler.py, snapping.py, headers.py, toolbar.py
    panels/rail.py, media.py, script.py, ai.py, voice.py, subtitle.py, export.py
    inspector/project.py, segment.py, video_clip.py, subtitle_style.py, multi.py
    dialogs/export.py, video_ready.py, shortcuts_overlay.py, relink.py, recovery.py, about_licences.py
assets/
  fonts/                 # + Inter, Hanuman, JetBrains Mono, Kantumruy Pro Bold (all OFL)
  licenses/              # generated THIRD_PARTY_NOTICES.md + full licence texts (section 6)
packaging/
  licenses/manifest.toml # native components, fonts, source URLs and hashes (section 6.3)
  thirdparty/            # pinned build scripts: FFmpeg CLI (GPL), FFmpeg libs + libmpv (LGPL)
```

Rules:

- `core/` and `services/` never import Tk or Qt. Both UIs use them, and pytest tests them headless.
- Services take plain dataclasses and report through callbacks plus a `CancelToken`. The caller resolves `config_manager` values into the settings object.
- `ui_qt` widgets never mutate the model directly. They push commands to the `UndoStack`.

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
    F[[ffmpeg CLI: proxy / export]]
  end
  MPV[[libmpv threads]]
  M -- immutable snapshot --> Pool
  M -- TakeSpec --> TTS
  Pool -- result signal --> GUI
  TTS -- event -> bridge signal --> GUI
  F -- progress via runner thread --> GUI
  MPV -- property/update callbacks -> queued invoke --> GUI
```

- **One writer.** Only the GUI thread mutates the model. Mutators call `assert_gui_thread()` in debug builds, and a pytest-qt test checks it.
- **Snapshots out, results in.** Jobs get a frozen snapshot and return a result object. The GUI thread applies results as non-undoable system updates: take ready, peaks ready, proxy ready.
- **Bridge.** `ui_qt/bridge.py` turns service callbacks into Qt signals. Cross-thread signals are queued, so no widget is touched off the GUI thread.
- **TTS lanes.** The Edge lane has 3 workers, matching the socket semaphore (F9). The VoxCPM lane has 1, matching the daemon lock (`vocpm_service.py:118`). Jobs are de-duplicated by `tts_hash`.
- **Cancel.** Queued jobs are dropped at once. A running job is allowed to finish, and its result is kept in the take store, since it is valid audio for its hash. Only "Stop engine" kills the VoxCPM daemon.
- **FFmpeg.** `services/ffmpeg_runner.py` takes over the `Popen` + stderr drain + `-progress pipe:1` + kill pattern (`video_processor.py:327-395`) and adds a process-tree kill on Windows. FFmpeg is only ever a separate executable; no FFmpeg library is linked into the app process except through libmpv (section 6).
- **Shutdown.** On `aboutToQuit`: cancel queues, kill ffmpeg children, `mpv.terminate()`, `shutdown_clone_daemon()`, then a final autosave flush.

### 2.3 VoxCPM daemon

The daemon class stays. Changes:

- Prewarm when a project with clone-voice segments opens.
- Shut down on exit (0a-9).
- Show daemon state (`not installed`, `loading`, `ready`, `busy n`) in the Voice panel.
- Add an optional `control` field behind a flag (Q12).

---

## 3. Data model: `project.json` v2

### 3.1 Units and conventions

- **Time is integer microseconds** (approved) in the model and in JSON, in fields ending `_us`. The UI shows `MM:SS.cc`. `timecode.py` is the only converter.
- **Video edit points snap to frames.** A cut is stored as `round(n * 1e6 * den / num)` for a whole frame index `n`. VFR sources snap to the proxy's CFR grid, and the compiler adds a quarter-frame bias so `trim` lands on the intended frame (T-C4). Audio and subtitle positions snap to 1 ms in the UI.
- **Rates.** fps is stored as `[num, den]`. The narration master is **48 kHz mono** with today's per-line peak levelling (approved). Loudness normalisation (`loudnorm`) moves to Phase 6.
- **IDs.** Prefixed: `m_`, `s_`, `c_`, `v_`, `t_`, `mk_`. New projects get `proj_` + ULID; v1 ids are kept.
- **Media is referenced by absolute path and never copied** (approved). A fingerprint supports relinking (3.6).

### 3.2 Schema

```jsonc
{
  "schema_version": 2,
  "id": "proj_01JF8...",
  "title": "str",
  "category": "General",
  "created_at": "2026-12-12T10:00:00+07:00", "updated_at": "...",
  "app_version": "1.1.0",
  "generation": {"goal": "str", "tone": "str", "provider": "gemini|groq", "model": "str",
                 "summary": "str", "title_suggestion": "str"},
  "settings": {
    "canvas": {"aspect": "original|16:9|9:16", "w": 1920, "h": 1080},
    "default_voice": {"engine": "edge|voxcpm", "voice_id": "piseth|sreymom|<voice_profile_id>", "label": "str"},
    "default_speed": 1.06, "default_pitch": "+0Hz",
    "timing_policy": "fit|push|overlap",        // new projects: "fit"; migrated v1: "push"
    "max_tempo": 1.35, "min_tempo": 0.85,
    "sample_rate": 48000
  },
  "media": [{
    "id": "m_1", "path": "/abs/video.mp4",
    "fingerprint": {"size": 351000000, "mtime_ns": 0, "head_tail_sha256": "hex", "duration_us": 261000000},
    "duration_us": 261000000,
    "video": {"w": 3456, "h": 2164, "fps": [60, 1], "vfr": false, "rotation": 0, "codec": "h264"},
    "audio": {"present": true, "sample_rate": 48000, "channels": 2},
    "derived": {"proxy": "cache/m_1_proxy720.mp4", "thumbs": "cache/m_1_thumbs.jpg",
                "thumbs_interval_us": 1000000, "thumb_size": [160, 90],
                "peaks": "cache/m_1_peaks.npy", "peaks_per_sec": 200},
    "status": "ok|missing|indexing|error"
  }],
  "segments": [{
    "id": "s_1", "text": "str (NFC)",
    "voice": null, "speed": null, "pitch": null, "timing_policy": null,   // null = project default
    "anchor": {"media": "m_1", "src_us": 0},
    "last_error": null
  }],
  "takes": {"9f2c...": {"file": "audio/9f2c....wav", "duration_us": 5230000, "engine": "edge",
                        "voice_id": "piseth", "created_at": "...", "peak_dbfs": -1.2, "authentic": true}},
  "timeline": {
    "tracks": [   // stored in this order; drawn top-down as SUB, VOICE, VIDEO, ORIGINAL AUDIO (design 03)
      {"id": "video", "kind": "video", "locked": false, "hidden": false,
       "clips": [{"id": "c_1", "media": "m_1", "src_in_us": 0, "src_out_us": 48000000, "start_us": 0}]},
      {"id": "orig_audio", "kind": "orig_audio", "linked_to": "video", "gain": 0.15, "muted": false, "locked": false, "hidden": false,
       "duck": {"enabled": true, "threshold": 0.025, "ratio": 4.5, "attack_ms": 40, "release_ms": 260}},
      {"id": "voice", "kind": "voice", "muted": false, "locked": false, "hidden": false, "gain": 1.0,
       "clips": [{"id": "v_1", "segment": "s_1", "take": "9f2c...", "start_us": 0,
                  "tempo": 1.0, "gain_db": 0.0, "trim_in_us": 0, "trim_out_us": null,
                  "fade_in_us": 15000, "fade_out_us": 15000, "anchor_mode": "video|free"}]},
      {"id": "sub", "kind": "subtitle", "muted": false, "locked": false, "hidden": false,
       "clips": [{"id": "t_1", "segment": "s_1", "linked": true, "start_us": 0, "end_us": 6000000,
                  "text_override": null, "style": "default", "pos_override": null}]}
    ],
    "markers": [{"id": "mk_1", "t_us": 12000000, "label": "str"}],
    "in_us": null, "out_us": null
  },
  "subtitle_styles": {
    "default": {"preset": "bold_yellow", "font": "Kantumruy Pro", "size_px": 48, "max_chars": 32,
                "color": "#FFFFFF", "past_color": "#FFFFFFB0", "highlight": "#FFD60A",
                "outline": true, "outline_px": 3, "shadow_px": 2, "box": false, "box_opacity": 0.70,
                "pos": [0.50, 0.68], "karaoke": true, "bold_highlight": true}
  },
  "export": {"filename": "str", "quality": "original|1080p|720p", "burn_subs": true, "srt": true,
             "keep_original_audio": true, "voice_boost": 1.0, "hw_accel": "auto|cpu", "range": "all|inout",
             "last_output": "/abs/out.mp4"},
  "ui": {"playhead_us": 0, "zoom_px_per_s": 80.0, "scroll_us": 0, "panel_sizes": {}, "left_tab": "script"}
}
```

Style fields follow the design's Style inspector (06a): font size, characters per line, colour, highlight, outline, box opacity, position and X/Y. `shadow_px`, `past_color` and `bold_highlight` have no control in the design; they are set by the presets. A migrated project gets today's values (`video_processor.py:71-98`), so it renders the same.

### 3.3 Time mapping

- **Video track.** An ordered list of clips with no overlaps. Gaps are allowed and render as black plus silence. Timeline length = end of the last video clip.
- **Timeline to source:** `t -> (clip, media, src_us)` with `src_us = clip.src_in_us + (t - clip.start_us)` inside the clip; otherwise `None` (a gap). Speed is fixed at 1.0 in MVP.
- **Source to timeline:** `(media, src_us) -> [t...]`. There can be several results; the clip that held the anchor when it was set wins.
- **Anchored voice clips** (`anchor_mode = "video"`) are positioned by their segment's anchor. After a video edit, the start becomes `source_to_timeline(anchor)` plus the policy's push offset. If the anchor was cut out, the clip is **orphaned**: it stays at the cut point, is flagged, and is never deleted automatically.
- **Moving a voice clip by hand** re-anchors it. Dropping it in a gap makes it `free`.
- **Free clips** keep `start_us`. Ripple edits shift them only if they start after the edit point.
- **Linked subtitle clips** take their span from the voice clip's laid-out audio. Unlinking freezes it.
- **Ripple delete `[a, b)`** removes or trims video clips and shifts later ones by `-(b - a)`. Then it re-resolves anchored voice clips and shifts free clips and markers after `b`.
- **Split at `t`** produces two clips meeting at the frame-snapped `t`.

### 3.4 Segment status (derived, not stored)

| Status | Rule | Design label (component sheet) |
|--------|------|--------------------------------|
| `draft` | The voice clip has no take. | ព្រាង |
| `generating` | A job for `spec_hash(segment)` is queued or running. | កំពុងផលិត n% |
| `ready` | `clip.take == spec_hash(segment)` and the file exists. | រួចរាល់ (the clip shows the audio length, for example 9.4s) |
| `stale` | `clip.take` is set but differs from `spec_hash`. | ត្រូវផលិតឡើងវិញ |
| `error` | The last job failed; `last_error` is set. | បរាជ័យ · សាកម្តងទៀត |
| `overflow` | Audio exceeds the policy (fit needs tempo above 1.35) or runs past the timeline end. Shown on top of `ready`. | លើសពេល (striped tail past the slot) |

`spec_hash = sha256(canonical_json({engine, voice_id, text_nfc, speed (2 dp), pitch, ref_audio_sha256, prompt_text, steps, engine_rev}))[:24]`. Because the hash depends only on the spec, undoing a text edit makes the segment `ready` again without synthesis.

### 3.5 On-disk layout and saving (approved: per-user data folder)

```
DATA_DIR/projects/<id>/
  project.json            # atomic: write .tmp, fsync, os.replace
  project.bak.json        # last good save
  project.autosave.json   # every 5 s while dirty; removed on clean save
  .lock                   # pid + host + timestamp
  audio/<tts_hash>.wav    # immutable takes, 48 kHz mono s16
  cache/                  # proxy, thumbnails, peaks, narration master, preview.edl, preview.ass (deletable)
DATA_DIR/projects.json    # library index (v1 file, kept), plus "v2": "projects/<id>/project.json"
```

- The source video stays where the user keeps it; only its path and fingerprint are stored.
- **Recovery.** If the autosave is newer than `project.json`, the editor offers to restore it.
- **Take clean-up.** A take is kept while the current state or the undo stack references it, then for 14 more days. The global `tts_cache` stays a cache only.
- **Portable mode.** Projects go under `<legacy_root>/data/projects/`.

### 3.6 Relink media

This is triggered when a media file is missing on open, and also from the Media panel ("រកឯកសារវិញ (Relink)").

1. On open, every `media.path` is checked. A missing file sets `status: "missing"`. The project still opens: timeline, script, takes and subtitles all work, and video clips draw with a red "missing" pattern. Preview and export are blocked until relink, with a banner above the preview: `រកមិនឃើញវីដេអូដើម · Relink`.
2. `RelinkMediaDialog` shows the old path, file size and duration, and offers "Choose file..." and "Search folder...".
3. Candidates are matched in this order:
    - same file name and `size`, then the head/tail SHA-256 must match (accepted silently);
    - same `duration_us` within one frame plus same resolution (accepted after the user confirms "this looks like a different file with the same length");
    - anything else is refused with the reason shown.
4. Batch relink: once one file is relinked from folder A to folder B, other missing media are tried under B with the same relative names.
5. On accept, the command updates `path` and `fingerprint` (undoable). Derived files are kept if the head/tail hash matches, otherwise rebuilt in the background.
6. In the CTk app, opening a v1 project with a missing video keeps today's behaviour. Relink is editor-only.

### 3.7 v1 -> v2 migration

Lazy when a v1 project opens in the editor, plus a one-time bulk pass behind a menu action. It is idempotent and copies data; it never deletes v1 data.

1. Back up `projects.json` to `projects.v1.bak.json` once.
2. For each record without a `v2` key: create `projects/<id>/` and keep the v1 id.
3. **Media.** Probe `video_path`. If the file is missing, set `status: "missing"` (relink later, 3.6).
4. **Settings.**
    - `default_voice` comes from the label: text containing `Clone` maps to `voxcpm` + the profile matched by name (as at `studio_tab.py:3844-3853`); `ស្រីមុំ` or `sreymom` maps to `edge/sreymom`; anything else to `edge/piseth`.
    - `default_speed` is the stored `speed` when 0a-8 saved one, otherwise `config.speech_speed x tone.rate_mult`.
    - `default_pitch` comes from the tone preset.
5. **Segments.** Each non-empty v1 segment becomes one segment, with `anchor.src_us = parse(start)`. After 0a-2, times are `MM:SS.cc`; older records are `MM:SS`.
6. **Timeline.**
    - Video: one clip `[0, duration]`.
    - Voice: one clip per segment at `parse(start)`.
    - Subtitles: one clip per segment at `[parse(start), parse(end)]`, linked.
    - `timing_policy: "push"` (approved) to reproduce v1 output.
7. **Audio recovery.** Recompute the v1 cache key exactly as `_compute_cache_key` does (`vocpm_service.py:360-382`). On a hit, copy the file into `audio/<v2 hash>.wav` and the segment is `ready`. On a miss, it is `draft`.
8. **Subtitle style** comes from the `studio_sub_*` config keys (`config.py:29-35`); export settings from `studio_vdo_quality`, `studio_aspect_ratio` and `studio_voice_boost`.
9. Write atomically, then add the `v2` key to the index record. v1 fields stay for the CTk app.
10. A failure on one record is logged; that project stays v1.

---

## 4. Design-to-component map

Source of truth: `docs/editor-redesign/design/editor-*.html` and `editor-components.html`. All values below come from those files.

### 4.1 Screens and states

| Design file | Screen or state | Qt implementation | Phase |
|-------------|-----------------|-------------------|-------|
| `editor-01-empty` | Empty project:<br>• Media panel with a dashed Import button and the formats hint<br>• "ជំហានចាប់ផ្តើម" with 3 numbered step cards<br>• Preview drop zone (640x360, dashed border, "អូសវីដេអូមកទីនេះ", "ជ្រើសរើសវីដេអូ")<br>• Project inspector<br>• Timeline placeholder "Timeline នឹងបង្ហាញនៅទីនេះ ..." | `MediaPanel.EmptyState`, `StepCard`, `DropZone(QFrame)` accepting drag-and-drop, `ProjectInspector`, `TimelineEmptyState` | 1 |
| `editor-02-generating` | Generating. AI panel:<br>• topic input and tone chips<br>• progress card: Analyze done "0:14", Script 9/14 with bar, Voices 4/14 with bar<br>• hint "អ្នកអាចមើល ឬកែឃ្លាដែលរួចរាល់បាន ..." and a Stop button<br><br>Elsewhere:<br>• preview status chip "AI កំពុងសរសេរស្គ្រីប និងផលិតសំឡេង…"<br>• timeline banner "AI បានសរសេរ 9/14 ឃ្លា · អ្នកអាចកែបានភ្លាម" with "លាក់"<br>• toolbar status "សំឡេង 4/14 រួចរាល់ · កំពុងផលិត #5, #6"<br>• the Segments tile shows a "កំពុងផលិត" count | `AIPanel`, `ToneChips`, `GenerationProgressCard` with `StageRow` x3, `PreviewStatusChip`, `TimelineBanner`, `TimelineToolbar.status` | 3 |
| `editor-03-main` | Editor main state:<br>• segment selected in the Script list (row bg `#221F3D`, 3 px accent left border)<br>• Segment inspector<br>• all clip states on VOICE<br>• video split into Clip A / Clip B<br>• ORIGINAL AUDIO lane "សំឡេងដើម · Duck 15%"<br>• playhead | full layout (4.2) | 1-3 |
| `editor-04-trim-split` | Trimming + split:<br>• Video clip inspector (thumbnail strip, In/Out inputs, duration, original volume slider 15%, Duck checkbox, Split + Delete)<br>• snap guide with chip "Snap · 00:46.00 (+1.00s)"<br>• trim edge line<br>• toast "បានបំបែកឃ្លីបនៅ 00:48.00 (Split)" with "មិនធ្វើវិញ (Undo)" | `VideoClipInspector`, `SnapGuideItem` + `SnapChipItem`, `TrimHandle`, `Toast` | 2 |
| `editor-05-reedit` | Re-edit one segment:<br>• focused textarea (accent border)<br>• amber hint "អត្ថបទបានកែ · សំឡេងចាស់ត្រូវផលិតឡើងវិញ"<br>• status pill "កំពុងផលិត 45%"<br>• audio-length tile "—"<br>• Regenerate button as a progress bar "កំពុងផលិតឡើងវិញ… 45%"<br>• toolbar "កំពុងផលិត #3 ឡើងវិញ · 3 ឃ្លាត្រូវការសំឡេង"<br>• toast "... ឃ្លាផ្សេងមិនប៉ះពាល់" with "បោះបង់" | `SegmentInspector` states, `ProgressButton`, `StaleHint` | 3 |
| `editor-06a-subtitle-16x9` | Subtitle studio 16:9:<br>• Subtitle panel with a 2-column preset grid (Clean, Bold Yellow, Box Pill, TikTok Center, Karaoke; sample text "សួស្តី")<br>• drag hint<br>• preview with action-safe and title-safe guides and an "Action safe" label<br>• subtitle box with side handles and the chip "Y 68% · ក្រោម"<br>• Style inspector<br>• safe-area toggle active | `SubtitlePanel`, `PresetCard`, `SubtitleOverlay` (drag, handles, Y chip), `SafeAreaGuides`, `SubtitleStyleInspector` | 4 |
| `editor-06b-subtitle-9x16` | The same at 9:16: preview frame 248x440, size 52, "Y 58% · កណ្តាល" | `preview_graph` 9:16 canvas emulation | 4 |
| `editor-07a-export` | Export dialog (modal, 560 px wide, scrim `rgba(8,8,10,0.72)`):<br>• file name, Quality select "1080p · High (H.264)", Aspect segmented, Burn subtitles and Save SRT checkboxes<br>• Range radios "ទាំងមូល 04:21.00" / "In / Out 00:12–01:40"<br>• footer: progress text "កំពុង Render… ជំហាន 3/3 បញ្ចូលអក្សររត់", "64% · នៅសល់ 00:41", 6 px bar, Cancel, disabled "កំពុងនាំចេញ…"<br>• the Export panel behind it shows Quality, Encoder "VideoToolbox GPU", "Burn-in + SRT" | `ExportDialog(QDialog)`, `ExportPanel` summary | 5 |
| `editor-07b-video-ready` | Video ready (modal, 480 px):<br>• green check circle, title "វីដេអូរួចរាល់ហើយ (Video ready)"<br>• file card (thumbnail 96x54, name, "04:21 · 1920×1080 · 62.8 MB · + SRT", "ចំណាយពេល 1 នាទី 52 វិនាទី")<br>• "បើកវីដេអូ (Open video)", "បើក Folder", "បិទ (Close)" | `VideoReadyDialog` | 5 |
| `editor-08-shortcuts` | Shortcut overlay "ផ្លូវកាត់ក្តារចុច (Shortcuts)", "ចុច ? ដើម្បីបើក / បិទ", groups:<br>• ចាក់ (Playback): Space, J/K/L, ← →, I/O<br>• កែ (Editing): S, Delete, Shift+Delete, R, M<br>• Timeline: + −, Shift+Z, N<br>• កម្មវិធី (App): Ctrl/⌘+Z, Ctrl/⌘+Shift+Z, Ctrl/⌘+E | `ShortcutsOverlay` built from the `shortcuts.py` registry, so it cannot drift | 1 |

### 4.2 Layout (1440x900 artboard)

| Region | Size | Background | Contents |
|--------|------|------------|----------|
| Top bar | height 48, padding 0 12, gap 8, bottom border | `bg.surface` | (1) Projects link "គម្រោង (Projects)" (ghost, 32 h)<br>(2) divider (1x20)<br>(3) title input (240x32, 14/600, transparent border until hover/focus)<br>(4) save state "បានរក្សាទុក (Saved)" / "កំពុងរក្សាទុក…"<br>(5) Undo/Redo icon buttons (32x32; disabled colour `text.disabled`)<br>(6) **aspect segmented control** Original / 16:9 / 9:16 (this is the "preset" control)<br>(7) "?" shortcuts button (32x32, bordered)<br>(8) primary "នាំចេញ (Export)" |
| Work area | height 536 | `bg.app` | rail, left panel, preview, inspector |
| Rail | width 56, padding 8 0, gap 4 | `bg.surface` | `IconTab` 48x52, radius 6, icon 18 + label 10 px:<br>មេឌៀ · ស្គ្រីប · AI · សំឡេង · អក្សររត់ · នាំចេញ<br>States: selected `accent.soft.bg`/`accent.soft.fg`, hover `bg.hover`, default `text.secondary` |
| Left panel | width 300 | `bg.panel` | header 44 (title 14/600 + meta 12 `text.secondary`, bottom border), then the panel body |
| Preview | remaining width (764 at 1440) | `bg.app` | frame centred (724x407 at 16:9; 248x440 at 9:16), radius 4<br>Transport bar 48 (`bg.timeline`, top border): timecode `01:02.12 / 04:21.00` (mono 13, total in `text.tertiary`), previous frame, round Play (36, `text.primary` fill with dark icon), next frame, safe-area toggle, "Fit" |
| Inspector | width 320, left border | `bg.panel` | header 44 (title 14/600 + status pill), body padding 14-16, gap 12 |
| Timeline | height 316, top border | `bg.timeline` | 5 px resize handle at the top edge<br>Toolbar 40 (`bg.surface`): Select, Split, Delete "លុប", Ripple, divider, Snap toggle, zoom slider (120) between −/+ icons, then right-aligned status text (`status.stale.fg`, 13) and a small primary button "ផលិតទាំងអស់ (Generate all)"<br>Header column 140 (`bg.surface`)<br>Ruler 28 (`bg.panel`; major tick 12 px with a mono 12 label, minor tick 6 px)<br>Tracks top-down: **SUB 44 · VOICE 64 · VIDEO 68 · ORIGINAL AUDIO 44**, separated by `border.subtle` |

`EditorWindow` uses one vertical `QSplitter` (work area / timeline) and one horizontal `QSplitter` (left panel / preview / inspector). The rail is fixed. Minimum sizes come from the artboard: left 260, inspector 300, preview 480, timeline 220. Sizes are saved in `editor_prefs.json`.

### 4.3 Component map

| Design component | Qt class | Visual spec (tokens in 4.4) |
|------------------|----------|-----------------------------|
| Primary button | `PrimaryButton(QPushButton)` | 32 h, radius 6, `accent`, white 13/600<br>hover `accent.hover`<br>focus ring 2 px `bg` gap + 2 px `accent.focus`<br>disabled `bg.disabled`/`text.tertiary` |
| Secondary button | `SecondaryButton` | 32 h, 1 px `border.strong`, transparent<br>hover `bg.hover` + `border.hover`<br>disabled `border.default`/`text.disabled` |
| Ghost / tool button | `ToolButton(QToolButton)` | 28 h, `text.icon`<br>hover `bg.hover`<br>active `bg.active` + inset 1 px `accent`<br>disabled `#5F5F6A` |
| Danger button | `DangerButton` | 1 px `#5C2A2A`, text `#FCA5A5`<br>hover border `#EF4444`, bg `#3A1515`, text `#FECACA` |
| Text input | `LineEdit(QLineEdit)` | 34 h (32 in the inspector), `bg.input`, 1 px `border.default`, radius 6, padding 0 10, 14 px<br>focus border `accent` + 3 px ring `rgba(109,93,252,0.25)`<br>disabled `bg.panel`/`#23232A`/`text.disabled`<br>timecode fields use mono 13 |
| Select | `ComboBox(QComboBox)` | same as input, 13 px |
| Slider + value | `ValueSlider` (QSlider + mono label, for example "1.06×", "15%") | groove `bg.active`, handle and fill `accent` |
| Toggle | `Toggle(QAbstractButton)` | 34x20 pill<br>on: `accent` with a white knob<br>off: `#3A3A44` with knob `text.secondary` |
| Checkbox | `QCheckBox` (QSS) | 16x16, used in the inspector and dialogs |
| Segmented control | `Segmented(QWidget)` with `QButtonGroup` | container `bg.input`, 1 px `border.default`, radius 8 (6 when small), padding 2<br>selected segment `bg.active` 600<br>Used for aspect, timing policy (Fit to slot / Push next / Allow overlap) and subtitle position (លើ / កណ្តាល / ក្រោម) |
| Icon tab (rail) | `IconTab` in `RailBar` | see 4.2 |
| Status pill | `StatusPill(QLabel)` | 12 px, radius 999, padding 0 8, 1 px border; per-status colours in 4.4 |
| Script row | `SegmentListView(QListView)` + `SegmentDelegate` | padding 8 16, bottom border `border.subtle`<br>meta line: `#n`, start time (mono 12 `text.secondary`), status pill<br>text 14 `text.primary`, Khmer line height 1.75<br>selected: bg `#221F3D` + 3 px `accent` left border |
| Inspector text area | `KhmerTextEdit(QPlainTextEdit)` | `bg.input`, radius 6, padding 8 10, 15 px, line height 1.75<br>focused border `accent` |
| Stat tile | `StatTile` | `bg.surface`, 1 px border, radius 6, padding 6 8<br>label 12 `text.secondary`, value mono `text.primary`<br>Used for start / end / audio length, and for the 2x2 Segments tiles (count 16/700 in the status colour) |
| Progress button | `ProgressButton` | 36 h, bg `status.generating.bg`, fill `status.generating.border`, label "កំពុងផលិតឡើងវិញ… 45%" |
| Progress bars | `ProgressBar` | determinate 6 h (`bg.active`/`accent`)<br>segment 4 h (`#16264A`/`#3B82F6`) + 16 px spinner |
| Tone chip | `Chip` | 28 h pill, 13 px<br>selected `accent.soft.bg` + `accent` border + `accent.soft.fg` |
| Preset card | `PresetCard` | padding 6, radius 8, `bg.surface`, 1 px border<br>selected 2 px `accent`<br>sample 52 h on `#3A3F4A`, rendered with the style's real font and colours |
| Colour swatch | `Swatch` | 28x28, radius 6, 1 px `border.strong`<br>text colours: White `#FFFFFF`, Yellow `#FFD60A`, Cyan `#5EEAD4`, Pink `#F9A8D4`, Black `#111111`<br>highlight colours: `#6D5DFC`, `#22C55E`, `#F97316` |
| Toast | `Toast` (frameless, in `toasts.py`) | anchored bottom-right of the preview (20 px from the inspector, 18 px above the timeline)<br>`bg.hover`, 1 px `#3A3A44`, radius 8, padding 10 12 10 14, 8 px dot in the kind's colour, action link `accent.link` 600<br>error kind: `#2A1717`/`#5C2A2A`<br>auto-hides after 6 s; the action stays reachable through the undo stack |
| Modal dialog | `Dialog(QDialog)` + `Scrim` | scrim `rgba(8,8,10,0.72)`; dialog `bg.surface`, 1 px border, radius 8<br>header 52 (title 16/700, close 30x30); footer with a top border |
| Track header | `TrackHeaderWidget` | name 12/700 uppercase, letter-spacing 0.04 em, `text.icon`<br>3 icon buttons 22x22 (lock, mute, hide) in `text.tertiary`<br>active state chip, for example Muted `#3A2C0C`/`#FCD34D` |
| Ruler | `RulerWidget` | see 4.2; ticks every 5 s at the default zoom, density chosen by zoom |
| Playhead | `PlayheadItem` | 1 px `#EF4444` line + 13x14 pentagon head; mono 11 `#FCA5A5` time label while dragging |
| Voice clip | `VoiceClipItem(QGraphicsObject)` | inset 5 px, radius 4, padding 4 8<br>first line: status dot 7, `#n`, label (duration or status text)<br>body: waveform drawn from the take peaks in the status waveform colour<br>generating: left-to-right fill<br>overflow: red border + striped tail item past the slot |
| Subtitle clip | `SubClipItem` | `#2A2552` / `#5144C9` / text `#E4E0FF` 12 px, elided |
| Video clip | `VideoClipItem` | inset 4 px, 1 px `border.strong`, thumbnails from the sprite with 2 px gaps<br>label chip 11 px on `rgba(15,15,17,0.8)`, for example "Clip A · 00:00–00:48" |
| Original audio lane | `OrigAudioLaneItem` | `#16302A` / `#2E6B5A`, waveform `#4FB39A`, label "សំឡេងដើម · Duck 15%" |
| Selection | on any clip item | 2 px `#FFFFFF` border + 6 px white trim handles at both ends |
| Snap guide | `SnapGuideItem` + `SnapChipItem` | dashed 1 px `accent.link`; chip `accent` with white mono 12 "Snap · 00:46.00" + delta in `accent.link` |
| Safe-area guides | `SafeAreaGuides` (painted in `SubtitleOverlay`) | action safe 5% (dashed `rgba(109,93,252,0.9)`, label "Action safe"), title safe 10% (dashed `rgba(255,255,255,0.7)`) |
| Subtitle drag box | `SubtitleOverlay` | 1.5 px `accent` box, radius 4, white 8x8 side handles, chip "Y 68% · ក្រោម" above it |

Items and states with **no screen in the design**, specified from the component sheet:

| Item | Specification |
|------|---------------|
| Voice panel (rail item សំឡេង) | Standard/clone `Segmented`; voice list rows with a preview play button; speed `ValueSlider`; VoxCPM engine status line; "ប្រើសម្រាប់ឃ្លាដែលបានជ្រើស" (apply to selected segments). |
| Media panel with items | Rows with a thumbnail 64x36, name, duration and resolution; `status` pill for indexing (with % progress), missing (red) or ready. |
| Script search (approved, D12) | A search icon in the panel header that expands into a `LineEdit` (240 wide, placeholder "ស្វែងរក (Search)"). Typing filters the rows (case-insensitive substring over Khmer text and the English note; matches highlighted in `accent.soft`); a counter shows "3/12". Enter / Shift+Enter jump to the next / previous match, selecting the segment and moving the playhead to its start. Esc clears and collapses. Shortcut Ctrl/⌘+F, active while the editor has focus. Filtering never changes the timeline or the undo stack. |
| Relink banner and dialog | 3.6; uses `Dialog`, danger and primary buttons. |
| Recovery dialog | `Dialog` with the text "មានការកែប្រែមិនទាន់រក្សាទុក ពីម៉ោង ...", buttons "Restore" (primary) and "Discard" (danger). |
| libmpv-missing banner | 5.6. |
| Issues | The Segments tile "បញ្ហា (Error/Overflow)" opens a popover listing those segments; clicking a row selects the clip. |
| Markers and In/Out on the ruler | Marker: 8 px `accent` triangle on the ruler + 1 px line through the tracks. In/Out: `accent` at 15% opacity over the ruler between I and O. |
| Multi-select inspector | Count + shared fields (voice, speed, timing policy) + Delete. |
| Export failure | Error toast + dialog footer with the FFmpeg message and "សាកម្តងទៀត". |
| Projects home | Phase 6a, when Library moves to Qt. The `option-b-*` dark mockups are reference only. |

The shortcut overlay lists only what the design shows. Shift+←/→ (1 s), Ctrl/⌘+S, Ctrl/⌘+B, Ctrl/⌘+F (script search), Enter/Esc and `?` also work and are listed in the Guide.

### 4.4 Theme tokens (`ui_qt/theme/tokens.py`)

| Token | Value | Used for |
|-------|-------|----------|
| `bg.app` | `#0F0F11` | window, preview area |
| `bg.surface` | `#1B1B1F` | top bar, rail, toolbars, cards, dialogs, track headers |
| `bg.panel` | `#17171B` | left panel, inspector, ruler, disabled inputs |
| `bg.timeline` | `#141417` | timeline area, transport bar |
| `bg.input` | `#0F0F11` | inputs, segmented containers |
| `bg.hover` | `#232329` | hover, toasts |
| `bg.active` | `#2C2C33` | pressed/selected tool, selected segment, progress groove |
| `bg.disabled` | `#3A3A44` | disabled primary, toggle off |
| `border.default` | `#2C2C33` | panel and input borders |
| `border.subtle` | `#23232A` | list and track separators |
| `border.strong` | `#4A4A55` | secondary buttons, video clips, ruler ticks |
| `border.hover` | `#5F5F6A` | secondary hover |
| `text.primary` | `#EDEDF0` | body text |
| `text.secondary` | `#A1A1AA` | labels, meta, inactive tabs |
| `text.tertiary` | `#8E8E99` | total time, track header icons |
| `text.icon` | `#C8C8D0` | tool buttons, track names |
| `text.disabled` | `#6B6B76` | disabled text, redo when empty |
| `accent` | `#6D5DFC` | primary, focus, selection, snap chip |
| `accent.hover` | `#8173FF` | primary hover |
| `accent.focus` | `#A99FFF` | focus ring |
| `accent.soft.bg` / `accent.soft.fg` | `#2A2552` / `#D9D4FF` | selected rail tab, Snap on, chips, position selected |
| `accent.row` | `#221F3D` | selected script row |
| `accent.link` | `#C9C2FF` | toast actions, snap guide |
| `sub.clip` (bg / border / fg) | `#2A2552` / `#5144C9` / `#E4E0FF` | subtitle clips |
| `orig.lane` (bg / border / wave) | `#16302A` / `#2E6B5A` / `#4FB39A` | original audio lane |
| `playhead` | `#EF4444` (label `#FCA5A5`) | playhead |
| `scrim` | `rgba(8,8,10,0.72)` | modal backdrop |
| `status.draft` | bg `#26262C`, border `#55555F`, dot `#A1A1AA`, fg `#C8C8D0` | |
| `status.stale` | bg `#3A2C0C`, border `#F59E0B`, fg `#FCD34D`, wave `#C9922A` | |
| `status.generating` | bg `#16264A`, border `#3B82F6`, fg `#93B8FF`, fill `rgba(59,130,246,0.28)` | |
| `status.ready` | bg `#15321F`, border `#2F8F55`, dot `#22C55E`, fg `#86EFAC`, wave `#4ADE80` | |
| `status.error` | bg `#3A1515`, border `#EF4444`, fg `#FCA5A5` | |
| `status.overflow` | ready body with border `#EF4444`; tail stripes 135° `#EF4444` / `#4A1515`, dashed white boundary | |
| `space` | 2, 4, 6, 8, 10, 12, 16, 20, 24, 32 | 8 px grid with 2/4/6 for tight groups |
| `radius` | 3 (small chips), 4 (clips, inner segments), 6 (buttons, inputs, tiles), 8 (cards, dialogs, segmented), 999 (pills), 50% (round) | |
| `type.size` | 10 rail labels · 11 clip chips · 12 meta, labels, timeline · 13 body, buttons · 14 list text, panel titles · 15 inspector text · 16 dialog title · 18 drop-zone title · 20 success title | |
| `type.weight` | 400, 600, 700 | |
| `type.leading` | Khmer body 1.75 (26 px at 14-15 px); single-line UI 1.2-1.4 | |
| `font.ui` | Inter, with Khmer falling back to Hanuman | |
| `font.km` | Hanuman (400, 700) | |
| `font.mono` | JetBrains Mono (400, 500): timecodes, durations, counters, keycaps | |

**Qt notes.**

- `qss.py` renders the QSS from the tokens with `string.Template` and sets a matching `QPalette`.
- `QGraphicsItem`s read the tokens directly.
- Fonts use `QFont.setFamilies(["Inter", "Hanuman"])`, so Latin text renders in Inter and Khmer in Hanuman.
- QSS has no line-height. `KhmerTextEdit` and `SegmentDelegate` set it with `QTextBlockFormat.setLineHeight(175, ProportionalHeight)` and `QTextLayout` leading.
- Row heights are measured from the font metrics, not hard-coded, because Hanuman has tall stacks.

### 4.5 Khmer text and fonts

- **Bundled UI fonts:** Inter, Hanuman (400/700) and JetBrains Mono (400/500), as specified by the design, plus the existing Khmer OS Battambang for the CTk app. All are registered with `QFontDatabase.addApplicationFont`; the smoke test fails if any returns -1.
- **Subtitle font.** The design's preview text inherits the UI font, so the design does not fix a subtitle font. The subtitle default stays **Kantumruy Pro** so exports look as they do today. **Kantumruy Pro Bold** is added so `\b1` uses real bold glyphs (F21). Hanuman is for the UI only and is not offered as a subtitle font (D11). Preset cards and the preview render with the style's real font, so what you see is what is exported.
- **Shaping.**
    - Qt shapes Khmer with HarfBuzz on all platforms. Test T-K1 compares a fixed sample (coeng stacks, ៀ, ោ, ុំ) laid out with `QTextLayout` against stored glyph counts and a golden image.
    - Export keeps `ass=...:fontsdir=...:shaping=complex`.
    - mpv uses `sub-ass-shaper=complex`, `sub-fonts-dir=<assets/fonts>` and `embeddedfonts=yes`.
    - ASS sets `WrapStyle: 2` with explicit `\N`, so libass never chooses line breaks.
    - Golden test T-S5 compares preview and export frames.
- **Input.** Qt's native IME (Windows NiDA, macOS Khmer). Shortcuts are disabled while a text field has focus.

---

## 5. libmpv integration

### 5.1 Embedding

- **Render API on both platforms.** `MpvWidget(QOpenGLWidget)` creates `mpv.MPV(vo="libmpv", hwdec="auto-safe", keep_open="yes", hr_seek="yes")`. In `initializeGL` it builds `MpvRenderContext(mpv, "opengl", opengl_init_params={"get_proc_address": ...})` from `QOpenGLContext.currentContext().getProcAddress`.
- **Painting.** `paintGL` renders into `defaultFramebufferObject()`.
- **Update callback.** It runs on mpv's thread and only queues `update()` on the widget.
- **Why the render API.** It lets Qt overlays (subtitle drag box, safe areas) composite on top, and it behaves the same on Windows and macOS. A `wid` path stays on Windows behind a setting, for broken GL drivers.
- **Locale.** After `QApplication`, call `locale.setlocale(locale.LC_NUMERIC, "C")`, as libmpv requires.
- **Properties.** `time-pos`, `pause`, `duration`, `eof-reached` and `estimated-vf-fps` are observed. `PlayerController` throttles them to about 30 Hz and emits `positionChanged(int us)`.

### 5.2 Proxy playback and seeking

- **Proxy.** 720p H.264 (`-g 15 -bf 0 -tune fastdecode -crf 23`, AAC 128 kb/s, CFR at the source's average fps), made with `detect_hardware_encoder()` and CPU fallback. Export always uses the original source.
- **Seeking.** `absolute+keyframes` while scrubbing (one seek in flight). `absolute+exact` on release, for frame steps and for arrow keys.
- **Cuts in preview.** The preview plays an mpv EDL generated from the video track (`cache/preview.edl`, `# mpv EDL v0`, one `%len%path,start=S,length=L` line per clip on the proxy). mpv time then equals timeline time. Gaps use a black/silent filler clip.
- **Reload after edits.** After an edit, the EDL is rewritten and reloaded at the playhead; while playing, this waits for 250 ms of edit idle.

### 5.3 Live subtitles

- `subtitle_renderer` writes `cache/preview.ass` in timeline time at the export canvas `PlayRes`, through the same code path as export.
- The player runs `sub-add <file> select` once, then `sub-reload` after changes, debounced to 150 ms. Budget: visible in under 300 ms.
- **Canvas match.** When the export aspect differs from the source (16:9 pad, 9:16 blur-fill), mpv applies the same transform with `vf=lavfi=[...]` at proxy resolution. The 9:16 preview of `editor-06b` then shows the real export canvas.

### 5.4 A/V sync with narration (preview mixing)

1. `narration_mixer` renders `cache/narration_preview.wav` (48 kHz mono) in timeline time.
2. mpv adds it with `audio-files-append` and mixes it with a `lavfi-complex` graph that matches the export chain, so ducking in preview matches export:

    ```
    [vid1]null[vo];
    [aid1]volume=<orig_gain>[bg];
    [aid2]asplit[n1][n2];
    [bg][n1]sidechaincompress=threshold=0.025:ratio=4.5:attack=40:release=260[d];
    [d][n2]amix=inputs=2:normalize=0[ao]
    ```

3. **Incremental mixing.** Regenerating a segment re-renders only its sample range, patches the file through `np.memmap` (fixed-size header), then runs `audio-reload`. Swaps wait for pause, or at most 1 s while playing.
4. **Spike P1-5b** checks that the swap glitch is at most 100 ms. The fallback is a `loadfile` at the playhead.

### 5.5 Native builds and packaging (approved: LGPL libmpv on both platforms, macOS 12+, Apple Silicon only for the beta)

| Item | Windows x64 | macOS arm64 |
|------|-------------|-------------|
| libmpv | `libmpv-2.dll`, **built by us in CI**: mpv `-Dgpl=false`, cross-compiled with mingw-w64 from pinned sources (script under `packaging/thirdparty/`, derived from the mpv-winbuild-cmake approach with GPL packages removed) | `libmpv.2.dylib` + dependent dylibs, **built by us in CI** with `MACOSX_DEPLOYMENT_TARGET=12.0`, mpv `-Dgpl=false` |
| FFmpeg libs used by libmpv | Shared `avcodec`/`avformat`/... built **without** `--enable-gpl` and `--enable-nonfree` (no x264, x265, fdk-aac). Deps: libass (ISC), HarfBuzz (MIT), FreeType (FTL), FriBidi (LGPL), libplacebo (LGPL), zlib, uchardet (MPL) | same |
| FFmpeg CLI (export, proxy, probe) | Separate `ffmpeg.exe` **built by us** from the same FFmpeg source, with `--enable-gpl --enable-libx264 --enable-libass --enable-libharfbuzz --enable-libfreetype`, statically linked, run only as a subprocess. Replaces the imageio-ffmpeg binary in release builds (F33); imageio-ffmpeg stays a development fallback | same, plus VideoToolbox |
| Licence gate in CI | Fails the build unless:<br>• `avcodec_license()` of the bundled lib (called through ctypes) starts with `LGPL`<br>• `mpv-configuration` contains `gpl=false`<br>• the CLI's `-version` shows the pinned version | same |
| Spec | `binaries`: `libmpv-2.dll` + FFmpeg DLLs at `.`; `ffmpeg.exe` at `tools/`. `os.add_dll_directory(sys._MEIPASS)` before `import mpv` | dylibs to `Frameworks` with `@rpath` install names checked by `otool -L`; `ffmpeg` to `tools/` |
| Installer | Inno Setup copies the tree recursively (no change). Adds `LicenseFile=LICENSE` and installs `licenses\` (section 6.4) | `sign_and_notarize.sh` already signs every Mach-O inside-out. The DMG root gets "Licences" with the notices |
| CI caching | Third-party builds are keyed by the pin file hash and cached; a cache miss rebuilds them (about 30-60 min) | same |
| Python binding | `python-mpv==1.0.8` under its LGPLv2.1+ option, collected as source `.py` (6.2) | same |

Expected size change is about +90-150 MB (PySide6-Essentials modules used plus libmpv and its FFmpeg libs). The own FFmpeg CLI should be smaller than the imageio-ffmpeg binary, because only the libraries we use are enabled. P1-1 reports the real numbers.

### 5.6 Fallback when libmpv fails to load

1. If `import mpv` raises `OSError`/`ImportError`, the editor uses `FallbackPlayer`: QtMultimedia `QMediaPlayer` + `QVideoWidget` on the proxy, with a second `QMediaPlayer` for narration, synced on seek.
2. `SubtitleOverlay` draws the current cue with QPainter. A banner (style of the toast error kind, full width above the preview) reads `Preview ប្រហាក់ប្រហែល - libmpv មិនដំណើរការ` and offers "Render exact frame" (ffmpeg + ASS at the playhead).
3. Cuts are handled by seeking at clip boundaries.
4. Release smoke tests fail if libmpv does not load. The fallback exists for broken end-user GPU setups, not for shipping without libmpv.

---

## 6. Licensing and third-party notices

**Approved policy.**

- The app is proprietary.
- libmpv and the FFmpeg libraries it loads are LGPL builds, dynamically linked.
- The FFmpeg CLI is a separate executable, called through `subprocess`, never linked.
- PySide6 is used under the LGPL with dynamic linking.
- Notices ship in the installer, in the DMG and in an About > Licences screen, with links to the exact sources we ship.

### 6.1 LICENSE (added in this PR)

```
Copyright (c) 2026 Ron Raksmey. All rights reserved.

This software includes third-party components that are licensed under their
own terms. They are listed, with their licences and links to their source
code, in the third-party notices shipped with the application (About >
Licences). Nothing in this notice limits the rights those licences grant you.
```

- The holder is **Ron Raksmey** (D10). `PUBLISHER` ("AI Video Studio") stays the product publisher name used for the install folder, the Windows `CompanyName` and the Inno `AppPublisher`. PR 0a-10 adds `COPYRIGHT_HOLDER = "Ron Raksmey"` to `src/__version__.py` and uses it for the Windows `LegalCopyright`, the macOS `NSHumanReadableCopyright` and the About screen.
- The second paragraph keeps "All rights reserved" from being read as covering the LGPL, MPL and GPL parts. Without it, the LGPL compliance below would be undermined.

### 6.2 Component obligations

| Component | Licence | How it is used | What we must do |
|-----------|---------|----------------|-----------------|
| PySide6-Essentials, shiboken6, Qt 6.12 | LGPL-3.0 (option chosen) | Shared libraries + extension modules in the PyInstaller **onedir** bundle (never onefile, never static) | • Ship the LGPL-3.0 and GPL-3.0 texts.<br>• State the Qt and PySide6 versions and link the exact source releases (`download.qt.io` URLs with SHA-256).<br>• Ship Qt libraries unmodified (any patch would be published).<br>• Users must be able to replace the Qt/PySide6 files in `_internal/PySide6/`. On macOS that breaks our signature, so the Licences screen documents re-signing ad hoc (`codesign --force --deep -s -`).<br>• The EULA must not forbid reverse engineering for debugging such changes. |
| libmpv | LGPL-2.1+ (built with `-Dgpl=false`) | Shared library loaded through ctypes | • Licence text and notice.<br>• Exact source + build scripts + patches published with each release (6.5).<br>• Users can replace the DLL/dylib. |
| FFmpeg libraries (inside the libmpv bundle) | LGPL-2.1+ (no `--enable-gpl`) | Shared libraries used by libmpv | Same as libmpv; the CI licence gate proves the configuration. |
| FFmpeg CLI | GPL-2.0+ (x264) | Separate executable, `subprocess` only, no linking, no shared address space | • GPL text.<br>• Exact corresponding source (FFmpeg, x264 and other enabled libs, configure line, build script) published with each release.<br>• Notice that it is a separate program. |
| python-mpv | GPLv2+ **or** LGPLv2.1+ (we use LGPL) | Pure-Python binding | Collected as `.py` source (PyInstaller `module_collection_mode={"mpv": "py"}`) so it stays replaceable; LGPL text. |
| edge-tts | LGPL-3.0-only AND MIT | Pure-Python package | Collected as `.py` source (`module_collection_mode={"edge_tts": "py"}`), not in the PYZ (F34); licence texts; link to the exact sdist. |
| certifi | MPL-2.0 | `cacert.pem` data file, unmodified | MPL text + link to the source. |
| opencv-python (until Phase 6b) | Apache-2.0, with bundled FFmpeg (LGPL) and Qt-free build | Wheel libraries | Apache text + its bundled third-party notices, copied from the wheel. |
| customtkinter, Pillow, requests, google-genai, aiohttp, numpy, imageio-ffmpeg, platformdirs, Python | CC0/MIT, MIT-CMU, Apache-2.0, Apache-2.0, Apache-2.0 AND MIT, BSD-3 (+ bundled), BSD-2, MIT, PSF-2.0 | Bundled | Licence texts and copyright notices (generated, 6.3). |
| PyInstaller bootloader | GPL-2.0+ with the bootloader exception | Runs the app | The exception allows proprietary apps; include the notice. |
| uv (bundled tool) | MIT OR Apache-2.0 | Separate executable | Licence texts. |
| VoxCPM engine source (bundled data) | Apache-2.0 (verify `VoxCPM/LICENSE`) | Copied out on install | Licence text (already shipped). |
| Fonts: Inter, Hanuman, JetBrains Mono, Kantumruy Pro | SIL OFL-1.1 | Bundled | OFL text + copyright lines. |
| Font: Khmer OS Battambang | to be verified (Khmer OS fonts are commonly LGPL-2.1) | Bundled (CTk UI) | Verify the licence in 0a-10. Replace with an OFL font if the terms are unclear. |

Packages pulled in by the user-installed VoxCPM engine (torch and others) are installed by `uv` from PyPI on the user's machine and are not distributed by us. The engine installer dialog says so.

### 6.3 Generating the notices

- **Python packages.** `pip-licenses==6.0.1` (build-time only) runs in the build environment: `--with-license-file --with-notice-file --with-urls --format=json`.
- **Native components and fonts.** These are listed in `packaging/licenses/manifest.toml`. Each entry gives name, version, licence, upstream URL, exact source archive URL, SHA-256, and the path of its licence file.
- **Generator.** `packaging/make_notices.py` merges both into:
    - `assets/licenses/THIRD_PARTY_NOTICES.md`, the human-readable list;
    - `assets/licenses/texts/<SPDX-id>.txt`, the full licence texts;
    - `assets/licenses/notices.json`, read by the About screens.
- **Licence gate.** The same script fails the build when:
    - a bundled distribution has an unknown licence;
    - a GPL-only licence appears outside the allow-list (the FFmpeg CLI, and the PyInstaller bootloader with its exception);
    - an LGPL Python package is not collected as source;
    - the generated files differ from the committed copy.

### 6.4 Where users see them

- **Windows installer:**
    - `LicenseFile=..\..\LICENSE` (shown before install);
    - `{app}\licenses\` with the notices and texts;
    - a Start-menu entry "Third-party licences".
- **macOS DMG:** a `Licences` folder at the DMG root and the same files in `AI Video Studio.app/Contents/Resources/licenses/`.
- **About > Licences:**
    - CTk app (0a-10): a new section in the Settings tab, built from `notices.json`.
    - Qt app (P1-10): Help > About > Licences, a `QDialog` with a searchable component list, a `QTextBrowser` for the licence text, and buttons that open the upstream URL and the **exact source URL**.

### 6.5 Exact sources

- Each release uploads `third-party-sources-<version>.tar.zst` to the GitHub Release. The repository is public (F35), so the downloads are public. The archive holds:
    - FFmpeg, mpv, libass, HarfBuzz, FreeType, FriBidi, libplacebo and x264 source tarballs, as used;
    - our build scripts, configure lines and any patches;
    - the sdists of edge-tts and python-mpv.
- `notices.json` links each component to that asset (`https://github.com/moeun-samet/AIVideoStudio/releases/download/v<version>/third-party-sources-<version>.tar.zst`) and to its upstream release, with SHA-256.
- Qt and PySide6 are not re-hosted; we link the official source releases for the exact version.
- Releases keep these assets for at least 3 years, as the GPL written-offer period requires.
- **Interim, until P1-1c replaces the binary.** The current imageio-ffmpeg build has no tracked source. 0a-10 ships the GPL text and the binary's version and configure line, links the FFmpeg 9.0 release source and imageio-ffmpeg's binary provenance, and records the gap as a known item. Own builds close it in Phase 1.

---

## 7. Phased roadmap

Effort is in developer-days (d). Each task is about one PR. "Tests" refers to section 8.

### 7.1 Coexistence and cut-over

- **Phases 0a-4:** the CustomTkinter app stays the default shipping UI. Phase 0a fixes ship as a patch release.
- **From Phase 1:** the Qt editor is a separate process of the same executable (`AIVideoStudio --editor [--project <id>]`) behind the `editor_qt_beta` flag (off by default). CTk Studio and Library show `បើកក្នុង Editor ថ្មី (Beta)`.
    - Tk and Qt never share a process.
    - Both processes share `DATA_DIR`; the project `.lock` prevents double-editing.
    - The Qt process reads `config.json` and writes `editor_prefs.json`.
- **End of Phase 5 (parity checklist):** the flag defaults to on, and the CTk sidebar's Studio opens the Qt editor. Classic Studio stays for one release.
- **Phase 6a:** Library, then Settings, Clone and Guide move to Qt, after which the app boots into Qt. **6b** removes CustomTkinter, OpenCV and `khmer_ime.py`.

### 7.2 Phase 0a: quick fixes on the current app, about 2 weeks

Small PRs on the CustomTkinter app. Each PR has a test, and together they ship as one patch release. 0a-1 comes first and creates the seams the tests need, without changing behaviour.

| ID | Bug / task | Change | Files | Test (must fail before, pass after) | Effort |
|----|-----------|--------|-------|-------------------------------------|--------|
| 0a-1 | Testable seams (no behaviour change) | Move the layout maths of the mixer loop into a pure `plan_layout(segments, take_durations_s, rate, video_dur_s) -> [Placement(start_s, tempo, end_s, cut_s)]`. Move the ASS chunker into `build_cues(...)`. `studio_tab` and `video_processor` call them. | `src/services/narration_layout.py`, `src/services/subtitle_cues.py`, `studio_tab.py:3995-4082`, `video_processor.py:104-235`, `tests/conftest.py` | Golden tests pin today's placements and today's ASS bytes for a Khmer fixture (they pass before and after). | 1.5d |
| 0a-2 | Whole-second rounding (F3) | Add `format_timecode_precise()` (`MM:SS.cc`). Use it for synced subtitle times, auto-fit and saved segments. `format_sec_timecode` stays for prompt text. The UI timecode fields accept `.cc`. | `script_utils.py`, `studio_tab.py:4080-4081`, `2088-2105` | ASS event start equals the placed audio start within 10 ms for segments starting at 3.4 s and 7.75 s (today: 3 s and 8 s). | 1d |
| 0a-3 | atempo drift (F5) | The fit budget is measured from the actual (pushed) start to the next segment's desired start minus the 40 ms gap, not from the original slot. | `narration_layout.py` | 5 segments, each 10% over its slot: after the fix every placement ends before the next desired start with tempo ≤ 1.35; before, segment 5 starts > 1 s late. | 0.5d |
| 0a-4 | Silent cut past video end (F6) | The last segment's budget is capped at the video end, so fit applies. Remaining overflow is reported as `cut_s`. Before export, the app shows a warning listing segment numbers and seconds that would be cut, with "Export anyway" / "Cancel". The log records it too. | `narration_layout.py`, `studio_tab.py` (pre-export check) | `plan_layout` on a last segment 3 s longer than the remaining video returns `tempo=1.35` and `cut_s≈0.8`, never silently; a UI-free test of the warning text builder. | 1d |
| 0a-5 | FIFO TTS cache (F15) | On a cache hit, `os.utime(cache_file)` refreshes the mtime, so pruning keeps recently used files. | `vocpm_service.py:441-443`, `463-465` | 181 cache files: hit the oldest, add one → the oldest is still present after pruning. | 0.5d |
| 0a-6 | CPU fallback loses ducking (F11) | The CPU retry tries `use_sidechain=True` first, then `False` only if that fails. | `video_processor.py:535-541` | Monkeypatch `_run_ffmpeg_with_progress` to fail the HW codec: the first CPU attempt's argv contains `sidechaincompress`. | 0.5d |
| 0a-7 | SRT/ASS chunk mismatch (F22) | `generate_srt_file` uses `build_cues` with the same limits as ASS. | `video_processor.py:242-319`, `subtitle_cues.py` | For a Khmer fixture, SRT cue texts and times equal the ASS chunk texts and times one-to-one. | 1d |
| 0a-8 | Speed not saved (F14) | Both `save_project` calls pass `speed=eff_speed`, plus new optional fields `voice_id` and `pitch`. `projects.json` is written atomically (tmp + `os.replace`). | `studio_tab.py:3704`, `4266`; `project_manager.py:38-44`, `55-141` | With `PROJECTS_FILE` patched to a temp path: the saved record has the given speed; a simulated crash between write and replace leaves the old file intact. | 0.5d |
| 0a-9 | Clone daemon not shut down (F18) | `MainWindow._on_close` calls `shutdown_clone_daemon()`; `vocpm_service` also registers it with `atexit`. | `main_window.py:155-163`, `vocpm_service.py:162-165` | A dummy child process stands in for the daemon (`python -c` that exits on the `exit` command): `shutdown_clone_daemon()` ends it within 5 s; `atexit` registration asserted. | 0.5d |
| 0a-10 | Licence compliance for the current app | • LICENSE (this PR)<br>• `make_notices.py` + `manifest.toml` + licence gate<br>• Inno `LicenseFile` + `licenses\`<br>• DMG `Licences`<br>• Settings > About > Licences in CTk<br>• `edge_tts` collected as `.py`<br>• interim FFmpeg source notice (6.5)<br>• verify the Khmer OS Battambang licence | `packaging/make_notices.py`, `packaging/licenses/manifest.toml`, `AIVideoStudio.spec`, `AIVideoStudio.iss`, `make_dmg.sh`, `settings_tab.py`, `assets/licenses/` | T-L1..T-L4; release CI installs the app and checks that the notices files exist in the installed tree. | 2d |

Optional, same size, if wanted in the same patch: F10 (pad the narration in the single-text path) and F23 (white base colour with karaoke off).

### 7.3 Phase 0: Foundation (no UI change), about 3 weeks

| ID | Task | Files | Acceptance criteria | Tests | Effort |
|----|------|-------|---------------------|-------|--------|
| P0-1 | Test harness extensions | `tests/conftest.py`, `tests/fixtures/` (lavfi videos generated at session start, Khmer corpus) | Fixtures build offline on both CI OSes | harness | 0.5d |
| P0-2 | `core/timecode.py` | new; replace the three parsers (F24) | One converter (µs); v1 `MM:SS`, `MM:SS.cc` and `HH:MM:SS` round-trip | T-T1 | 0.5d |
| P0-3 | `core/timeline.py` model + ops | new | Dataclasses + schema validation; split, trim, move, ripple delete, insert gap, re-anchor; time mapping (3.3) | T-T2..T-T6 | 4d |
| P0-4 | `core/commands.py` | new | `PatchCommand`, `Composite`, coalescing, limit 200, clean index | T-U1..T-U4 | 2d |
| P0-5 | `core/project_store.py` | new; `paths.py` adds `PROJECTS_DIR` | Atomic save + `.bak`, autosave, recovery detection, `.lock`, index with additive fields | T-P1..T-P4 | 3d |
| P0-6 | `core/migrate_v1.py` | new | Algorithm 3.7 incl. audio recovery; idempotent; per-record isolation | T-M1..T-M5 | 2d |
| P0-7 | `services/tts_engine.py` | new | `TakeSpec -> tts_hash`; writes `audio/<hash>.wav` at 48 kHz with today's per-line levelling | T-E1..T-E3 | 2d |
| P0-8 | `services/tts_jobs.py` | new | Lanes, priority, dedupe, cancel, retry, events | T-J1..T-J5 | 3d |
| P0-9 | `services/narration_mixer.py` + timing policies | builds on `narration_layout` (0a-1) | `layout(policy)` for fit/push/overlap; summing mix with a limiter for overlap; v1 behaviour = post-0a `push` | T-X1..T-X5 | 2.5d |
| P0-10 | `services/subtitle_renderer.py` | builds on `subtitle_cues` (0a-1) | Styles from the model, `WrapStyle: 2`, `\an2\pos`; compat wrappers keep the CTk output unchanged | T-S1..T-S4 | 1.5d |
| P0-11 | `services/export_jobs.py` (v1 job) + `ffmpeg_runner.py` | new | `NarrationExportJob(settings)` with no widget access; process-tree kill | T-C1 | 3d |
| P0-12 | Wire CTk Studio to the services | `studio_tab.py` (pipeline shrinks from about 490 to about 60 lines) | Same output as the 0a release on the QA script (8.4); takes kept in the project folder; v2 project written next to the v1 record | smoke + manual QA | 3d |

### 7.4 Phase 1: Qt shell, libmpv, own native builds, licences, about 6 weeks

| ID | Task | Files | Acceptance criteria | Tests | Effort |
|----|------|-------|---------------------|-------|--------|
| P1-1a | macOS spike: LGPL libmpv + FFmpeg libs built in CI (target 12.0, arm64), minimal PySide6 window playing a lavfi clip, signed + notarized DMG | `packaging/thirdparty/macos/*`, spec, `build_macos.sh`, `release.yml`, `requirements-qt.txt` | Installed app `--smoke-test` loads libmpv and plays 1 s headless; licence gate passes; `otool -L` clean; runs on macOS 12 | smoke, T-L5 | 4d |
| P1-1b | Windows LGPL libmpv build | `packaging/thirdparty/windows/*`, `build_windows.ps1`, `release.yml` | Same acceptance on the installed Windows build | smoke, T-L5 | 4d |
| P1-1c | Own FFmpeg CLI (GPL, separate executable) on both platforms, replacing the imageio-ffmpeg binary in release builds | `packaging/thirdparty/*/ffmpeg_cli.*`, spec, `ffmpeg_utils.get_ffmpeg_binary` (prefer `tools/ffmpeg`) | Export, proxy and probe unchanged on the QA script; `-version` matches the pin; HW encoders still detected | T-C*, smoke | 3d |
| P1-1d | Third-party source bundle + notices for Qt, libmpv and FFmpeg | `make_notices.py`, `manifest.toml`, `release.yml` (upload `third-party-sources-<v>.tar.zst`) | The release has the source asset; `notices.json` links resolve (CI link check) | T-L1..T-L6 | 1.5d |
| P1-2 | Entry point + flag | `main.py` (`--editor`), `ui_qt/app.py`, `config.py`, CTk launch button | Qt starts with or without `--project`; the lock blocks a second editor; CTk unaffected with the flag off | T-Q1 | 2d |
| P1-3 | Theme tokens, QSS, fonts | `ui_qt/theme/*`, `assets/fonts/` | Tokens 4.4 exactly; Inter/Hanuman/JetBrains Mono/Kantumruy Pro Bold registered; contrast check over text/background pairs | T-K1, T-Q2 | 2d |
| P1-4 | Editor shell layout + empty state (`editor-01`) | `editor_window.py`, `topbar.py`, `panels/rail.py`, `panels/media.py`, `inspector/project.py` | Matches 4.2 at 1440x900 (screenshot compared against the HTML mockup with a tolerance); splitter sizes saved; drop zone imports | T-Q3, T-D1 | 3d |
| P1-5 | `MpvWidget` + `PlayerController` + transport. **P1-5b:** spike EDL reload and `audio-reload` with `lavfi-complex` | `player/*` | Play, pause, seek, frame-step; 30 Hz position; GL on both OSes | T-Q4, B1 | 4d |
| P1-6 | `media_indexer` incl. relink matching | new; `ffmpeg_utils.probe_video` extended (fps, rotation, codec, VFR) | Proxy, sprite and peaks in the background with progress rows in the Media panel; fingerprint re-use; candidate scoring for 3.6 | T-I1..T-I5 | 3d |
| P1-7 | Timeline view, read-only | `timeline/*` | Toolbar, header column, ruler, the 4 tracks in design order, playhead; click/drag seek; zoom | T-Q5 | 3d |
| P1-8 | Shortcut registry + overlay (`editor-08`) | `shortcuts.py`, `dialogs/shortcuts_overlay.py` | Overlay generated from the registry, grouped as in the design; shortcuts disabled in text fields | T-Q6 | 1.5d |
| P1-9 | Khmer verification in Qt | tests | NiDA typing (Windows) and Khmer input (macOS) in `KhmerTextEdit`; shaping golden passes | T-K1, T-K2 | 1d |
| P1-10 | Help > About > Licences (Qt) | `dialogs/about_licences.py` | Lists every component in `notices.json` with licence text, upstream and exact-source links; documents replacing Qt/libmpv | T-L6 | 1d |

### 7.5 Phase 2: Timeline editing + undo/redo, about 3.5 weeks

| ID | Task | Files | Acceptance criteria | Tests | Effort |
|----|------|-------|---------------------|-------|--------|
| P2-1 | Clip items per the component sheet (all states, selection, waveform and thumbnails with level of detail) | `timeline/items.py` | Visual match with `editor-03` and `editor-components` | T-Q7, T-D1, B4 | 3d |
| P2-2 | Move/trim with snapping, snap chip "Snap · t (+Δ)" (`editor-04`) | `timeline/snapping.py`, items | Snap to playhead, edges, markers and segment bounds; one command per drag | T-Q8, T-U3 | 4d |
| P2-3 | Split, Delete, Ripple delete + Video clip inspector (`editor-04`) | `core/timeline.py`, toolbar, `inspector/video_clip.py` | Frame-snapped; anchors follow; orphans flagged; In/Out fields edit the clip | T-T3..T-T6 | 3d |
| P2-4 | Undo/redo, toasts with Undo, autosave, recovery | `commands.py` wiring, `toasts.py`, `dialogs/recovery.py` | The split toast offers "មិនធ្វើវិញ (Undo)"; autosave 5 s; restore after a simulated crash | T-U*, T-P3 | 2d |
| P2-5 | Markers, In/Out, multi-select, marquee, copy/paste | timeline, shortcuts M/I/O | As specified (4.3, items without a screen) | T-Q9 | 3d |
| P2-6 | EDL preview of the edited timeline | `player/preview_graph.py` | The cut result plays within 300 ms of edit idle | T-Q10 | 2d |
| P2-7 | Track headers (lock, mute, hide), original volume + Duck | `timeline/headers.py`, inspector | Reflected in the preview | T-Q11 | 1.5d |
| P2-8 | Relink banner + dialog in the editor | `dialogs/relink.py` | Flow 3.6 incl. batch relink | T-I5, T-Q15 | 1.5d |
| P2-9 | Performance pass | | 1-hour source, 500 clips, 60 fps pan/zoom | B4 | 1d |

### 7.6 Phase 3: Generation + post-generation re-edit, about 3.2 weeks

| ID | Task | Files | Acceptance criteria | Tests | Effort |
|----|------|-------|---------------------|-------|--------|
| P3-1 | Progressive generation (`editor-02`) | `panels/ai.py`, `gemini_service.py` (add a streaming variant), `script_utils.py` | Segments appear as Gemini streams them (`generate_content_stream` + incremental JSON-array parse) and each one queues its TTS job at once. Analyze / Script / Voices stages with counts. Stop cancels both. Fallback: a non-streaming call, where all segments appear at once and voices still run progressively. Prompts unchanged. | T-G1, T-G2 | 3d |
| P3-2 | Script panel + Segment inspector (`editor-03`) | `panels/script.py`, `inspector/segment.py` | Rows, pills, selection sync, Khmer editing; Enter edits, Esc leaves; script search (4.3, Ctrl/⌘+F: filter + jump to segment) | T-Q12, T-Q16 | 3.5d |
| P3-3 | Status machine + queue UI (`editor-05`) | bridge, toolbar status, `ProgressButton` | Edit → stale hint at once; R / Regenerate shows progress in the pill, button, clip and toolbar; "ផលិតទាំងអស់"; cancel via toast "បោះបង់"; per-segment voice and speed | T-J*, T-Q13, B2 | 3d |
| P3-4 | Timing policies + overflow | `narration_mixer`/layout, inspector segmented control | Fit to slot (default), Push next, Allow overlap; striped overflow tail; Issues popover | T-X3..T-X5 | 3d |
| P3-5 | Narration preview mixing | `narration_mixer` incremental, `preview_graph.py` | Regenerated audio is heard without a playhead jump; preview ducking matches export | T-X6, B2 | 3d |
| P3-6 | Segment split, merge, insert, delete | `core/timeline.py`, commands | Takes re-used where the hash matches | T-T7 | 1d |

### 7.7 Phase 4: Subtitle studio, about 2 weeks

| ID | Task | Files | Acceptance criteria | Tests | Effort |
|----|------|-------|---------------------|-------|--------|
| P4-1 | Live ASS in mpv | `player/*`, `subtitle_renderer` | Style change visible in under 300 ms | B3 | 2d |
| P4-2 | Subtitle panel presets + Style inspector (`editor-06a`) | `panels/subtitle.py`, `inspector/subtitle_style.py` | 5 presets; size, chars/line, colour, highlight, outline, box %, position; undoable | T-S1..T-S3 | 3d |
| P4-3 | Drag position, Y chip, safe areas; 9:16 canvas (`editor-06b`) | `player/subtitle_overlay.py`, `preview_graph.py` | Position saved as a canvas fraction → `\an2\pos`; guides at 5% and 10% | T-Q14 | 2d |
| P4-4 | Unlink text/timing, SRT import/export | renderer, Script panel | SRT round-trips | T-S4 | 2d |
| P4-5 | WYSIWYG golden + Edge word-timing spike | tests | SSIM ≥ 0.98 between mpv and ffmpeg frames; spike report (Q11) | T-S5 | 1d |

### 7.8 Phase 5: Export compiler + polish, about 2.5 weeks

| ID | Task | Files | Acceptance criteria | Tests | Effort |
|----|------|-------|---------------------|-------|--------|
| P5-1 | `timeline_compiler.py` | new | trim/atrim + setpts + concat; gaps as color/anullsrc; aspect, scale, ASS; mastering + sidechain identical to `video_processor.py:481-494`; stream copy when possible | T-C1..T-C5 | 4d |
| P5-2 | Export dialog + Video ready dialog (`editor-07a`, `07b`) | `dialogs/export.py`, `dialogs/video_ready.py`, `panels/export.py`, `export_jobs.py` | Fields, progress steps "ជំហាន n/3", remaining time, cancel; ready dialog with Open video / Open folder; HW → CPU fallback keeps ducking. A queue exists in the service; a queue UI is deferred (not in the design). | T-C6 | 3d |
| P5-3 | Quick preview + I/O range | compiler | 540p ultrafast; Range radio "In / Out" | T-C7 | 1d |
| P5-4 | Hardening + performance | | Budgets B1-B5 met | perf | 2d |
| P5-5 | Parity checklist + cut-over | docs, flag default | Every CTk Studio feature is reachable; flag on by default; docs updated | manual | 2d |

### 7.9 Phase 6: Later

- **6a:** Qt ports of Library (1.5 w), Settings (1.5 w), Clone (1.5 w), Guide (0.5 w).
- **6b:** remove CustomTkinter, OpenCV and `khmer_ime.py`.
- **Features:** loudness normalisation (`loudnorm`) as a project option, export queue UI, Intel Mac build, project zip export, multi-clip import, BGM track, overlays, zoom and pan, transitions, auto-cut silence, AI rewrite per segment, templates, word-level karaoke (if the P4-5 spike succeeds).

### 7.10 Effort summary

| Phase | Weeks |
|-------|------:|
| 0a Quick fixes + licences on current app | 2.0 |
| 0 Foundation | 3.0 |
| 1 Shell + player + native builds + licences | 6.0 |
| 2 Timeline editing + relink | 3.5 |
| 3 Generation + re-edit | 3.2 |
| 4 Subtitle studio | 2.0 |
| 5 Export + polish | 2.5 |
| **MVP total** | **22.2** (range 20-24) |

### 7.11 Dependencies (added in the phases named; none added now)

| Package | Version (PyPI, 2026-12-12) | Licence | Phase |
|---------|----------------------------|---------|-------|
| `PySide6-Essentials` (+ `shiboken6`) | 6.12.1 | LGPL-3.0 option | 1 |
| `python-mpv` | 1.0.8 | GPLv2+ or LGPLv2.1+ (we use LGPL) | 1 |
| libmpv, FFmpeg (native) | pinned in `packaging/thirdparty/pins.toml` | LGPL builds; FFmpeg CLI GPL | 1 |
| `pytest-qt` | 4.5.0 | MIT (test only) | 1 |
| `pip-licenses` | 6.0.1 | MIT (build only) | 0a |
| `pytest` | 9.2.0 | already in `requirements-build.txt` | - |

---

## 8. Testing strategy

### 8.1 Unit tests (pytest, no display)

| ID | Area | What is checked |
|----|------|-----------------|
| 0a-* | quick fixes | One regression test per Phase 0a PR (7.2) |
| T-T1..T7 | timecode, mapping, split, trim, ripple, re-anchor, segment ops | as in revision 1, in microseconds |
| T-U1..U4 | commands | round-trips, coalescing, limit, clean index |
| T-P1..P4 | project store | atomic write under a simulated crash, `.bak`, autosave/recovery, lock, index |
| T-M1..M5 | migration | real-shape v1 records (Khmer labels, `MM:SS` and `MM:SS.cc`, missing video, clone); audio recovery; idempotency; CTk still reads the index |
| T-E1..E3 | tts_engine | hash stability and sensitivity; reference hashed by content; 48 kHz output with per-line levelling |
| T-J1..J5 | tts_jobs | lanes, priority, dedupe, cancel, retry, event order |
| T-X1..X6 | layout/mixer | golden vs the 0a behaviour for `push`; fit/push/overlap; past-end overflow; summing + limiter; incremental equals full |
| T-S1..S4 | subtitles | Khmer cluster-safe breaking; ASS snapshot per preset; SRT and ASS share cues; SRT round-trip |
| T-C1..C7 | compiler/export | argv snapshots (copy, cuts, gaps, 9:16, 16:9+720p, no original audio, HW→CPU keeps sidechain, I/O, preview) + one real ffmpeg run on a 3 s fixture |
| T-I1..I5 | indexer/relink | probe parsing of recorded outputs; fingerprint re-use; relink scoring (exact, same length, refused); batch relink |
| T-G1..G2 | generation | mocked Gemini JSON to segments + clips; incremental stream parser on chunked JSON (split mid-string, mid-escape, Khmer multibyte) |
| T-L1 | notices | Generator output is deterministic and equals the committed copy |
| T-L2 | licence gate | Fails on an unknown licence, a GPL-only package not in the allow-list, or an LGPL package inside the PYZ |
| T-L3 | spec | `edge_tts` and `mpv` are collected as `.py` files in the built tree (inspected after the PyInstaller build in release CI) |
| T-L4 | installers | Installed Windows tree and mounted DMG contain LICENSE, `THIRD_PARTY_NOTICES.md` and the licence texts |
| T-L5 | native licence check | `avcodec_license()` starts with `LGPL`; `mpv-configuration` has `gpl=false`; the CLI `-version` matches the pin |
| T-L6 | links | Every source URL in `notices.json` returns HTTP 200 (release CI, after upload) |

### 8.2 Widget tests (pytest-qt, offscreen)

- **T-Q1..Q16:**
    - boot and lock; theme;
    - shell layout; player controller with a fake mpv; timeline seek and zoom;
    - shortcut context (Space in a text field types a space);
    - drag produces one command; ripple via keyboard; marquee;
    - EDL rewrite; track headers; Script/Inspector sync;
    - status flow on a fake queue; subtitle drag to `\pos`;
    - relink dialog flow;
    - script search: filter, match counter, Enter/Shift+Enter jump selects the segment and seeks, Esc clears, Ctrl/⌘+F focus, no undo entry.
- **T-K1, T-K2:** Khmer shaping golden; `KhmerTextEdit` keeps composed input.
- **T-D1 (design conformance):** each implemented screen is rendered at 1440x900 offscreen with fixture data. Region rectangles (top bar, rail, panels, transport, toolbar, track heights) are compared against values parsed from the design HTML, with a tolerance of 2 px. Colours of key widgets are sampled against the tokens.
- **GL tests** are marked `gl` and run on macOS CI and locally.

### 8.3 Smoke test changes (`src/smoke_test.py`)

- The new modules are added to `REQUIRED_MODULES`.
- Fonts: Inter, Hanuman, JetBrains Mono and Kantumruy Pro (Regular + Bold) are present and register in Qt.
- libmpv loads and plays `av://lavfi:testsrc=d=1` with `vo=null`/`ao=null`; the report includes the mpv, FFmpeg and libass versions and the licence check (T-L5).
- The bundled FFmpeg CLI renders a one-line Khmer ASS over a lavfi frame.
- `assets/licenses/notices.json` is present and parses.
- Release builds fail on any of these; source CI without libmpv reports "skipped".

### 8.4 Manual QA script

`docs/editor-redesign/QA.md` (added in 0a-1):

1. A 4-minute 3456x2164 recording with Gemini, Piseth, karaoke yellow, at 16:9.
2. The same with a clone voice.
3. 9:16 with box style.
4. No original audio.
5. HW encoder forced to fail (ducking must remain).
6. A script whose last line overruns the video (warning shown).
7. Cancel at each stage.
8. Reopen from the Library; reopen with the video moved (relink, editor only).

### 8.5 Performance budgets

| ID | Budget | Measurement |
|----|--------|-------------|
| B1 | Scrub at 30 fps or better on the proxy of a 3456x2164 source | 60 keyframe seeks/s for 10 s; mpv `estimated-vf-fps` + drop count; M-series Mac and a mid-range Windows laptop |
| B2 | Single-segment regenerate under 5 s with Edge TTS, R to audible | median of 10, 20-word Khmer segment |
| B3 | Subtitle style change visible in under 300 ms | command to `sub-reload` + one frame |
| B4 | Timeline pan and zoom at 60 fps with 500 clips | `paintEvent` under 16 ms |
| B5 | 4-minute 1080p export under 1.5x realtime on a HW encoder; project opens in under 1 s | wall clock |

---

## 9. Decisions, risks and open questions

### 9.1 Decisions (plan review, 2026-12-12)

| # | Decision |
|---|----------|
| D1 | The design artboards are exported to `design/`; section 4 is finalised from them. |
| D2 | Time unit: integer microseconds. |
| D3 | Projects live in the per-user data folder. Source video is referenced by path, never copied, with a Relink flow (3.6). Zip export later (Phase 6). |
| D4 | Overflow default: fit to slot (atempo up to 1.35x), overflow shown on the clip. Migrated v1 projects keep push. |
| D5 | Keep per-line levelling at 48 kHz; `loudnorm` in Phase 6. |
| D6 | Build libmpv ourselves; macOS 12 stays supported. |
| D7 | The app is proprietary. LICENSE "All rights reserved". libmpv LGPL (`-Dgpl=false`) on Windows and macOS. FFmpeg CLI is a separate executable via `subprocess`. Third-party notices ship in the installer and in About > Licences with exact-source links. PySide6 is used with dynamic linking (LGPL). |
| D8 | The macOS beta is Apple Silicon only. |
| D9 | The Phase 0a quick-fix list ships before Phase 0. |
| D10 | LICENSE copyright holder: **Ron Raksmey** (Q15). `PUBLISHER` stays the product name; a new `COPYRIGHT_HOLDER` constant carries the owner (0a-10). |
| D11 | Subtitle default font: **Kantumruy Pro** (Regular + Bold). Hanuman is for the UI only and is not offered as a subtitle font (Q16). |
| D12 | Script search is in: search field in the script panel header, filter + jump to segment, Ctrl/⌘+F (Q17, P3-2). |

### 9.2 Open items

| # | Question or risk | Recommendation |
|---|------------------|----------------|
| Q10 | Media probing without ffprobe | With our own FFmpeg build (P1-1c), ship `ffprobe` from the same build; until then, extend `ffmpeg -i` parsing. |
| Q11 | Edge word boundaries for karaoke timing | Spike in P4-5. |
| Q12 | `control_instruction` and the dead cloud path (F17) | Leave as is until Phase 3. |
| Q14 | Undo history across sessions | Session-only. |
| R1 | Schedule (22 weeks) | Phase 0a and Phase 0 deliver value on their own. Each later phase ends in a usable beta behind the flag. |
| R2 | Windows LGPL libmpv cross-build is the least proven piece | It has its own task (P1-1b, 4d) in week 1-2 of Phase 1. Fallback: an MSYS2 UCRT64 native build on the Windows runner with GPL packages excluded. |
| R3 | LGPL compliance details (user replacement of Qt/libmpv on signed macOS apps) | Documented re-sign steps in About > Licences. Never onefile. Python LGPL packages kept as `.py`. Legal review of the notices before the first Qt release. |
| R4 | libass drift between the FFmpeg CLI and libmpv | Both now come from the same pinned FFmpeg/libass sources (P1-1), plus `WrapStyle: 2` and golden T-S5. |
| R5 | `audio-reload` with `lavfi-complex` may glitch | Spike P1-5b; fallback `loadfile` at the playhead. |
| R6 | Bundle size grows by about 90-150 MB | Essentials only, unused Qt plugins excluded; measured in P1-1. |
| R7 | Gemini streaming JSON may be malformed mid-stream | Tolerant incremental parser (T-G2) and the non-streaming fallback (P3-1). |
| R8 | Time-mapping bugs could corrupt edits | Pure ops with tests, schema validation on save, `.bak` + autosave. |
