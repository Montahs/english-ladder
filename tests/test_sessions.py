"""Staying signed in after a refresh, and signing devices out."""
import streamlit as st
from conftest import A, app, button, db, field, log_in, signed_in, sql, staff, student


class Ctx:
    def __init__(self, token):
        self.cookies = {"el_session": token} if token else {}


def refreshed(monkeypatch, token):
    """A new tab or a refresh: empty memory, only the cookie is left."""
    monkeypatch.setattr(st, "context", Ctx(token))
    return app()


def test_refresh_keeps_the_student_signed_in(monkeypatch):
    u = student()
    db.save_progress(u["id"], dict(db.EMPTY, xp=40, days=[]))
    token = log_in(u["email"], "password1").session_state["token"]
    a = refreshed(monkeypatch, token)
    assert signed_in(a)["id"] == u["id"] and a.session_state["prog"]["xp"] == 40 and not a.exception


def test_wrong_old_or_missing_tokens_open_nothing(monkeypatch):
    u = student()
    token = db.new_session(u["id"])
    for bad in (None, "", "x", token[:-1], "'; drop table users; --", "x" * 5000):
        assert signed_in(refreshed(monkeypatch, bad)) is None
    sql("update sessions set expires = now() - interval '1 day' where user_id=:u", u=u["id"])
    assert signed_in(refreshed(monkeypatch, token)) is None


def test_token_is_not_stored_readable():
    u = student()
    token = db.new_session(u["id"])
    assert token not in str(sql("select * from sessions where user_id=:u", u=u["id"]))


def test_logout_ends_it_for_good(monkeypatch):
    u = student()
    a = log_in(u["email"], "password1")
    token = a.session_state["token"]
    a = button(a, label=A["logout"]).click().run()
    assert signed_in(a) is None and signed_in(a.run()) is None
    assert signed_in(refreshed(monkeypatch, token)) is None


def test_suspended_teacher_cannot_return_with_the_cookie(monkeypatch, owner):
    t = staff()
    token = db.new_session(t["id"])
    db.set_disabled(owner["id"], t["id"], True)
    assert signed_in(refreshed(monkeypatch, token)) is None


def test_changing_the_password_signs_other_devices_out(monkeypatch):
    u = student()
    phone, laptop = (log_in(u["email"], "password1") for _ in range(2))
    laptop.session_state["nav_student"] = "account"
    laptop.run()
    field(laptop, A["se_old"]).set_value("password1")
    field(laptop, A["fp_new"]).set_value("newpassword2")
    button(laptop, label=A["fp_btn"]).click().run()
    assert signed_in(laptop)["id"] == u["id"] and not laptop.exception
    assert signed_in(phone.run()) is None
    assert db.login(u["email"], "newpassword2") and not db.login(u["email"], "password1")


def test_password_change_needs_the_current_one():
    u = student()
    assert not db.change_password(u["id"], "wrong-one", "newpassword2") and db.login(u["email"], "password1")


def test_log_out_everywhere(monkeypatch):
    u = student()
    other = db.new_session(u["id"])
    a = log_in(u["email"], "password1")
    a.session_state["nav_student"] = "account"
    button(a.run(), key="logout_all").click().run()
    assert signed_in(a) is None and signed_in(refreshed(monkeypatch, other)) is None


def test_next_user_of_the_tab_sees_nothing_of_the_last():
    u = student()
    a = log_in(u["email"], "password1")
    a.session_state["pay"] = dict(url="https://pay.example/x", amount=2)
    button(a.run(), label=A["logout"]).click().run()
    b = log_in(student()["email"], "password1", a=button(a, label=A["acc_login"]).click().run())
    assert "pay" not in b.session_state and signed_in(b)["id"] != u["id"]


def test_shared_device_option_is_short():
    u = student()
    db.new_session(u["id"], hours=12)
    assert sql("select count(*) from sessions where user_id=:u and expires < now() at time zone 'utc' + interval '13 hours'", u=u["id"]) == [(1,)]
