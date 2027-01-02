"""Roles, teacher invites, the retired shared code, attempt limits, and field checks."""
import threading

import pytest
from conftest import A, app, button, cur, db, field, log_in, mail, signed_in, sql, staff, student


# ---------- existing accounts keep working ----------
def test_existing_teacher_and_student_still_log_in():
    for u in (staff(), student()):
        a = log_in(u["email"], "password1")
        assert signed_in(a)["id"] == u["id"] and not a.exception


def test_existing_account_with_odd_email_still_logs_in():
    u = student()
    odd = "odd" + str(u["id"])
    sql("update users set email=:e where id=:i", e=odd, i=u["id"])
    assert db.login(odd, "password1")["id"] == u["id"]


def test_teacher_keeps_every_daily_tab():
    a = app(staff(), "tdash")
    labels = [t.label for t in a.tabs]
    for k in ("d_book", "d_live", "d_games", "d_up", "d_files", "d_reviews"):
        assert A[k] in labels
    assert not a.exception


# ---------- the old shared code ----------
def test_shared_code_cannot_change_a_password():
    t = staff()
    a = app(page="account")
    code_label = A["fp_code"] if [x for x in a.text_input if x.label == A["fp_code"]] else A["t_code"]
    field(a, A["l_mail"], 1).set_value(t["email"])
    field(a, code_label).set_value("OLD-SHARED-CODE")
    field(a, A["fp_new"]).set_value("hacked123")
    a = button(a, label=A["fp_btn"]).click().run()
    assert db.login(t["email"], "password1") and len(a.error) == 1


def test_shared_code_cannot_create_a_teacher():
    e = mail()
    a = app(page="account", reg_role="teacher")
    field(a, A["l_name"]).set_value("Intruder")
    field(a, A["l_mail"], 2).set_value(e)
    field(a, A["l_pass"], 1).set_value("password1")
    [t for t in a.text_input if t.label == A["t_code"]][-1].set_value("OLD-SHARED-CODE")
    button(a, label=A["r_btn"]).click().run()
    assert sql("select count(*) from users where email=:e", e=e) == [(0,)]


# ---------- invites ----------
def test_invite_works_once_for_its_email_only(owner):
    e, other = mail(), mail()
    code = db.create_invite(owner["id"], e)
    assert db.create_user("X", other, "password1", "teacher", invite=code) is None
    u = db.create_user("New Teacher", e, "password1", "teacher", invite=code)
    assert u["role"] == "teacher"
    assert sql("select used_by from teacher_invites where email=:e", e=e) == [(u["id"],)]
    sql("update users set email=:n where id=:i", n=mail(), i=u["id"])
    assert db.create_user("Again", e, "password1", "teacher", invite=code) is None


def test_invite_through_the_sign_up_form(owner):
    e = mail()
    code = db.create_invite(owner["id"], e)
    a = app(page="account", reg_role="teacher")
    field(a, A["l_name"]).set_value("Invited")
    field(a, A["l_mail"], 2).set_value(e.upper())
    field(a, A["l_pass"], 1).set_value("password1")
    field(a, A["t_code"]).set_value(" " + code + " ")
    a = button(a, label=A["r_btn"]).click().run()
    assert signed_in(a)["role"] == "teacher" and not a.exception


def test_expired_and_revoked_invites_are_refused(owner):
    e1, e2 = mail(), mail()
    c1, c2 = db.create_invite(owner["id"], e1), db.create_invite(owner["id"], e2)
    sql("update teacher_invites set expires=now() at time zone 'utc' - interval '1 minute' where email=:e", e=e1)
    db.revoke_invite(owner["id"], sql("select id from teacher_invites where email=:e", e=e2)[0][0])
    assert db.create_user("X", e1, "password1", "teacher", invite=c1) is None
    assert db.create_user("X", e2, "password1", "teacher", invite=c2) is None


def test_invite_code_is_not_stored_readable(owner):
    e = mail()
    code = db.create_invite(owner["id"], e)
    assert code not in str(sql("select * from teacher_invites where email=:e", e=e))


def test_invite_race_gives_one_teacher(owner):
    e = mail()
    code, out = db.create_invite(owner["id"], e), []

    def go():
        try:
            out.append(db.create_user("R", e, "password1", "teacher", invite=code))
        except Exception as ex:
            out.append(ex)
    ts = [threading.Thread(target=go) for _ in range(5)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert sum(isinstance(x, dict) for x in out) == 1 and not [x for x in out if isinstance(x, Exception)]


@pytest.mark.parametrize("role", ["teacher", "student"])
def test_only_the_owner_manages_staff(role):
    u, victim = (staff() if role == "teacher" else student()), student()
    for call in (lambda: db.create_invite(u["id"], mail()), lambda: db.set_disabled(u["id"], victim["id"], True),
                 lambda: db.issue_reset_code(u["id"], victim["email"]), lambda: db.list_staff(u["id"]),
                 lambda: db.list_invites(u["id"]), lambda: db.revoke_invite(u["id"], 1)):
        with pytest.raises(PermissionError):
            call()


@pytest.mark.parametrize("role", ["teacher", "owner", "admin"])
def test_staff_roles_cannot_be_self_assigned(role):
    assert db.create_user("X", mail(), "password1", role) is None


# ---------- owner ----------
def test_owner_is_claimed_once_with_email_and_code():
    sql("update users set role='teacher' where role='owner'")
    sql("delete from users where email='owner@example.com'")
    other, o = staff(), staff(email="owner@example.com")
    assert not db.claim_owner(other["id"], "one-time-setup-code-123")   # right code, wrong account
    assert not db.claim_owner(o["id"], "wrong")                         # right account, wrong code
    a = app(o, "account")
    a.text_input(key="own_code").set_value("one-time-setup-code-123")
    button(a, label=A["own_go"]).click().run()
    assert db.get_user(o["id"])["role"] == "owner"
    assert db.login("owner@example.com", "password1")["id"] == o["id"]  # password untouched
    assert not db.claim_owner(o["id"], "one-time-setup-code-123")       # cannot be used again


def test_owner_cannot_be_claimed_without_or_with_weak_setup_code(monkeypatch):
    sql("update users set role='teacher' where role='owner'")
    o = db.login("owner@example.com", "password1") or staff(email="owner@example.com")
    for weak in ("", "1234"):
        monkeypatch.setenv("OWNER_SETUP_CODE", weak)
        assert not db.claim_owner(o["id"], weak)


def test_owner_panel_and_student_blocked_from_it(owner):
    a = app(owner, "tdash")
    assert A["d_team"] in [t.label for t in a.tabs] and not a.exception
    assert A["d_team"] not in [t.label for t in app(staff(), "tdash").tabs]
    assert not app(student(), "tdash").tabs


def test_owner_invites_from_the_screen(owner):
    e = mail()
    a = app(owner, "tdash")
    a.text_input(key="inv_mail").set_value(e)
    a = button(a, label=A["inv_go"]).click().run()
    shown = a.code[0].value
    assert db.create_user("From screen", e, "password1", "teacher", invite=shown)


def test_suspended_teacher_is_out_at_once_and_can_return(owner):
    t = staff()
    a = app(t, "tdash")
    db.set_disabled(owner["id"], t["id"], True)
    a = a.run()
    assert signed_in(a) is None and not a.tabs
    a = log_in(t["email"], "password1")
    assert signed_in(a) is None and a.error[0].value == A["l_off"]
    db.set_disabled(owner["id"], t["id"], False)
    assert signed_in(log_in(t["email"], "password1"))["id"] == t["id"]


def test_owner_cannot_suspend_self(owner):
    with pytest.raises(PermissionError):
        db.set_disabled(owner["id"], owner["id"], True)


def test_role_change_applies_to_open_session():
    t = staff()
    a = app(t, "tdash")
    sql("update users set role='student', track='qa', grade=5 where id=:i", i=t["id"])
    a = a.run()
    assert not a.tabs and not a.exception


def test_owner_issued_code_resets_one_account(owner):
    s, other = student(), student()
    code = db.issue_reset_code(owner["id"], s["email"])
    assert not db.check_reset_code(other["email"], code)
    a = app(page="account")
    field(a, A["l_mail"], 1).set_value(s["email"])
    field(a, A["fp_code"]).set_value(code)
    field(a, A["fp_new"]).set_value("brandnew1")
    a = button(a, label=A["fp_btn"]).click().run()
    assert a.success and db.login(s["email"], "brandnew1")["id"] == s["id"]
    assert not db.check_reset_code(s["email"], code)


def test_income_is_for_the_owner(owner):
    assert A["d_income"] in [m.label for m in app(owner, "tdash").metric]
    assert A["d_income"] not in [m.label for m in app(staff(), "tdash").metric]


# ---------- students see only their own ----------
def test_students_do_not_see_each_others_data():
    a_, b_ = student(name="Aya Private"), student(name="Badr Hidden")
    db.save_progress(b_["id"], dict(db.EMPTY, xp=50, days=[]))
    for page in ("dash", "mine", "live", "book", "account"):
        a = app(a_, page)
        text = " ".join(str(getattr(x, "value", "")) for x in [*a.markdown, *a.text_input, *a.caption])
        assert b_["email"] not in text and "Hidden" not in text and not a.exception


# ---------- attempt limits ----------
def test_login_locks_after_five_wrong_then_reopens():
    u = student()
    for _ in range(5):
        a = log_in(u["email"], "wrong-pass")
        assert a.error[0].value == A["l_bad"]
    a = log_in(u["email"], "password1")
    assert signed_in(a) is None and a.error
    sql("update auth_attempts set at = at - interval '16 minutes' where key=:k", k=u["email"])
    assert signed_in(log_in(u["email"], "password1"))["id"] == u["id"]


def test_lock_is_per_account_and_success_clears_it():
    u, v = student(), student()
    for _ in range(4):
        assert db.login(u["email"], "nope") is None
    assert db.login(u["email"], "password1")
    for _ in range(5):
        assert db.login(u["email"], "nope") is None
    with pytest.raises(db.TooMany):
        db.login(u["email"].upper(), "password1")
    assert db.login(v["email"], "password1")


def test_login_limit_holds_under_parallel_guessing():
    u, out = student(), []

    def go():
        try:
            out.append(db.login(u["email"], "nope"))
        except db.TooMany:
            out.append("locked")
    ts = [threading.Thread(target=go) for _ in range(7)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert out.count(None) == 5 and out.count("locked") == 2


def test_reset_guesses_do_not_restart_with_a_new_code():
    u, tried = student(), 0
    with pytest.raises(db.TooMany):
        for _ in range(4):
            sql("update password_resets set expires = expires - interval '2 minutes' where email=:e", e=u["email"])
            db.new_reset_code(u["email"])
            for _ in range(5):
                assert not db.check_reset_code(u["email"], "bad")
                tried += 1
    assert tried == 10


def test_reset_code_requests_are_limited_the_same_for_unknown_emails():
    for e in (student()["email"], mail()):
        for _ in range(5):
            db.new_reset_code(e)
        with pytest.raises(db.TooMany):
            db.new_reset_code(e)


def test_reset_code_works_and_expires():
    u = student()
    code = db.new_reset_code(u["email"])
    sql("update password_resets set expires = now() at time zone 'utc' - interval '1 minute' where email=:e", e=u["email"])
    assert not db.check_reset_code(u["email"], code)
    code = db.new_reset_code(u["email"])
    assert db.check_reset_code(u["email"], code)


# ---------- field checks ----------
@pytest.mark.parametrize("bad", ["notanemail", "@", "a@b", "a b@example.com", "a@@example.com", "a@example..com", "a@example.com\n", "<x>@example.com"])
def test_bad_emails_are_refused(bad):
    assert not db.valid_email(bad)
    u = student()
    with pytest.raises(ValueError):
        db.create_user("X", bad, "password1", "student", "qa", 1)
    with pytest.raises(ValueError):
        db.set_parent_email(u["id"], bad)


@pytest.mark.parametrize("good", ["a@example.com", "first.last+tag@mail.example.com.qa", "A_B-1@example.co"])
def test_good_emails_are_accepted(good):
    assert db.valid_email(good)


def test_sign_up_form_refuses_a_bad_email():
    a = app(page="account")
    field(a, A["l_name"]).set_value("Sara")
    field(a, A["l_mail"], 2).set_value("notanemail")
    field(a, A["l_pass"], 1).set_value("password1")
    a = button(a, label=A["r_btn"]).click().run()
    assert signed_in(a) is None and a.error and not a.exception


def test_sign_up_form_survives_a_very_long_name():
    a = app(page="account")
    field(a, A["l_name"]).set_value("n" * 500)
    field(a, A["l_mail"], 2).set_value(mail())
    field(a, A["l_pass"], 1).set_value("password1")
    a = button(a, label=A["r_btn"]).click().run()
    assert signed_in(a) is None and a.error and not a.exception


def test_booking_form_survives_a_very_long_phone():
    a = app(page="book")
    field(a, A["f_name"]).set_value("Sara")
    field(a, A["f_phone"]).set_value("5" * 300)
    a = button(a, label=A["f_submit"]).click().run()
    assert a.error and not a.exception
    field(a, A["f_name"]).set_value("Sara")
    field(a, A["f_phone"]).set_value("+974 5551 2345")
    a = button(a, label=A["f_submit"]).click().run()
    assert a.success and not a.exception


def test_parent_email_can_still_be_cleared():
    u = student()
    db.set_parent_email(u["id"], "p@example.com")
    assert db.set_parent_email(u["id"], "")["parent_email"] is None
