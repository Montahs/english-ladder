"""Sends each parent a short weekly progress email. Run by GitHub Actions every Thursday
(.github/workflows/weekly-report.yml). Needs DATABASE_URL and SMTP_* as repository secrets."""
from datetime import datetime, timedelta

import db
import mailer
from content import LEVELS, RANK_XP, D

A = D["ar"]


def rank(xp):
    return A["ranks"][max(i for i, v in enumerate(RANK_XP) if xp >= v)]


def track(u):
    if not u["track"]:
        return ""
    if u["track"] == "gen":
        return f"{A['tracks3'][2]} · {LEVELS[(u['grade'] or 1) - 1]}"
    return f"{A['tracks3'][0 if u['track'] == 'qa' else 1]} · الصف {A['gnames'][(u['grade'] or 1) - 1]}"


def body(s):
    lines = ["السلام عليكم،", "", f"هذا تقرير الأسبوع عن تقدّم {s['name']} في موقع سُلّم الإنجليزية.", ""]
    if track(s):
        lines.append(f"المسار: {track(s)}")
    lines += [f"مجموع النقاط: {s['xp']} (المستوى: {rank(s['xp'])})", f"أيام النشاط هذا الأسبوع: {s['days']} من 7",
              f"الألعاب التي أنهاها حتى الآن: {s['games']}"]
    if s["answered"]:
        lines.append(f"الأسئلة التي أجابها هذا الأسبوع: {s['answered']}، منها {s['right']} صحيحة")
    if s["tests"]:
        lines += ["", "نتائج الاختبارات هذا الأسبوع:"] + [f"- {t['test_name']}: {t['score']} من {t['total']}" for t in s["tests"]]
    tip = "ممتاز! استمرّوا على هذا الإيقاع." if s["days"] >= 4 else "ننصح بربع ساعة يوميًا، فالاستمرار أهم من طول الجلسة."
    lines += ["", tip, "", "مع التحية،", "فريق سُلّم الإنجليزية"]
    return "\n".join(lines)


def main():
    if not mailer.enabled():
        print("SMTP not configured; nothing sent.")
        return
    sent = 0
    for s in db.weekly_summaries(datetime.utcnow() - timedelta(days=7)):
        try:
            mailer.send(s["parent_email"], f"تقرير الأسبوع · {s['name']} · سُلّم الإنجليزية", body(s))
            sent += 1
        except Exception as e:  # keep going for the other parents
            print("failed for one student:", type(e).__name__)
    print(f"sent {sent} report(s)")


if __name__ == "__main__":
    main()
