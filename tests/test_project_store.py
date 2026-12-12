"""
P0-5: the v2 project store (src/core/project_store.py, plan 3.5).
T-P1 atomic save under a simulated crash and the .bak · T-P2 autosave and recovery ·
T-P3 the project lock (with a real second process) · T-P4 the shared library index.
"""
import json
import os
import subprocess
import sys
import time

import pytest

from src.core import atomic
from src.core import project_manager as pm_module
from src.core import project_store as ps
from src.core import timeline as T
from tests.test_timeline import S, make_project

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def store(tmp_path):
    return ps.ProjectStore(root=tmp_path / "projects", index_file=tmp_path / "projects.json")


def saved(store, p):
    return json.loads((store.project_dir(p.id) / ps.PROJECT_FILE).read_text(encoding="utf-8"))


def retitled(p, title):
    q = p.copy()
    q.title = title
    return q


# ---------------------------------------------------------------- layout
def test_projects_dir_sits_next_to_the_index(tmp_path):
    from src.core import paths
    lay = paths.build_layout(portable=True, legacy_root=tmp_path, home=tmp_path)
    assert lay.projects_dir == tmp_path / "data" / "projects"
    lay = paths.build_layout(portable=False, legacy_root=tmp_path, home=tmp_path)
    assert lay.projects_dir == lay.data_dir / "projects"


def test_save_creates_the_folder_layout(store):
    p = make_project()
    path = store.save(p)
    d = store.project_dir(p.id)
    assert path == d / "project.json" and (d / "audio").is_dir() and (d / "cache").is_dir()
    assert T.Project.from_dict(saved(store, p)).to_dict() == p.to_dict()
    assert store.list_ids() == [p.id]


@pytest.mark.parametrize("bad", ["", "..", "a/b", "a\\b", "c:x"])
def test_project_ids_cannot_escape_the_folder(store, bad):
    with pytest.raises(ps.ProjectStoreError):
        store.project_dir(bad)


# ---------------------------------------------------------------- T-P1 atomic save + backup
def test_previous_save_becomes_the_backup(store):
    p = make_project()
    store.save(retitled(p, "one"))
    store.save(retitled(p, "two"))
    d = store.project_dir(p.id)
    assert json.loads((d / ps.BACKUP_FILE).read_text("utf-8"))["title"] == "one"
    assert saved(store, p)["title"] == "two"


def test_crash_before_replace_keeps_the_old_file(store):
    p = make_project()
    store.save(retitled(p, "good"))
    before = (store.project_dir(p.id) / ps.PROJECT_FILE).read_bytes()

    def power_cut(src, dst):
        raise OSError("power cut")

    with pytest.raises(OSError):
        store.save(retitled(p, "lost"), replace=power_cut)
    d = store.project_dir(p.id)
    assert (d / ps.PROJECT_FILE).read_bytes() == before
    assert not list(d.glob("*.tmp"))


def test_crash_while_writing_keeps_the_old_file(store, monkeypatch):
    p = make_project()
    store.save(retitled(p, "good"))
    before = (store.project_dir(p.id) / ps.PROJECT_FILE).read_bytes()
    real_fsync = os.fsync

    def disk_full(fd):
        raise OSError("disk full")

    monkeypatch.setattr(atomic.os, "fsync", disk_full)
    with pytest.raises(OSError):
        store.save(retitled(p, "lost"))
    monkeypatch.setattr(atomic.os, "fsync", real_fsync)
    assert (store.project_dir(p.id) / ps.PROJECT_FILE).read_bytes() == before


def test_damaged_project_file_falls_back_to_the_backup(store):
    p = make_project()
    store.save(retitled(p, "one"))
    store.save(retitled(p, "two"))
    (store.project_dir(p.id) / ps.PROJECT_FILE).write_text('{"schema_version": 2, "id": ', "utf-8")
    res = store.load(p.id)
    assert res.source == "backup" and res.project.title == "one" and res.problem
    store.save(retitled(p, "three"))  # a damaged main file never replaces the good backup
    assert json.loads((store.project_dir(p.id) / ps.BACKUP_FILE).read_text("utf-8"))["title"] == "one"


def test_both_files_damaged_is_an_error(store):
    p = make_project()
    store.save(p)
    d = store.project_dir(p.id)
    (d / ps.PROJECT_FILE).write_text("nope", "utf-8")
    (d / ps.BACKUP_FILE).write_text("nope", "utf-8")
    with pytest.raises(ps.ProjectCorrupt):
        store.load(p.id)


def test_save_stamps_times(tmp_path):
    clock = iter([1_700_000_000.0, 1_700_000_600.0])
    store = ps.ProjectStore(tmp_path / "projects", tmp_path / "projects.json", clock=lambda: next(clock))
    p = make_project()
    store.save(p)
    first_created = p.created_at
    store.save(p)
    assert p.created_at == first_created and p.updated_at > first_created


# ---------------------------------------------------------------- T-P2 autosave + recovery
class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_autosaver_writes_every_interval_while_dirty(store):
    p = make_project()
    store.save(p)
    clock, dirty = Clock(), {"v": False}
    saver = ps.Autosaver(store, lambda: p, lambda: dirty["v"], clock=clock)
    clock.t = 10
    assert not saver.tick()                      # clean: nothing to write
    dirty["v"] = True
    clock.t = 12
    assert not saver.tick()                      # dirty for 2 s only
    clock.t = 15.1
    assert saver.tick()
    clock.t = 17
    assert not saver.tick()
    clock.t = 20.2
    assert saver.tick()
    assert (store.project_dir(p.id) / ps.AUTOSAVE_FILE).is_file()


def test_recovery_offered_after_a_crash_and_not_after_a_save(store):
    p = make_project()
    store.save(retitled(p, "saved"))
    time.sleep(0.01)
    store.autosave(retitled(p, "unsaved edits"))
    info = store.recovery_info(p.id)
    assert info and info.autosave_time >= info.saved_time
    assert store.load_autosave(p.id).title == "unsaved edits"
    store.save(retitled(p, "saved again"))      # a clean save removes the autosave
    assert store.recovery_info(p.id) is None
    store.autosave(p)
    store.discard_autosave(p.id)
    assert store.recovery_info(p.id) is None


def test_recovery_for_a_project_never_saved(store):
    p = make_project()
    store.autosave(p)
    info = store.recovery_info(p.id)
    assert info and info.saved_time is None


# ---------------------------------------------------------------- T-P3 lock
HOLDER = """
import os, sys
sys.path.insert(0, {root!r})
from src.core import project_store as ps
s = ps.ProjectStore({proj!r}, {index!r})
s.acquire_lock({pid!r})
print("locked", os.getpid(), flush=True)
sys.stdin.readline()
os._exit(0)                     # exit without releasing: the lock file stays, as after a crash
"""


def test_second_editor_is_refused_until_the_first_exits(store, tmp_path):
    p = make_project()
    store.save(p)
    child = subprocess.Popen(
        [sys.executable, "-c", HOLDER.format(root=ROOT, proj=str(store.root), index=str(store.index_file),
                                             pid=p.id)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    # The holder reports its own pid: on Windows a venv python.exe is a launcher, so
    # child.pid can be a different process from the interpreter that took the lock.
    try:
        word, holder_pid = child.stdout.readline().split()
        assert word == "locked"
        with pytest.raises(ps.ProjectLocked) as err:
            store.acquire_lock(p.id)
        assert err.value.info["pid"] == int(holder_pid)
        assert store.lock_owner(p.id)["pid"] == int(holder_pid)
    finally:
        child.stdin.close()
        child.wait(timeout=30)
    assert store.lock_owner(p.id) is None          # holder gone: the lock is stale
    store.acquire_lock(p.id)
    assert store.lock_owner(p.id)["pid"] == os.getpid()
    store.release_lock(p.id)
    assert not store.lock_path(p.id).exists()


def test_lock_is_reentrant_and_can_be_forced(store):
    p = make_project()
    store.acquire_lock(p.id)
    store.acquire_lock(p.id)                       # same process: fine
    other = {"pid": 4242, "host": "another-machine", "created_at": time.time()}
    store.lock_path(p.id).write_text(json.dumps(other), "utf-8")
    with pytest.raises(ps.ProjectLocked):
        ps.ProjectStore(store.root, store.index_file).acquire_lock(p.id)
    ps.ProjectStore(store.root, store.index_file).acquire_lock(p.id, force=True)


def test_unreadable_lock_is_stale(store):
    p = make_project()
    store.lock_path(p.id).parent.mkdir(parents=True)
    store.lock_path(p.id).write_text("garbage", "utf-8")
    store.acquire_lock(p.id)


def test_pid_alive():
    assert atomic.pid_alive(os.getpid())
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    assert not atomic.pid_alive(child.pid)
    assert not atomic.pid_alive(0)


def test_locked_project_cannot_be_deleted_by_another_store(store):
    p = make_project()
    store.save(p)
    other = {"pid": 4242, "host": "another-machine", "created_at": time.time()}
    store.lock_path(p.id).write_text(json.dumps(other), "utf-8")
    with pytest.raises(ps.ProjectLocked):
        store.delete(p.id)


# ---------------------------------------------------------------- T-P4 library index
def test_new_v2_project_gets_a_full_index_record(store):
    p = make_project()
    store.save(p)
    (rec,) = ps.read_index(store.index_file)
    assert rec["id"] == p.id and rec["v2"] == f"projects/{p.id}/project.json"
    for key in ("title", "video_path", "duration", "category", "created_at", "updated_at", "segments",
                "is_favorite", "speed", "voice"):
        assert key in rec
    assert rec["video_path"] == "/v/a.mp4" and rec["duration"] == 60.0
    assert rec["segments"][0] == {"start": "00:02", "end": "00:05", "text": "line 1"}


def test_saving_a_migrated_project_only_adds_fields(store):
    v1 = {"id": "proj_20261201_101010", "title": "old", "video_path": "/v.mp4", "segments": [{"start": "00:00",
          "end": "00:03", "text": "ក"}], "speed": 1.1, "voice": "Piseth", "is_favorite": True}
    store.index_file.write_text(json.dumps([v1]), "utf-8")
    p = make_project()
    p.id, p.title = v1["id"], "renamed"
    store.save(p)
    (rec,) = ps.read_index(store.index_file)
    assert rec["v2"].endswith(f"{v1['id']}/project.json") and rec["title"] == "renamed"
    assert rec["segments"] == v1["segments"] and rec["speed"] == 1.1 and rec["is_favorite"] is True


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setattr(pm_module, "PROJECTS_DATA_FILE", tmp_path / "projects.json")
    return pm_module.ProjectManager()


def test_ctk_save_keeps_what_the_editor_wrote(manager, tmp_path):
    """The CTk app loaded the index before the editor (another process) added a v2 key and a
    new project. Its next save must keep both."""
    rec = manager.save_project("ctk", "/a.mp4", [], duration=5.0)
    store = ps.ProjectStore(tmp_path / "projects", manager.data_file)
    p = make_project()
    p.id = rec["id"]
    store.save(p)                                  # adds "v2" to the CTk record
    q = make_project()
    q.id = "proj_editoronly"
    store.save(q)                                  # a record CTk has never seen
    manager.toggle_favorite(rec["id"])             # CTk writes its stale in-memory copy
    on_disk = {r["id"]: r for r in json.loads(manager.data_file.read_text("utf-8"))}
    assert on_disk[rec["id"]]["v2"].endswith(f"{rec['id']}/project.json")
    assert on_disk[rec["id"]]["is_favorite"] is True
    assert "proj_editoronly" in on_disk


def test_ctk_delete_still_deletes(manager, tmp_path):
    a = manager.save_project("a", "/a.mp4", [], duration=5.0)
    manager.save_project("b", "/b.mp4", [], duration=9.0)
    manager.delete_project(a["id"])
    assert [r["title"] for r in json.loads(manager.data_file.read_text("utf-8"))] == ["b"]


def test_store_delete_removes_folder_and_record(store):
    p = make_project()
    store.save(p)
    store.delete(p.id)
    assert not store.project_dir(p.id).exists() and ps.read_index(store.index_file) == []


def test_index_writes_are_serialised(tmp_path):
    index = tmp_path / "projects.json"
    lock = ps.index_lock(index)
    lock.acquire()
    try:
        with pytest.raises(TimeoutError):
            atomic.FileLock(lock.path, timeout_s=0.2).acquire()
    finally:
        lock.release()
    ps.update_index(index, lambda r: r + [{"id": "x"}])
    assert ps.read_index(index) == [{"id": "x"}]


def test_merge_index():
    mine = [{"id": "a", "title": "A2"}, {"id": "b"}]
    disk = [{"id": "new"}, {"id": "a", "title": "A1", "v2": "p/a"}, {"id": "gone"}]
    out = ps.merge_index(mine, disk, deleted={"gone"})
    assert out == [{"id": "new"}, {"id": "a", "title": "A2", "v2": "p/a"}, {"id": "b"}]


def test_ctk_ids_stay_unique_within_one_second(manager):
    ids = {manager.save_project(f"t{i}", f"/{i}.mp4", [], duration=float(i + 1))["id"] for i in range(3)}
    assert len(ids) == 3
