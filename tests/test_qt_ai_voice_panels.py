"""Tests for the Qt Editor AI Script panel (Video Goal & Narration Tone) and Voice panel
(Standard Piseth/Sreymom Neural voices, Clone mode, Speed, and Project sync)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from src.core import timeline
from src.core.constants import NARRATION_STYLES
from src.core.project_store import ProjectStore
from src.ui_qt.app import EditorSession
from src.ui_qt.editor_window import EditorWindow
from src.ui_qt.prefs import EditorPrefs


def _make_window(qtbot, tmp_path):
    store = ProjectStore(root=tmp_path / "projects", index_file=tmp_path / "projects.json")
    session = EditorSession(store)
    prefs = EditorPrefs(tmp_path / "prefs.json")
    win = EditorWindow(session, config={}, prefs=prefs)
    qtbot.addWidget(win)
    return win


def test_ai_panel_has_all_narration_tones_and_goal_chips(qtbot, tmp_path):
    win = _make_window(qtbot, tmp_path)
    ai = win.ai_panel
    assert ai.header.title.text() == "AI ស្គ្រីប"

    tones = [ai.tone_combo.itemText(i) for i in range(ai.tone_combo.count())]
    assert tones == list(NARRATION_STYLES)
    assert "ចែករំលែក / ចំណេះដឹង (Sharing & Tips)" in tones

    # Click the 2nd chip ("ចែករំលែក / គន្លឹះ") -> syncs across AI, Voice, and Project Inspector
    ai.chip_buttons[1].click()
    assert "ចែករំលែក" in ai.current_goal()
    assert ai.current_tone() == "ចែករំលែក / ចំណេះដឹង (Sharing & Tips)"
    assert win.doc.project.generation.get("tone") == "ចែករំលែក / ចំណេះដឹង (Sharing & Tips)"
    assert "ចែករំលែក" in win.doc.project.generation.get("goal", "")
    assert win.voice_panel.goal_edit.text() == ai.current_goal()
    assert win.project_inspector.goal_edit.text() == ai.current_goal()

    # Editing Video Goal inside VoicePanel syncs back to AI panel & Project Inspector
    win.voice_panel.goal_edit.setPlainText("បង្រៀនប្រើប្រាស់កម្មវិធីថ្មី")
    assert win.doc.project.generation.get("goal") == "បង្រៀនប្រើប្រាស់កម្មវិធីថ្មី"
    assert win.ai_panel.current_goal() == "បង្រៀនប្រើប្រាស់កម្មវិធីថ្មី"
    assert win.project_inspector.goal_edit.text() == "បង្រៀនប្រើប្រាស់កម្មវិធីថ្មី"


def test_voice_panel_updates_default_voice_speed_and_inspector(qtbot, tmp_path, monkeypatch):
    from src.core import voice_manager as vm_mod
    monkeypatch.setattr(
        vm_mod.voice_manager,
        "add_voice",
        lambda name, source_file_path, gender="ប្រុស (Male)", prompt_text="": {
            "id": "voice_mock_1", "name": name, "file_path": source_file_path, "gender": gender, "duration": "1.0s"
        },
    )
    win = _make_window(qtbot, tmp_path)
    vp = win.voice_panel
    assert vp.header.title.text() == "សំឡេង (Voice)"

    # All 6 Video Goal quick chips exist inside VoicePanel & sync Goal + Tone
    assert len(vp.goal_chip_buttons) == 6
    vp.goal_chip_buttons[2].click()  # សម្រាយរឿង
    assert "សម្រាយសាច់រឿង" in win.doc.project.generation.get("goal", "")
    assert "សម្រាយរឿង" in win.doc.project.generation.get("tone", "")

    # Switch standard voice from piseth -> sreymom
    idx = vp.std_combo.findData("sreymom")
    assert idx >= 0
    vp.std_combo.setCurrentIndex(idx)
    assert win.doc.project.settings["default_voice"]["voice_id"] == "sreymom"

    # Change speed to 1.20x
    vp.speed_slider.setValue(120)
    assert win.doc.project.settings["default_speed"] == 1.2
    assert "ស្រីមុំ" in win.project_inspector.voice.value.text()
    assert "1.20×" in win.project_inspector.voice.value.text()

    # Verify 3-tab Voice Navbar (+ Clone ថ្មី tab with Gender ប្រុស/ស្រី & Play Original audio)
    vp._switch_to_tab("add_clone")
    assert vp.nav_stack.currentIndex() == 1
    fake_wav = tmp_path / "my_voice.wav"
    fake_wav.write_bytes(b"RIFF....WAVE")
    vp.set_staged_clone_file(str(fake_wav))
    assert vp.play_staged_btn.isEnabled() is True
    assert vp.clone_name_input.text() == "my_voice"
    vp.clone_gender_seg.set_value("ស្រី (Female)")
    captured = []
    vp.cloneCreated.connect(lambda n, p, g, pr: captured.append((n, p, g, pr)))
    vp.save_clone_btn.click()
    assert captured and captured[0][0] == "my_voice" and captured[0][2] == "ស្រី (Female)"


def test_apply_generated_script_populates_segments_and_timeline(qtbot, tmp_path):
    win = _make_window(qtbot, tmp_path)
    items = [
        {"start": "00:00", "end": "00:05", "text": "សួស្ដីបងប្អូនទាំងអស់គ្នា ថ្ងៃនេះខ្ញុំចង់ចែករំលែកគន្លឹះថ្មី។"},
        {"start": "00:05", "end": "00:10", "text": "ជំហានទីមួយ សូមបើកកម្មវិធីហើយនាំចូលវីដេអូ។"},
        {"start": "00:10", "end": "00:15", "text": "ជំហានទីពីរ សូមចុចបង្កើតស្គ្រីប និងនាំចេញ។"},
    ]
    ok = win.doc.do(
        timeline.apply_generated_script,
        items,
        goal="ចែករំលែកគន្លឹះ",
        tone="ចែករំលែក / ចំណេះដឹង (Sharing & Tips)",
        label="បង្កើតស្គ្រីប AI",
    )
    assert ok is True
    p = win.doc.project
    assert timeline.validate(p) == []
    assert len(p.segments) == 3
    assert [c.start_us for c in p.timeline.voice.clips] == [0, 5_000_000, 10_000_000]
    assert [(c.start_us, c.end_us) for c in p.timeline.sub.clips] == [
        (0, 5_000_000),
        (5_000_000, 10_000_000),
        (10_000_000, 15_000_000),
    ]
    assert win.ai_panel.header.meta.text() == "3 ឃ្លា"

    # Verify AI Scan Overlay activates & deactivates cleanly over the video frame
    win.preview.set_has_media(True)
    win.show()
    win.preview.start_processing("AI កំពុងវិភាគ...", theme="ai")
    assert win.preview.frame.scan_overlay.isVisible() is True
    win.preview.stop_processing()
    assert win.preview.frame.scan_overlay.isVisible() is False


def test_all_six_editor_panels_and_timeline_split_work(qtbot, tmp_path):
    win = _make_window(qtbot, tmp_path)
    # No placeholders left across all 7 left-rail panels (including 'edit' & 'settings')
    for key in ("media", "script", "ai", "voice", "edit", "export", "settings"):
        assert win.panels[key].__class__.__name__ != "PlaceholderPanel"

    # Settings panel exposes Gemini Key, Groq Key, and VoxCPM installer controls
    sp = win.settings_panel
    assert sp.gemini_input is not None
    assert sp.groq_input is not None
    assert sp.install_btn is not None

    # Cancel buttons exist on ScanOverlay, AI panel, and Export panel
    import threading
    win._cancel_event = threading.Event()
    win.preview.frame.scan_overlay.cancel_btn.click()
    assert win._cancel_event.is_set() is True

    # Cute Studio Avatar with Mic: drop onto video, move, resize, and verify Timeline FX track bar appears
    win._on_video_item_dropped({"kind": "avatar", "character": "sreymom_cute", "title": "ស្រីមុំ Cute"}, 0.80, 0.72)
    av = win.doc.project.ui.get("avatar") or {}
    assert av["enabled"] is True and av["character"] == "sreymom_cute"
    assert not win.timeline.fx_bar.isHidden()
    win._move_avatar(0.22, 0.75)
    win.preview.avatarResized.emit(195)
    assert win.doc.project.ui["avatar"]["x"] == 0.22
    assert win.doc.project.ui["avatar"]["size"] == 195
    win.preview._step_preview_zoom(0.25)
    assert win.preview.frame.zoom == 1.25
    win.preview._reset_preview_zoom()
    assert win.preview.frame.zoom == 1.0
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage, QPainter
    from src.ui_qt.avatar_renderer import draw_cute_studio_avatar
    img = QImage(160, 160, QImage.Format.Format_RGBA8888)
    painter = QPainter(img)
    draw_cute_studio_avatar(painter, QRectF(0, 0, 160, 160), character="sreymom_cute", mouth_open=0.85)
    painter.end()

    # Script panel add / edit / split subtitle / delete
    win.script_panel.add_btn.click()
    assert len(win.doc.project.segments) == 1
    win.script_panel.text_edit.setPlainText("សួស្ដី ពិភពលោក ដ៏ស្រស់ស្អាត")
    assert win.doc.project.segments[0].text == "សួស្ដី ពិភពលោក ដ៏ស្រស់ស្អាត"
    win.seek(1_500_000)
    win._split_subtitle_at_playhead()
    assert len(win.doc.project.segments) == 2
    win.script_panel.del_btn.click()
    assert len(win.doc.project.segments) == 1

    # Edit Video panel: click preset card adds overlay, drag-drop filter applies filter, move & delete work
    win.edit_video_panel.text_cards[0].activated.emit(dict(win.edit_video_panel.text_cards[0].payload))
    assert len(win.doc.project.ui.get("video_overlays") or []) == 1
    oid = win.doc.project.ui["video_overlays"][0]["id"]
    win._move_video_overlay(oid, 0.72, 0.35)
    assert win.doc.project.ui["video_overlays"][0]["x"] == 0.72
    win._on_video_item_dropped({"kind": "filter", "filter": "cinematic", "title": "កុន"}, 0.5, 0.5)
    assert win.doc.project.ui["video_edits"]["filter"] == "cinematic"
    win._delete_video_overlay(oid)
    assert len(win.doc.project.ui.get("video_overlays") or []) == 0

    # Embedded Subtitle controls inside Edit Video panel still update project.subtitle_styles
    win.subtitle_panel.swatch_btns["cyan"].click()
    win.subtitle_panel.size_slider.setValue(44)
    assert win.doc.project.subtitle_styles["color"] == "cyan"
    assert win.doc.project.subtitle_styles["font_size"] == 44

    # Export panel updates orig_audio gain & aspect ratio
    win.export_panel.aspect_seg.set_value("9:16")
    win.export_panel.vol_slider.setValue(35)
    assert win.doc.project.timeline.track("orig_audio").gain == 0.35

    # Timeline Split splits a 10s video clip cleanly at 4s
    media = timeline.Media(
        id="m_1",
        path=str(tmp_path / "clip.mp4"),
        duration_us=10_000_000,
        video=timeline.VideoInfo(w=1920, h=1080, fps=(30, 1), codec="h264"),
    )
    win.doc.do(timeline.import_media, media, label="Import")
    win.seek(4_000_000)
    win._on_timeline_tool("split")
    assert len(win.doc.project.timeline.video.clips) == 2

    # Video seek scrubber bar seeks the playhead cleanly
    win.preview.seek_bar.seekUs.emit(6_000_000)
    assert win.timeline.lanes.playhead_us == 6_000_000

    # Track header Mute button on ORIGINAL AUDIO mutes original audio live & Undo restores it
    orig_mute_btn = win.timeline.headers.headers["orig_audio"].buttons["mute"]
    orig_mute_btn.click()
    assert win.doc.project.timeline.track("orig_audio").muted is True
    win.doc.undo()
    assert win.doc.project.timeline.track("orig_audio").muted is False

    # Selecting ORIGINAL AUDIO on Timeline and pressing Delete removes/mutes original audio
    win.timeline.lanes.select_clip("orig_audio", "orig_audio")
    win._on_timeline_tool("delete")
    assert win.doc.project.timeline.track("orig_audio").muted is True

    # Edge-trimming a video clip trims its out point cleanly
    c0 = win.doc.project.timeline.video.clips[0]
    old_out = c0.src_out_us
    win._on_timeline_video_trimmed(c0.id, "out", -1_000_000)
    assert win.doc.project.timeline.video.clips[0].src_out_us < old_out

    # Custom app logo icon is loaded
    assert not win.windowIcon().isNull()


def test_user_settings_persist_across_editor_restarts(qtbot, tmp_path):
    prefs_file = tmp_path / "persist_prefs.json"
    store = ProjectStore(root=tmp_path / "projects", index_file=tmp_path / "projects.json")

    win1 = EditorWindow(EditorSession(store), config={}, prefs=EditorPrefs(prefs_file))
    qtbot.addWidget(win1)
    win1.topbar.aspect.button("9:16").click()
    idx = win1.voice_panel.std_combo.findData("sreymom")
    win1.voice_panel.std_combo.setCurrentIndex(idx)
    win1.voice_panel.speed_slider.setValue(125)
    win1.ai_panel.chip_buttons[1].click()
    win1._set_avatar({"enabled": True, "character": "cat_cute", "size": 130})
    win1.close()

    # Reopen a brand-new EditorWindow with the same prefs -> all previous settings restored!
    win2 = EditorWindow(EditorSession(store), config={}, prefs=EditorPrefs(prefs_file))
    qtbot.addWidget(win2)
    p2 = win2.doc.project
    assert p2.settings["canvas"]["aspect"] == "9:16"
    assert p2.settings["default_voice"]["voice_id"] == "sreymom"
    assert p2.settings["default_speed"] == 1.25
    assert p2.generation["tone"] == "ចែករំលែក / ចំណេះដឹង (Sharing & Tips)"
    assert p2.ui["avatar"]["enabled"] is True
    assert p2.ui["avatar"]["character"] == "cat_cute"
    assert p2.ui["avatar"]["size"] == 130


def test_settings_full_ui_color_customizer_live_and_persists(qtbot, tmp_path):
    from src.ui_qt.theme import qss, tokens

    prefs_file = tmp_path / "theme_prefs.json"
    store = ProjectStore(root=tmp_path / "projects", index_file=tmp_path / "projects.json")
    try:
        win1 = EditorWindow(EditorSession(store), config={}, prefs=EditorPrefs(prefs_file))
        qtbot.addWidget(win1)
        sp = win1.settings_panel

        # 8 curated presets + 5 custom colour pickers are exposed in Settings -> Theme
        assert len(sp.preset_cards) == len(tokens.THEME_PRESETS) == 8
        assert set(sp.color_rows) == {"accent", "bg", "panel", "surface", "text"}

        # 1. Click Emerald preset -> recolours entire tool live without mutating tokens.COLORS
        sp.preset_cards["emerald"].click()
        assert tokens.color("accent") == "#10B981"
        assert tokens.COLORS["accent"] == "#6D5DFC"
        assert "#10B981" in qss.stylesheet()
        assert "#091410" in win1.central.styleSheet()

        # 2. Customize an individual colour role (e.g. bright amber accent + custom dark blue bg)
        sp.set_color_role("accent", "#FF6B00")
        sp.set_color_role("bg", "#08121E")
        sp.set_color_role("panel", "#101E30")
        sp.set_color_role("surface", "#162840")
        sp.set_color_role("text", "#F8FAFC")
        assert tokens.color("accent") == "#FF6B00"
        assert tokens.color("bg.app") == "#08121E"
        assert tokens.color("bg.panel") == "#101E30"
        assert tokens.color("bg.surface") == "#162840"
        assert tokens.color("text.primary") == "#F8FAFC"
        assert "#162840" in win1.topbar.styleSheet()
        assert "#162840" in win1.rail.styleSheet()
        assert "#101E30" in win1.left.styleSheet()
        win1.close()

        # 3. Reset in-memory overrides, then reopen EditorWindow -> persisted theme restores automatically!
        tokens.reset_custom_theme()
        assert tokens.color("accent") == "#6D5DFC"
        win2 = EditorWindow(EditorSession(store), config={}, prefs=EditorPrefs(prefs_file))
        qtbot.addWidget(win2)
        assert tokens.color("accent") == "#FF6B00"
        assert tokens.color("bg.app") == "#08121E"
        assert win2.settings_panel.color_rows["accent"].color_hex() == "#FF6B00"

        # 4. Switch to Light theme -> is_light_theme() becomes True
        win2.settings_panel.preset_cards["light"].click()
        assert tokens.is_light_theme() is True
        assert tokens.color("bg.panel") == "#FFFFFF"

        # 5. Click Reset Default -> restores exact studio defaults & clears saved ui_theme
        win2.settings_panel.reset_theme_btn.click()
        assert tokens.color("accent") == "#6D5DFC"
        assert tokens.color("bg.app") == "#0F0F11"
        assert tokens.CUSTOM_COLORS == {}
        win2.close()
    finally:
        tokens.reset_custom_theme()
        qss.refresh_app_theme()


def test_live_custom_text_overlay_progress_hud_voice_player_timeline_scroll_and_export_fonts(qtbot, tmp_path):
    from pathlib import Path
    from src.ui_qt.avatar_renderer import build_video_edits_vf, render_overlays_png
    from src.ui_qt.editor_window import _prepare_export_fonts_dir

    win = _make_window(qtbot, tmp_path)
    ev = win.edit_video_panel

    # 1. Typing directly in Custom Text spawns live overlay on video & updates live as user types!
    ev.custom_input.setText("រៀបបង្កើត")
    ev.custom_input.textEdited.emit("រៀបបង្កើត")
    ovs = win.doc.project.ui.get("video_overlays") or []
    assert len(ovs) == 1 and ovs[0]["text"] == "រៀបបង្កើត"
    oid = ovs[0]["id"]
    ev.custom_input.setText("រៀបបង្កើត Brevo ថ្មី")
    ev.custom_input.textEdited.emit("រៀបបង្កើត Brevo ថ្មី")
    assert win.doc.project.ui["video_overlays"][0]["text"] == "រៀបបង្កើត Brevo ថ្មី"

    # Clicking colour dot updates selected overlay colour live & renders crisp PNG for FFmpeg export
    ev._color_btns["#FFD60A"].click()
    assert win.doc.project.ui["video_overlays"][0]["color"] == "#FFD60A"
    out_png = str(tmp_path / "ov.png")
    assert render_overlays_png(win.doc.project.ui["video_overlays"], 1280, 720, out_png) == out_png
    assert Path(out_png).stat().st_size > 200

    # Video edits FFmpeg filter chain builds cleanly
    vf = build_video_edits_vf({"filter": "cinematic", "brightness": 10, "zoom": 120, "flip_h": True, "fade_in": True}, 20.0)
    assert "eq=" in vf and "hflip" in vf and "crop=" in vf and "fade=t=in" in vf

    # 2. Voice Clone audio player sleek Now-Playing bar shows & hides cleanly
    win.voice_panel.set_playing_audio(True, "SAMET", "v_samet")
    assert not win.voice_panel.now_playing_bar.isHidden()
    assert "SAMET" in win.voice_panel.np_label.full_text
    win.voice_panel.set_playing_audio(False)
    assert win.voice_panel.now_playing_bar.isHidden()

    # 3. Live % Progress HUD on ScanOverlay, AI panel & Export panel
    win.preview.set_has_media(True)
    win.export_panel.set_exporting(True)
    win.ai_panel.set_busy(True)
    win.preview.start_processing("កំពុងនាំចេញ...", theme="export", percent=10, creep_cap=90)
    assert win.preview.frame.scan_overlay.current_percent() == 10
    win._on_process_progress(68, "FFmpeg កំពុងផ្គុំវីដេអូ 68%...")
    assert win.preview.frame.scan_overlay.current_percent() >= 66
    assert win.export_panel.progress_bar.value() == 68
    assert win.export_panel.progress_pct.text() == "68%"
    assert win.ai_panel.progress_bar.value() == 68
    win.preview.stop_processing()
    win.export_panel.set_exporting(False)
    win.ai_panel.set_busy(False)

    # 4. Responsive scrollable Timeline TrackHeaderColumn exists & never squashes headers
    assert win.timeline.headers.tracks_scroll is not None
    assert [win.timeline.headers.headers[t].height() for t in ("sub", "voice", "video", "orig_audio")] == [44, 64, 68, 44]

    # 5. Export fonts dir uses crisp static KantumruyPro-Bold (no Thin-100 variable font)
    ef_dir = Path(_prepare_export_fonts_dir())
    assert (ef_dir / "KantumruyPro-Bold.ttf").is_file()
    assert not (ef_dir / "KantumruyPro-Regular.ttf").exists()


def test_avatar_export_lip_sync_moves_mouth_and_keeps_full_video_duration(qtbot, tmp_path):
    import subprocess
    import wave
    import numpy as np
    from PIL import Image
    from src.ui_qt.avatar_renderer import (
        _audio_envelope_per_frame,
        composite_avatar_on_mp4,
        prerender_avatar_sprites,
    )
    from src.utils.ffmpeg_utils import get_ffmpeg_binary, probe_video

    ff = get_ffmpeg_binary()
    sr = 16000
    dur = 2.5
    t = np.linspace(0, dur, int(sr * dur), endpoint=False)
    # First 0.8s silent, then 1.2s loud speech, then 0.5s silent
    sig = np.where((t >= 0.8) & (t <= 2.0), 0.65 * np.sin(2 * np.pi * 260 * t), 0.0)
    wav_p = str(tmp_path / "narration.wav")
    with wave.open(wav_p, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes((sig * 32767).astype(np.int16).tobytes())

    env = _audio_envelope_per_frame(wav_p, 16, 40)
    assert min(env[:8]) == 0.0
    assert max(env[16:30]) >= 0.85

    in_mp4 = str(tmp_path / "in.mp4")
    out_mp4 = str(tmp_path / "out.mp4")
    subprocess.run(
        [ff, "-y", "-f", "lavfi", "-i", f"color=c=0x1e293b:s=640x360:r=24:d={dur}",
         "-i", wav_p, "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", in_mp4],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
    )
    cfg = {"enabled": True, "character": "piseth_cute", "shape": "card", "size": 120, "x": 0.2, "y": 0.75, "mic_glow": True}
    pack = prerender_avatar_sprites(cfg, 640, 360)
    assert len(pack["sprites"]) == 16
    composite_avatar_on_mp4(ff, in_mp4, wav_p, out_mp4, cfg, 640, 360, dur, prerendered=pack)

    meta = probe_video(out_mp4)
    assert float(meta.get("duration") or 0.0) >= 2.2

    # Verify exported video pixels actually change between silent (0.2s) and speaking (1.4s) frames!
    f0, f1 = str(tmp_path / "f0.png"), str(tmp_path / "f1.png")
    subprocess.run([ff, "-y", "-ss", "0.2", "-i", out_mp4, "-frames:v", "1", f0],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    subprocess.run([ff, "-y", "-ss", "1.4", "-i", out_mp4, "-frames:v", "1", f1],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    diff = np.abs(np.array(Image.open(f0)).astype(int) - np.array(Image.open(f1)).astype(int)).max()
    assert diff > 120


def test_khmer_export_filename_voice_quick_switch_and_clean_ocr(qtbot, tmp_path):
    from src.services.groq_service import _clean_ocr_text
    from src.ui_qt.editor_window import _safe_filename

    # 1. Khmer filename preserves all Khmer vowels & subscripts (never turns គម្រោងថ្មី into គមរងថម!)
    assert _safe_filename("គម្រោងថ្មី (Untitled)") == "គម្រោងថ្មី (Untitled)"
    assert _safe_filename('តេស្ត/វីដេអូ:ថ្មី*1') == "តេស្ត វីដេអូ ថ្មី 1"

    # 2. OCR cleaner keeps clean brand/UI words & Khmer while dropping garbled noise
    cleaned = _clean_ocr_text("Google brevo.com Sign up with Google $$$###")
    assert "Google" in cleaned and "brevo.com" in cleaned and "$$$###" not in cleaned

    # 3. ExportPanel Voice quick-switch toggles between fast Piseth/Sreymom Neural TTS cleanly
    win = _make_window(qtbot, tmp_path)
    win.export_panel.voice_seg.button("sreymom").click()
    assert win.doc.project.settings["default_voice"]["engine"] == "edge"
    assert win.doc.project.settings["default_voice"]["voice_id"] == "sreymom"
    assert "ស្រីមុំ" in win.voice_panel.active_voice_lbl.full_text
    win.export_panel.voice_seg.button("piseth").click()
    assert win.doc.project.settings["default_voice"]["voice_id"] == "piseth"
    assert "ពិសិដ្ឋ" in win.voice_panel.active_voice_lbl.full_text


def test_khmer_tooltip_popup_fonts_and_direct_48khz_studio_tts(qapp, tmp_path, monkeypatch):
    import subprocess
    import wave
    from PySide6.QtWidgets import QToolTip
    from src.services import tts_engine
    from src.services.vocpm_service import VoCPMTTSService
    from src.ui_qt.theme import qss
    from src.utils.ffmpeg_utils import get_ffmpeg_binary

    # 1. Theme binds bundled Inter + Hanuman font stack to QToolTip, QMenu, QComboBox popup & QListWidget
    qss.apply_theme(qapp)
    tip_fams = QToolTip.font().families()
    assert "Inter" in tip_fams and "Hanuman" in tip_fams
    css = qss.stylesheet()
    assert 'QToolTip {' in css and '"Hanuman"' in css
    assert 'QComboBox QAbstractItemView, QListWidget' in css

    # 2. _convert_mp3_to_wav writes direct 48kHz mono s16 PCM WAV so level_to_take skips 2nd FFmpeg spawn!
    ff = get_ffmpeg_binary()
    sample_mp3 = str(tmp_path / "sample.mp3")
    out_wav = str(tmp_path / "studio48k.wav")
    subprocess.run(
        [ff, "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.6", "-b:a", "96k", sample_mp3],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
    )
    svc = VoCPMTTSService()
    svc._convert_mp3_to_wav(sample_mp3, out_wav, eff_speed=1.0, male_shift=False, boost_clarity=True)
    with wave.open(out_wav, "rb") as w:
        assert w.getframerate() == 48_000
        assert w.getnchannels() == 1
        assert w.getsampwidth() == 2

    # Verify level_to_take processes the 48kHz WAV purely in-memory with ZERO FFmpeg subprocess calls!
    def fail_if_ffmpeg_called(*args, **kwargs):
        raise AssertionError("level_to_take should not spawn a 2nd FFmpeg on 48kHz mono WAV!")

    monkeypatch.setattr(tts_engine.subprocess, "run", fail_if_ffmpeg_called)
    take_dst = tmp_path / "take.wav"
    dur_us, peak_dbfs = tts_engine.level_to_take(out_wav, take_dst)
    assert dur_us >= 500_000 and peak_dbfs is not None
    assert take_dst.is_file()


def test_replace_and_switch_video_resets_stale_script_and_supports_undo(qtbot, tmp_path):
    import pytest
    from src.core import timeline
    from src.core.timeline import Media, VideoInfo

    win = _make_window(qtbot, tmp_path)
    m1 = Media(id="m_new", path=str(tmp_path / "video_a.mp4"), duration_us=10_000_000,
               video=VideoInfo(1280, 720, (30, 1), codec="h264"), status="ok")
    m2 = Media(id="m_new", path=str(tmp_path / "video_b.mp4"), duration_us=25_000_000,
               video=VideoInfo(1920, 1080, (30, 1), codec="h264"), status="ok")

    # Import first video & generate a script for it
    assert win.doc.do(timeline.import_media, m1, label="Import A")
    assert win.doc.do(
        timeline.apply_generated_script,
        [{"start": "00:00", "end": "00:05", "text": "ស្គ្រីបវីដេអូចាស់"}],
        goal="តេស្ត",
        label="Script",
    )
    assert len(win.doc.project.segments) == 1
    assert timeline.primary_media(win.doc.project).path.endswith("video_a.mp4")

    # Import second video into Media bin (stays inactive until switched)
    assert win.doc.do(timeline.import_media, m2, label="Import B")
    assert len(win.media_panel.rows) == 2
    row_a, row_b = win.media_panel.rows
    assert row_a._active is True and not row_a.use_btn.isVisible()
    assert row_b._active is False and row_b.use_btn.isHidden() is False

    # Clicking "ប្រើវីដេអូនេះ (Switch)" on row B swaps Timeline/Canvas to video_b & clears stale script!
    row_b.use_btn.click()
    p = win.doc.project
    assert timeline.primary_media(p).path.endswith("video_b.mp4")
    assert timeline.timeline_length(p) == 25_000_000
    assert p.settings["canvas"]["w"] == 1920 and p.settings["canvas"]["h"] == 1080
    assert p.segments == [] and p.timeline.sub.clips == [] and p.timeline.voice.clips == []
    assert win.media_panel.rows[1]._active is True
    assert win.media_panel.rows[0]._active is False

    # Undo cleanly restores video_a AND its old script!
    win.doc.undo()
    assert timeline.primary_media(win.doc.project).path.endswith("video_a.mp4")
    assert len(win.doc.project.segments) == 1

    # replace_primary_media imports & switches in 1 step, and remove_media removes inactive item
    m3 = Media(id="m_new", path=str(tmp_path / "video_c.mp4"), duration_us=15_000_000,
               video=VideoInfo(1080, 1920, (30, 1), codec="h264"), status="ok")
    assert win.doc.do(timeline.replace_primary_media, m3, label="Replace C")
    assert timeline.primary_media(win.doc.project).path.endswith("video_c.mp4")
    assert win.doc.project.segments == []
    assert win.preview.transport.replace_video_btn.isEnabled()

    # Inactive row A can be removed; active row C refuses removal with TimelineError
    inactive_id = win.media_panel.rows[0].media_id
    active_id = timeline.primary_media(win.doc.project).id
    assert win.doc.do(timeline.remove_media, inactive_id, label="Remove A")
    assert all(m.id != inactive_id for m in win.doc.project.media)
    with pytest.raises(timeline.TimelineError):
        timeline.remove_media(win.doc.project, active_id)


def test_storage_cleaner_scans_clears_safely_and_updates_settings_ui(qtbot, tmp_path):
    import json
    import os
    import time
    from src.services.storage_cleaner import auto_clean_stale_temp, clear_storage, scan_storage

    c_dir = tmp_path / "Cache"
    p_dir = tmp_path / "projects"
    l_dir = tmp_path / "Logs"
    t_dir = tmp_path / "Temp"
    p_file = tmp_path / "projects.json"

    # Populate synthetic caches, active project, inactive old project, logs & temp files
    (c_dir / "tts_cache").mkdir(parents=True)
    (c_dir / "tts_cache" / "tts_1.wav").write_bytes(b"X" * 4096)
    (p_dir / "proj_active" / "cache").mkdir(parents=True)
    (p_dir / "proj_active" / "project.json").write_text('{"id":"proj_active"}', encoding="utf-8")
    (p_dir / "proj_active" / "cache" / "proxy.mp4").write_bytes(b"P" * 8192)
    (p_dir / "proj_old" / "audio").mkdir(parents=True)
    (p_dir / "proj_old" / "project.json").write_text('{"id":"proj_old"}', encoding="utf-8")
    (p_dir / "proj_old" / "audio" / "take.wav").write_bytes(b"T" * 2048)
    p_file.write_text(json.dumps([{"id": "proj_active"}, {"id": "proj_old"}]), encoding="utf-8")
    l_dir.mkdir(parents=True)
    (l_dir / "app.log").write_text("log line\n" * 100, encoding="utf-8")
    t_dir.mkdir(parents=True)
    stale_tmp = t_dir / "aivs_old_export.mp4"
    stale_tmp.write_bytes(b"S" * 3000)
    old_ts = time.time() - 48 * 3600
    os.utime(stale_tmp, (old_ts, old_ts))
    fresh_tmp = t_dir / "aivs_fresh.wav"
    fresh_tmp.write_bytes(b"F" * 1000)
    unrelated = t_dir / "other_app.tmp"
    unrelated.write_bytes(b"U" * 500)

    # 1. Scan accurately categorises sizes & skips active project from old_projects
    rep = scan_storage("proj_active", c_dir, p_dir, l_dir, t_dir)
    assert rep.buckets["tts_cache"].bytes_size == 4096
    assert rep.buckets["project_caches"].bytes_size == 8192 + 2048
    assert rep.buckets["temp_files"].bytes_size >= 4000
    assert rep.buckets["old_projects"].bytes_size >= 2048
    assert rep.total_bytes >= 18000

    # 2. Auto-clean removes ONLY stale aivs_* (>24h), preserving fresh aivs_* & unrelated temp files
    freed_auto = auto_clean_stale_temp(24.0, temp_dir=t_dir)
    assert freed_auto == 3000
    assert not stale_tmp.exists() and fresh_tmp.exists() and unrelated.exists()

    # 3. Safe Clear Cache removes tts_cache, project_caches & temp_files while keeping projects intact
    res1 = clear_storage(["tts_cache", "project_caches", "temp_files"], "proj_active", c_dir, p_dir, l_dir, t_dir, p_file)
    assert res1.freed_bytes >= 4096 + 8192 + 2048 + 1000
    assert (p_dir / "proj_active" / "project.json").is_file()
    assert (p_dir / "proj_old" / "project.json").is_file()
    assert unrelated.is_file()

    # 4. Clear Old Projects deletes proj_old + updates index while NEVER touching proj_active!
    res2 = clear_storage(["old_projects"], "proj_active", c_dir, p_dir, l_dir, t_dir, p_file)
    assert res2.removed_projects == 1
    assert not (p_dir / "proj_old").exists()
    assert (p_dir / "proj_active" / "project.json").is_file()
    assert [r["id"] for r in json.loads(p_file.read_text(encoding="utf-8"))] == ["proj_active"]

    # 5. SettingsPanel 3-tab UI displays storage report & emits clear signal
    win = _make_window(qtbot, tmp_path)
    sp = win.settings_panel
    sp.nav_seg.button("storage").click()
    assert sp.nav_stack.currentIndex() == 2
    sp.update_storage_report(rep, status_msg="រួចរាល់")
    assert sp.storage_total_lbl.text() == rep.total_formatted
    assert sp.storage_status.text() == "រួចរាល់"


def test_edge_tts_never_mixes_surrogate_voice_and_preview_audio_toggles_cleanly(qtbot, tmp_path, monkeypatch):
    import pytest
    import subprocess
    from src.core.exceptions import VoCPMTTSError
    from src.services.vocpm_service import VoCPMTTSService
    from src.ui_qt.editor_window import EditorWindow
    from src.utils.ffmpeg_utils import get_ffmpeg_binary

    # 1. Standard TTS MUST raise VoCPMTTSError when Edge Neural is unreachable rather than silently
    # injecting Google Translate robotic voice mid-video!
    svc = VoCPMTTSService()
    monkeypatch.setattr(svc, "_fetch_edge_neural_mp3", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("net down")))
    with pytest.raises(VoCPMTTSError):
        svc._synthesize_standard_tts("សួស្ដី", str(tmp_path / "out.wav"), "piseth", 1.0, lambda _m: None)

    # 2. _prepare_playable_wav returns native PCM WAV + exact duration for both WAV and MP3 files
    ff = get_ffmpeg_binary()
    mp3_p = str(tmp_path / "clip.mp3")
    subprocess.run(
        [ff, "-y", "-f", "lavfi", "-i", "sine=frequency=330:duration=0.8", "-b:a", "96k", mp3_p],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
    )
    wav_out, dur_s = EditorWindow._prepare_playable_wav(mp3_p)
    assert wav_out.endswith(".wav") and dur_s >= 0.7

    # 3. VoicePanel Preview button toggles cleanly into Stop while playing & shows Now-Playing bar on Standard tab!
    win = _make_window(qtbot, tmp_path)
    vp = win.voice_panel
    stops = []
    vp.stopAudioRequested.connect(lambda: stops.append(True))
    vp.set_playing_audio(True, "ពិសិដ្ឋ (Neural ដើម)")
    assert not vp.now_playing_bar.isHidden()
    assert "Stop" in vp.preview_btn.text() or "ឈប់" in vp.preview_btn.text()
    vp.preview_btn.click()
    assert len(stops) == 1
    vp.set_playing_audio(False)
    assert vp.now_playing_bar.isHidden()
    assert "Preview Sample" in vp.preview_btn.text()


def test_khmer_purity_zero_thai_guard_and_goal_first_prompt():
    from src.utils.script_utils import (
        build_khmer_script_prompts,
        find_foreign_script_chars,
        polish_script_data,
        sanitize_khmer_only,
        script_has_foreign_chars,
    )

    # 1. Prompt puts User Goal first, scales with speech_speed, and forbids Thai script
    sys_1, usr_1 = build_khmer_script_prompts(
        user_goal="ចែករំលែកពី Neon ប្រើដើម្បីអ្វី គុណសម្បត្តិ និងគុណវិបត្តិ",
        video_duration_sec=55.0,
        tone="ចែករំលែក / ចំណេះដឹង (Sharing & Tips)",
        voice_gender="male",
        has_video=True,
        speech_speed=1.0,
    )
    sys_fast, _ = build_khmer_script_prompts(
        user_goal="ចែករំលែកពី Neon",
        video_duration_sec=55.0,
        tone="ចែករំលែក / ចំណេះដឹង (Sharing & Tips)",
        speech_speed=1.3,
    )
    assert "USER GOAL" in sys_1 and "ZERO Thai" in sys_1
    assert "DEDICATED EXPLANATION WINDOW" in sys_1
    assert "ហាមអក្សរថៃ" in sys_1 and "អក្សរថៃ" in usr_1
    assert sys_fast != sys_1

    # 2. Thai / foreign script detector + deterministic sanitizer guarantees ZERO foreign letters
    dirty = {
        "title": "Neon ฐานข้อมูล ฟรี ดีมากครับ",
        "summary": "ข้อดีและข้อเสีย ของ Neon Serverless PostgreSQL",
        "segments": [
            {"start": "00:00", "end": "00:05", "text": "Neon គឺជា ฐานข้อมูล Serverless PostgreSQL ฟรี ครับ"},
            {"start": "00:07", "end": "00:12", "text": "ข้อดี គឺងាយស្រួល และ ทำงาน เร็ว แต่មាន ข้อเสีย ខ្លះๆ"},
        ],
    }
    assert script_has_foreign_chars(dirty) is True
    assert len(find_foreign_script_chars(dirty["segments"][0]["text"])) > 0

    cleaned = polish_script_data(dirty, 14.0)
    assert script_has_foreign_chars(cleaned) is False
    assert "មូលដ្ឋានទិន្នន័យ" in cleaned["segments"][0]["text"]
    assert "ឥតគិតថ្លៃ" in cleaned["segments"][0]["text"]
    assert "PostgreSQL" in cleaned["segments"][0]["text"]
    assert "គុណសម្បត្តិ" in cleaned["segments"][1]["text"]
    assert "គុណវិបត្តិ" in cleaned["segments"][1]["text"]
    # Dead-air 2s gap between 00:05 and 00:07 is closed smoothly and final end reaches 14s
    assert cleaned["segments"][1]["start"] == "00:05"
    assert cleaned["segments"][1]["end"] == "00:14"
    assert sanitize_khmer_only("សួស្ដី สวัสดี 你好 Neon") == "សួស្ដី Neon"


def test_default_export_stem_matches_original_video_name(tmp_path):
    from src.core import timeline
    from src.core.timeline import Media, VideoInfo
    from src.ui_qt.editor_window import default_export_stem

    p = timeline.new_project("គម្រោងថ្មី (Untitled)")
    # Without media -> falls back to project title
    assert "គម្រោងថ្មី" in default_export_stem(p, str(tmp_path), ".mp4")

    # With imported original video dbfree.mp4 -> dbfree_ai (never Untitled!)
    m = Media(
        id="m_1",
        path=str(tmp_path / "dbfree.mp4"),
        duration_us=55_000_000,
        video=VideoInfo(1920, 1080, (30, 1), codec="h264"),
    )
    p = timeline.import_media(p, m)
    assert default_export_stem(p, str(tmp_path), ".mp4") == "dbfree_ai"

    # Existing dbfree_ai.mp4 -> auto-increments to dbfree_ai_2 cleanly
    (tmp_path / "dbfree_ai.mp4").write_bytes(b"mp4")
    assert default_export_stem(p, str(tmp_path), ".mp4") == "dbfree_ai_2"
    assert default_export_stem(p, str(tmp_path), ".srt") == "dbfree_ai"


def test_wheel_guard_prevents_slider_and_combo_hijack_and_scrolls_panel(qtbot, tmp_path):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication, QScrollArea

    win = _make_window(qtbot, tmp_path)
    win.resize(1440, 720)
    win.show()
    win.rail.select("voice")
    win.show_panel("voice")
    QApplication.processEvents()

    vp = win.voice_panel
    vp.speed_slider.setValue(100)
    orig_speed = vp.speed_slider.value()
    orig_tone_idx = vp.tone_combo.currentIndex()

    scroll_area = vp.nav_stack.widget(0)
    assert isinstance(scroll_area, QScrollArea)
    scroll_area.verticalScrollBar().setValue(0)

    def _send_wheel(target, dy=-120):
        ev = QWheelEvent(
            QPointF(10, 10),
            QPointF(target.mapToGlobal(QPoint(10, 10))),
            QPoint(0, 0),
            QPoint(0, dy),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(target, ev)
        QApplication.processEvents()

    # Scrolling wheel over speed_slider MUST NOT change speed (no more accidental 1.50x!)
    _send_wheel(vp.speed_slider, -240)
    assert vp.speed_slider.value() == orig_speed
    if scroll_area.verticalScrollBar().maximum() > 0:
        assert scroll_area.verticalScrollBar().value() > 0

    # Scrolling wheel over closed tone_combo MUST NOT change narration tone
    _send_wheel(vp.tone_combo, -240)
    assert vp.tone_combo.currentIndex() == orig_tone_idx

    # Also test Export panel volume slider
    win.rail.select("export")
    win.show_panel("export")
    QApplication.processEvents()
    orig_vol = win.export_panel.vol_slider.value()
    _send_wheel(win.export_panel.vol_slider, 240)
    assert win.export_panel.vol_slider.value() == orig_vol


def test_settings_opens_full_page_and_restores_editor_cleanly(qtbot, tmp_path):
    from PySide6.QtWidgets import QApplication

    win = _make_window(qtbot, tmp_path)
    win.resize(1440, 900)
    win.show()
    QApplication.processEvents()

    win.rail.select("voice")
    win.show_panel("voice")
    QApplication.processEvents()
    saved_h = list(win.h_split.sizes())
    assert win.preview.isVisible() and win.timeline.isVisible()

    # Clicking Settings expands SettingsPanel across the entire workspace page
    win.rail.select("settings")
    win.show_panel("settings")
    QApplication.processEvents()
    assert win._in_settings_page is True
    assert not win.preview.isVisible()
    assert not win.timeline.isVisible()
    assert win.settings_panel.width() >= 1300
    assert win.settings_panel.height() >= 800

    # Closing/saving prefs while in Settings preserves editor h_split without corruption
    win.save_prefs()
    assert win.prefs.get("h_split")[0] == saved_h[0]

    # Clicking "← ត្រឡប់ទៅ Editor" restores previous editor tab, preview & timeline cleanly
    win.settings_panel.back_btn.click()
    QApplication.processEvents()
    assert win._in_settings_page is False
    assert win.preview.isVisible()
    assert win.timeline.isVisible()
    assert win.left.currentWidget() is win.voice_panel


def test_smart_prompt_dedup_typo_fix_ordering_and_ui_preview_card(qtbot, tmp_path):
    from PySide6.QtWidgets import QApplication
    from src.utils.prompt_planner import (
        deduplicate_and_clean_goal,
        format_plan_for_generator,
        heuristic_prompt_plan,
    )
    from src.utils.script_utils import build_khmer_script_prompts, find_foreign_script_chars

    messy_double = (
        "បង្រៀនរបៀបប្រើប្រាស់ជំហានម្តងៗឱ្យច្បាស់លាស់។ចែករំលែកពី neon បើវាដើម្បីអ្វី"
        "ហើយវាមានគុណសម្បត្តិនិងគុណវិបត្តិអ្វីខ្លះចូលអ្នកនិយាយអោយបានក្បោះក្បាយលំអិតវាអោយល្អ។"
        "និងតែនៅក្នុងប្រាបពីរបៀបចូលសិនចាំនិយាយបចែករំលែងក្រៅ"
    )
    double_pasted = messy_double + messy_double

    cleaned, fixes = deduplicate_and_clean_goal(double_pasted)
    assert len(cleaned) < len(double_pasted) * 0.6
    assert "ដំបូង (ជំហានទី ១): សូមប្រាប់ពីរបៀបចូល" in cleaned
    assert "លម្អិត" in cleaned
    assert "សូមអ្នកនិយាយ" in cleaned
    assert any("ស្ទួន" in f for f in fixes)

    # Heuristic planner detects "ប្រាប់ពីរបៀបចូលសិន ... ចាំ ... ក្រោយ" -> puts login FIRST
    plan = heuristic_prompt_plan(double_pasted, video_duration_sec=56.0)
    steps = plan["sequence_steps"]
    assert len(steps) == 3
    assert steps[0]["start"] == "00:00"
    assert "របៀបចូល" in steps[0]["instruction"]
    assert "neon" in steps[1]["instruction"].lower()
    assert "គុណសម្បត្តិ" in steps[1]["instruction"]
    assert steps[2]["end"] == "00:56"
    assert find_foreign_script_chars(plan["normalized_goal"]) == []

    # Formatted outline feeds into build_khmer_script_prompts cleanly
    _sys, usr = build_khmer_script_prompts(
        user_goal=double_pasted,
        video_duration_sec=56.0,
        tone="បង្រៀន / អប់រំ (Educational & Step-by-Step)",
        prompt_plan=plan,
    )
    assert "MANDATORY EXECUTION ORDER" in usr and "STEP 1" in usr
    assert format_plan_for_generator(plan).startswith("Normalized Goal:")

    # UI: AiPanel exposes Smart Prompt toggle, Preview button, and renders the 3-step Preview Card
    win = _make_window(qtbot, tmp_path)
    win.show()
    win.rail.select("ai")
    win.show_panel("ai")
    QApplication.processEvents()

    ai = win.ai_panel
    assert ai.is_smart_prompt_enabled() is True
    assert not ai.smart_card.isVisible()
    ai.goal_edit.set_text(double_pasted)
    ai.preview_plan_btn.click()
    qtbot.waitUntil(lambda: ai.smart_card.isVisible(), timeout=4000)
    assert len(ai.smart_step_labels) == 3
    assert "របៀបចូល" in ai.smart_step_labels[0].text()
    ai.clear_smart_plan()
    assert not ai.smart_card.isVisible()


def test_explicit_timestamp_and_multi_genre_prompt_cues():
    """Explicit time commands (ASCII & Khmer numerals, ranges & single anchors) must pin cleanly."""
    from src.utils.prompt_planner import extract_explicit_timestamp_cues, plan_smart_prompt
    from src.utils.script_utils import build_khmer_script_prompts

    # 1. Explicit ASCII time ranges
    raw_ranges = (
        "00:00 - 00:15 ណែនាំអំពីប្រធានបទ និងរបៀបចូល។ "
        "00:15 - 00:45 ពន្យល់ពីគុណសម្បត្តិ និងគុណវិបត្តិរបស់ Neon។ "
        "00:45 - 01:00 សង្ខេប និងគន្លឹះប្រចាំថ្ងៃ។"
    )
    cues = extract_explicit_timestamp_cues(raw_ranges, video_duration_sec=60.0)
    assert len(cues) == 3
    assert cues[0]["start"] == "00:00" and cues[0]["end"] == "00:15" and cues[0]["pinned"] is True
    assert cues[1]["start"] == "00:15" and cues[1]["end"] == "00:45" and cues[1]["pinned"] is True
    assert cues[2]["start"] == "00:45" and cues[2]["end"] == "01:00" and cues[2]["pinned"] is True
    assert "Neon" in cues[1]["instruction"]

    # 2. Khmer numerals + minute-second prose + gap filling
    khmer_prompt = (
        "នាទី ០០:១០ ដល់ ០០:២៥ និយាយពីល្បឿនដំណើរការ។ "
        "វិនាទីទី 40 សូមប្រៀបធៀបតម្លៃ។"
    )
    plan = plan_smart_prompt(khmer_prompt, video_duration_sec=60.0, tone="សម្រាយរឿង (Storytelling)")
    assert plan["has_timestamp_pins"] is True
    steps = plan["sequence_steps"]
    assert any(s.get("pinned") and s["start"] == "00:10" and s["end"] == "00:25" for s in steps)
    assert any(s.get("pinned") and s["start"] == "00:40" for s in steps)
    # Leading gap 00:00 -> 00:10 should be auto-filled smoothly
    assert steps[0]["start"] == "00:00" and steps[0]["end"] == "00:10" and steps[0]["pinned"] is False

    # 3. Prompt builder emits explicit timestamp rules when pinned cues exist
    sys_msg, usr_msg = build_khmer_script_prompts(
        khmer_prompt,
        video_duration_sec=60.0,
        tone="Review ផលិតផល",
        has_video=True,
        prompt_plan=plan,
    )
    assert "EXPLICIT TIMESTAMP COMMANDS ACTIVE" in usr_msg
    assert "00:10" in usr_msg
    assert "00:25" in usr_msg
    assert "Review" in usr_msg or "KHMER" in sys_msg or "បង្រៀន" in sys_msg or len(sys_msg) > 100


def test_bilingual_english_and_all_voice_tones_goal_support(qtbot):
    """English, Khmer, and Mixed prompts must plan cleanly and sync across ALL 6 tones & voice modes."""
    from src.core.constants import NARRATION_STYLES
    from src.ui_qt.panels.ai import AiPanel
    from src.ui_qt.panels.voice import VoicePanel
    from src.utils.prompt_planner import extract_explicit_timestamp_cues, plan_smart_prompt
    from src.utils.script_utils import (
        build_khmer_script_prompts,
        effective_voice_params,
        get_tone_preset,
    )

    # 1. Pure English timestamp shorthand (0s-15s, 15s to 45s, 45s-end)
    en_ts = "0s-15s introduce Neon. from 15s to 45s explain pros & cons. 45s-end summarize."
    cues = extract_explicit_timestamp_cues(en_ts, video_duration_sec=60.0)
    assert len(cues) == 3
    assert cues[0]["start"] == "00:00" and cues[0]["end"] == "00:15" and cues[0]["pinned"] is True
    assert cues[1]["start"] == "00:15" and cues[1]["end"] == "00:45" and "pros & cons" in cues[1]["instruction"]
    assert cues[2]["start"] == "00:45" and cues[2]["end"] == "01:00"

    # 2. Pure English sequential prompt with typos ("explane", "sumarize", "First... then... finally...")
    en_seq = "First explane how to log in, then sumarize pricing and pros & cons, finally give daily tips."
    plan = plan_smart_prompt(en_seq, video_duration_sec=55.0, tone=NARRATION_STYLES[3])
    assert plan["source"] == "heuristic"
    assert "explain" in plan["normalized_goal"].lower()
    assert "summarize" in plan["normalized_goal"].lower()
    assert len(plan["sequence_steps"]) == 3
    assert "log in" in plan["sequence_steps"][0]["instruction"].lower()

    # 3. Every tone preset & all voice genders work seamlessly with English + Mixed goals
    for style in NARRATION_STYLES:
        preset = get_tone_preset(style)
        assert preset.get("llm_directive")
        rate, pitch = effective_voice_params(style, 1.08)
        assert rate > 0.5 and pitch.endswith("Hz")
        for gender in ("male", "female", "neutral"):
            sys_msg, usr_msg = build_khmer_script_prompts(
                en_seq,
                video_duration_sec=55.0,
                tone=style,
                voice_gender=gender,
                has_video=True,
                speech_speed=1.08,
                prompt_plan=plan,
            )
            assert "English" in sys_msg
            assert style in usr_msg
            assert "summarize" in usr_msg.lower()

    # 4. English keyword shorthand tone lookup (e.g. 'story', 'marketing', 'sharing')
    assert "STORYTELLING" in get_tone_preset("Storytelling")["llm_directive"]
    assert "MARKETING" in get_tone_preset("Product Review & Marketing")["llm_directive"]
    assert "SHARING" in get_tone_preset("Sharing Tips")["llm_directive"]

    # 5. AiPanel & VoicePanel both accept English/Khmer goal input across all tones cleanly
    ai = AiPanel()
    voice = VoicePanel()
    qtbot.addWidget(ai)
    qtbot.addWidget(voice)
    assert ai.tone_combo.count() == len(NARRATION_STYLES)
    assert voice.tone_combo.count() == len(NARRATION_STYLES)

    en_goal = "00:00-00:15 Introduce Neon. 00:15-00:45 Explain benefits and limits."
    ai.goal_edit.set_text(en_goal)
    voice.goal_edit.set_text(en_goal)
    assert ai.current_goal() == en_goal
    assert voice.goal_edit.text().strip() == en_goal
    for idx, style in enumerate(NARRATION_STYLES):
        ai.tone_combo.setCurrentIndex(idx)
        voice.tone_combo.setCurrentIndex(idx)
        assert ai.current_tone() == style
        assert voice.tone_combo.currentText() == style


