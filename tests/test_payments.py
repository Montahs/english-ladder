"""Buying with an imitation SkipCash: nothing here contacts the real gateway or its test site."""
import threading
import uuid
from datetime import datetime, timedelta

import payments
import pytest
import requests
from conftest import A, app, button, cur, db, sql, staff, student


class Gateway:
    """Answers the two calls the site makes, in the shape of SkipCash's own Python package."""
    def __init__(self):
        self.pay, self.down, self.create_down, self.created = {}, False, False, 0

    def post(self, url, json=None, **kw):
        if self.create_down:
            raise requests.ConnectionError()
        self.created += 1
        pid = str(uuid.uuid4())
        self.pay[pid] = dict(id=pid, statusId=0, payUrl=f"https://pay.example/{pid}", amount=json["Amount"], currency="QAR",
                             transactionId=json["TransactionId"])
        return self._answer(self.pay[pid])

    def get(self, url, **kw):
        if self.down:
            raise requests.Timeout()
        return self._answer(self.pay.get(url.rsplit("/", 1)[1]))

    @staticmethod
    def _answer(obj):
        r = requests.Response()
        r.status_code = 200
        r._content = __import__("json").dumps({"resultObj": obj}).encode()
        return r

    def last(self):
        return list(self.pay)[-1]


@pytest.fixture
def gw(monkeypatch):
    for k in ("SKIPCASH_CLIENT_ID", "SKIPCASH_KEY_ID", "SKIPCASH_KEY_SECRET"):
        monkeypatch.setenv(k, "fake")
    monkeypatch.delenv("SKIPCASH_SANDBOX", raising=False)
    g = Gateway()
    monkeypatch.setattr(requests, "post", g.post)
    monkeypatch.setattr(requests, "get", g.get)
    return g


def a_game(price=2):
    i = db.save_game(None, curriculum="qa", grade=5, term=1, title="g", gtype="mcq", questions=[{"q": "a", "a": "b", "w": ["c"]}], url=None,
                     price=price, active=True, unit=None)
    return i, {"gid": i, "title": "g"}


def buy(u, gw, kind="game", item=None, amount=2):
    res, url = payments.start(u, kind, item or a_game()[1], amount)
    assert res == "pay" and url
    return gw.last(), db.my_orders(u["id"])[0]


def status(u):
    return db.my_orders(u["id"])[0]["status"]


def come_back(u, pid):
    a = app(u, "dash") if u else app()
    a.query_params["id"] = pid
    return a.run()


# ---------- nothing opens without confirmed money ----------
def test_no_keys_means_nothing_is_sold(monkeypatch):
    u = student()
    assert payments.mode() == "off" and payments.start(u, "plan", {"days": 30}, 25) == ("off", None)
    a = app(u, "mine", cur=cur(3))
    assert button(a, key="plan_buy").disabled and all(b.disabled for b in a.button if str(b.key).startswith("gm"))
    assert not db.plan_until(u["id"]) and not db.my_orders(u["id"]) and not a.exception


@pytest.mark.parametrize("code,expect", [(0, "pending"), (1, "pending"), (3, "canceled"), (4, "failed"), (5, "failed"), (7, "pending"), (99, "unknown"), (None, "unknown")])
def test_only_paid_opens_the_game(gw, code, expect):
    u = student()
    pid, o = buy(u, gw)
    gw.pay[pid]["statusId"] = code
    assert payments.check(o) == expect
    assert not db.unlocked_games(u["id"]) and not come_back(u, pid).exception


def test_gateway_down_says_unknown_then_delivers_later(gw):
    u = student()
    pid, o = buy(u, gw)
    gw.pay[pid]["statusId"], gw.down = 2, True
    a = come_back(u, pid)
    assert A["pay_wait"] in [x.value for x in a.info] and not db.unlocked_games(u["id"])
    gw.down = False
    sql("update orders set checked_at = checked_at - interval '5 minutes' where txn=:t", t=o["txn"])
    app(u, "dash")                                                     # just opens the site again
    assert db.unlocked_games(u["id"]) == {o["item"]["gid"]} and status(u) == "paid"


@pytest.mark.parametrize("change", [dict(amount="1.00"), dict(amount=None), dict(amount="abc"), dict(currency="USD"), dict(currency=None)])
def test_wrong_amount_or_currency_goes_to_review(gw, change, owner):
    u = student()
    pid, o = buy(u, gw)
    gw.pay[pid].update(statusId=2, **change)
    assert payments.check(o) == "review" and not db.unlocked_games(u["id"])
    assert o["txn"] in [x["txn"] for x in db.owner_orders(owner["id"])]


def test_payment_of_another_order_opens_nothing(gw):
    rich, thief = student(), student()
    pid, _ = buy(rich, gw)
    _, cheap = buy(thief, gw)
    gw.pay[pid]["statusId"] = 2
    a = app(thief, "dash")
    a.query_params["id"], a.query_params["transId"] = pid, cheap["txn"]
    a.run()
    assert not db.unlocked_games(thief["id"]) and db.unlocked_games(rich["id"])
    assert db.settle_order(cheap["txn"], payments.get_payment(pid)) is None


def test_invented_payment_ids_are_never_sent_to_the_gateway(gw, monkeypatch):
    monkeypatch.setattr(payments, "get_payment", lambda i: pytest.fail("asked"))
    for bad in ("x", "../refund", str(uuid.uuid4())):
        assert not come_back(None, bad).exception


def test_return_link_does_not_log_anyone_in(gw):
    u = student()
    pid, _ = buy(u, gw)
    gw.pay[pid]["statusId"] = 2
    a = come_back(None, pid)
    assert a.session_state["user"] is None and db.unlocked_games(u["id"])


# ---------- delivered once, and never half ----------
def test_ten_simultaneous_confirmations_deliver_once(gw):
    u = student()
    pid, o = buy(u, gw, "plan", {"days": 30}, 25)
    gw.pay[pid]["statusId"] = 2
    out = []
    ts = [threading.Thread(target=lambda: out.append(payments.check(o))) for _ in range(6)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert out == ["paid"] * 6
    assert db.plan_until(u["id"]) < datetime.utcnow() + timedelta(days=31)


@pytest.mark.parametrize("kind,item,amount", [("test", {"c": "qa", "g": 5, "name": "T"}, 9), ("plan", {"days": 30}, 25)])
def test_a_crash_while_delivering_leaves_it_retryable(gw, monkeypatch, kind, item, amount):
    u = student()
    pid, o = buy(u, gw, kind, item, amount)
    gw.pay[pid]["statusId"] = 2
    real = db._deliver
    monkeypatch.setattr(db, "_deliver", lambda c, o: (real(c, o), 1 / 0))
    with pytest.raises(ZeroDivisionError):
        payments.check(o)
    assert status(u) == "pending" and not db.plan_until(u["id"]) and not db.open_tests(u["id"], "qa", 5)
    monkeypatch.setattr(db, "_deliver", real)
    assert payments.check(o) == "paid"
    assert db.plan_until(u["id"]) if kind == "plan" else len(db.open_tests(u["id"], "qa", 5)) == 1


def test_second_press_reuses_the_same_payment_page(gw):
    u, (_, item) = student(), a_game()
    assert payments.start(u, "game", item, 2) == payments.start(u, "game", item, 2)
    assert gw.created == 1 and len(db.my_orders(u["id"])) == 1


def test_no_second_payment_while_the_first_is_unknown(gw):
    u, (_, item) = student(), a_game()
    payments.start(u, "game", item, 2)
    gw.down = True
    assert payments.start(u, "game", item, 2) == ("wait", None) and gw.created == 1
    gw.down = False
    gw.pay[gw.last()]["statusId"] = 2
    assert payments.start(u, "game", item, 2) == ("done", None) and gw.created == 1


def test_can_try_again_after_cancelling_or_a_broken_page(gw):
    u, (gid, item) = student(), a_game()
    gw.create_down = True
    assert payments.start(u, "game", item, 2) == ("error", None) and status(u) == "failed"
    gw.create_down = False
    payments.start(u, "game", item, 2)
    gw.pay[gw.last()]["statusId"] = 3
    assert payments.start(u, "game", item, 2)[0] == "pay" and gw.created == 2
    gw.pay[gw.last()]["statusId"] = 2
    assert payments.check(db.my_orders(u["id"])[0]) == "paid" and db.unlocked_games(u["id"]) == {gid}


def test_game_paid_twice_is_flagged_for_refund(gw, owner):
    u, (gid, item) = student(), a_game()
    p1, o1 = buy(u, gw, "game", item)
    gw.pay[p1]["statusId"] = 3
    payments.check(o1)
    p2, o2 = buy(u, gw, "game", item)
    gw.pay[p1]["statusId"] = gw.pay[p2]["statusId"] = 2
    assert payments.check(o2) == "paid" and payments.check(dict(o1, status="canceled")) == "review"
    assert sql("select note from orders where txn=:t", t=o1["txn"]) == [("duplicate",)]
    assert not db.resolve_order(owner["id"], o1["txn"], "deliver") and db.resolve_order(owner["id"], o1["txn"], "refund")


def test_deleting_a_game_keeps_it_for_a_waiting_buyer(gw):
    u, (gid, item) = student(), a_game()
    pid, o = buy(u, gw, "game", item)
    assert db.delete_game(gid) is False
    gw.pay[pid]["statusId"] = 2
    assert payments.check(o) == "paid" and db.unlocked_games(u["id"]) == {gid}


# ---------- trial and real money stay apart ----------
def test_trial_purchases_stop_opening_when_real_payments_start(gw, monkeypatch):
    u, (gid, item) = student(), a_game()
    monkeypatch.setenv("SKIPCASH_SANDBOX", "true")
    for kind, it, amount in (("game", item, 2), ("plan", {"days": 30}, 25), ("test", {"c": "qa", "g": 5, "name": "T"}, 9)):
        pid, o = buy(u, gw, kind, it, amount)
        gw.pay[pid]["statusId"] = 2
        assert payments.check(o) == "paid"
    assert db.unlocked_games(u["id"]) and db.plan_until(u["id"]) and db.open_tests(u["id"], "qa", 5)
    before = db.sales_stats()["income"]
    monkeypatch.delenv("SKIPCASH_SANDBOX")
    assert not (db.unlocked_games(u["id"]) or db.plan_until(u["id"]) or db.open_tests(u["id"], "qa", 5))
    pid, o = buy(u, gw, "game", item)
    gw.pay[pid]["statusId"] = 2
    assert payments.check(o) == "paid" and db.unlocked_games(u["id"]) == {gid}
    assert db.sales_stats()["income"] == before + 2


def test_purchases_recorded_before_this_version_keep_working(gw):
    u, (gid, _) = student(), a_game()
    sql("insert into game_unlocks (user_id, game_id, amount, created_at) values (:u, :g, 2, now())", u=u["id"], g=gid)
    sql("insert into test_purchases (user_id, curriculum, grade, test_name, amount, created_at) values (:u, 'qa', 5, 'old', 9, now())", u=u["id"])
    sql("insert into subscriptions (user_id, until, amount_total) values (:u, now() + interval '9 days', 25)", u=u["id"])
    assert payments.mode() == "live"
    assert db.unlocked_games(u["id"]) == {gid} and db.plan_until(u["id"]) and "old" in db.open_tests(u["id"], "qa", 5)


def test_renewing_a_real_plan_adds_days(gw):
    u = student()
    for _ in range(2):
        pid, o = buy(u, gw, "plan", {"days": 30}, 25)
        gw.pay[pid]["statusId"] = 2
        payments.check(o)
    assert timedelta(days=59) < db.plan_until(u["id"]) - datetime.utcnow() <= timedelta(days=60)


def test_demo_mode_is_marked_and_never_income(monkeypatch):
    monkeypatch.setenv("PAYMENTS_DEMO", "true")
    u, before = student(), db.sales_stats()["income"]
    a = button(app(u, "mine", cur=cur(3)), key="plan_buy").click().run()
    assert not a.exception and db.plan_until(u["id"]) and db.sales_stats()["income"] == before
    assert sql("select mode, status from orders where user_id=:u", u=u["id"]) == [("demo", "paid")]


# ---------- the owner's screen ----------
def test_only_the_owner_settles_orders(gw, owner):
    u = student()
    pid, o = buy(u, gw)
    gw.pay[pid].update(statusId=2, amount="1.00")
    payments.check(o)
    for other in (u, staff()):
        for act in (lambda: db.owner_orders(other["id"]), lambda: db.resolve_order(other["id"], o["txn"], "deliver")):
            with pytest.raises(PermissionError):
                act()
    a = app(owner, "tdash")
    a = button(a, key=f"so_g{o['id']}_yes").click().run()
    assert not a.exception and db.unlocked_games(u["id"]) and status(u) == "paid"
    assert not db.resolve_order(owner["id"], o["txn"], "deliver")


def test_student_sees_only_own_purchases(gw):
    a_, b_ = student(), student()
    buy(a_, gw, "test", {"c": "qa", "g": 5, "name": "Aya secret test"}, 9)
    seen = lambda u: " ".join(m.value for m in app(u, "account").markdown)
    assert "Aya secret test" in seen(a_) and "Aya secret test" not in seen(b_)

