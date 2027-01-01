"""Two devices, confirmations, purchases kept, files on demand, old data and old schema."""
import threading

import pytest
from conftest import A, SRC, app, button, content, cur, db, sql, staff, student


def load(u):
    return db.load_progress(u["id"])


# ---------- two devices ----------
def test_two_devices_add_up():
    u = student()
    p1, p2 = load(u), load(u)
    p1["xp"] += 100
    p1["games"] += 1
    db.save_progress(u["id"], p1)
    p2["xp"] += 10
    db.save_progress(u["id"], p2)
    assert (load(u)["xp"], load(u)["games"]) == (110, 1)


def test_saving_twice_does_not_double_points():
    u = student()
    p = load(u)
    p["xp"] += 30
    for _ in range(3):
        p.update(db.save_progress(u["id"], p) or {})
    assert load(u)["xp"] == 30


def test_badges_from_both_devices_are_kept():
    u = student()
    p1, p2 = load(u), load(u)
    p1["badges"], p2["badges"] = "0,2", "1"
    db.save_progress(u["id"], p1)
    db.save_progress(u["id"], p2)
    assert set(load(u)["badges"].split(",")) == {"0", "1", "2"}


def test_parallel_saves_lose_nothing():
    u, errs = student(), []

    def go():
        try:
            p = load(u)
            for _ in range(5):
                p["xp"] += 10
                p.update(db.save_progress(u["id"], p) or {})
        except Exception as e:
            errs.append(e)
    ts = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert not errs and load(u)["xp"] == 300


def test_two_open_screens_playing_the_same_game():
    u = student()
    g = [x for x in db.list_games("qa", 5, 1) if x["gtype"] == "mcq"][0]
    db.unlock_game(u["id"], g["id"], 2)
    one, two = (app(u, "mine", cur=cur(3)) for _ in range(2))
    for a in (one, two):
        button(a, key=f"gm{g['id']}").click().run()
        for _ in range(2):
            gm = a.session_state["game"]
            it = gm["items"][gm["i"]]
            button(a, key=f"opt{gm['i']}_{it['opts'].index(it['a'])}").click().run()
            assert not a.exception
    assert load(u)["xp"] == 40


def test_reset_on_one_device_is_not_undone_by_the_other():
    u = student()
    p = load(u)
    p["xp"] += 300
    p["badges"] = "0"
    p.update(db.save_progress(u["id"], p) or {})
    db.reset_progress(u["id"])
    p["xp"] += 10
    db.save_progress(u["id"], p)
    assert (load(u)["xp"], load(u)["badges"]) == (10, "")


# ---------- confirmations ----------
def test_reset_progress_asks_first():
    u = student()
    db.save_progress(u["id"], dict(db.EMPTY, xp=70, days=[]))
    a = app(u, "dash")
    first = [b for b in a.button if b.label == A["pr_reset"]]
    if first:
        first[0].click().run()
    assert load(u)["xp"] == 70, "progress was wiped without asking"
    button(a, key="pr_reset_yes").click().run()
    assert load(u)["xp"] == 0


@pytest.mark.parametrize("what", ["live", "review", "file", "game"])
def test_deletes_ask_first(what, owner):
    from datetime import datetime, timedelta
    extra = {}
    if what == "live":
        db.add_live(title="L", curriculum="all", grade=0, starts_at=datetime.now() + timedelta(days=1), url="https://example.com")
        i, table = sql("select max(id) from live_lessons")[0][0], "live_lessons"
        key = f"dlv{i}"
    elif what == "review":
        db.add_review(None, "S", "nice", 5)
        i, table = sql("select max(id) from reviews")[0][0], "reviews"
        key = f"rvd{i}"
    elif what == "file":
        db.add_material(curriculum="qa", grade=5, term=1, kind="notes", title="T", description="", filename="a.pdf", mime="application/pdf",
                        data=b"x", uploaded_by=owner["id"])
        i, table = sql("select max(id) from materials")[0][0], "materials"
        key = f"del{i}"
    else:
        i = db.save_game(None, curriculum="qa", grade=1, term=1, title="tmp", gtype="order", questions=["I am here"], url=None, price=2, active=True, unit=None)
        table, key, extra = "games", f"dge_sel_qa_1_1_{i}_0", {"ge_sel_qa_1_1": i}
    a = app(owner, "tdash", **extra)
    direct = [b for b in a.button if b.key == key]
    if direct:
        direct[0].click().run()
    assert sql(f"select count(*) from {table} where id={i}") == [(1,)], "deleted without asking"
    a = button(a, key=key + "_yes").click().run()
    assert sql(f"select count(*) from {table} where id={i}") == [(0,)] and not a.exception


def test_bought_game_is_hidden_not_deleted():
    u = student()
    i = db.save_game(None, curriculum="qa", grade=2, term=1, title="bought", gtype="order", questions=["I am here"], url=None, price=2, active=True, unit=None)
    db.unlock_game(u["id"], i, 2)
    db.delete_game(i)
    assert sql(f"select amount from game_unlocks where game_id={i}") == [(2,)]
    assert sql(f"select active from games where id={i}") == [(False,)]


def test_teacher_deletes_only_own_files(owner):
    t1, t2 = staff(), staff()
    db.add_material(curriculum="qa", grade=5, term=1, kind="notes", title="T", description="", filename="a.pdf", mime="application/pdf", data=b"x", uploaded_by=t1["id"])
    i = sql("select max(id) from materials")[0][0]
    with pytest.raises(PermissionError):
        db.delete_material(i, t2["id"])
    with pytest.raises(PermissionError):
        db.delete_material(i, student()["id"])
    assert not app(t2, "tdash").exception
    db.delete_material(i, t1["id"])
    assert sql(f"select count(*) from materials where id={i}") == [(0,)]


# ---------- files ----------
def test_files_are_read_only_when_downloaded(monkeypatch):
    t, u = staff(), student(grade=7)
    for n in range(3):
        db.add_material(curriculum="qa", grade=7, term=1, kind="notes", title=f"F{n}", description="", filename="f.pdf", mime="application/pdf",
                        data=b"%PDF" + bytes(1000), uploaded_by=t["id"])
    reads, real = [], db.material_data
    monkeypatch.setattr(db, "material_data", lambda i: reads.append(i) or real(i))
    a = app(u, "mine", cur=cur(0, grade=7))
    a.run()
    assert not a.exception and "F2" in " ".join(m.value for m in a.markdown)
    assert reads == []


def test_long_file_names_are_shortened_not_rejected():
    db.add_material(curriculum="qa", grade=8, term=1, kind="notes", title="T", description="", filename="x" * 300 + ".pdf", mime="application/pdf",
                    data=b"x", uploaded_by=None)
    n = db.list_materials("qa", 8, "notes", 1)[0]["filename"]
    assert len(n) <= 200 and n.endswith(".pdf")


# ---------- wording and versions ----------
def test_recording_note_is_accurate():
    assert "على جهازك فقط" not in content.D["ar"]["sp_note"] and "الخادم" in content.D["ar"]["sp_note"]
    assert "stays on your device" not in content.D["en"]["sp_note"] and "server" in content.D["en"]["sp_note"]


def test_both_languages_have_the_same_texts():
    assert set(content.D["ar"]) == set(content.D["en"])


def test_every_library_version_is_pinned():
    lines = [x for x in (SRC / "requirements.txt").read_text().split("\n") if x.strip() and not x.startswith("#")]
    assert lines and all("==" in x for x in lines)


@pytest.mark.parametrize("lang", ["ar", "en"])
@pytest.mark.parametrize("role", ["guest", "student", "teacher", "owner"])
def test_every_page_opens(role, lang, owner):
    u = {"guest": None, "student": student(), "teacher": staff(), "owner": owner}[role]
    pages = {"guest": ["home", "qa", "ps", "gen", "book", "account"], "student": ["dash", "mine", "live", "book", "account"]}
    for p in pages.get(role, ["tdash", "qa", "ps", "gen", "account"]):
        assert not app(u, p, lang=lang).exception, p
