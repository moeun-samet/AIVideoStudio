# CTk Studio to Qt editor: parity checklist (P5-5)

> **Classic Studio was removed in Phase 6b** (`src/ui/` is gone; the last commit with it is 7cf7948). This list is kept as the record of what moved.

Every control of the CustomTkinter Studio (`src/ui/components/studio_tab.py`) and where it now lives in the Qt editor (`src/ui_qt/`). The cut-over (plan 7.1) depends on this list:
- the `editor_qt_beta` flag defaults to on;
- the CTk sidebar's Studio, Ctrl+1, Ctrl+N and the Library's Edit open the Qt editor;
- Classic Studio stays for one release (removed in Phase 6b).

Status values:
- **Yes**: the same feature is reachable.
- **Changed**: reachable in a different form.
- **Dropped**: deliberately not carried over (see the reason).

## Header

| CTk Studio | Qt editor | Status |
|---|---|---|
| Project title field | Top bar title (click to rename; one undo step) | Yes |
| Category box (General, Education, ...) | Project inspector: ប្រភេទ (Category). Added in P5-5 (`timeline.set_category`). | Yes |
| Layout ratio buttons (Video 60%, 50:50, Script 60%) | Draggable splitters between the left panel, the preview and the inspector; sizes are kept in `editor_prefs.json` | Changed |
| 1-Click Auto (script, voices, export in one go) | Three steps: AI panel Generate, toolbar "ផលិតទាំងអស់" (produce all), Export. Each step shows its own progress and can be cancelled. | Changed |
| Log console | Settings > Storage: "បើកថត Log" opens the logs folder (`app.log`). Added in P5-5. Errors also show as toasts and in the Issues popover. | Changed |
| Editor Beta button | Not needed: Studio is the editor. | Changed |

## 01 Source video

| CTk Studio | Qt editor | Status |
|---|---|---|
| Import video (button or drop) | Media panel import, drop on the window, empty-state Import | Yes |
| Replace video | Media panel "ប្តូរវីដេអូ (Replace)"; missing files open the Relink dialog | Yes |
| Embedded player: play/pause, scrub, Space | libmpv preview with transport, J/K/L, frame step, Space; timeline scrubbing | Yes |
| Enlarge monitor | Preview splitter; the left panel and inspector can be collapsed | Changed |

## 02 Topic and goal

| CTk Studio | Qt editor | Status |
|---|---|---|
| Goal text and goal chips | AI panel (goal plus quick chips); Project inspector goal field | Yes |
| Drag to resize the goal box | The fields grow with the panel | Changed |

## 03 Voice and tone

| CTk Studio | Qt editor | Status |
|---|---|---|
| Voice mode: standard / clone | Voice panel: ស្តង់ដារ / សំឡេង Clone / + Clone ថ្មី | Yes |
| Standard voice (Piseth, Sreymom) | Voice panel; per segment in the Segment inspector | Yes |
| Clone voice pick and quick upload | Voice panel clone library and inline "+ Clone ថ្មី" | Yes |
| Listen to sample | Voice panel sample play | Yes |
| Fast TTS switch (Edge instead of VoxCPM) | Choosing the standard (Edge) voice; per-segment engine | Changed |
| Narration tone | AI panel tone selector | Yes |
| Voice boost (100 / 125 / 150%) | Project inspector: កម្រិតសំឡេងអត្ថាធិប្បាយ. Added in P5-5 (`timeline.set_voice_boost`; preview and export both use it). | Yes |

## 04 Subtitles and export

| CTk Studio | Qt editor | Status |
|---|---|---|
| Hardsub switch | Export dialog "Burn subtitles"; subtitle track hide | Yes |
| Save .srt | Export dialog "Save SRT"; Subtitle panel Export SRT | Yes |
| Highlight colour, size, position | Subtitle panel presets and Style inspector; drag the subtitle on the preview | Yes |
| Pill box, karaoke highlight | Subtitle presets (Box Pill, Karaoke) and Style inspector | Yes |
| Video quality | Export dialog quality (Original, 1080p, 720p, 540p quick preview) | Yes |
| Aspect ratio | Top bar aspect and Export dialog aspect | Yes |
| Export Video | Export dialog (progress, cancel, HW to CPU fallback, In/Out range) | Yes |
| Play output, open folder | Video ready dialog: Open video / Open folder | Yes |

## Script

| CTk Studio | Qt editor | Status |
|---|---|---|
| Generate script, regenerate, cancel | AI panel Generate (streamed rows) and Cancel | Yes |
| Segment list with times and text | Script panel and the timeline voice/subtitle lanes | Yes |
| Add segment | Script panel insert above/below; insert at the playhead | Yes |
| Delete segment | Delete key, context menu, Ripple delete | Yes |
| Previous / next segment | Up/Down in the Script panel; clicking clips on the timeline | Yes |
| Listen to a segment | Segment inspector Play; R regenerates the take | Yes |
| Copy segment text | Select the text in the Segment inspector, then Ctrl+C | Changed |
| Sort segments by time | Not needed: the timeline is always in time order | Dropped |
| Auto-fit timings (spread segments over the video by text length) | The AI script carries timestamps; the `fit` timing policy fits each take to its slot; segments are moved on the timeline | Dropped: v2 segments are anchored to the source, so a whole-script respacing would undo the anchors |
| Script font size +/- | Fixed type scale of the design system (tokens) | Dropped |
| Word / segment counters | Project inspector status tiles and length | Changed |

## Not in CTk Studio, new in the editor

Undo/redo, the timeline (cuts, ripple, markers, In/Out, snap), WYSIWYG subtitle preview, takes and stale status, Issues popover, recovery after a crash, project lock, quick preview export.

## Settings page (P6a-2)

`src/ui/components/settings_tab.py` against the Settings page on Home and the editor's Settings tab (one panel, one controller).

| CTk Settings | Qt | Status |
|---|---|---|
| Gemini and Groq keys: show, save, test, clear | API Keys: show, save, test. To clear a key, empty the field and save. The test lists the provider's models, so it generates nothing. | Yes |
| Gemini / Groq model pick | None. The services try fast models in a fixed order and skip those that are retired or busy; the setting was only one more candidate. | Dropped |
| Clone engine install, cancel, remove | API Keys & VoxCPM. The download goes on while moving between Home and the editor. | Yes |
| Default speech speed, original audio level | A new project starts with the values last used in the editor (saved with voice, tone and style) | Changed |
| TTS cache, clone quality (6 / 8 / 12 steps), encoder | General | Yes |
| Output folder | General; Export and "Save SRT" start there | Yes |
| Clean cache (deleted the whole output folder, exports included) | Storage: caches and temporary files only; exports are never deleted | Changed |
| Theme | Theme: presets and five colours | Yes |
| Editor switch (Classic Studio) | Not needed: the app starts in Qt; `--studio` and `--legacy` are accepted and open Home | Dropped |

## Voice Clone page (P6a-3)

`src/ui/components/clone_tab.py` against Home > សំឡេង Clone (Voices).

| CTk Clone | Qt | Status |
|---|---|---|
| Add voice (file, name, gender, transcript) | "+ Add" dialog; also takes a video and uses its sound (first 20 s) | Yes |
| Gender "Neutral" | Male or Female, as in the editor's Voice panel | Dropped |
| Voice list, count, search | Same | Yes |
| Sort (recent, name, default first) | Newest first, with search | Dropped |
| Play a sample | Play and stop | Yes |
| Seek inside a sample | Samples are 5 to 20 s; play again instead | Dropped |
| Set as default | "Use in new projects" (config.json and the editor's last used voice) | Yes |
| Rename, delete | Same; delete asks first | Yes |
| Test a sentence | Test bar at the bottom | Yes |
| Prepare GPU | The first test loads the model | Dropped |

## Guide page (P6a-4)

`src/ui/components/guide_tab.py` against Home > មគ្គុទ្ទេសក៍ (Guide).

| CTk Guide | Qt | Status |
|---|---|---|
| Set up API keys, with a button to Settings | Same; the button opens the API Keys tab | Yes |
| Make a video in Studio | Rewritten for the Qt editor's panels; the button starts a new project | Yes |
| Voice cloning | Rewritten for the Voices page | Yes |
| Subtitles and library | Subtitles, export and where projects are kept | Yes |
| Shortcuts (fixed text) | Every Home and editor shortcut, from the list that binds them | Yes |
