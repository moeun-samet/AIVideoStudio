"""P6a-1: the Library's core. Items from old and new records, filters, changes to the index
that keep what others wrote, delete rules, and what a save writes for the Library."""
import json
import time

import pytest

from src.core import library as L
from src.core import project_store as ps
from src.core import timeline as T
from tests.test_timeline import make_project


@pytest.fixture
def store(tmp_path):
    return ps.ProjectStore(root=tmp_path / "projects", index_file=tmp_path / "projects.json")


@pytest.fixture
def lib(store):
    return L.Library(store)


def write_index(store, *records):
    store.index_file.write_text(json.dumps(list(records)), "utf-8")


def record(pid, **kw):
    return {"id": pid, "title": pid, "video_path": f"/v/{pid}.mp4", "segments": [], "category": "General",
            "updated_at": "2026-12-01 10:00", **kw}


def lock_elsewhere(store, pid):
    store.project_dir(pid).mkdir(parents=True, exist_ok=True)
    store.lock_path(pid).write_text(json.dumps({"pid": 4242, "host": "another-machine",
                                                "created_at": time.time()}), "utf-8")


def test_items_are_newest_first_and_tolerate_old_records(store, lib):
    write_index(store, record("a"), record("b", updated_at="2026-12-20 09:00", segments=[{}, {}]),
                {"title": "no id"}, {"id": "c", "video_path": "/x/clip.mov", "duration": "bad"})
    items = lib.items()
    assert [i.id for i in items] == ["b", "a", "c"]
    assert items[0].segments == 2
    c = items[2]
    assert (c.title, c.duration_s, c.category, c.favorite, c.exported) == ("clip", 0.0, "General", False, False)


def test_exported_needs_the_file(tmp_path, store, lib):
    out = tmp_path / "out.mp4"
    write_index(store, record("a", final_video_path=str(out)))
    (it,) = lib.items()
    assert not it.exported and it.picture_path == "/v/a.mp4"
    out.write_bytes(b"x")
    assert it.exported and it.picture_path == str(out)


def test_filters(store, lib):
    write_index(store, record("one", is_favorite=True), record("two", category="Khmer", goal="Teach  EXCEL"),
                record("វីដេអូ", category="Khmer"))
    items = lib.items()
    ids = lambda *a: {i.id for i in L.filter_items(items, *a)}      # noqa: E731
    assert ids() == {"one", "two", "វីដេអូ"}
    assert ids(L.FAVORITES) == {"one"} and ids("Khmer") == {"two", "វីដេអូ"}
    assert ids("Khmer", "excel") == {"two"} and ids(L.ALL, " វីដេអូ ") == {"វីដេអូ"}
    assert ids("Work") == set()


def test_changes_keep_other_fields_and_records(store, lib):
    write_index(store, record("a", speed=1.1, v2="projects/a/project.json"), record("b"))
    lib.set_favorite("a", True)
    lib.set_category("a", "Work")
    a, b = ps.read_index(store.index_file)
    assert a["is_favorite"] is True and a["category"] == "Work" and a["speed"] == 1.1 and a["v2"]
    assert b == record("b")


def test_category_and_delete_are_refused_while_an_editor_has_the_project(store, lib):
    write_index(store, record("a"), record("b"))
    lock_elsewhere(store, "a")
    with pytest.raises(ps.ProjectLocked):
        lib.set_category("a", "Work")
    with pytest.raises(ps.ProjectLocked):
        lib.delete("a")
    lib.set_favorite("a", True)                              # not part of the project: allowed
    assert lib.delete_many(["a", "b"]) == (["b"], ["a"])
    assert [i.id for i in lib.items()] == ["a"]


def test_delete_leaves_the_videos(tmp_path, store, lib):
    src, out = tmp_path / "src.mp4", tmp_path / "out.mp4"
    for f in (src, out):
        f.write_bytes(b"x")
    p = make_project()
    p.media[0].path = str(src)
    store.save(T.set_last_output(p, str(out)))
    lib.delete(p.id)
    assert lib.items() == [] and not store.project_dir(p.id).exists()
    assert src.is_file() and out.is_file()


def test_a_save_updates_what_the_library_shows(store, lib):
    """The record of a project the CTk app made: exports and category changes in the editor
    used to stay out of the index, so it showed as a draft for ever."""
    p = make_project()
    v1_rows = [{"start": "00:00", "end": "00:03", "text": "ក"}]
    write_index(store, record(p.id, segments=v1_rows, is_favorite=True))
    store.save(T.set_last_output(T.set_category(p, "Tutorial"), "/out/final.mp4"))
    (it,) = lib.items()
    assert (it.output_path, it.category, it.video_path) == ("/out/final.mp4", "Tutorial", "/v/a.mp4")
    assert it.segments == len(p.segments) and it.favorite
    (rec,) = ps.read_index(store.index_file)
    assert rec["segments"] == v1_rows                        # Classic Studio's rows stay


def test_a_new_project_counts_segments_added_later(store, lib):
    p = make_project()
    empty = p.copy()
    empty.segments, empty.timeline.voice.clips, empty.timeline.sub.clips = [], [], []
    store.save(empty)
    assert lib.items()[0].segments == 0
    store.save(p)
    assert lib.items()[0].segments == len(p.segments)


def test_stamp_changes_with_the_file(store, lib):
    assert lib.stamp() == (0, 0)
    write_index(store, record("a"))
    before = lib.stamp()
    lib.set_favorite("a", True)
    assert lib.stamp() != before
