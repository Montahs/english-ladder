"""Bookings, following students, the weekly report, and the same texts in both languages."""
import re
from datetime import datetime, timedelta

import pytest
import questions
import weekly_report
from conftest import A, app, button, content, db, sql, staff, student

TOMORROW = db.today() + timedelta(days=1)


def book(u=None, phone="55501234", day=TOMORROW, hour=10, hours=1):
    return db.request_booking(u and u["id"], "Test", phone, "المنهاج القطري", "الخامس", day, hour, hours, 100)


# ---------- bookings ----------
@pytest.mark.parametrize("typed,kept", [("٥٥٥٠١٢٣٤", "55501234"), ("+974 5550-1234", "97455501234"), ("0097455501234", "97455501234"),
                                        ("call me", None), ("1234", None), ("9" * 16, None), ("", None), ("5550123²", None)])
def test_phone_numbers(typed, kept):
    assert db.clean_phone(typed) == kept


def test_a_request_is_recorded_once():
    u = student()
    assert book(u) == "ok" and book(u) == "same" and book(u, hour=11) == "ok"
    assert sql("select lesson_time, amount, status, phone from bookings where user_id=:u order by id", u=u["id"]) == [
        ("10:00", 100, "new", "55501234"), ("11:00", 100, "new", "55501234")]


def test_wrong_phone_and_past_time_are_refused():
    u = student()
    assert book(u, phone="abc") == "phone" and book(u, day=db.today(), hour=0) == "past" and book(u, day=db.today() - timedelta(days=1)) == "past"
    assert db.my_bookings(u["id"]) == []


def test_one_person_cannot_flood_the_teacher():
    u = student()
    assert [book(u, hour=9 + i) for i in range(6)] == ["ok"] * 5 + ["many"]
    assert db.cancel_booking(u["id"], db.my_bookings(u["id"])[0]["id"]) and book(u, hour=20) == "ok"
    assert [book(phone="66601234", hour=9 + i) for i in range(6)] == ["ok"] * 5 + ["many"]        # a visitor, by phone number


def test_students_cancel_only_their_own_waiting_requests():
    u, other = student(), student()
    book(u)
    b = db.my_bookings(u["id"])[0]["id"]
    assert not db.cancel_booking(other["id"], b)
    db.set_booking_status(b, "confirmed")
    assert not db.cancel_booking(u["id"], b) and sql("select status from bookings where id=:b", b=b) == [("confirmed",)]


def test_overlap_with_a_confirmed_lesson_is_flagged():
    day = TOMORROW + timedelta(days=40)
    row = lambda i, t, h, s, d=day: dict(id=i, lesson_date=d, lesson_time=t, hours=h, status=s)
    rows = [row(1, "10:00", 2, "confirmed"), row(2, "11:00", 1, "new"), row(3, "12:00", 1, "new"), row(4, "10:00", 1, "canceled"),
            row(5, "10:00", 1, "new", day + timedelta(days=1))]
    assert db.clashes(rows) == {2}


def test_booking_screen_for_student_and_teacher():
    u = student()
    a = app(u, "book")
    a.text_input[1].input("٥٥٥٠ ٩٩٩٩")
    a.date_input[0].set_value(TOMORROW)
    a = [b for b in a.button if b.label == A["f_submit"]][0].click().run()
    assert a.success and not a.exception
    b = db.my_bookings(u["id"])[0]
    assert b["phone"] == "55509999"
    button(app(u, "book"), key=f"bkx{b['id']}_yes").click().run()
    assert db.my_bookings(u["id"])[0]["status"] == "canceled"
    t = app(staff(), "tdash")
    assert not t.exception and any("طلبات حجز جديدة" in i.value for i in t.info) == bool(
        sql("select 1 from bookings where status='new' and lesson_date >= :d", d=db.today()))


# ---------- following students ----------
def say(u, ok, rule="be", skill="grammar", at=None, kind="game"):
    p = db.load_progress(u["id"])
    db.save_answer(u["id"], p, dict(kind=kind, skill=skill, rule=rule, game_id=None, curriculum=u["track"], grade=u["grade"], term=1, q="q", given="x", ok=ok, xp=0))
    if at:
        sql("update answers set at=:t where id=(select max(id) from answers)", t=at)


def test_the_teacher_sees_progress_and_weak_rules_but_no_contact_details():
    rule = next(iter(questions._rules()))
    u, quiet = student("ps", 11), student("ps", 11)
    for ok in (True, False, False):
        say(u, ok, rule)
    say(u, True, None, "reading")
    say(u, False, rule, at=datetime.utcnow() - timedelta(days=31))
    say(u, True, None, "speaking", kind="speak")
    rows = {r["id"]: r for r in db.class_report("ps", 11)}
    assert rows[u["id"]]["skills"] == {"grammar": (1, 3), "reading": (1, 1)} and rows[u["id"]]["answered"] == 4
    assert rows[quiet["id"]]["answered"] == 0 and not {"email", "phone", "parent_email"} & set(rows[u["id"]])
    assert db.student_report(u["id"])["hard"] == [(rule, 2, 3)]
    a = app(staff(), "tdash", fw_class=("ps", 11))
    box = next(s for s in a.selectbox if s.key == "fw_s_ps_11")
    a = box.set_value(u["id"]).run()
    assert not a.exception and questions.explain({"rule": rule}, "ar")[:20] in " ".join(m.value for m in a.markdown).replace("&quot;", '"')
    assert u["email"] not in str(a.markdown) + str(a.dataframe)


def test_a_student_sees_only_their_own_weak_rules():
    rule = next(iter(questions._rules()))
    u, other = student(), student()
    say(u, False, rule)
    assert A["fw_mine"] in [e.label for e in app(u, "dash").expander]
    assert A["fw_mine"] not in [e.label for e in app(other, "dash").expander]


# ---------- weekly report ----------
def test_a_week_has_seven_days_and_counts_tests_when_taken():
    u = student()
    sql("update users set parent_email='p@example.com' where id=:u", u=u["id"])
    for i in range(10):
        sql("insert into activity_days values (:u, :d)", u=u["id"], d=db.today() - timedelta(days=i))
    with db.engine().begin() as c:
        pid = db._add_purchase(c, u["id"], "qa", 5, "اختبار", 9, None)
    sql("update test_purchases set score=8, total=10, created_at=now() - interval '20 days' where id=:p", p=pid)
    get = lambda: next((s for s in db.weekly_summaries(datetime.utcnow() - timedelta(days=7)) if s["id"] == u["id"]), None)
    assert get()["days"] == 7 and get()["tests"] == []
    sql("insert into test_attempts (purchase_id, user_id, items, finished_at) values (:p, :u, '[]', now() at time zone 'utc')", p=pid, u=u["id"])
    say(u, True)
    text = weekly_report.body(get())
    assert "7 من 7" in text and "8 من 10" in text and "هذا الأسبوع: 1، منها 1" in text
    sql("update users set disabled=true where id=:u", u=u["id"])
    assert get() is None                                        # nothing is sent about a closed account


# ---------- both languages ----------
def shape(v):
    return {k: shape(x) for k, x in v.items()} if isinstance(v, dict) else [shape(x) for x in v] if isinstance(v, (list, tuple)) else type(v).__name__


def test_arabic_and_english_have_the_same_texts():
    ar, en = content.D["ar"], content.D["en"]
    assert set(ar) == set(en)
    assert [k for k in ar if shape(ar[k]) != shape(en[k])] == []
    holes = lambda s: set(re.findall(r"{(\w+)}", str(s)))
    assert [k for k in ar if holes(ar[k]) != holes(en[k])] == []


@pytest.mark.parametrize("page", ["dash", "mine", "live", "book", "account"])
def test_english_pages_have_no_arabic_left(page):
    a = app(student(), page, lang="en")
    assert not a.exception
    shown = [x.value for x in [*a.markdown, *a.caption, *a.info, *a.title, *a.subheader] if "<style" not in x.value] + [b.label for b in a.button]
    left = [s for s in shown if re.search("[\u0600-\u06ff]", re.sub(r"سُلّم الإنجليزية|العربية", "", s))]
    assert left == []
