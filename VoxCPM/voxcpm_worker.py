#!/usr/bin/env python3
"""
VoxCPM Synthesis Worker & Persistent In-Memory Daemon.
Optimized with TF32 Tensor Cores and torch.inference_mode() for maximum GPU inference speed
and 0% SSD bandwidth consumption.
"""
import os
import sys
import json
import argparse
import contextlib
from pathlib import Path
import soundfile as sf
import torch

# Enable high-speed TensorFloat-32 (TF32) and allocate safe CPU threads to prevent UI lag
try:
    safe_threads = max(1, min(4, (os.cpu_count() or 4) // 2))
    torch.set_num_threads(safe_threads)
except Exception:
    pass

def select_device() -> str:
    """cuda -> mps (Apple Silicon) -> cpu. AIVS_VOXCPM_DEVICE=cpu|mps|cuda overrides."""
    forced = os.environ.get("AIVS_VOXCPM_DEVICE", "").strip().lower()
    if forced:
        return forced
    if torch.cuda.is_available():
        return "cuda"
    mps = getattr(torch.backends, "mps", None)
    if mps is not None and mps.is_available():
        return "mps"
    return "cpu"


if torch.cuda.is_available():
    torch.backends.cuda.matmul.allow_tf32 = True
    torch.backends.cudnn.allow_tf32 = True
    torch.backends.cudnn.benchmark = True

# Reconfigure stdout/stdin to UTF-8
if hasattr(sys.stdin, "reconfigure"):
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# Ensure VoxCPM src is in sys.path
SCRIPT_DIR = Path(__file__).resolve().parent
candidates = [
    SCRIPT_DIR / "src",
    SCRIPT_DIR.parent / "src",
    SCRIPT_DIR.parent / "VoxCPM" / "src",
    SCRIPT_DIR.parent.parent.parent / "VoxCPM" / "src",
    Path("D:/project_pos/tools/tools-ai-translat/VoxCPM/src"),
    Path("D:/project_pos/tools/VoxCPM/src")
]
for c in candidates:
    if c.exists() and str(c) not in sys.path:
        sys.path.insert(0, str(c))
        break

import re as _re
import numpy as _np
from voxcpm.core import VoxCPM
from voxcpm.model.utils import next_and_close as _next_and_close


def resolve_default_model_path() -> str:
    snapshots_dir = Path.home() / ".cache" / "huggingface" / "hub" / "models--openbmb--VoxCPM2" / "snapshots"
    if snapshots_dir.exists():
        for sub in snapshots_dir.iterdir():
            if sub.is_dir() and (sub / "model.safetensors").exists():
                return str(sub)
    return "openbmb/VoxCPM2"


def parse_args():
    parser = argparse.ArgumentParser("VoxCPM synthesis worker")
    parser.add_argument("--daemon", action="store_true", help="Run as persistent daemon reading JSON lines from stdin")
    parser.add_argument("--text", type=str, default="", help="Khmer / target text to synthesize")
    parser.add_argument("--output", type=str, default="", help="Target output wav path")
    parser.add_argument("--reference_audio", type=str, default="", help="Reference wav for voice cloning")
    parser.add_argument("--prompt_text", type=str, default="", help="Transcript of reference audio (optional)")
    parser.add_argument("--control", type=str, default="", help="Voice description or style instruction")
    parser.add_argument("--timesteps", type=int, default=8, help="Inference steps (default: 8)")
    parser.add_argument(
        "--model_id",
        type=str,
        default=resolve_default_model_path(),
        help="Local checkpoint path or HuggingFace ID"
    )
    return parser.parse_args()


def _trim_and_fade_audio(audio_np: _np.ndarray, sr: int) -> _np.ndarray:
    """Trim excessive trailing/leading dead silence and apply 12ms anti-pop fades."""
    if audio_np is None or len(audio_np) < int(0.05 * sr):
        return audio_np
    arr = audio_np.astype(_np.float32, copy=False)
    peak = float(_np.max(_np.abs(arr))) if len(arr) else 0.0
    if peak <= 1e-4:
        return arr
    thresh = max(1e-4, peak * 0.012)
    nz = _np.where(_np.abs(arr) > thresh)[0]
    if len(nz) > 0:
        pad = int(0.06 * sr)
        start = max(0, int(nz[0]) - pad)
        end = min(len(arr), int(nz[-1]) + pad)
        if end - start > int(0.15 * sr):
            arr = arr[start:end]
    fade = min(int(0.012 * sr), len(arr) // 6)
    if fade > 8:
        arr = arr.copy()
        arr[:fade] *= _np.linspace(0.0, 1.0, fade, dtype=_np.float32)
        arr[-fade:] *= _np.linspace(1.0, 0.0, fade, dtype=_np.float32)
    return arr


def run_daemon(args):
    """
    Persistent daemon mode:
    Loads 2.5GB model once into CUDA VRAM with TF32 + prompt-cache reuse across all segments.
    Subsequent segments skip re-encoding reference audio and generate rapidly on GPU.
    All internal library logs are redirected to stderr to keep stdout strictly for JSON IPC.
    """
    print(f"[VoxCPM Daemon] Loading model into VRAM once: {args.model_id}", file=sys.stderr)
    with contextlib.redirect_stdout(sys.stderr):
        model = VoxCPM.from_pretrained(
            hf_model_id=args.model_id,
            load_denoiser=False,
            optimize=False,
            device=select_device(),
        )
    print(f"[VoxCPM Daemon] Model ready in memory (device={select_device()}).", file=sys.stderr)

    prompt_cache_map = {}  # (ref_path, mtime_ns, prompt_txt) -> prompt_cache dict
    text_normalizer = None
    has_cached_api = (
        hasattr(model.tts_model, "build_prompt_cache")
        and hasattr(model.tts_model, "_generate_with_prompt_cache")
    )

    # Signal parent process that worker is ready
    print(json.dumps({"status": "READY"}), flush=True)

    while True:
        try:
            line = sys.stdin.readline()
            if not line:
                break
            line = line.strip()
            if not line:
                continue

            req = json.loads(line)
            cmd = req.get("cmd")
            if cmd == "exit":
                break
            if cmd in ("ping", "status"):
                print(json.dumps({"status": "pong" if cmd == "ping" else "ready", "cached_voices": len(prompt_cache_map)}), flush=True)
                continue

            text = str(req.get("text", "")).strip()
            out_file = str(req.get("output", "")).strip()
            ref_audio = req.get("reference_audio")
            prompt_txt = str(req.get("prompt_text") or "").strip()
            timesteps = max(4, min(20, int(req.get("timesteps", 8))))
            cfg_value = float(req.get("cfg_value", 2.2))

            if not text or not out_file:
                print(json.dumps({"status": "error", "error": "Missing text or output"}), flush=True)
                continue

            out_path = Path(out_file)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            has_ref = bool(ref_audio and os.path.exists(str(ref_audio)))

            # Fast path: reuse encoded prompt_cache in RAM across all segments for same voice
            with contextlib.redirect_stdout(sys.stderr):
                with torch.inference_mode():
                    if has_ref and has_cached_api:
                        norm_text = _re.sub(r"\s+", " ", text.replace("\n", " ")).strip()
                        try:
                            if text_normalizer is None:
                                from voxcpm.utils.text_normalize import TextNormalizer
                                text_normalizer = TextNormalizer()
                            norm_text = text_normalizer.normalize(norm_text)
                        except Exception:
                            pass

                        try:
                            mtime_ns = os.stat(str(ref_audio)).st_mtime_ns
                        except Exception:
                            mtime_ns = 0
                        cache_key = (os.path.abspath(str(ref_audio)), mtime_ns, prompt_txt)
                        pc = prompt_cache_map.get(cache_key)
                        if pc is None:
                            pc_kwargs = {"reference_wav_path": str(ref_audio)}
                            if prompt_txt:
                                pc_kwargs["prompt_wav_path"] = str(ref_audio)
                                pc_kwargs["prompt_text"] = prompt_txt
                            pc = model.tts_model.build_prompt_cache(**pc_kwargs)
                            if len(prompt_cache_map) >= 6:
                                prompt_cache_map.clear()
                            prompt_cache_map[cache_key] = pc

                        gen_res = model.tts_model._generate_with_prompt_cache(
                            target_text=norm_text,
                            prompt_cache=pc,
                            min_len=2,
                            max_len=4096,
                            inference_timesteps=timesteps,
                            cfg_value=cfg_value,
                            retry_badcase=False,
                            streaming=False,
                        )
                        wav, _, _ = _next_and_close(gen_res)
                        audio_np = wav.squeeze(0).cpu().numpy()
                    else:
                        generate_kwargs = {
                            "text": text,
                            "cfg_value": cfg_value,
                            "inference_timesteps": timesteps,
                            "normalize": True,
                            "denoise": False,
                            "retry_badcase": False,
                        }
                        if has_ref:
                            generate_kwargs["reference_wav_path"] = str(ref_audio)
                            if prompt_txt:
                                generate_kwargs["prompt_wav_path"] = str(ref_audio)
                                generate_kwargs["prompt_text"] = prompt_txt
                        audio_np = model.generate(**generate_kwargs)

            sr = int(model.tts_model.sample_rate)
            audio_np = _trim_and_fade_audio(audio_np, sr)
            sf.write(str(out_path), audio_np, sr)
            print(json.dumps({"status": "ok", "output": str(out_path)}), flush=True)

        except Exception as e:
            print(f"[VoxCPM Daemon] Synthesis error: {e}", file=sys.stderr)
            print(json.dumps({"status": "error", "error": str(e)}), flush=True)


def run_oneshot(args):
    """Original one-shot execution."""
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    print(f"[VoxCPM] Loading checkpoint: {args.model_id}", file=sys.stderr)
    with contextlib.redirect_stdout(sys.stderr):
        model = VoxCPM.from_pretrained(
            hf_model_id=args.model_id,
            load_denoiser=False,
            optimize=False,
            device=select_device(),
        )

    ref_audio = args.reference_audio if args.reference_audio and os.path.exists(args.reference_audio) else None
    prompt_txt = args.prompt_text.strip() if args.prompt_text and args.prompt_text.strip() else None

    generate_kwargs = {
        "text": args.text,
        "cfg_value": 2.0,
        "inference_timesteps": args.timesteps if args.timesteps else 8,
        "normalize": True,
        "denoise": False,
        "retry_badcase": False,
    }

    if ref_audio:
        generate_kwargs["reference_wav_path"] = ref_audio
        if prompt_txt:
            generate_kwargs["prompt_wav_path"] = ref_audio
            generate_kwargs["prompt_text"] = prompt_txt

    with contextlib.redirect_stdout(sys.stderr):
        with torch.inference_mode():
            audio_np = model.generate(**generate_kwargs)

    sf.write(str(out_path), audio_np, model.tts_model.sample_rate)
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    print(f"[VoxCPM] Success. Output: {out_path}", file=sys.stderr)


def main():
    args = parse_args()
    if args.daemon:
        run_daemon(args)
    else:
        run_oneshot(args)


if __name__ == "__main__":
    main()
