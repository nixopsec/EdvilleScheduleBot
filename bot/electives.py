"""Electives and AP courses, and putting the ones a student takes into their timetable.

The site's timetable has a single lesson for every elective: "Элективы (STEM / Art /
Гуманитарное / Спорт)", at 11:40 from Monday to Thursday, for classes 5 to 11. Which
elective that is for each student, and when the AP courses are, is only in two
spreadsheets the school sends around ("Элективы расписание.xlsx" and "AP
расписание.xlsx"). `COURSES` below is a copy of them. When they change, update it.

A student ticks the courses they take (/electives). `personalize` then puts each one
into their class's timetable at its time, in place of the general lesson there:
"Элективы", or "Study Time" or a club for the AP courses held later in the day. A day
with none of their courses stays as it is on the site. If the site has a real lesson
at that time (10А has Geography during Thursday's AP English, for example), both are
shown, the way a class split into groups is, so neither one is hidden.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass, replace

from .edville import Day, Lesson, Schedule

MON, TUE, WED, THU = range(4)
_SHORT_DAYS = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")

ELECTIVES_TIME = "11:40–12:20"

# Lessons on the site that a student's own course takes the place of.
PLACEHOLDERS = ("элективы", "study time", "клубная деятельность", "flex lessons")


@dataclass(frozen=True)
class Meeting:
    day: int  # 0 = Monday
    time: str  # "11:40–12:20"
    room: str
    teacher: str


@dataclass(frozen=True)
class Course:
    id: str  # short and ASCII: it goes into button data
    name: str
    icon: str
    grades: tuple[int, ...]
    meetings: tuple[Meeting, ...]

    @property
    def days(self) -> str:
        """ "Пн, Ср" """
        return ", ".join(_SHORT_DAYS[d] for d in sorted({m.day for m in self.meetings}))


def _course(id: str, icon: str, name: str, grades: tuple[int, ...], *meetings: tuple) -> Course:
    """`meetings` are (day, room, teacher) at the electives' time, or (day, room, teacher, time)."""
    return Course(id, name, icon, grades, tuple(Meeting(m[0], m[3] if len(m) > 3 else ELECTIVES_TIME, m[1], m[2]) for m in meetings))


JUNIOR = (5, 6, 7)  # the "5-7 классы" sheet
SENIOR = (8, 9, 10, 11)  # the "8-10 классы" sheet, which also has IELTS for 11th grade
AP = (10, 11)  # the AP sheet doesn't say; AP courses are for the last two years

# In the spreadsheets' order. Rooms are spelled like the site's, in Cyrillic ("А302").
COURSES: tuple[Course, ...] = (
    # Элективы, 5–7 классы
    _course("j-football", "⚽", "Футбол", JUNIOR, (MON, "Спортзал", "Рахат мырза")),
    _course("j-volleyball", "🏐", "Волейбол", JUNIOR, (WED, "Спортзал", "Эльдар мырза")),
    _course("j-vocal", "🎤", "Вокал", JUNIOR, (MON, "Б204", "Еркебулан мырза"), (WED, "Б204", "Еркебулан мырза")),
    _course("j-programming", "💻", "Programming", JUNIOR, (TUE, "А302", "Денис мырза"), (THU, "А302", "Денис мырза")),
    _course("j-aitylym", "🗣", "Айтылым", JUNIOR, (MON, "Б202", "Маржан ханым"), (WED, "Б202", "Маржан ханым")),
    _course("j-geox", "🌍", "GeoX", JUNIOR, (TUE, "Б203", "Яна ханым"), (THU, "Б203", "Яна ханым")),
    _course("j-reading", "📖", "Читательская грамотность", JUNIOR, (THU, "Б202", "Галия ханым")),
    # Элективы, 8–11 классы
    _course("s-football", "⚽", "Футбол", SENIOR, (TUE, "Спортзал", "Рахат мырза")),
    _course("s-volleyball", "🏐", "Волейбол", SENIOR, (THU, "Спортзал", "Эльдар мырза")),
    _course("s-vocal", "🎤", "Вокал", SENIOR, (TUE, "А207", "Еркебулан мырза"), (THU, "А207", "Еркебулан мырза")),
    _course("s-digital-lab", "💻", "Digital Lab", SENIOR, (MON, "А302", "Арсен мырза"), (WED, "А302", "Арсен мырза")),
    _course(
        "s-science", "🔬", "Science Research", SENIOR,
        (TUE, "А201", "Күнсұлу ханым"), (THU, "А201", "Күнсұлу ханым"),
    ),
    _course(
        "s-publication", "✍️", "From Idea to Publication", SENIOR,
        (MON, "А207", "Нурмахан мырза"), (WED, "А206", "Нурмахан мырза"),
    ),
    _course("s-tedx", "🎙", "TEDx", SENIOR, (TUE, "А306", "Бакытжан мырза"), (THU, "А206", "Бакытжан мырза")),
    _course("s-journalism", "📰", "Журналистика в школе", SENIOR, (WED, "А207", "Галия ханым")),
    _course("s-pre-ielts", "🇬🇧", "pre-IELTS", (9,), (MON, "А305", "Аяулым ханым"), (WED, "А305", "Аяулым ханым")),
    _course("s-ielts-10", "🇬🇧", "IELTS", (10,), (MON, "А304", "Фатима ханым"), (WED, "А304", "Фатима ханым")),
    _course("s-ielts-11", "🇬🇧", "IELTS", (11,), (MON, "А306", "Сапар мырза"), (WED, "А306", "Сапар мырза")),
    _course(
        "s-english", "🇬🇧", "General English", SENIOR,
        (MON, "А308", "Зарина ханым"), (WED, "А308", "Зарина ханым"),
    ),
    _course("s-sat", "📝", "SAT", SENIOR, (TUE, "А305", "Gregory мырза"), (THU, "А305", "Gregory мырза")),
    # AP
    _course("ap-calculus", "🎓", "AP Calculus", AP, (MON, "А208", "Miss Meirzhan"), (WED, "А208", "Miss Meirzhan")),
    _course(
        "ap-world-history", "🎓", "AP World History", AP,
        (MON, "А206", "Mr Gregory"), (WED, "А301", "Mr Gregory"),
    ),
    _course("ap-chemistry", "🎓", "AP Chemistry", AP, (TUE, "А301", "Mr Quinton")),
    _course(
        "ap-english", "🎓", "AP English Language", AP,
        (TUE, "А304", "Miss Fatima"), (THU, "А304", "Miss Fatima", "16:15–16:55"),
    ),
    _course("ap-statistics", "🎓", "AP Statistics", AP, (TUE, "А208", "Mr Aibyn"), (THU, "А208", "Mr Aibyn")),
    _course(
        "ap-physics", "🎓", "AP Physics", AP,
        (MON, "А301", "Mr Quinton", "16:15–16:55"), (THU, "А301", "Mr Quinton"),
    ),
    _course(
        "ap-economics", "🎓", "AP Economics", AP,
        (WED, "А205", "Mr Oral", "15:25–16:05"), (WED, "А205", "Mr Oral", "16:15–16:55"),
    ),
    _course(
        "ap-cs", "🎓", "AP Computer Science A", AP,
        (TUE, "А304", "Mr Torekhan", "16:15–16:55"), (THU, "А302", "Mr Torekhan", "16:15–16:55"),
    ),
)


def grade(class_title: str) -> int | None:
    """9 for "9А"; None for a name that doesn't start with a grade."""
    m = re.match(r"\s*(\d+)", class_title)
    return int(m[1]) if m else None


def offered(class_title: str) -> list[Course]:
    """The electives and AP courses a class's students can take."""
    g = grade(class_title)
    return [c for c in COURSES if g in c.grades]


def chosen(class_title: str, ids: Collection[str]) -> list[Course]:
    """The courses in `ids` that the class has, in the spreadsheets' order. Ids of
    another grade's courses (kept from before the student changed class) are left out."""
    return [c for c in offered(class_title) if c.id in ids]


# --- putting them into the timetable ---------------------------------------------


def _minutes(time: str) -> int | None:
    m = re.match(r"(\d{1,2}):(\d{2})", time)
    return int(m[1]) * 60 + int(m[2]) if m else None


def _placeholder(lesson: Lesson) -> bool:
    return lesson.subject.casefold().startswith(PLACEHOLDERS)


def personalize(schedule: Schedule, ids: Collection[str]) -> Schedule:
    """A class's timetable with the student's own courses in it (see the module's
    docstring). Teachers' timetables, and students who chose nothing, are unchanged."""
    if schedule.kind != "class" or not ids:
        return schedule
    courses = chosen(schedule.title, ids)
    if not courses:
        return schedule
    days = tuple(
        _day(schedule, day, [(c, m) for c in courses for m in c.meetings if m.day == day.index])
        for day in schedule.days
    )
    return replace(schedule, days=days)


def _day(schedule: Schedule, day: Day, meetings: list[tuple[Course, Meeting]]) -> Day:
    if not meetings or not day.lessons:  # no school that day: no electives either
        return day
    items = list(day.items)
    at: dict[int, list[tuple[Course, Meeting]]] = {}
    for course, meeting in meetings:
        start = _minutes(meeting.time)
        if start is not None:
            at.setdefault(start, []).append((course, meeting))

    for start, group in sorted(at.items()):
        here = [i for i, item in enumerate(items) if isinstance(item, Lesson) and _minutes(item.time) == start]
        kept: list[Lesson] = []
        if here:
            num, time, pos = items[here[0]].num, items[here[0]].time, here[0]
            kept = [items[i] for i in here if not _placeholder(items[i])]
            for i in reversed(here):
                del items[i]
        else:  # a free period, e.g. an AP course after the class's last lesson
            num, time = _period(schedule, items, start, group[0][1].time)
            pos = next(
                (i for i, item in enumerate(items) if (_minutes(item.time) or 0) > start),
                len(items),
            )
        items[pos:pos] = kept + [Lesson(num, time, c.name, m.teacher, m.room) for c, m in group]
    return Day(day.index, tuple(items))


def _period(schedule: Schedule, items: list, start: int, time: str) -> tuple[int, str]:
    """The number and time of the class's lesson that starts at `start` minutes."""
    for num, bell in enumerate(schedule.bells, 1):
        if _minutes(bell) == start:
            return num, bell
    # Not a bell the timetable knows (an old snapshot has none): the lesson after the previous one.
    before = [l.num for l in items if isinstance(l, Lesson) and (_minutes(l.time) or 0) < start]
    return (max(before) + 1 if before else 1), time
