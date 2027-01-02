"""The site's own question bank: general English, graded by level. The text files in bank/ hold it.

It is NOT taken from, or checked against, the Qatari or Palestinian textbooks, and the site must not say that it is.
bank/*.txt: "= grade term CEFR theme" starts a set; then "skill+difficulty rule|question|answer|wrong|wrong|wrong",
"w|word=meaning;..." and "o|sentence to order/another correct order;...". bank/rules.txt explains each rule in both languages.
"""
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).parent / "bank"
SKILLS = {"g": "grammar", "v": "vocabulary", "f": "conversation", "r": "reading"}
LEVEL_GRADE = {1: 4, 2: 6, 3: 8, 4: 11, 5: 13}      # conversation students (A1..C1) use the set written for that CEFR level
PARTS = ("grammar", "words", "order")               # the three games made from every set


@lru_cache
def _sets():
    out, cur = {}, None
    for f in sorted([*HERE.glob("grades_*.txt"), *HERE.glob("level_*.txt")]):
        for line in f.read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            if line.startswith("="):
                _, grade, term, cefr, theme = line.split(" ", 4)
                cur = out[int(grade), int(term)] = dict(cefr=cefr, theme=theme, mcq=[], order=[], words=[])
                continue
            kind, *rest = line.split("|")
            if kind == "w":
                cur["words"] = [tuple(x.split("=")) for x in rest[0].split(";")]
            elif kind == "o":
                for x in rest[0].split(";"):
                    first, *alt = x.split("/")
                    cur["order"].append(dict(s=first, alt=alt) if alt else first)
            else:
                code, _, rule = kind.partition(" ")
                q = dict(q=rest[0], a=rest[1], w=rest[2:], skill=SKILLS[code[0]], level=int(code[1]))
                cur["mcq"].append(dict(q, rule=rule) if rule else q)
    return out


def grade_of(track, grade):
    return LEVEL_GRADE.get(grade, 4) if track == "gen" else grade


def get(track, grade, term=1):
    """The set for a class: {cefr, theme, mcq, order, words}."""
    return _sets()[grade_of(track, grade), term]


@lru_cache
def _rules():
    out = {}
    for line in (HERE / "rules.txt").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            keys, ar, en = line.split("|")
            for k in keys.split(","):
                out[k] = dict(ar=ar, en=en)
    return out


def explain(q, lang):
    """Why the answer is right: the teacher's own note, or the grammar rule. "" if there is none."""
    return q.get("why") or _rules().get(q.get("rule"), {}).get(lang, "")


@lru_cache
def placement():
    """[(CEFR number 1-5, question)], easiest first."""
    out, lv = [], 0
    for line in (HERE / "placement.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith("="):
            lv += 1
        elif line and not line.startswith("#"):
            q, a, *w = line.split("|")
            out.append((lv, dict(q=q, a=a, w=w)))
    return out


def placed(right):
    """The level to study, from {level: right answers out of four}: climb while at least three are right."""
    lv = 1
    while lv < 5 and right.get(lv, 0) >= 3:
        lv += 1
    return lv


def starter_games():
    """Every ready-made game: [{curriculum, grade, term, title, gtype, unit, src, questions}]."""
    rows = []
    for track, grades in (("qa", range(1, 13)), ("ps", range(1, 13)), ("gen", range(1, 6))):
        for g in grades:
            for term in (1, 2):
                s = get(track, g, term)
                parts = ([q for q in s["mcq"] if q["skill"] == "grammar"], [q for q in s["mcq"] if q["skill"] != "grammar"], s["order"])
                for part, qs in zip(PARTS, parts):
                    rows.append(dict(curriculum=track, grade=g, term=1 if track == "gen" else term, unit=s["theme"],
                                     title={"grammar": "تحدي القواعد", "words": "كلمات ومواقف", "order": "رتّب الجملة"}[part],
                                     gtype="order" if part == "order" else "mcq", src=f"bank:{track}:{g}:{term}:{part}", questions=qs))
    return rows
