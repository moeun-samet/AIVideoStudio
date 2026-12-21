"""Storage monitor and safe cache / temporary data cleaner for AI Video Studio.

Measures and safely frees disk space consumed by:
- TTS audio caches (`Cache/tts_cache`, `Cache/ref_cache`)
- Per-project regenerable caches (`projects/<id>/cache` proxies/sprites & `projects/<id>/audio`)
- Temporary staging files & rotated logs (`%TEMP%/aivs_*`, `Cache/export_fonts`, `Logs/`)
- Inactive old project folders (`projects/<id>` excluding every project open in an editor,
  in this process or another one)

Never touches user API keys (`config.json`), custom theme (`editor_prefs.json`),
Voice Clone profiles/samples (`voice_profiles.json`, `voices/`), source videos,
or exported MP4 files in `Videos/AI Video Studio`.

No Qt or Tk imports here.
"""
from __future__ import annotations

import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional, Sequence, Tuple

from src.core import atomic, paths, project_store
from src.core.logger import app_logger


def format_bytes(num_bytes: int) -> str:
    n = max(0, int(num_bytes))
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024.0:.1f} KB"
    if n < 1024 * 1024 * 1024:
        return f"{n / (1024.0 * 1024.0):.1f} MB"
    return f"{n / (1024.0 * 1024.0 * 1024.0):.2f} GB"


@dataclass
class StorageBucket:
    key: str
    label_km: str
    description_km: str
    bytes_size: int = 0
    file_count: int = 0

    @property
    def formatted(self) -> str:
        return format_bytes(self.bytes_size)


@dataclass
class StorageReport:
    buckets: Dict[str, StorageBucket] = field(default_factory=dict)
    total_bytes: int = 0
    total_files: int = 0
    safe_cache_bytes: int = 0

    @property
    def total_formatted(self) -> str:
        return format_bytes(self.total_bytes)

    @property
    def safe_cache_formatted(self) -> str:
        return format_bytes(self.safe_cache_bytes)


@dataclass
class CleanResult:
    freed_bytes: int = 0
    removed_files: int = 0
    skipped_locked: int = 0
    removed_projects: int = 0

    @property
    def freed_formatted(self) -> str:
        return format_bytes(self.freed_bytes)


def _dir_stats(root: Path) -> Tuple[int, int]:
    if not root.exists():
        return 0, 0
    if root.is_file():
        try:
            return root.stat().st_size, 1
        except OSError:
            return 0, 0
    total, count = 0, 0
    for f in root.rglob("*"):
        if f.is_file():
            try:
                total += f.stat().st_size
                count += 1
            except OSError:
                pass
    return total, count


def _remove_path(target: Path) -> Tuple[int, int, int]:
    """Delete a file or directory safely, returning (freed_bytes, removed_files, skipped_locked)."""
    if not target.exists():
        return 0, 0, 0
    if target.is_file() or target.is_symlink():
        try:
            sz = target.stat().st_size if target.is_file() else 0
            target.unlink()
            return sz, 1, 0
        except OSError:
            return 0, 0, 1
    freed, removed, skipped = 0, 0, 0
    for item in sorted(target.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if item.is_file() or item.is_symlink():
            try:
                sz = item.stat().st_size if item.is_file() else 0
                item.unlink()
                freed += sz
                removed += 1
            except OSError:
                skipped += 1
        elif item.is_dir():
            try:
                item.rmdir()
            except OSError:
                pass
    try:
        target.rmdir()
    except OSError:
        pass
    return freed, removed, skipped


def _clear_dir_contents(folder: Path) -> Tuple[int, int, int]:
    """Delete all children inside `folder` while keeping `folder` itself."""
    if not folder.is_dir():
        return 0, 0, 0
    freed, removed, skipped = 0, 0, 0
    for child in list(folder.iterdir()):
        f, r, s = _remove_path(child)
        freed += f
        removed += r
        skipped += s
    return freed, removed, skipped


def _is_open(project_dir: Path, active_project_id: Optional[str]) -> bool:
    """Open in this window, or locked by a live editor (any process)."""
    if active_project_id and project_dir.name == active_project_id:
        return True
    info = atomic.read_lock(project_dir / project_store.LOCK_FILE)
    return info is not None and not atomic.lock_is_stale(info, None, time.time())


def _iter_temp_items(temp_dir: Path):
    if not temp_dir.is_dir():
        return []
    items = []
    for child in temp_dir.iterdir():
        if child.name.lower().startswith("aivs_"):
            items.append(child)
    return items


def _resolve_dirs(
    cache_dir: Optional[Path] = None,
    projects_dir: Optional[Path] = None,
    logs_dir: Optional[Path] = None,
    temp_dir: Optional[Path] = None,
    projects_file: Optional[Path] = None,
) -> Tuple[Path, Path, Path, Path, Path]:
    c_dir = Path(cache_dir) if cache_dir is not None else paths.CACHE_DIR
    p_dir = Path(projects_dir) if projects_dir is not None else paths.PROJECTS_DIR
    l_dir = Path(logs_dir) if logs_dir is not None else paths.LOGS_DIR
    t_dir = Path(temp_dir) if temp_dir is not None else Path(tempfile.gettempdir())
    p_file = Path(projects_file) if projects_file is not None else paths.PROJECTS_FILE
    return c_dir, p_dir, l_dir, t_dir, p_file


def scan_storage(
    active_project_id: Optional[str] = None,
    cache_dir: Optional[Path] = None,
    projects_dir: Optional[Path] = None,
    logs_dir: Optional[Path] = None,
    temp_dir: Optional[Path] = None,
) -> StorageReport:
    """Measure exact disk space used by every cleanable category."""
    c_dir, p_dir, l_dir, t_dir, _ = _resolve_dirs(cache_dir, projects_dir, logs_dir, temp_dir)

    # 1. Global TTS & clone reference cache
    b1, c1 = _dir_stats(c_dir / "tts_cache")
    b1r, c1r = _dir_stats(c_dir / "ref_cache")
    tts_bucket = StorageBucket(
        key="tts_cache",
        label_km="សំឡេង TTS Cache",
        description_km="ឯកសារសំឡេងដែលបានផលិតទុក (អាចបង្កើតឡើងវិញស្វ័យប្រវត្តិ)",
        bytes_size=b1 + b1r,
        file_count=c1 + c1r,
    )

    # 2. Per-project regenerable caches (heavy H.264 edit proxies, filmstrips, cached audio takes)
    pc_bytes, pc_files = 0, 0
    if p_dir.is_dir():
        for proj in p_dir.iterdir():
            if not proj.is_dir():
                continue
            for sub in ("cache", "audio"):
                sb, sc = _dir_stats(proj / sub)
                pc_bytes += sb
                pc_files += sc
    proj_cache_bucket = StorageBucket(
        key="project_caches",
        label_km="Cache វីដេអូ & សំឡេងគម្រោង",
        description_km="Proxy វីដេអូ, រូបភាព Timeline និង Take សំឡេងចាស់ៗ (ធំបំផុត)",
        bytes_size=pc_bytes,
        file_count=pc_files,
    )

    # 3. Temp files & Logs (%TEMP%/aivs_*, export_fonts, logs)
    tmp_bytes, tmp_files = 0, 0
    for item in _iter_temp_items(t_dir):
        ib, ic = _dir_stats(item)
        tmp_bytes += ib
        tmp_files += ic
    ef_b, ef_c = _dir_stats(c_dir / "export_fonts")
    lg_b, lg_c = _dir_stats(l_dir)
    temp_bucket = StorageBucket(
        key="temp_files",
        label_km="ឯកសារបណ្តោះអាសន្ន & Logs",
        description_km="ឯកសារ Temp Export និងកំណត់ហេតុប្រព័ន្ធ (Logs)",
        bytes_size=tmp_bytes + ef_b + lg_b,
        file_count=tmp_files + ef_c + lg_c,
    )

    # 4. Old inactive projects (excluding every project open in an editor)
    op_bytes, op_files = 0, 0
    old_count = 0
    if p_dir.is_dir():
        for proj in p_dir.iterdir():
            if not proj.is_dir():
                continue
            if _is_open(proj, active_project_id):
                continue
            pb, pc = _dir_stats(proj)
            op_bytes += pb
            op_files += pc
            old_count += 1
    old_proj_bucket = StorageBucket(
        key="old_projects",
        label_km=f"គម្រោងចាស់ៗ ({old_count} គម្រោង)",
        description_km="លុបគម្រោងចាស់ៗទាំងអស់ លើកលែងគម្រោងដែលកំពុងបើកបច្ចុប្បន្ន",
        bytes_size=op_bytes,
        file_count=op_files,
    )

    buckets = {
        "tts_cache": tts_bucket,
        "project_caches": proj_cache_bucket,
        "temp_files": temp_bucket,
        "old_projects": old_proj_bucket,
    }
    # Safe cache bytes = tts + project_caches + temp (does not double-count old_projects' cache)
    safe_bytes = tts_bucket.bytes_size + proj_cache_bucket.bytes_size + temp_bucket.bytes_size
    # Total disk footprint = tts + temp + ALL project directories (including active & inactive)
    all_proj_b, all_proj_c = _dir_stats(p_dir)
    total_bytes = tts_bucket.bytes_size + temp_bucket.bytes_size + all_proj_b
    total_files = tts_bucket.file_count + temp_bucket.file_count + all_proj_c
    return StorageReport(
        buckets=buckets,
        total_bytes=total_bytes,
        total_files=total_files,
        safe_cache_bytes=safe_bytes,
    )


def clear_storage(
    categories: Sequence[str],
    active_project_id: Optional[str] = None,
    cache_dir: Optional[Path] = None,
    projects_dir: Optional[Path] = None,
    logs_dir: Optional[Path] = None,
    temp_dir: Optional[Path] = None,
    projects_file: Optional[Path] = None,
) -> CleanResult:
    """Safely delete selected storage categories, skipping any locked files gracefully."""
    cats = set(categories)
    c_dir, p_dir, l_dir, t_dir, p_file = _resolve_dirs(
        cache_dir, projects_dir, logs_dir, temp_dir, projects_file
    )
    res = CleanResult()

    if "tts_cache" in cats:
        for sub in (c_dir / "tts_cache", c_dir / "ref_cache"):
            f, r, s = _clear_dir_contents(sub)
            res.freed_bytes += f
            res.removed_files += r
            res.skipped_locked += s

    if "temp_files" in cats:
        for item in _iter_temp_items(t_dir):
            f, r, s = _remove_path(item)
            res.freed_bytes += f
            res.removed_files += r
            res.skipped_locked += s
        f, r, s = _clear_dir_contents(c_dir / "export_fonts")
        res.freed_bytes += f
        res.removed_files += r
        res.skipped_locked += s
        if l_dir.is_dir():
            for lf in list(l_dir.iterdir()):
                if lf.is_file():
                    try:
                        sz = lf.stat().st_size
                        if lf.name == "app.log":
                            # Truncate active log file safely instead of failing on Windows lock
                            with open(lf, "w", encoding="utf-8") as fh:
                                fh.truncate(0)
                            if sz > 0:
                                res.freed_bytes += sz
                                res.removed_files += 1
                        else:
                            lf.unlink()
                            res.freed_bytes += sz
                            res.removed_files += 1
                    except OSError:
                        res.skipped_locked += 1

    if "old_projects" in cats and p_dir.is_dir():
        removed_ids = set()
        for proj in list(p_dir.iterdir()):
            if not proj.is_dir():
                continue
            if _is_open(proj, active_project_id):
                continue
            f, r, s = _remove_path(proj)
            res.freed_bytes += f
            res.removed_files += r
            res.skipped_locked += s
            if not proj.exists():
                removed_ids.add(proj.name)
                res.removed_projects += 1
        if removed_ids and p_file.is_file():
            try:
                project_store.update_index(
                    p_file, lambda recs: [r for r in recs if str(r.get("id") or "") not in removed_ids])
            except (project_store.ProjectStoreError, OSError) as exc:
                app_logger.warning(f"Storage cleaner: could not update the library index: {exc}")

    if "project_caches" in cats and p_dir.is_dir():
        for proj in list(p_dir.iterdir()):
            if not proj.is_dir():
                continue
            # this window's project is refreshed by the caller; another editor's is left alone
            if proj.name != active_project_id and _is_open(proj, None):
                continue
            for sub in ("cache", "audio"):
                f, r, s = _clear_dir_contents(proj / sub)
                res.freed_bytes += f
                res.removed_files += r
                res.skipped_locked += s

    return res


def auto_clean_stale_temp(max_age_hours: float = 24.0, temp_dir: Optional[Path] = None) -> int:
    """Silently remove `%TEMP%/aivs_*` items older than `max_age_hours` so temp files never pile up."""
    t_dir = Path(temp_dir) if temp_dir is not None else Path(tempfile.gettempdir())
    cutoff = time.time() - max(0.0, float(max_age_hours)) * 3600.0
    freed = 0
    for item in _iter_temp_items(t_dir):
        try:
            if item.stat().st_mtime < cutoff:
                f, _, _ = _remove_path(item)
                freed += f
        except OSError:
            pass
    return freed
