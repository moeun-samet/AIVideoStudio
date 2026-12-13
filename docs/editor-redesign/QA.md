# Manual QA checklist

Run before each Phase 0a patch release and at the end of each editor phase, on Windows 11 and macOS (Apple Silicon). Automated tests cover the maths. This list covers what only a real export can show.

For each run, record:
- app version and OS;
- encoder used (from the log);
- pass or fail;
- a note for anything odd.

| # | Scenario | Check |
|---|----------|-------|
| 1 | A 4-minute 3456x2164 screen recording, Gemini script, Piseth voice, karaoke yellow subtitles, 16:9 | Narration lines start on their video moments. Subtitles follow the voice. Original audio ducks under the voice. Export finishes with the HW encoder. |
| 2 | The same project with a clone voice | Clone daemon starts. Voice is clear and at the same level as Edge lines. The daemon is gone after the app closes (0a-9). |
| 3 | 9:16 with box subtitle style | Box stays inside the frame. Khmer stacks (coeng, vowels above and below) are not clipped. |
| 4 | Video with no original audio track | Export succeeds. Narration only. |
| 5 | HW encoder forced to fail (rename the encoder or use a machine without one) | CPU fallback is used. **Ducking is still applied** (0a-6). |
| 6 | Script whose last line runs past the video end | A warning lists the line and the seconds that would be cut, before export (0a-4). |
| 7 | Cancel at each stage: script generation, voice generation, mixing, export | The app returns to an idle state. No half-written output file is left. A new run works. |
| 8 | Reopen from the Library. Then move the source video and reopen. | Script, voice and settings come back, including speed (0a-8). The relink flow applies only to the new editor (Phase 2). |
| 9 | Install from the installer or DMG. Open Settings > អំពី & អាជ្ញាប័ណ្ណ (About & Licences). | The installer shows LICENSE. Windows has a Start-menu entry "AI Video Studio Third-party licences". The DMG has a Licences folder. In the app, every component opens its licence text, Source opens a browser, and the Licences folder button opens the folder (0a-10). |
| 10 | New editor (Beta): press `?`, then អំពីកម្មវិធី និងអាជ្ញាប័ណ្ណ (About & Licences). On macOS also use Help > About. | The dialog lists every component with its licence text. Search filters the list. Upstream and Exact source open a browser; Licences folder opens the folder. The section on replacing Qt and libmpv names the right library file for the OS (P1-10). |
| 11 | New editor (Beta), with the Khmer keyboard: NiDA on Windows 11, Khmer on macOS. Type a title with coeng stacks (ស្ត្រី, ក្រុមហ៊ុន), vowels above and below (ពិសេស, ស៊ូ) and a word break (Ctrl+Shift+Space / ZWSP). From Phase 3 do the same in a segment's text area. | Every cluster renders joined, as typed. Space, S and Delete type into the field instead of playing or editing the timeline. Backspace removes the last mark only. Saved text reopens unchanged (P1-9). |
| 12 | New editor (Beta): import a long screen recording (10 min or more, ideally variable frame rate), then close and reopen the project. | The Media row shows កំពុងរៀបចំ with a rising % and then រួចរាល់ with the first frame as its thumbnail. The video track shows thumbnails and the original-audio lane a waveform. The editor stays responsive meanwhile. Undo does not remove the thumbnails. Reopening does not index again. The project folder's cache holds a 720p proxy (P1-6). |
| 13 | New editor (Beta): import two recordings, split or trim so the video track has a cut and a gap. Press Space, drag the playhead on the ruler, use ← and →, then edit a clip while playing. | The picture plays in the preview at the canvas aspect, upright and sharp on a Retina or HiDPI screen. The playhead and timecode follow playback. Dragging shows frames as you move and lands on the exact frame on release. ← and → move one frame. The gap is black and silent, the cut shows no hiccup. After an edit, playback continues from the same spot within about a quarter second. On a machine without working OpenGL a red banner says Preview មិនដំណើរការ (P1-5). |

A PR id in parentheses, such as (0a-6), names the Phase 0a fix that the scenario checks. Until that PR is merged, the scenario shows the old behaviour.
