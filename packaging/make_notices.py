#!/usr/bin/env python3
"""
Build the third-party notices shipped with the app, and enforce the licence policy.

    python packaging/make_notices.py            # write build/licenses/
    python packaging/make_notices.py --check    # same, then exit 1 on any policy problem

Run it with the interpreter that builds the app (the build venv): it reads the licence
metadata of the Python packages installed there, and probes the Python runtime, OpenSSL,
Tcl/Tk, FFmpeg and PyInstaller that PyInstaller will bundle. Everything that is not a Python
package is described in packaging/licenses/manifest.toml.

Output (git-ignored, regenerated on every build, identical for identical inputs):
    build/licenses/LICENSE.txt               this app's own licence
    build/licenses/THIRD_PARTY_NOTICES.txt   every component with its licence texts
    build/licenses/notices.json              the same data for the About > Licences screen
    build/licenses/texts/<component>.txt     one file per component

Policy (--check fails when any of these is true):
    - a component's licence is unknown or cannot be classified;
    - a component is GPL/AGPL (strong copyleft) and the manifest does not allow it;
    - a Python package is LGPL and is not collected as .py source files
      (module_collection_mode "py" in packaging/AIVideoStudio.spec), so users can replace it;
    - a component has no licence text, or a file the manifest names is missing;
    - a build probe failed (unknown version).
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.metadata as md
import json
import re
import shutil
import subprocess
import os
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "packaging" / "licenses" / "manifest.toml"
SPEC = ROOT / "packaging" / "AIVideoStudio.spec"
# The Qt editor's packages are bundled when the build env has them (requirements-qt.txt);
# packages that are not installed are skipped, so a build without Qt lists none of them.
REQUIREMENTS = [ROOT / "requirements.txt", ROOT / "requirements-qt.txt"]
PINS = ROOT / "packaging" / "thirdparty" / "pins.toml"
DEFAULT_OUT = ROOT / "build" / "licenses"
SCHEMA = 1

# ------------------------------------------------------------------ licence classes
PERMISSIVE = {
    "0BSD", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "BSL-1.0", "CC0-1.0", "HPND", "IJG",
    "ISC", "MIT", "MIT-0", "MIT-CMU", "OFL-1.1", "PSF-2.0", "Python-2.0", "TCL", "Unlicense",
    "X11", "Zlib", "curl", "libpng-2.0", "FTL", "MIT-Modern-Variant",
}
WEAK = {"MPL-2.0"}  # file-level copyleft: fine when shipped unmodified with notice and source link
LGPL = {"LGPL-2.1-only", "LGPL-2.1-or-later", "LGPL-3.0-only", "LGPL-3.0-or-later"}
STRONG = {
    "GPL-2.0-only", "GPL-2.0-or-later", "GPL-3.0-only", "GPL-3.0-or-later",
    "AGPL-3.0-only", "AGPL-3.0-or-later",
}
EXCEPTIONS = {"Bootloader-exception", "Classpath-exception-2.0", "GCC-exception-3.1"}
RANK = {"permissive": 0, "weak": 1, "lgpl": 2, "strong": 3, "unknown": 9}
DEPRECATED_IDS = {"GPL-2.0+": "GPL-2.0-or-later", "GPL-3.0+": "GPL-3.0-or-later",
                  "LGPL-2.1+": "LGPL-2.1-or-later", "LGPL-3.0+": "LGPL-3.0-or-later",
                  "GPL-2.0": "GPL-2.0-only", "GPL-3.0": "GPL-3.0-only",
                  "LGPL-2.1": "LGPL-2.1-only", "LGPL-3.0": "LGPL-3.0-only"}

# Free-text `License:` values and trove classifiers seen in practice -> SPDX
LEGACY_NAMES = {
    "apache 2.0": "Apache-2.0", "apache-2.0": "Apache-2.0", "apache 2": "Apache-2.0",
    "apache license 2.0": "Apache-2.0", "apache license, version 2.0": "Apache-2.0",
    "apache software license": "Apache-2.0", "apache license version 2.0": "Apache-2.0",
    "mit": "MIT", "mit license": "MIT", "the mit license": "MIT",
    "bsd-2-clause": "BSD-2-Clause", "bsd 2-clause": "BSD-2-Clause",
    "bsd-3-clause": "BSD-3-Clause", "bsd 3-clause": "BSD-3-Clause", "new bsd": "BSD-3-Clause",
    "psf": "PSF-2.0", "psf-2.0": "PSF-2.0", "psf license": "PSF-2.0",
    "python software foundation license": "PSF-2.0",
    "mpl-2.0": "MPL-2.0", "mpl 2.0": "MPL-2.0", "mozilla public license 2.0 (mpl 2.0)": "MPL-2.0",
    "isc": "ISC", "isc license": "ISC", "isc license (iscl)": "ISC",
    "zlib": "Zlib", "unlicense": "Unlicense", "the unlicense": "Unlicense",
}
CLASSIFIERS = {
    "MIT License": "MIT",
    "Apache Software License": "Apache-2.0",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "Python Software Foundation License": "PSF-2.0",
    "ISC License (ISCL)": "ISC",
    "The Unlicense (Unlicense)": "Unlicense",
    "zlib/libpng License": "Zlib",
    "GNU Lesser General Public License v3 (LGPLv3)": "LGPL-3.0-only",
    "GNU Lesser General Public License v2 (LGPLv2)": "LGPL-2.1-only",
    "GNU General Public License v2 (GPLv2)": "GPL-2.0-only",
    "GNU General Public License v3 (GPLv3)": "GPL-3.0-only",
    # "BSD License" says nothing about the clause count: left unknown on purpose
}
LICENSE_FILE_GUESSES = ("LICENSE", "LICENSE.txt", "LICENSE.md", "LICENSE.rst", "COPYING", "COPYING.txt")
KIND_ORDER = {"runtime": 0, "program": 1, "python-package": 2, "font": 3, "data": 4}


class LicenceError(ValueError):
    pass


# ------------------------------------------------------------------ SPDX expressions
_TOKEN = re.compile(r"\s*(\(|\)|[A-Za-z0-9.+\-:]+)")


def _tokens(expr: str) -> List[str]:
    pos, out = 0, []
    expr = expr.strip()
    while pos < len(expr):
        m = _TOKEN.match(expr, pos)
        if not m:
            raise LicenceError(f"cannot parse licence expression {expr!r}")
        out.append(m.group(1))
        pos = m.end()
    return out


def licence_class(expr: str) -> str:
    """permissive / weak / lgpl / strong / unknown for an SPDX expression.
    OR takes the most permissive choice, AND the most restrictive part."""
    try:
        toks = _tokens(expr)
    except LicenceError:
        return "unknown"
    if not toks:
        return "unknown"
    names = {v: k for k, v in RANK.items()}
    pos = 0

    def peek() -> Optional[str]:
        return toks[pos] if pos < len(toks) else None

    def take() -> str:
        nonlocal pos
        pos += 1
        return toks[pos - 1]

    def factor() -> int:
        tok = take()
        if tok == "(":
            r = or_expr()
            if take() != ")":
                raise LicenceError("unbalanced parentheses")
            return r
        lid = DEPRECATED_IDS.get(tok, tok)
        if lid in PERMISSIVE:
            r = RANK["permissive"]
        elif lid in WEAK:
            r = RANK["weak"]
        elif lid in LGPL:
            r = RANK["lgpl"]
        elif lid in STRONG:
            r = RANK["strong"]
        else:
            r = RANK["unknown"]
        if peek() == "WITH":
            take()
            if take() not in EXCEPTIONS:
                r = RANK["unknown"]
        return r

    def and_expr() -> int:
        r = factor()
        while peek() == "AND":
            take()
            r = max(r, factor())
        return r

    def or_expr() -> int:
        r = and_expr()
        while peek() == "OR":
            take()
            r = min(r, and_expr())
        return r

    try:
        result = or_expr()
        if pos != len(toks):
            return "unknown"
    except (LicenceError, IndexError):
        return "unknown"
    return names[result]


def normalise(raw: str) -> Optional[str]:
    """A free-text licence name or SPDX expression -> an SPDX expression we can classify."""
    text = (raw or "").strip()
    if not text or "\n" in text or len(text) > 120:
        return None  # a pasted licence text is not a name
    mapped = LEGACY_NAMES.get(text.lower())
    if mapped:
        return mapped
    return text if licence_class(text) != "unknown" else None


def classify_metadata(meta) -> Tuple[Optional[str], str]:
    """(SPDX expression or None, raw value) from a distribution's metadata:
    License-Expression first, then the short License field, then the trove classifiers."""
    expr = (meta.get("License-Expression") or "").strip()
    if expr:
        return (expr if licence_class(expr) != "unknown" else None), expr
    raw = (meta.get("License") or "").strip()
    got = normalise(raw)
    if got:
        return got, raw
    classifiers = [c.split("::")[-1].strip() for c in (meta.get_all("Classifier") or [])
                   if c.startswith("License ::")]
    mapped = [CLASSIFIERS.get(c) for c in classifiers]
    if classifiers and all(mapped):
        return " OR ".join(sorted(set(mapped))), "; ".join(classifiers)
    return None, raw.splitlines()[0][:80] if raw else "; ".join(classifiers) or "(none)"


# ------------------------------------------------------------------ data model
@dataclass
class Component:
    name: str
    version: str
    license: str
    kind: str
    homepage: str = ""
    source_url: str = ""
    copyright: str = ""
    notes: str = ""
    build_configuration: str = ""
    allow_gpl: bool = False
    texts: List[Tuple[str, str]] = field(default_factory=list)  # (label, text)
    raw_license: str = ""
    top_level: List[str] = field(default_factory=list)
    replaceable: str = ""      # how users can replace an LGPL binary component (reviewed)

    @property
    def slug(self) -> str:
        s = re.sub(r"[^A-Za-z0-9]+", "-", self.name.split(" (")[0]).strip("-").lower()
        return s or "component"


@dataclass
class Report:
    components: List[Component]
    problems: List[str]


# ------------------------------------------------------------------ Python packages
def _req_roots(requirements: Path) -> List[str]:
    roots = []
    for line in requirements.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line and not line.startswith("-"):
            roots.append(line)
    return roots


def walk_requirements(roots: Iterable[str], get_dist: Callable[[str], object]) -> Dict[str, object]:
    """Installed distributions reachable from `roots`, following markers and extras."""
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name

    found: Dict[str, object] = {}
    stack: List[Tuple[object, str]] = [(Requirement(r), "") for r in roots]
    while stack:
        req, extra = stack.pop()
        if req.marker is not None and not req.marker.evaluate({"extra": extra}):
            continue
        key = canonicalize_name(req.name)
        if key in found:
            continue
        try:
            dist = get_dist(req.name)
        except md.PackageNotFoundError:
            continue  # optional on this platform, or not installed: not bundled either
        found[key] = dist
        for spec in dist.requires or []:
            child = Requirement(spec)
            for ex in (sorted(req.extras) or [""]):
                stack.append((child, ex))
    return found


def _dist_licence_texts(dist) -> List[Tuple[str, str]]:
    names = list(dict.fromkeys(dist.metadata.get_all("License-File") or [])) or list(LICENSE_FILE_GUESSES)
    texts = []
    for lf in names:
        text = dist.read_text(f"licenses/{lf}") or dist.read_text(lf)
        if text and text.strip():
            texts.append((lf, text))
    return texts


def _dist_top_level(dist) -> List[str]:
    top = dist.read_text("top_level.txt")
    if top:
        return sorted({t.strip() for t in top.splitlines() if t.strip()})
    mods = set()
    for f in dist.files or []:
        first = f.parts[0] if f.parts else ""
        if first.endswith((".dist-info", ".egg-info", ".data")) or first in ("..", ""):
            continue
        mods.add(first[:-3] if first.endswith(".py") else first)
    return sorted(m for m in mods if m.isidentifier())


def _dist_homepage(meta) -> str:
    urls = {}
    for entry in meta.get_all("Project-URL") or []:
        label, _, url = entry.partition(",")
        urls[label.strip().lower()] = url.strip()
    for key in ("source", "source code", "repository", "homepage", "home", "code"):
        if urls.get(key):
            return urls[key]
    return (meta.get("Home-page") or "").strip() or next(iter(sorted(urls.values())), "")


def package_components(dists: Dict[str, object], overrides: Dict[str, dict]) -> List[Component]:
    out = []
    for key in sorted(dists):
        dist = dists[key]
        meta = dist.metadata
        name = meta["Name"]
        expr, raw = classify_metadata(meta)
        ov = overrides.get(key, {})
        if ov.get("license"):
            expr, raw = ov["license"], f"{raw} (overridden: {ov.get('reason', '')})".strip()
        # The licence we chose (override) comes first, then what the package ships.
        texts = []
        for rel in ov.get("license_files", []):
            path = ROOT / rel
            texts.append((path.name, path.read_text(encoding="utf-8", errors="replace")))
        texts += _dist_licence_texts(dist)
        out.append(Component(
            name=name,
            version=dist.version,
            license=expr or "UNKNOWN",
            kind="python-package",
            homepage=_dist_homepage(meta),
            source_url=f"https://pypi.org/project/{name}/{dist.version}/#files",
            notes=ov.get("notes", ""),
            texts=texts,
            raw_license=raw,
            top_level=_dist_top_level(dist),
            replaceable=ov.get("replaceable", ""),
        ))
    return out


# ------------------------------------------------------------------ build probes
def probe_python() -> Dict[str, str]:
    import platform
    return {"version": platform.python_version()}


def probe_openssl() -> Dict[str, str]:
    import ssl
    m = re.search(r"OpenSSL (\d+\.\d+\.\d+)", ssl.OPENSSL_VERSION)
    return {"version": m.group(1)} if m else {}


def probe_tcl() -> Dict[str, str]:
    import tkinter
    return {"version": str(tkinter.Tcl().eval("info patchlevel"))}


def probe_pyinstaller() -> Dict[str, str]:
    return {"version": md.version("pyinstaller")}


def parse_ffmpeg_version(output: str) -> Dict[str, str]:
    """Version, build configuration and licence from `ffmpeg -version` output."""
    first = re.search(r"ffmpeg version (\S+)", output)
    if not first:
        return {}
    version = first.group(1)
    config = re.search(r"^configuration:\s*(.*)$", output, re.M)
    config = config.group(1).strip() if config else ""
    if "--enable-nonfree" in config:
        lic = "LicenseRef-FFmpeg-nonfree"  # not redistributable: the gate fails on it
    elif "--enable-gpl" in config:
        lic = "GPL-3.0-or-later" if "--enable-version3" in config else "GPL-2.0-or-later"
    else:
        lic = "LGPL-3.0-or-later" if "--enable-version3" in config else "LGPL-2.1-or-later"
    release = re.match(r"n?(\d+(?:\.\d+)+)", version)
    out = {"version": version, "build_configuration": config, "license": lic}
    if release:
        out["source_url"] = f"https://ffmpeg.org/releases/ffmpeg-{release.group(1)}.tar.xz"
    else:
        out["source_url"] = "https://ffmpeg.org/download.html"
    return out


def own_ffmpeg_cli() -> Optional[Path]:
    """Our FFmpeg program, when this build bundles it (the spec's rule: AIVS_FFMPEG_CLI or the
    default build output)."""
    win = sys.platform == "win32"
    exe = Path(os.environ.get("AIVS_FFMPEG_CLI") or
               ROOT / "build" / ("thirdparty-windows/out/tools/ffmpeg.exe" if win
                                 else "thirdparty-macos/out/tools/ffmpeg"))
    return exe if exe.is_file() else None


def probe_ffmpeg() -> Dict[str, str]:
    """The FFmpeg program the build bundles: ours, else the imageio-ffmpeg binary."""
    own = own_ffmpeg_cli()
    if own is not None:
        exe = str(own)
    else:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
    res = subprocess.run([exe, "-hide_banner", "-version"], capture_output=True, text=True,
                         timeout=30, encoding="utf-8", errors="replace")
    return parse_ffmpeg_version(res.stdout)


def pin_version(tag: str) -> str:
    """n9.1 -> 9.1, v0.42.0 -> 0.42.0, VER-2-15-0 -> 2.15.0, 0.17.5 -> 0.17.5"""
    m = re.fullmatch(r"VER-(\d+(?:-\d+)*)", tag)
    if m:
        return m.group(1).replace("-", ".")
    return re.sub(r"^[nv](?=\d)", "", tag)


def pin_source_url(url: str, commit: str) -> str:
    """Archive of exactly the pinned commit."""
    base = url[:-4] if url.endswith(".git") else url
    if "github.com/" in base:
        return f"{base}/archive/{commit}.tar.gz"
    return f"{base}/-/archive/{commit}/{base.rsplit('/', 1)[-1]}-{commit}.tar.gz"     # GitLab


def probe_pin(name: str, pins_path: Path = PINS) -> Dict[str, str]:
    pin = tomllib.loads(pins_path.read_text(encoding="utf-8"))[name]
    version = pin.get("version") or pin_version(pin["tag"])
    return {"version": version, "source_url": pin_source_url(pin["url"], pin["commit"])}


def bundles_libmpv() -> bool:
    """The build bundles our libmpv: the Qt editor is installed and a libmpv build exists."""
    try:
        md.distribution("PySide6-Essentials")
    except md.PackageNotFoundError:
        return False
    sys.path.insert(0, str(ROOT))
    try:
        from src.utils.libmpv import find_libmpv
        found = find_libmpv()
    finally:
        sys.path.remove(str(ROOT))
    return found is not None and not found.startswith(("/usr/", "/lib"))


def windows_build_infos() -> List[Path]:
    """build-info files of the Windows native builds this build bundles (spec paths)."""
    out = []
    libmpv = os.environ.get("AIVS_LIBMPV_DIR")
    out.append(Path(libmpv).parent / "build-info.txt" if libmpv
               else ROOT / "build" / "thirdparty-windows" / "out" / "build-info.txt")
    cli = own_ffmpeg_cli()
    if cli is not None:
        out.append(cli.parent.parent / "ffmpeg-build-info.txt")
    return [p for p in out if p.is_file()]


def probe_winpthreads(paths: Optional[List[Path]] = None) -> Dict[str, str]:
    """The MSYS2 winpthreads package the Windows natives were linked with (build-info.txt)."""
    versions = set()
    for p in windows_build_infos() if paths is None else paths:
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("winpthreads "):
                versions.add(line.split()[1])
    if len(versions) != 1:
        raise ValueError(f"winpthreads version in build-info: {sorted(versions) or 'none'}")
    return {"version": versions.pop()}


# manifest `bundled_if` names -> whether this build bundles the component
CONDITIONS: Dict[str, Callable[[], bool]] = {
    "libmpv": lambda: bundles_libmpv(),
    "ffmpeg_cli": lambda: own_ffmpeg_cli() is not None,
    "imageio_ffmpeg": lambda: own_ffmpeg_cli() is None,
}

PROBES: Dict[str, Callable[[], Dict[str, str]]] = {
    "python": probe_python,
    "openssl": probe_openssl,
    "tcl": probe_tcl,
    "pyinstaller": probe_pyinstaller,
    "ffmpeg": probe_ffmpeg,
    "ffmpeg_own": lambda: {**probe_ffmpeg(), "source_url": probe_pin("ffmpeg")["source_url"]},
    "winpthreads": probe_winpthreads,
}


# ------------------------------------------------------------------ manifest
def manifest_components(manifest: dict, root: Path, probes: Dict[str, Callable],
                        problems: List[str], conditions: Optional[Dict[str, Callable]] = None,
                        platform: str = sys.platform) -> List[Component]:
    out = []
    conditions = {**CONDITIONS, **(conditions or {})}
    for entry in manifest.get("component", []):
        name = entry["name"]
        if platform not in entry.get("platforms", [platform]):
            continue                     # built only on the platforms named
        when = entry.get("bundled_if")
        if when and not any(conditions[w]() for w in ([when] if isinstance(when, str) else when)):
            continue                     # bundled when any of the named parts is
        values = {k: entry.get(k, "") for k in ("version", "license", "source_url", "notes")}
        probe_name = entry.get("probe")
        if probe_name:
            try:
                if probe_name.startswith("pin:"):
                    got = probe_pin(probe_name[4:])
                else:
                    got = probes[probe_name]()
            except Exception as exc:  # noqa: BLE001 - any failure means an unknown version
                got = {}
                problems.append(f"{name}: probe '{probe_name}' failed ({type(exc).__name__}: {exc})")
            if not got.get("version"):
                problems.append(f"{name}: could not read its version (probe '{probe_name}')")
            for k, v in got.items():
                if k == "source_url" and values["source_url"] and "{version}" not in values["source_url"]:
                    continue
                values[k] = v
        version = values["version"] or "unknown"
        source = (values["source_url"] or "").replace("{version}", version)
        texts = []
        for rel in entry.get("license_files", []):
            path = root / rel
            if path.is_file():
                texts.append((path.name, path.read_text(encoding="utf-8", errors="replace")))
            else:
                problems.append(f"{name}: licence file missing: {rel}")
        out.append(Component(
            name=name,
            version=version,
            license=values["license"],
            kind=entry.get("kind", "data"),
            homepage=entry.get("homepage", ""),
            source_url=source,
            copyright=entry.get("copyright", ""),
            notes=values["notes"],
            build_configuration=values.get("build_configuration", ""),
            allow_gpl=bool(entry.get("allow_gpl", False)),
            texts=texts,
            raw_license=values["license"],
            replaceable=entry.get("replaceable", ""),
        ))
    return out


def spec_py_modules(spec_path: Path) -> set:
    """Top-level modules the PyInstaller spec collects as .py files (module_collection_mode 'py')."""
    try:
        tree = ast.parse(spec_path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return set()
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "module_collection_mode":
            try:
                mapping = ast.literal_eval(node.value)
            except ValueError:
                continue
            mods |= {k.split(".")[0] for k, v in mapping.items() if v == "py"}
    return mods


# ------------------------------------------------------------------ policy
def check_policy(components: List[Component], py_modules: set) -> List[str]:
    problems = []
    for c in components:
        cls = licence_class(c.license)
        label = f"{c.name} {c.version}"
        if cls == "unknown":
            problems.append(f"{label}: unknown licence ({c.raw_license or c.license}); "
                            f"add an override in packaging/licenses/manifest.toml after reading its licence")
        elif cls == "strong" and not c.allow_gpl:
            problems.append(f"{label}: {c.license} is strong copyleft and not allowed in the app bundle")
        elif cls == "lgpl":
            if c.replaceable:
                pass                # reviewed: a shared library users can swap (see its notes)
            elif c.kind != "python-package":
                problems.append(f"{label}: {c.license} component needs a replaceable-library review")
            else:
                missing = [m for m in c.top_level if m not in py_modules] or ([] if c.top_level else ["?"])
                if missing:
                    wanted = ", ".join(f"'{m}': 'py'" for m in missing)
                    problems.append(
                        f"{label}: {c.license} package must be collected as .py source so users can "
                        f"replace it; add module_collection_mode={{{wanted}}} to packaging/AIVideoStudio.spec")
        if not c.texts:
            problems.append(f"{label}: no licence text found")
    return problems


def collect(root: Path = ROOT, manifest_path: Path = MANIFEST, requirements=REQUIREMENTS,
            spec: Path = SPEC, probes: Optional[Dict[str, Callable]] = None,
            get_dist: Callable[[str], object] = md.distribution,
            conditions: Optional[Dict[str, Callable]] = None, platform: str = sys.platform) -> Report:
    problems: List[str] = []
    manifest = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    from packaging.utils import canonicalize_name
    overrides = {canonicalize_name(o["package"]): o for o in manifest.get("override", [])}
    comps = manifest_components(manifest, root, PROBES if probes is None else probes, problems, conditions,
                                platform)
    files = [requirements] if isinstance(requirements, Path) else list(requirements)
    files = [f for f in files if f.is_file()]
    per_file = [walk_requirements(_req_roots(f), get_dist) for f in files]
    dists: Dict[str, object] = {}
    for found in per_file:
        dists.update(found)
    # A requirements file with nothing installed is not part of this build (the Qt editor
    # on a platform that does not ship it yet). Its overrides cannot match then, so a stale
    # override is only reported when every file is installed.
    if all(per_file):
        unused = sorted(set(overrides) - set(dists))
        problems += [f"override for '{u}' matches no bundled package" for u in unused]
    comps += package_components(dists, overrides)
    comps.sort(key=lambda c: (KIND_ORDER.get(c.kind, 9), c.name.lower()))
    problems += check_policy(comps, spec_py_modules(spec))
    return Report(comps, problems)


# ------------------------------------------------------------------ output
def _app_identity(root: Path) -> Dict[str, str]:
    meta: Dict[str, str] = {}
    exec((root / "src" / "__version__.py").read_text(encoding="utf-8"), meta)
    return {"name": meta["APP_NAME"], "version": meta["__version__"],
            "copyright": f"Copyright (c) 2026 {meta['COPYRIGHT_HOLDER']}. All rights reserved."}


def _component_header(c: Component) -> List[str]:
    lines = [c.name, "=" * len(c.name), f"Version:  {c.version}", f"Licence:  {c.license}"]
    if c.homepage:
        lines.append(f"Homepage: {c.homepage}")
    if c.source_url:
        lines.append(f"Source:   {c.source_url}")
    if c.copyright:
        lines += ["", c.copyright]
    if c.notes:
        lines += ["", c.notes]
    if c.build_configuration:
        lines += ["", f"Build configuration: {c.build_configuration}"]
    return lines


def write_outputs(report: Report, out_dir: Path, root: Path = ROOT) -> None:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    (out_dir / "texts").mkdir(parents=True)
    app = _app_identity(root)
    shutil.copyfile(root / "LICENSE", out_dir / "LICENSE.txt")

    slugs: Dict[str, int] = {}
    entries = []
    notices = [
        f"{app['name']} {app['version']}",
        app["copyright"],
        "",
        "Third-party notices",
        "",
        "This application includes the third-party components listed below. Each is licensed",
        "under its own terms, reproduced in full in this file. Where a licence asks for the",
        "source code to be offered, the Source line gives where to get it.",
        "",
        f"{'Component':<48} {'Version':<14} Licence",
        f"{'-' * 48} {'-' * 14} {'-' * 30}",
    ]
    for c in report.components:
        notices.append(f"{c.name[:48]:<48} {c.version[:14]:<14} {c.license}")
    notices.append("")

    printed: Dict[str, str] = {}
    for c in report.components:
        slug = c.slug
        slugs[slug] = slugs.get(slug, 0) + 1
        if slugs[slug] > 1:
            slug = f"{slug}-{slugs[slug]}"
        text_file = f"texts/{slug}.txt"
        header = _component_header(c)
        body = []
        notices += ["", "#" * 78, ""] + header
        for label, text in c.texts:
            text = text.replace("\r\n", "\n").rstrip() + "\n"
            body += ["", f"---------- {label} ----------", "", text.rstrip()]
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            if digest in printed:
                notices += ["", f"---------- {label} ----------",
                            f"(The same text as the {printed[digest]} above.)"]
            else:
                printed[digest] = f"{label} of {c.name}"
                notices += ["", f"---------- {label} ----------", "", text.rstrip()]
        (out_dir / text_file).write_text("\n".join(header + body) + "\n", encoding="utf-8", newline="\n")
        entries.append({
            "name": c.name, "version": c.version, "license": c.license, "kind": c.kind,
            "homepage": c.homepage, "source_url": c.source_url, "copyright": c.copyright,
            "notes": c.notes, "build_configuration": c.build_configuration, "text_file": text_file,
        })
    (out_dir / "THIRD_PARTY_NOTICES.txt").write_text("\n".join(notices) + "\n", encoding="utf-8", newline="\n")
    data = {"schema": SCHEMA, "app": app, "components": entries}
    (out_dir / "notices.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0].strip())
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output folder (default build/licenses)")
    ap.add_argument("--check", action="store_true", help="exit 1 when the licence policy is not met")
    args = ap.parse_args(argv)

    report = collect()
    write_outputs(report, args.out)
    print(f"==> Third-party notices: {len(report.components)} components -> {args.out}")
    for p in report.problems:
        print(f"    {'ERROR' if args.check else 'warning'}: {p}")
    if args.check and report.problems:
        print("Licence check FAILED", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
