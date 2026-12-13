"""Cute Studio Cartoon Avatar renderer with studio condenser microphone & real-time mouth lip-sync.

Draws crisp high-DPI chibi characters inside a cozy neon podcast studio booth:
  - piseth_cute: Cute Studio Boy (headphones, hoodie, mic in front)
  - sreymom_cute: Cute Studio Girl (bob hair, pink clip, headphones, mic in front)
  - bear_cute: Cute Studio Teddy Bear (round ears, bow-tie, headphones, mic in front)
  - cat_cute: Cute Studio Cat (cat ears, whiskers, headphones, mic in front)

Used both live at 24fps on PreviewPanel's VideoCanvasOverlay AND for burning real audio-driven
lip-sync animation onto the final exported MP4 video via FFmpeg!
"""
import math
import os
import subprocess
import wave
from typing import Dict, List, Optional, Tuple

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)

AVATAR_PRESETS = (
    {
        "id": "piseth_cute",
        "title": "ពិសិដ្ឋ Cute",
        "sub": "Studio Boy",
        "accent": "#6D5DFC",
        "bg1": "#1E1B4B",
        "bg2": "#0F172A",
        "skin": "#FDE2C8",
        "hair": "#1E293B",
        "shirt": "#4F46E5",
        "headphone": "#38BDF8",
    },
    {
        "id": "sreymom_cute",
        "title": "ស្រីមុំ Cute",
        "sub": "Studio Girl",
        "accent": "#EC4899",
        "bg1": "#3B133D",
        "bg2": "#1A102B",
        "skin": "#FFE6D5",
        "hair": "#2D1B2E",
        "shirt": "#EC4899",
        "headphone": "#F472B6",
    },
    {
        "id": "bear_cute",
        "title": "កូនខ្លាឃ្មុំ Cute",
        "sub": "Studio Bear",
        "accent": "#F59E0B",
        "bg1": "#2D1E12",
        "bg2": "#141016",
        "skin": "#C68B59",
        "hair": "#9A6238",
        "shirt": "#0EA5E9",
        "headphone": "#FBBF24",
    },
    {
        "id": "cat_cute",
        "title": "កូនឆ្មា Cute",
        "sub": "Studio Cat",
        "accent": "#22D3EE",
        "bg1": "#102A3A",
        "bg2": "#0E1420",
        "skin": "#FFF5E8",
        "hair": "#FDBA74",
        "shirt": "#10B981",
        "headphone": "#22D3EE",
    },
)

_BY_ID: Dict[str, dict] = {a["id"]: a for a in AVATAR_PRESETS}


def get_avatar_preset(character_id: str) -> dict:
    return _BY_ID.get(str(character_id), AVATAR_PRESETS[0])


def draw_cute_studio_avatar(
    p: QPainter,
    rect: QRectF,
    character: str = "piseth_cute",
    shape: str = "card",
    mouth_open: float = 0.0,
    blink: bool = False,
    bob_phase: float = 0.0,
    mic_glow: bool = True,
) -> None:
    """Draw the cute studio avatar with studio mic & animated lip-sync mouth inside `rect`."""
    preset = get_avatar_preset(character)
    mouth = max(0.0, min(1.0, float(mouth_open)))
    w, h = rect.width(), rect.height()
    if w < 24 or h < 24:
        return

    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    # Clip to rounded studio card or circle
    clip = QPainterPath()
    if shape == "circle":
        side = min(w, h)
        crect = QRectF(rect.center().x() - side / 2, rect.center().y() - side / 2, side, side)
        clip.addEllipse(crect)
    else:
        crect = QRectF(rect)
        clip.addRoundedRect(crect, min(w, h) * 0.16, min(w, h) * 0.16)
    p.setClipPath(clip)

    # Normalize drawing to a 200x200 virtual studio canvas
    sx, sy = crect.width() / 200.0, crect.height() / 200.0
    s = min(sx, sy)
    p.translate(crect.center().x() - 100.0 * s, crect.center().y() - 100.0 * s)
    p.scale(s, s)

    # 1. Cozy neon studio backdrop + acoustic wall stripes + soft ring light
    bg_grad = QLinearGradient(0, 0, 0, 200)
    bg_grad.setColorAt(0.0, QColor(preset["bg1"]))
    bg_grad.setColorAt(1.0, QColor(preset["bg2"]))
    p.fillRect(QRectF(0, 0, 200, 200), bg_grad)

    # Subtle studio acoustic foam diagonal lines
    p.setPen(QPen(QColor(255, 255, 255, 16), 2))
    for x in range(-40, 240, 22):
        p.drawLine(x, 0, x + 50, 140)

    # Soft studio backlight halo behind character
    halo = QRadialGradient(100, 96, 82)
    ac = QColor(preset["accent"])
    halo.setColorAt(0.0, QColor(ac.red(), ac.green(), ac.blue(), 110 + int(45 * mouth)))
    halo.setColorAt(0.7, QColor(ac.red(), ac.green(), ac.blue(), 22))
    halo.setColorAt(1.0, QColor(0, 0, 0, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(halo)
    p.drawEllipse(QRectF(16, 14, 168, 168))

    # Gentle lively head/body bob while speaking
    bob_y = -2.8 * math.sin(bob_phase) * (0.25 + 0.75 * mouth)

    # 2. Cozy studio desk at bottom
    p.setBrush(QColor("#1E202C"))
    p.drawRect(QRectF(0, 164, 200, 40))
    p.setPen(QPen(QColor(preset["accent"]), 2.0))
    p.drawLine(0, 164, 200, 164)

    p.save()
    p.translate(0, bob_y)

    # 3. Cute shoulders / hoodie
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(preset["shirt"]))
    p.drawRoundedRect(QRectF(52, 134, 96, 52), 28, 28)
    # Hoodie collar / cute accent
    p.setBrush(QColor(255, 255, 255, 45))
    p.drawRoundedRect(QRectF(80, 138, 40, 16), 8, 8)
    if character == "bear_cute":
        # Cute red bow-tie
        p.setBrush(QColor("#EF4444"))
        p.drawEllipse(QRectF(84, 142, 14, 10))
        p.drawEllipse(QRectF(102, 142, 14, 10))
        p.setBrush(QColor("#FCA5A5"))
        p.drawEllipse(QRectF(96, 144, 8, 6))

    # Neck
    p.setBrush(QColor(preset["skin"]))
    p.drawRoundedRect(QRectF(90, 124, 20, 18), 6, 6)

    # 4. Back hair (for Sreymom) or animal ears (Bear / Cat)
    if character == "sreymom_cute":
        p.setBrush(QColor(preset["hair"]))
        p.drawRoundedRect(QRectF(42, 42, 116, 102), 46, 46)
    elif character == "bear_cute":
        p.setBrush(QColor(preset["skin"]))
        p.drawEllipse(QRectF(44, 34, 32, 32))
        p.drawEllipse(QRectF(124, 34, 32, 32))
        p.setBrush(QColor("#F3C5A2"))
        p.drawEllipse(QRectF(52, 42, 16, 16))
        p.drawEllipse(QRectF(132, 42, 16, 16))
    elif character == "cat_cute":
        p.setBrush(QColor(preset["skin"]))
        left_ear = QPainterPath()
        left_ear.moveTo(50, 72)
        left_ear.lineTo(54, 32)
        left_ear.lineTo(84, 54)
        left_ear.closeSubpath()
        p.drawPath(left_ear)
        right_ear = QPainterPath()
        right_ear.moveTo(150, 72)
        right_ear.lineTo(146, 32)
        right_ear.lineTo(116, 54)
        right_ear.closeSubpath()
        p.drawPath(right_ear)
        p.setBrush(QColor("#F9A8D4"))
        inner_l = QPainterPath()
        inner_l.moveTo(57, 66)
        inner_l.lineTo(59, 43)
        inner_l.lineTo(76, 56)
        inner_l.closeSubpath()
        p.drawPath(inner_l)
        inner_r = QPainterPath()
        inner_r.moveTo(143, 66)
        inner_r.lineTo(141, 43)
        inner_r.lineTo(124, 56)
        inner_r.closeSubpath()
        p.drawPath(inner_r)

    # 5. Studio Headphone Arch (over top of head)
    hp_col = QColor(preset["headphone"])
    p.setPen(QPen(hp_col, 8.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(42, 30, 116, 114), 10 * 16, 160 * 16)

    # 6. Cute Chibi Head
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(preset["skin"]))
    p.drawEllipse(QRectF(52, 46, 96, 88))

    # Front hair bangs (Human characters)
    if character == "piseth_cute":
        p.setBrush(QColor(preset["hair"]))
        bangs = QPainterPath()
        bangs.addRoundedRect(QRectF(50, 38, 100, 42), 26, 26)
        p.drawPath(bangs)
        # Cute side-swept hair tuft
        tuft = QPainterPath()
        tuft.moveTo(62, 68)
        tuft.quadTo(92, 86, 128, 66)
        tuft.lineTo(148, 76)
        tuft.lineTo(148, 54)
        tuft.lineTo(52, 54)
        tuft.closeSubpath()
        p.drawPath(tuft)
    elif character == "sreymom_cute":
        p.setBrush(QColor(preset["hair"]))
        p.drawRoundedRect(QRectF(50, 40, 100, 36), 24, 24)
        # Cute pink star hairclip
        p.setBrush(QColor("#F472B6"))
        p.drawRoundedRect(QRectF(122, 60, 16, 7), 3.5, 3.5)
    elif character == "bear_cute":
        # Cute lighter snout muzzle
        p.setBrush(QColor("#F7DFC4"))
        p.drawEllipse(QRectF(80, 96, 40, 28))
        p.setBrush(QColor("#3E2723"))
        p.drawEllipse(QRectF(94, 98, 12, 8))
    elif character == "cat_cute":
        # Cute pink triangle nose + whiskers
        p.setBrush(QColor("#FB7185"))
        p.drawEllipse(QRectF(96, 98, 8, 6))
        p.setPen(QPen(QColor("#CBD5E1"), 1.6))
        p.drawLine(56, 96, 74, 99)
        p.drawLine(54, 104, 73, 104)
        p.drawLine(144, 96, 126, 99)
        p.drawLine(146, 104, 127, 104)

    # 7. Headphone Earcups (glowing softly when speaking!)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#1E2433"))
    p.drawRoundedRect(QRectF(40, 74, 18, 36), 9, 9)
    p.drawRoundedRect(QRectF(142, 74, 18, 36), 9, 9)
    p.setBrush(hp_col)
    p.drawRoundedRect(QRectF(43, 80, 8, 24), 4, 4)
    p.drawRoundedRect(QRectF(149, 80, 8, 24), 4, 4)

    # 8. Big Shiny Chibi Eyes + Blink
    if blink:
        p.setPen(QPen(QColor("#1E1B24"), 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(69, 80, 18, 12), 10 * 16, 160 * 16)
        p.drawArc(QRectF(113, 80, 18, 12), 10 * 16, 160 * 16)
    else:
        for ex in (78, 122):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#18181B"))
            p.drawEllipse(QRectF(ex - 7.5, 78, 15, 17))
            # Sparkling anime catchlights
            p.setBrush(QColor("#FFFFFF"))
            p.drawEllipse(QRectF(ex - 4.5, 81, 5.5, 5.5))
            p.drawEllipse(QRectF(ex + 1.5, 88, 2.8, 2.8))

    # Cute rosy blushed cheeks
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(251, 113, 133, 95))
    p.drawEllipse(QRectF(60, 96, 16, 9))
    p.drawEllipse(QRectF(124, 96, 16, 9))

    # 9. ANIMATED LIP-SYNC MOUTH (ហើបមាត់និយាយ!) — placed cleanly above the condenser mic
    mouth_y = 105.0 if character in ("bear_cute", "cat_cute") else 103.5
    if mouth < 0.08:
        # Relaxed cute smile
        p.setPen(QPen(QColor("#5C2D2D"), 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(89, mouth_y - 4, 22, 12), 200 * 16, 140 * 16)
    else:
        # Talking mouth opens dynamically from subtle 'o' to wide expressive speaking 'D'
        mw = 14.0 + 13.0 * mouth
        mh = 6.0 + 15.5 * mouth
        mrect = QRectF(100.0 - mw / 2.0, mouth_y - 2.5, mw, mh)
        p.setPen(QPen(QColor("#4A1D1D"), 1.8))
        p.setBrush(QColor("#7F1D1D"))
        p.drawRoundedRect(mrect, mw * 0.45, mh * 0.48)
        # Cute pink tongue inside mouth
        if mh > 8.5:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#FB7185"))
            p.drawEllipse(QRectF(100.0 - mw * 0.32, mrect.bottom() - mh * 0.44, mw * 0.64, mh * 0.44))
        # Upper teeth highlight
        if mh > 10.5:
            p.setBrush(QColor("#FFFFFF"))
            p.drawRoundedRect(QRectF(100.0 - mw * 0.34, mrect.top() + 1.0, mw * 0.68, 3.2), 1.5, 1.5)

    p.restore()  # end character bob

    # 10. STUDIO CONDENSER MICROPHONE RIGHT IN FRONT OF CHARACTER (positioned cleanly below mouth!)
    # Boom arm coming cleanly from bottom-right desk to front-center-bottom
    p.setPen(QPen(QColor("#334155"), 5.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(178, 195), QPointF(146, 158))
    p.drawLine(QPointF(146, 158), QPointF(112, 149))

    # Shock-mount ring
    p.setPen(QPen(QColor("#64748B"), 2.2))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QRectF(88, 140, 24, 18))

    # Condenser microphone body & grille right in front of the speaker
    p.setPen(QPen(QColor("#94A3B8"), 1.5))
    p.setBrush(QColor("#1E293B"))
    p.drawRoundedRect(QRectF(91, 128, 18, 27), 9, 9)
    # Metallic mesh lines on mic capsule
    p.setPen(QPen(QColor("#64748B"), 1.1))
    for my in (133, 137, 141):
        p.drawLine(94, my, 106, my)

    # Glowing Live ON-AIR / Voice LED ring on the microphone!
    led_col = QColor("#22C55E") if (mouth > 0.08 and mic_glow) else QColor("#64748B")
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(led_col)
    p.drawEllipse(QRectF(97.5, 146.5, 5, 5))

    # Pulsing voice soundwave arcs around the mic while talking!
    if mouth > 0.12 and mic_glow:
        wave_alpha = int(min(235, 110 + 125 * mouth))
        p.setPen(QPen(QColor(34, 211, 238, wave_alpha), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        spread = 4.5 * mouth
        p.drawArc(QRectF(77 - spread, 128, 12, 20), 120 * 16, 120 * 16)
        p.drawArc(QRectF(111 + spread, 128, 12, 20), -60 * 16, 120 * 16)

    # Small glowing "ON AIR" studio pill in top-left corner of studio booth
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(15, 15, 22, 180))
    p.drawRoundedRect(QRectF(14, 14, 52, 16), 8, 8)
    p.setBrush(QColor("#EF4444") if mouth > 0.08 else QColor("#64748B"))
    p.drawEllipse(QRectF(20, 18.5, 7, 7))
    p.setPen(QColor("#F8FAFC"))
    f = p.font()
    f.setPixelSize(8)
    f.setBold(True)
    p.setFont(f)
    p.drawText(QRectF(30, 14, 34, 16), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "STUDIO")

    p.restore()

    # Outer sleek neon frame border
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    border_c = QColor(preset["accent"])
    border_c.setAlpha(200 if mouth > 0.08 else 140)
    p.setPen(QPen(border_c, 2.2))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(clip)
    p.restore()


def _audio_envelope_per_frame(wav_path: str, fps: int, total_frames: int) -> List[float]:
    """Compute crisp, syllable-responsive [0.0..1.0] speech loudness per video frame from WAV
    so the exported avatar opens and closes its mouth expressively on every spoken syllable."""
    if not wav_path or not os.path.isfile(wav_path):
        return [0.0] * total_frames
    try:
        with wave.open(wav_path, "rb") as wf:
            sr = wf.getframerate()
            ch = wf.getnchannels()
            sw = wf.getsampwidth()
            raw = wf.readframes(wf.getnframes())
        if sw != 2 or not raw:
            return [0.0] * total_frames
        samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        if ch > 1:
            samples = samples.reshape(-1, ch).mean(axis=1)
        spf = max(1, int(round(sr / float(fps))))

        # Compute per-frame RMS first so normalization uses real speech RMS (not raw sample peaks!)
        rms_vals = np.zeros(total_frames, dtype=np.float32)
        n_samp = len(samples)
        for i in range(total_frames):
            a = i * spf
            if a >= n_samp:
                break
            b = min(n_samp, a + spf)
            seg = samples[a:b]
            rms_vals[i] = float(np.sqrt(np.mean(seg * seg)))

        active = rms_vals[rms_vals > 0.004]
        if len(active) == 0:
            return [0.0] * total_frames

        # Normalize against 88th percentile of active speech RMS so syllables hit full 0.7..1.0 open!
        noise_floor = float(np.percentile(rms_vals, 15))
        speech_ref = max(0.015, float(np.percentile(active, 88)))
        gate = max(0.008, noise_floor + (speech_ref - noise_floor) * 0.14)

        env: List[float] = []
        prev = 0.0
        for i in range(total_frames):
            r = float(rms_vals[i])
            if r <= gate:
                val = 0.0
            else:
                norm = min(1.0, (r - gate) / max(0.008, speech_ref - gate))
                # Gentle power curve makes mid-level syllables clearly visible & expressive
                val = min(1.0, max(0.0, norm ** 0.72))
            # Snappy smoothing preserves rapid syllable open/close rhythm without jitter
            sm = 0.72 * val + 0.28 * prev
            if sm < 0.06:
                sm = 0.0
            prev = sm
            env.append(sm)
        return env
    except Exception:
        return [0.0] * total_frames


def _parse_rgba_color(text: str) -> QColor:
    s = str(text or "").strip()
    if s.startswith("rgba(") and s.endswith(")"):
        parts = [p.strip() for p in s[5:-1].split(",")]
        if len(parts) == 4:
            try:
                r, g, b = int(float(parts[0])), int(float(parts[1])), int(float(parts[2]))
                a = float(parts[3])
                alpha = int(round(a * 255)) if a <= 1.0 else int(a)
                return QColor(r, g, b, max(0, min(255, alpha)))
            except ValueError:
                pass
    c = QColor(s)
    return c if c.isValid() else QColor(15, 15, 22, 195)


def render_overlays_png(overlays: List[dict], video_w: int, video_h: int, out_png: str) -> Optional[str]:
    """Render all custom text/badge overlays to one crisp RGBA PNG at full video resolution
    using the bundled Khmer Hanuman Bold font so FFmpeg composites them in a single GPU pass."""
    items = [ov for ov in (overlays or []) if str(ov.get("text") or "").strip()]
    if not items or video_w <= 0 or video_h <= 0:
        return None
    from src.ui_qt.theme import fonts
    img = QImage(video_w, video_h, QImage.Format.Format_RGBA8888)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    scale = max(0.75, video_w / 680.0)
    for ov in items:
        txt = str(ov.get("text") or "").strip()
        px = max(18, int(round(int(ov.get("font_size", 28)) * scale)))
        f = fonts._font(("Kantumruy Pro", "Hanuman", "Inter"), px, 700)
        p.setFont(f)
        fm = p.fontMetrics()
        tw = fm.horizontalAdvance(txt)
        th = fm.height()
        pad_x, pad_y = int(round(14 * scale)), int(round(7 * scale))
        bw = min(video_w - 24, tw + pad_x * 2)
        bh = th + pad_y * 2
        cx = float(ov.get("x", 0.5)) * video_w
        cy = float(ov.get("y", 0.25)) * video_h
        rx = max(8.0, min(video_w - bw - 8.0, cx - bw / 2.0))
        ry = max(8.0, min(video_h - bh - 8.0, cy - bh / 2.0))
        rect = QRectF(rx, ry, bw, bh)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_parse_rgba_color(ov.get("bg", "rgba(15,15,22,0.78)")))
        radius = bh / 2.0 if ov.get("style") in ("badge", "cta") else max(8.0, 8.0 * scale)
        p.drawRoundedRect(rect, radius, radius)
        p.setPen(QColor(str(ov.get("color") or "#FFFFFF")))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, txt)
    p.end()
    img.save(out_png, "PNG")
    return out_png if os.path.isfile(out_png) else None


def build_video_edits_vf(edits: Optional[dict], duration_s: float = 0.0) -> str:
    """Translate project.ui['video_edits'] (filter, brightness, contrast, zoom, rotate, flip, fade)
    into a clean FFmpeg -vf chain executed in the single export pass."""
    if not isinstance(edits, dict) or not edits:
        return ""
    vf: List[str] = []
    fid = str(edits.get("filter") or "none").lower()
    br = max(-100, min(100, int(edits.get("brightness", 0)))) / 100.0 * 0.35
    ct = 1.0 + max(-100, min(100, int(edits.get("contrast", 0)))) / 100.0 * 0.65
    sat = 1.0
    if fid == "vivid":
        sat = 1.38
        ct *= 1.08
    elif fid == "cinematic":
        sat = 0.90
        ct *= 1.14
        br -= 0.03
    elif fid == "warm":
        sat = 1.15
    elif fid == "cool":
        sat = 1.08
    elif fid == "bw":
        sat = 0.0
        ct *= 1.10
    if abs(br) > 0.005 or abs(ct - 1.0) > 0.01 or abs(sat - 1.0) > 0.01:
        vf.append(f"eq=brightness={br:.3f}:contrast={ct:.3f}:saturation={sat:.3f}")
    if fid == "warm":
        vf.append("colorbalance=rs=0.08:gs=0.02:bs=-0.08")
    elif fid == "cool":
        vf.append("colorbalance=rs=-0.07:gs=0.01:bs=0.09")

    if edits.get("flip_h"):
        vf.append("hflip")
    rot = int(edits.get("rotate", 0)) % 360
    if rot == 90:
        vf.append("transpose=1")
    elif rot == 180:
        vf.append("hflip,vflip")
    elif rot == 270:
        vf.append("transpose=2")

    zoom = int(edits.get("zoom", 100))
    if zoom > 100:
        zf = max(1.01, min(2.0, zoom / 100.0))
        vf.append(f"crop=iw/{zf:.3f}:ih/{zf:.3f}:(iw-ow)/2:(ih-oh)/2,scale=iw*{zf:.3f}:ih*{zf:.3f}")

    if edits.get("fade_in"):
        vf.append("fade=t=in:st=0:d=0.6")
    if edits.get("fade_out") and duration_s > 1.0:
        vf.append(f"fade=t=out:st={max(0.0, duration_s - 0.7):.2f}:d=0.7")
    return ",".join(vf)


AVATAR_MOUTH_LEVELS = (0.0, 0.16, 0.30, 0.45, 0.60, 0.75, 0.88, 1.0)


def prerender_avatar_sprites(avatar_cfg: dict, video_w: int, video_h: int) -> dict:
    """Pre-render all 16 avatar lip-sync sprites (8 mouth openness levels x 2 blink states)
    on the GUI thread (~20ms) so the FFmpeg export worker thread never touches Qt QFont/QPainter."""
    scale = max(0.5, min(2.0, video_w / 1280.0))
    px_size = int(round(max(80, min(260, int(avatar_cfg.get("size", 150)))) * scale))
    px_size = max(80, px_size - (px_size % 2))  # even dimension for FFmpeg

    cx = int(round(float(avatar_cfg.get("x", 0.84)) * video_w))
    cy = int(round(float(avatar_cfg.get("y", 0.74)) * video_h))
    ox = max(8, min(video_w - px_size - 8, cx - px_size // 2))
    oy = max(8, min(video_h - px_size - 8, cy - px_size // 2))

    char_id = str(avatar_cfg.get("character", "piseth_cute"))
    shape = str(avatar_cfg.get("shape", "card"))
    mic_glow = bool(avatar_cfg.get("mic_glow", True))

    sprites: Dict[tuple, bytes] = {}
    img = QImage(px_size, px_size, QImage.Format.Format_RGBA8888)
    row_bytes = px_size * 4
    bpl = img.bytesPerLine()
    for m_idx, m_val in enumerate(AVATAR_MOUTH_LEVELS):
        for blink in (False, True):
            img.fill(Qt.GlobalColor.transparent)
            painter = QPainter(img)
            draw_cute_studio_avatar(
                painter,
                QRectF(2, 2, px_size - 4, px_size - 4),
                character=char_id,
                shape=shape,
                mouth_open=m_val,
                blink=blink,
                bob_phase=m_idx * 0.65,
                mic_glow=mic_glow,
            )
            painter.end()
            raw = img.constBits().tobytes()
            if bpl == row_bytes:
                sprites[(m_idx, blink)] = raw[: row_bytes * px_size]
            else:
                # Strip any scanline padding safely
                sprites[(m_idx, blink)] = b"".join(
                    raw[r * bpl : r * bpl + row_bytes] for r in range(px_size)
                )
    return {
        "px_size": px_size,
        "ox": ox,
        "oy": oy,
        "mouth_levels": AVATAR_MOUTH_LEVELS,
        "sprites": sprites,
    }


def composite_avatar_on_mp4(
    ffmpeg_bin: str,
    input_mp4: str,
    narration_wav: str,
    output_mp4: str,
    avatar_cfg: dict,
    video_w: int,
    video_h: int,
    duration_s: float,
    cancel_check=None,
    progress_cb=None,
    prerendered: Optional[dict] = None,
) -> str:
    """Burn the real-time audio lip-synced Cute Studio Avatar directly onto the exported MP4.
    Uses GUI-pre-rendered RGBA sprites, non-truncating overlay (eof_action=repeat),
    async stderr draining (no pipe deadlock!), and NVIDIA NVENC GPU encoding."""
    import threading

    fps = 16
    # Generate 0.5s extra margin past duration_s so the avatar NEVER ends before the video!
    total_frames = max(1, int(math.ceil((max(0.5, float(duration_s)) + 0.5) * fps)))

    pack = prerendered if prerendered is not None else prerender_avatar_sprites(avatar_cfg, video_w, video_h)
    px_size = int(pack["px_size"])
    cx = int(round(float(avatar_cfg.get("x", 0.84)) * video_w))
    cy = int(round(float(avatar_cfg.get("y", 0.74)) * video_h))
    ox = max(8, min(max(8, video_w - px_size - 8), cx - px_size // 2))
    oy = max(8, min(max(8, video_h - px_size - 8), cy - px_size // 2))
    mouth_levels = pack["mouth_levels"]
    sprite_cache = pack["sprites"]

    env = _audio_envelope_per_frame(narration_wav, fps, total_frames)

    from src.utils.ffmpeg_utils import detect_hardware_encoder
    from src.utils.platform_utils import no_window_flags
    hw = detect_hardware_encoder()
    codec_attempts = []
    if hw.get("is_hw") and hw.get("codec"):
        hw_args = list(hw.get("extra_args") or [])
        if hw["codec"] == "h264_nvenc":
            hw_args = ["-preset", "p1", "-profile:v", "high", "-g", "60", "-rc", "vbr", "-cq", "21", "-b:v", "0"]
        codec_attempts.append(["-c:v", hw["codec"], *hw_args, "-pix_fmt", "yuv420p"])
    codec_attempts.append(["-c:v", "libx264", "-preset", "ultrafast", "-crf", "21", "-pix_fmt", "yuv420p", "-threads", "0"])

    last_err = ""
    n_levels = len(mouth_levels)
    for v_args in codec_attempts:
        cmd = [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "warning",
            "-i", input_mp4,
            "-f", "rawvideo", "-pix_fmt", "rgba",
            "-s", f"{px_size}x{px_size}", "-r", str(fps), "-i", "pipe:0",
            "-filter_complex", f"[0:v][1:v]overlay={ox}:{oy}:eof_action=repeat:shortest=0[vout]",
            "-map", "[vout]", "-map", "0:a?",
            *v_args,
            "-c:a", "copy", "-t", f"{max(0.5, float(duration_s)):.3f}", "-movflags", "+faststart",
            output_mp4,
        ]
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            creationflags=no_window_flags(),
        )
        # Continuously drain stderr in a background thread so FFmpeg NEVER deadlocks on long videos!
        err_chunks: List[bytes] = []

        def _drain_stderr(pipe=proc.stderr, out_list=err_chunks):
            try:
                if pipe is not None:
                    while True:
                        chunk = pipe.read(4096)
                        if not chunk:
                            break
                        out_list.append(chunk)
                        if len(out_list) > 32:
                            out_list.pop(0)
            except Exception:
                pass

        err_thread = threading.Thread(target=_drain_stderr, daemon=True)
        err_thread.start()

        try:
            assert proc.stdin is not None
            step_report = max(1, total_frames // 25)
            for fi in range(total_frames):
                if cancel_check and cancel_check():
                    proc.terminate()
                    raise InterruptedError("បានបោះបង់ការនាំចេញវីដេអូ")
                blink = (fi % (fps * 4)) in (0, 1)
                m_idx = min(n_levels - 1, int(round(env[fi] * (n_levels - 1))))
                try:
                    proc.stdin.write(sprite_cache[(m_idx, blink)])
                except (BrokenPipeError, OSError):
                    break
                if progress_cb and (fi % step_report == 0 or fi == total_frames - 1):
                    progress_cb((fi + 1) / float(total_frames))
            try:
                proc.stdin.close()
            except Exception:
                pass
            proc.wait(timeout=300)
            err_thread.join(timeout=2.0)
            if proc.returncode == 0 and os.path.isfile(output_mp4) and os.path.getsize(output_mp4) > 1024:
                return output_mp4
            last_err = b"".join(err_chunks).decode("utf-8", "ignore")[-300:]
        finally:
            if proc.poll() is None:
                proc.kill()
    raise RuntimeError(f"Avatar overlay export failed: {last_err}")
