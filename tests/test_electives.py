import re
from dataclasses import replace

import pytest

from bot.edville import Break, Lesson, Schedule, Timetable
from bot.electives import COURSES, chosen, grade, offered, personalize
from bot.keyboards import Elective
from tests.test_edville import site_data, timetable

ELECTIVES = "Элективы (STEM / Art / Гуманитарное / Спорт)"


def ids(courses) -> list[str]:
    return [c.id for c in courses]


def at_time(s: Schedule, day: int, start: str) -> list[Lesson]:
    return [l for l in s.day(day).lessons if l.time.startswith(start)]


# --- the courses ---


def test_course_data():
    assert len(set(ids(COURSES))) == len(COURSES)
    for c in COURSES:
        assert len(Elective(course=c.id).pack().encode()) <= 64  # Telegram's limit for button data
        assert c.meetings and c.grades
        for m in c.meetings:
            assert m.day in range(4)  # Monday to Thursday, like the spreadsheets
            assert re.fullmatch(r"\d{2}:\d{2}–\d{2}:\d{2}", m.time)
            assert m.room and m.teacher
            assert not re.search(r"[A-Z]\d", m.room)  # rooms in Cyrillic, like the site


@pytest.mark.parametrize("title, expected", [("9А", 9), ("11С", 11), ("(5)", None), ("Кружки", None)])
def test_grade(title, expected):
    assert grade(title) == expected


def test_each_grade_gets_its_own_courses():
    junior = ids(offered("7А"))
    assert "j-football" in junior and "s-football" not in junior and not any(i.startswith("ap-") for i in junior)
    nine = ids(offered("9В"))
    assert "s-pre-ielts" in nine and "s-ielts-10" not in nine and not any(i.startswith("ap-") for i in nine)
    eleven = ids(offered("11С"))
    assert "s-ielts-11" in eleven and "s-pre-ielts" not in eleven and "ap-calculus" in eleven
    assert offered("3А") == [] and offered("(5)") == []


def test_days():
    by_id = {c.id: c for c in COURSES}
    assert by_id["j-vocal"].days == "Пн, Ср"
    assert by_id["ap-physics"].days == "Пн, Чт"  # Monday after school, Thursday at the electives' time
    assert by_id["ap-economics"].days == "Ср"  # twice on Wednesday


def test_choices_from_another_grade_are_ignored():
    assert chosen("10А", {"j-football", "s-football"}) == [c for c in COURSES if c.id == "s-football"]
    s = timetable().schedule("class", "10a")
    assert personalize(s, {"j-football"}) == s


# --- in the timetable ---


def test_elective_replaces_the_electives_lesson_on_its_day():
    s = timetable().schedule("class", "9a")
    mine = personalize(s, {"s-digital-lab"})  # Monday and Wednesday
    assert at_time(mine, 0, "11:40") == [Lesson(5, "11:40–12:20", "Digital Lab", "Арсен мырза", "А302")]
    assert at_time(mine, 2, "11:40")[0].room == "А302"
    assert [l.subject for l in at_time(mine, 1, "11:40")] == [ELECTIVES]  # not chosen for Tuesday: as on the site
    for index in (1, 3, 4):
        assert mine.day(index) == s.day(index)
    others = [l for l in mine.day(0).lessons if not l.time.startswith("11:40")]
    assert others == [l for l in s.day(0).lessons if not l.time.startswith("11:40")]
    assert mine.fingerprint() != s.fingerprint() and (mine.kind, mine.slug, mine.bells) == (s.kind, s.slug, s.bells)


def test_two_courses_at_the_same_time_are_both_shown():
    mine = personalize(timetable().schedule("class", "10a"), {"s-football", "ap-chemistry"})  # both Tuesday 11:40
    assert [(l.num, l.subject) for l in at_time(mine, 1, "11:40")] == [(5, "Футбол"), (5, "AP Chemistry")]


def test_ap_after_school_takes_the_place_of_study_time_and_clubs():
    s = timetable().schedule("class", "10a")
    mine = personalize(s, {"ap-physics"})
    monday = at_time(mine, 0, "16:15")
    assert [(l.num, l.subject, l.meta, l.room) for l in monday] == [(10, "AP Physics", "Mr Quinton", "А301")]
    assert [l.subject for l in at_time(s, 0, "16:15")] == ["Клубная деятельность"]

    economics = personalize(s, {"ap-economics"})
    assert [l.subject for l in at_time(economics, 2, "15:25")] == ["AP Economics"]  # was Study Time
    # 10А has Geography at 16:15 on Wednesdays: a real lesson is never hidden.
    assert [l.subject for l in at_time(economics, 2, "16:15")] == ["География", "AP Economics"]


def test_course_in_a_free_period_is_added_with_the_right_number():
    data = site_data()
    data["lessons"] = [
        l for l in data["lessons"] if not (l["day"] == 3 and l["slot"] == 11 and l["classes"] == ["10А"])
    ]
    s = Timetable(data).schedule("class", "10a")
    assert at_time(s, 3, "16:15") == []
    thursday = personalize(s, {"ap-cs"}).day(3)
    last = thursday.items[-1]
    assert last == Lesson(10, "16:15–16:55", "AP Computer Science A", "Mr Torekhan", "А302")
    assert thursday.items[-2] == Break("🍎 Полдник", "16:05–16:15")

    # A snapshot saved without bell times: the lesson after the class's last one.
    old = replace(s, bells=())
    assert personalize(old, {"ap-cs"}).day(3).items[-1].num == 10


def test_day_without_school_gets_no_electives():
    s = timetable().schedule("class", "9a")
    empty = replace(s, days=tuple(replace(d, items=()) if d.index == 0 else d for d in s.days))
    assert personalize(empty, {"s-digital-lab"}).day(0).items == ()


def test_teachers_and_students_without_electives_are_unchanged():
    tt = timetable()
    teacher = tt.schedule("teacher", "zhasulanbek-bakhtiyar")
    assert personalize(teacher, {"s-digital-lab"}) is teacher
    s = tt.schedule("class", "9a")
    assert personalize(s, set()) is s


def test_personalized_timetable_survives_a_snapshot():
    mine = personalize(timetable().schedule("class", "11c"), {"s-sat", "ap-cs"})
    assert Schedule.from_dict(mine.to_dict()) == mine
