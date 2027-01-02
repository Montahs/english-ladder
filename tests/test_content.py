"""The question bank, tests that keep their promise, resumed tests, fair points."""
import collections
import re

import pytest
import questions
from conftest import A, app, button, content, cur, db, sql, staff, student

SETS = questions._sets()
ALL = [(k, q) for k, s in SETS.items() for q in s["mcq"]]


# ---------- the bank itself ----------
def test_every_class_has_a_full_set():
    assert set(SETS) == {(g, t) for g in range(1, 14) for t in (1, 2)}
    for k, s in SETS.items():
        skills = collections.Counter(q["skill"] for q in s["mcq"])
        assert len(s["mcq"]) >= 30 and skills["grammar"] >= 10 and set(skills) == set(questions.SKILLS.values()), k
        assert len(s["order"]) >= 8 and len(s["words"]) >= 12 and s["theme"] and s["cefr"] in content.LEVELS, k


def test_nothing_repeats_between_grades_levels_or_the_placement_test():
    stems = [" ".join(q["q"].lower().split()) for _, q in ALL] + [q["q"].lower() for _, q in questions.placement()]
    words = [w for s in SETS.values() for w, _ in s["words"]]
    orders = [str(o) for s in SETS.values() for o in s["order"]]
    for group in (stems, words, orders):
        assert [x for x, n in collections.Counter(group).items() if n > 1] == []


def test_every_question_is_well_formed():
    for k, q in [*ALL, *questions.placement()]:
        opts = [q["a"], *q["w"]]
        assert len(opts) == 4 and len({o.lower() for o in opts}) == 4 and all(opts), (k, q)
        assert q["q"].count("___") <= 1 and q.get("level", 2) in (1, 2, 3), (k, q)


def test_no_question_gives_its_answer_away():
    for k, q in ALL:
        if q["skill"] == "vocabulary" and len(q["a"]) > 3:
            assert not re.search(rf"\b{re.escape(q['a'].lower())}\b", q["q"].lower()), (k, q)


def test_every_grammar_question_is_explained_in_both_languages():
    for k, q in ALL:
        if q["skill"] == "grammar":
            assert questions.explain(q, "ar") and questions.explain(q, "en"), (k, q)


def test_order_alternatives_use_the_same_words():
    for s in SETS.values():
        for o in s["order"]:
            for alt in (o["alt"] if isinstance(o, dict) else []):
                assert sorted(alt.lower().split()) == sorted(o["s"].lower().split())


def test_levels_climb_from_a1_to_c1():
    order = [content.LEVELS.index(SETS[g, 1]["cefr"]) for g in range(1, 14)]
    assert order == sorted(order) and order[0] == 0 and order[-1] == 4
    assert [SETS[questions.LEVEL_GRADE[i], 1]["cefr"] for i in range(1, 6)] == content.LEVELS


def test_the_site_does_not_claim_to_match_a_textbook():
    assert "ليست منقولة من الكتاب" in content.D["ar"]["bank_note"]
    text = " ".join(m.value for m in app(student(), "mine", cur=cur(4)).caption)
    assert A["bank_note"] in text


@pytest.mark.parametrize("right,level", [({}, 1), ({1: 2}, 1), ({1: 3}, 2), ({1: 4, 2: 4, 3: 2, 4: 4, 5: 4}, 3), ({i: 3 for i in range(1, 6)}, 5),
                                         ({1: 4, 2: 3, 3: 3, 4: 1}, 4)])
def test_placement_climbs_while_answers_are_right(right, level):
    assert questions.placed(right) == level


def test_placement_test_runs_to_the_end():
    a = app(student("gen", 1), "account")
    a = button(a, key="pl_start").click().run()
    for _ in range(20):
        pl = a.session_state["placement"]
        it = pl["items"][pl["i"]]
        a = button(a, key=f"pl{pl['i']}_{it['opts'].index(it['a'])}").click().run()
    assert a.session_state["placement"]["level"] == 5 and a.session_state["user"]["grade"] == 5 and not a.exception


# ---------- tests keep their promise ----------
def open_test(u, kind, name=None, amount=9):
    """Buys (directly in the database) and opens one test on screen."""
    name = name or f"{A['tests'][kind][0]} · {A['terms'][0]}"
    with db.engine().begin() as c:
        pid = db._add_purchase(c, u["id"], u["track"], u["grade"], name, amount, None)
    return pid, press_test(u, kind)


def press_test(u, kind):
    return button(app(u, "mine", cur=cur(4, u["grade"])), key=f"t{u['track']}{kind}").click().run()


def reply(a, right=True):
    gm = a.session_state["game"]
    it = gm["items"][gm["i"]]
    opt = it["a"] if right else next(o for o in it["opts"] if o != it["a"])
    return button(a, key=f"opt{gm['i']}_{it['opts'].index(opt)}").click().run()


@pytest.mark.parametrize("grade", [1, 6, 12])
@pytest.mark.parametrize("track", ["qa", "ps"])
@pytest.mark.parametrize("kind,size", enumerate([10, 10, 20, 30]))
def test_each_test_has_the_promised_number(track, grade, kind, size):
    _, a = open_test(student(track, grade), kind)
    items = a.session_state["game"]["items"]
    assert len(items) == size == len({i["q"] for i in items}) and not a.exception
    if kind == 1:
        assert {i["skill"] for i in items} == {"grammar"}
    if kind > 1:
        assert {i["skill"] for i in items} == set(questions.SKILLS.values())
        assert [i["level"] for i in items] == sorted(i["level"] for i in items)


def test_a_test_without_enough_questions_is_not_sold(monkeypatch):
    monkeypatch.setenv("PAYMENTS_DEMO", "true")
    monkeypatch.setattr(db, "test_pool", lambda *a: [])
    u = student()
    a = app(u, "mine", cur=cur(4))
    assert [b.key for b in a.button if str(b.key).startswith("tqa")] == ["tqa0"] and not a.exception
    open_test(u, 3)                                   # bought earlier: says so instead of breaking
    assert not press_test(u, 3).exception


def test_leaving_a_test_early_continues_it_and_never_restarts_it():
    u = student(grade=6)
    pid, a = open_test(u, 1)
    first = [i["q"] for i in a.session_state["game"]["items"]]
    a = reply(reply(a), right=False)
    a = button(a, key="stopgame").click().run()
    b = press_test(u, 1)                              # another device
    gm = b.session_state["game"]
    assert [i["q"] for i in gm["items"]] == first and (gm["i"], gm["score"]) == (2, 1)
    for _ in range(8):
        b = reply(b)
    assert sql("select score, total from test_purchases where id=:p", p=pid) == [(9, 10)]
    assert db.load_progress(u["id"])["tests"] == 1 and not b.exception
    shown = " ".join(m.value for m in b.markdown)
    assert A["rev_h"].format(n="١") in [e.label for e in b.expander] and "إجابتك" in shown


def test_two_screens_cannot_answer_the_same_question_twice():
    u = student(grade=6)
    pid, a = open_test(u, 1)
    b = press_test(u, 1)
    reply(a)
    b = reply(b)
    assert b.session_state["game"] is None and not b.exception
    assert sql("select done, score from test_attempts where purchase_id=:p", p=pid) == [(1, 1)]
    assert db.load_progress(u["id"])["xp"] == 10


def test_nobody_opens_another_students_test():
    pid, _ = open_test(student(), 1)
    thief = student()
    with pytest.raises(PermissionError):
        db.start_attempt(thief["id"], pid, [])
    assert db.test_review(thief["id"], pid) == []


# ---------- answers ----------
def test_wrong_answer_shows_the_rule():
    u = student(grade=6)
    _, a = open_test(u, 1)
    a = reply(a, right=False)
    it = a.session_state["game"]["items"][0]
    assert questions.explain(it, "ar") in a.error[0].value.replace("&quot;", '"').replace("&gt;", ">")


@pytest.mark.parametrize("said,ok", [("In the evening we study", True), ("We study in the evening", True), ("evening the in study We", False)])
def test_a_second_correct_order_is_accepted(said, ok):
    u = student()
    gid = db.save_game(None, curriculum="qa", grade=5, term=1, title="o", gtype="order",
                       questions=[{"s": "We study in the evening", "alt": ["In the evening we study"]}], url=None, price=0, active=True, unit=None)
    a = button(app(u, "mine", cur=cur(3)), key=f"gm{gid}").click().run()
    for w in said.split():
        pool = a.session_state["game"]["pool"]
        k = next(i for i, (_, x) in enumerate(pool) if x.lower() == w.lower())
        a = button(a, key=f"w0_{k}_{len(pool)}").click().run()
    assert a.session_state["game"]["score"] == ok and not a.exception


# ---------- points ----------
def test_replaying_a_game_stops_paying_at_the_daily_limit():
    u = student()
    p = db.load_progress(u["id"])
    e = dict(kind="game", skill="grammar", game_id=1, curriculum="qa", grade=5, term=1, q="x", given="y", ok=True, xp=10)
    got = []
    for _ in range(12):
        xp, m = db.save_answer(u["id"], p, dict(e), cap=100)
        p.update(m)
        got.append(xp)
    assert sum(got) == 100 == db.load_progress(u["id"])["xp"] and got[-1] == 0
    assert db.save_answer(u["id"], p, dict(e, game_id=2), cap=100)[0] == 10            # another game still pays
    sql("update answers set at = at - interval '1 day' where user_id=:u", u=u["id"])
    assert db.save_answer(u["id"], p, dict(e), cap=100)[0] == 10                       # and so does tomorrow


def test_points_do_not_follow_a_student_to_another_grade():
    u = student(grade=5)
    p = db.load_progress(u["id"])
    db.save_answer(u["id"], p, dict(kind="game", skill="grammar", game_id=1, curriculum="qa", grade=5, term=1, q="x", given="y", ok=True, xp=90))
    assert u["id"] in [r["id"] for r in db.leaderboard("qa", 5, limit=100)]
    db.set_track(u["id"], "qa", 1)
    assert u["id"] not in [r["id"] for r in db.leaderboard("qa", 1, limit=100)] and db.load_progress(u["id"])["xp"] == 90


# ---------- an existing site moves to the new bank ----------
@pytest.fixture
def old_site(owner):
    """Games as the first release left them: 2 untouched copies, one edited by a teacher, one bought."""
    sql("delete from games")
    ids = [db.save_game(None, curriculum="qa", grade=g, term=1, title=A["g_types"]["mcq"], gtype="mcq", questions=qs, url=None, price=2, active=True, unit=None)
           for g, qs in ((5, content.SEED["mid", 1]["mcq"]), (6, content.SEED["mid", 1]["mcq"]), (7, content.SEED["mid", 1]["mcq"][:3]))]
    yield owner, ids
    sql("delete from games")
    with db.engine().begin() as c:
        db._add_starters(c, questions.starter_games())


def test_new_games_replace_untouched_old_ones_and_delete_nothing(old_site):
    owner, (bought, plain, edited) = old_site
    u = student(grade=5)
    db.unlock_game(u["id"], bought, 2)
    a = app(owner, "tdash")
    a = button(a, key="starters_yes").click().run()
    assert not a.exception
    assert sql("select id, active from games where src is null order by id") == [(bought, False), (plain, False), (edited, True)]
    assert sql("select count(*) from games where src is not null") == [(len(questions.starter_games()),)]
    assert db.add_starters(owner["id"]) == (0, 0)                                        # pressing again changes nothing
    keys = [b.key for b in app(u, "mine", cur=cur(3)).button]
    assert f"gm{bought}" in keys                                                         # the buyer still has it
    assert f"gm{bought}" not in [b.key for b in app(student(grade=5), "mine", cur=cur(3)).button]


def test_only_the_owner_adds_them(old_site):
    for u in (staff(), student()):
        with pytest.raises(PermissionError):
            db.add_starters(u["id"])


def test_a_question_the_teacher_removed_never_returns_in_tests():
    g = next(x for x in db.list_games("ps", 3, 1) if x["src"].endswith("grammar"))
    gone, keep = g["questions"][0], g["questions"][1:]
    db.save_game(g["id"], curriculum="ps", grade=3, term=1, title=g["title"], gtype="mcq", questions=keep, url=None, price=2, active=True, unit=g["unit"])
    assert gone["q"] not in [q["q"] for q in db.test_pool("ps", 3, 1)]


def test_teacher_questions_enter_the_tests():
    db.save_game(None, curriculum="ps", grade=4, term=1, title="mine", gtype="mcq", questions=[{"q": "My own ___", "a": "x", "w": ["y"]}], url=None,
                 price=2, active=True, unit=None)
    assert db.test_pool("ps", 4, 1)[0]["q"] == "My own ___"


def test_the_editor_opens_every_kind_of_ready_game():
    t = staff()
    sql("update users set role='teacher' where role='owner'")
    for g in db.list_games("qa", 9, 1):
        a = app(t, "tdash", ge_cur="qa", ge_grade_qa=9, ge_term=1, ge_sel_qa_9_1=g["id"])
        assert not a.exception and not [w for w in a.warning if "صفوف" in w.value], g["src"]
        button(a, key=f"sge_sel_qa_9_1_{g['id']}_0").click().run()
        assert next(x for x in db.list_games("qa", 9, 1) if x["id"] == g["id"])["questions"] == g["questions"]
