"""Licence gate and load test for the player's native libraries (plan 5.5, T-L5).

    python packaging/thirdparty/check_native.py <lib dir> [--json report.json]
    python packaging/thirdparty/check_native.py --cli <ffmpeg program> [--json report.json]

Fails (exit 1) unless:
- libavcodec reports an LGPL licence and was not configured with --enable-gpl/--enable-nonfree;
- libmpv's configuration has gpl=false;
- libmpv plays av://lavfi:testsrc=d=1 to the end with vo=null and ao=null;
- on macOS every library links only to @rpath, /usr/lib or /System, and targets macOS 12 or
  earlier;
- on Windows every DLL imports only DLLs of the same folder or Windows system DLLs (no
  MinGW runtime or MSYS2 library that is not ours).
With --cli it checks our FFmpeg program instead (P1-1c). It fails unless:
- `-version` shows the pinned FFmpeg tag, --enable-gpl and libx264, and no --enable-nonfree
  (a nonfree build may not be distributed at all);
- the encoders and filters export, proxies and the mix use are present;
- it renders a Khmer ASS line with libass and the bundled Hanuman font;
- on macOS it links only /usr/lib and /System and targets macOS 12 or earlier.
Plain ctypes, so it runs before (and without) python-mpv or the app.
"""
import ctypes
import glob
import json
import os
import re
import subprocess
import sys

MACOS_MIN = (12, 0)
# Swift runtime libraries in /usr/lib/swift on macOS 12; anything newer must be weak-linked
SWIFT_ON_MACOS12 = {"Core", "CoreFoundation", "CoreImage", "Darwin", "Dispatch", "Foundation", "IOKit",
                    "Metal", "ObjectiveC", "OSLog", "QuartzCore", "UniformTypeIdentifiers", "XPC", "os",
                    "simd"}
MPV_EVENT_SHUTDOWN, MPV_EVENT_END_FILE, MPV_EVENT_FILE_LOADED = 1, 7, 8
MPV_END_FILE_REASON_EOF = 0


class _Event(ctypes.Structure):
    _fields_ = [("event_id", ctypes.c_int), ("error", ctypes.c_int),
                ("reply_userdata", ctypes.c_uint64), ("data", ctypes.c_void_p)]


class _EndFile(ctypes.Structure):
    _fields_ = [("reason", ctypes.c_int), ("error", ctypes.c_int)]


def gpl_disabled(mpv_configuration: str) -> bool:
    return bool(re.search(r"(?:^|\s)(?:-D)?gpl=false(?:\s|$)", mpv_configuration))


def ffmpeg_problems(licence: str, configuration: str):
    problems = []
    if not licence.startswith("LGPL"):
        problems.append(f"avcodec licence is {licence!r}, not LGPL")
    for flag in ("--enable-gpl", "--enable-nonfree", "--enable-version3"):
        if flag in configuration.split():
            problems.append(f"FFmpeg configured with {flag}")
    return problems


def link_problems(name: str, otool_L: str, otool_l: str):
    """`otool -L` / `otool -l` output of one library -> what breaks it on a user's macOS 12."""
    problems = []
    for line in otool_L.splitlines()[1:]:
        dep = line.split()[0] if line.strip() else ""
        if dep and not dep.startswith(("@rpath/", "/usr/lib/", "/System/Library/")):
            problems.append(f"{name} links to {dep}")
    for kind, dep in re.findall(r"cmd (LC_LOAD_\w*DYLIB)\n.*?\n\s*name (\S+)", otool_l):
        lib = re.fullmatch(r"/usr/lib/swift/libswift(\w+)\.dylib", dep)
        if lib and kind == "LC_LOAD_DYLIB" and lib.group(1) not in SWIFT_ON_MACOS12:
            problems.append(f"{name} needs {dep}, which macOS 12 does not have (link it weak)")
    m = re.search(r"minos (\S+)", otool_l) or re.search(r"cmd LC_VERSION_MIN_MACOSX.*?\n.*?version (\S+)", otool_l, re.S)
    if not m or _macos_version(m.group(1)) > MACOS_MIN:
        problems.append(f"{name} targets macOS {m.group(1) if m else '?'}, not 12.0")
    return problems


CLI_ENCODERS = {"all": ("libx264", "aac", "pcm_s16le"),
                "darwin": ("h264_videotoolbox",),
                "win32": ("h264_nvenc", "h264_qsv", "h264_amf")}
CLI_FILTERS = ("ass", "subtitles", "overlay", "pad", "crop", "scale", "fps", "tile", "split", "boxblur",
               "amix", "asplit", "sidechaincompress", "atempo", "dynaudnorm", "alimiter", "acompressor",
               "silenceremove", "afade", "aresample", "volume")


def _names(listing: str):
    """Names from `ffmpeg -encoders` / `-filters` (second column after the flags)."""
    out = set()
    for line in listing.splitlines():
        parts = line.split()
        if len(parts) >= 2 and re.fullmatch(r"[A-Z.|]{2,6}", parts[0]):
            out.add(parts[1])
    return out


def cli_problems(version_out: str, encoders_out: str, filters_out: str, tag: str, platform: str):
    """What is wrong with an FFmpeg program for export, from its -version/-encoders/-filters."""
    problems = []
    first = version_out.splitlines()[0] if version_out.strip() else ""
    m = re.match(r"ffmpeg version (\S+)", first)
    if not m or m.group(1) not in (tag, tag.lstrip("nv")):
        problems.append(f"ffmpeg version is {m.group(1) if m else first!r}, pinned {tag}")
    conf = re.search(r"^\s*configuration:(.*)$", version_out, re.M)
    flags = conf.group(1).split() if conf else []
    for flag in ("--enable-gpl", "--enable-libx264", "--enable-libass"):
        if flag not in flags:
            problems.append(f"ffmpeg not configured with {flag}")
    if "--enable-nonfree" in flags:
        problems.append("ffmpeg configured with --enable-nonfree: may not be distributed")
    encoders = _names(encoders_out)
    for enc in CLI_ENCODERS["all"] + CLI_ENCODERS.get(platform, ()):
        if enc not in encoders:
            problems.append(f"encoder {enc} missing")
    filters = _names(filters_out)
    problems += [f"filter {f} missing" for f in CLI_FILTERS if f not in filters]
    return problems


def check_cli(exe, report, pins_path=None):
    import tomllib
    pins_path = pins_path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "pins.toml")
    with open(pins_path, "rb") as f:
        tag = tomllib.load(f)["ffmpeg"]["tag"]

    def run(*args):
        return subprocess.run([exe, "-hide_banner", *args], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60).stdout

    version = subprocess.run([exe, "-version"], capture_output=True, text=True, timeout=60).stdout
    report["cli_version"] = version.splitlines()[0] if version else ""
    problems = cli_problems(version, run("-encoders"), run("-filters"), tag, sys.platform)
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sys.path.insert(0, root)
    try:
        from src.utils.khmer_render_check import khmer_subtitle_check
        khmer = khmer_subtitle_check(exe, os.path.join(root, "assets", "fonts"))
    finally:
        sys.path.remove(root)
    report["khmer_lit_pixels"] = khmer["lit"]
    if khmer["error"] or khmer["lit"] < 200:
        problems.append(f"Khmer ASS line not rendered: {khmer['error'] or str(khmer['lit']) + ' pixels'}")
    if sys.platform == "darwin":
        name = os.path.basename(exe)
        out = subprocess.run(["otool", "-L", exe], capture_output=True, text=True, check=True).stdout
        load = subprocess.run(["otool", "-l", exe], capture_output=True, text=True, check=True).stdout
        report["links"] = {name: [line.split()[0] for line in out.splitlines()[1:] if line.strip()]}
        problems += link_problems(name, out, load)
        problems += [f"{name} links to {d}" for d in report["links"][name] if d.startswith("@rpath/")]
    elif sys.platform == "win32":                 # statically linked: Windows system DLLs only
        name = os.path.basename(exe)
        with open(exe, "rb") as f:
            imports = pe_imports(f.read())
        report["links"] = {name: imports}
        system_dir = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
        problems += windows_link_problems(name, imports, set(), system_dir)
    return problems


def pe_imports(data: bytes):
    """Names of the DLLs a PE file (DLL or EXE, 32 or 64 bit) imports, delay-loaded included."""
    import struct
    if data[:2] != b"MZ":
        raise ValueError("not a PE file")
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe:pe + 4] != b"PE\0\0":
        raise ValueError("not a PE file")
    n_sections, opt_size = struct.unpack_from("<H", data, pe + 6)[0], struct.unpack_from("<H", data, pe + 20)[0]
    opt = pe + 24
    magic = struct.unpack_from("<H", data, opt)[0]
    dirs = opt + (112 if magic == 0x20B else 96)
    sections = []
    for i in range(n_sections):
        off = opt + opt_size + 40 * i
        vsize, vaddr, rawsize, rawptr = struct.unpack_from("<IIII", data, off + 8)
        sections.append((vaddr, max(vsize, rawsize), rawptr))

    def at(rva):
        for vaddr, size, rawptr in sections:
            if vaddr <= rva < vaddr + size:
                return rva - vaddr + rawptr
        raise ValueError(f"RVA {rva:#x} outside the sections")

    def cstr(rva):
        o = at(rva)
        return data[o:data.index(b"\0", o)].decode("ascii", "replace")

    names = []
    for index, size, name_at in ((1, 20, 12), (13, 32, 4)):          # imports, delay imports
        rva = struct.unpack_from("<I", data, dirs + 8 * index)[0]
        if not rva:
            continue
        o = at(rva)
        while True:
            entry = data[o:o + size]
            if len(entry) < size or not any(entry):
                break
            name_rva = struct.unpack_from("<I", entry, name_at)[0]
            if name_rva:
                names.append(cstr(name_rva))
            o += size
    return names


def windows_link_problems(name: str, imports, local, system_dir: str):
    """A DLL may import DLLs of its own folder (local) and Windows system DLLs only."""
    problems = []
    for dep in imports:
        low = dep.lower()
        if low in local or low.startswith(("api-ms-win-", "ext-ms-")):
            continue
        if not os.path.isfile(os.path.join(system_dir, dep)):
            problems.append(f"{name} imports {dep}, which is neither ours nor a Windows system DLL")
    return problems


def check_windows_links(lib_dir, report):
    system_dir = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
    dlls = sorted(glob.glob(os.path.join(lib_dir, "*.dll")))
    local = {os.path.basename(p).lower() for p in dlls}
    problems, links = [], {}
    for path in dlls:
        name = os.path.basename(path)
        with open(path, "rb") as f:
            imports = pe_imports(f.read())
        links[name] = imports
        problems += windows_link_problems(name, imports, local, system_dir)
    report["links"] = links
    return problems


def find(lib_dir, *patterns):
    for pattern in patterns:
        hits = sorted(glob.glob(os.path.join(lib_dir, pattern)))
        if hits:
            return hits[0]
    raise FileNotFoundError(f"none of {patterns} in {lib_dir}")


def check_ffmpeg(lib_dir, report):
    path = find(lib_dir, "libavcodec.*.dylib", "avcodec-*.dll", "libavcodec.so.*")
    lib = ctypes.CDLL(path)
    lib.avcodec_license.restype = ctypes.c_char_p
    lib.avcodec_configuration.restype = ctypes.c_char_p
    lic = lib.avcodec_license().decode()
    conf = lib.avcodec_configuration().decode()
    report["ffmpeg_license"] = lic
    report["ffmpeg_configuration"] = conf
    return ffmpeg_problems(lic, conf)


def check_mpv(lib_dir, report, timeout_s=20.0):
    path = find(lib_dir, "libmpv.2.dylib", "libmpv-2.dll", "libmpv.so.2")
    lib = ctypes.CDLL(path)
    lib.mpv_create.restype = ctypes.c_void_p
    lib.mpv_initialize.argtypes = [ctypes.c_void_p]
    lib.mpv_set_option_string.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
    lib.mpv_get_property_string.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    lib.mpv_get_property_string.restype = ctypes.c_void_p
    lib.mpv_free.argtypes = [ctypes.c_void_p]
    lib.mpv_command.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p)]
    lib.mpv_wait_event.argtypes = [ctypes.c_void_p, ctypes.c_double]
    lib.mpv_wait_event.restype = ctypes.POINTER(_Event)
    lib.mpv_terminate_destroy.argtypes = [ctypes.c_void_p]
    lib.mpv_client_api_version.restype = ctypes.c_ulong

    def prop(h, name):
        ptr = lib.mpv_get_property_string(h, name.encode())
        if not ptr:
            return ""
        try:
            return ctypes.string_at(ptr).decode()
        finally:
            lib.mpv_free(ptr)

    problems = []
    h = lib.mpv_create()
    if not h:
        return ["mpv_create failed"]
    try:
        for k, v in (("vo", "null"), ("ao", "null"), ("terminal", "no"), ("config", "no")):
            lib.mpv_set_option_string(h, k.encode(), v.encode())
        if lib.mpv_initialize(h) < 0:
            return ["mpv_initialize failed"]
        conf = prop(h, "mpv-configuration")
        report["mpv_version"] = prop(h, "mpv-version")
        report["mpv_ffmpeg_version"] = prop(h, "ffmpeg-version")
        report["mpv_configuration"] = conf
        report["mpv_client_api"] = "%d.%d" % divmod(lib.mpv_client_api_version(), 1 << 16)
        if not gpl_disabled(conf):
            problems.append("mpv-configuration does not contain gpl=false")
        args = (ctypes.c_char_p * 3)(b"loadfile", b"av://lavfi:testsrc=d=1:r=30", None)
        if lib.mpv_command(h, args) < 0:
            return problems + ["loadfile failed"]
        loaded, end = False, None
        import time
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline and end is None:
            ev = lib.mpv_wait_event(h, 0.5).contents
            if ev.event_id == MPV_EVENT_FILE_LOADED:
                loaded = True
            elif ev.event_id == MPV_EVENT_END_FILE:
                end = ctypes.cast(ev.data, ctypes.POINTER(_EndFile)).contents.reason
            elif ev.event_id == MPV_EVENT_SHUTDOWN:
                break
        report["play_loaded"], report["play_end_reason"] = loaded, end
        if not loaded or end != MPV_END_FILE_REASON_EOF:
            problems.append(f"playback of the lavfi test clip failed (loaded={loaded}, end={end})")
    finally:
        lib.mpv_terminate_destroy(h)
    return problems


def _macos_version(text):
    parts = [int(x) for x in text.split(".")]
    return tuple(parts + [0] * (2 - len(parts)))[:2]


def check_macos_links(lib_dir, report):
    problems, links = [], {}
    for path in sorted(glob.glob(os.path.join(lib_dir, "*.dylib"))):
        name = os.path.basename(path)
        out = subprocess.run(["otool", "-L", path], capture_output=True, text=True, check=True).stdout
        load = subprocess.run(["otool", "-l", path], capture_output=True, text=True, check=True).stdout
        links[name] = [line.split()[0] for line in out.splitlines()[1:] if line.strip()]
        problems += link_problems(name, out, load)
    report["links"] = links
    return problems


def main(argv):
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    if argv[1] == "--cli":
        return finish(argv, {"cli": os.path.abspath(argv[2])}, lambda r: check_cli(r["cli"], r),
                      lambda r: f"ffmpeg program: {r.get('cli_version', '?')} | Khmer pixels: "
                                f"{r.get('khmer_lit_pixels', 0)}")
    lib_dir = os.path.abspath(argv[1])
    report = {"lib_dir": lib_dir}
    if sys.platform == "win32":
        os.add_dll_directory(lib_dir)          # the FFmpeg DLLs libmpv and avcodec load
    problems = check_ffmpeg(lib_dir, report)
    if sys.platform == "darwin":
        problems += check_macos_links(lib_dir, report)
    elif sys.platform == "win32":
        problems += check_windows_links(lib_dir, report)
    problems += check_mpv(lib_dir, report)
    return finish(argv, report, lambda r: problems,
                  lambda r: f"ffmpeg: {r.get('ffmpeg_license')} | mpv: {r.get('mpv_version', '?')} "
                            f"| played: {r.get('play_end_reason') == MPV_END_FILE_REASON_EOF}")


def finish(argv, report, check, summary):
    problems = check(report)
    report["problems"] = problems
    report["ok"] = not problems
    if "--json" in argv:
        with open(argv[argv.index("--json") + 1], "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
    print(summary(report))
    for p in problems:
        print(f"FAIL: {p}", file=sys.stderr)
    print("native check: ok" if not problems else "native check: FAILED")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
