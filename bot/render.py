"""Turning schedules (and differences between two schedules) into Telegram HTML."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from html import escape, unescape

from .edville import DAY_NAMES, Break, Day, Kind, Lesson, Schedule

MAX_MESSAGE = 4096
MAX_CHANGES_SHOWN = 20

_KEYCAPS = ["0️⃣", "1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]
_SHORT_DAYS = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")
_ON_DAY = ("В понедельник", "Во вторник", "В среду", "В четверг", "В пятницу", "В субботу", "В воскресенье")


def _num(n: int) -> str:
    return _KEYCAPS[n] if 0 <= n < len(_KEYCAPS) else f"{n}."


def label(kind: Kind, title: str) -> str:
    """HTML-escaped heading: "Класс 9А" for a class, just the name for a teacher."""
    return escape(title) if kind == "teacher" else f"Класс {escape(title)}"


def _heading(schedule: Schedule) -> str:
    return label(schedule.kind, schedule.title)


def render_day(schedule: Schedule, day: Day, note: str = "") -> str:
    lines = []
    if note:
        lines += [note, ""]
    lines += [f"📚 <b>{_heading(schedule)} · {day.name}</b>", ""]
    if not day.lessons:
        lines.append("Уроков нет 🎉")
    for item in day.items:
        if isinstance(item, Break):
            lines.append(f"<i>{escape(item.name)} · {item.time}</i>")
        else:
            lines += _lesson_lines(item)
    return "\n".join(lines).strip()


def room_label(room: str) -> str:
    """ "каб. А206", but a place that isn't a numbered room is just named ("Спортзал")."""
    if not room:
        return ""
    return f"каб. {escape(room)}" if any(ch.isdigit() for ch in room) else escape(room)


def _lesson_lines(lesson: Lesson) -> list[str]:
    lines = [f"{_num(lesson.num)} <b>{escape(lesson.subject)}</b>"]
    details = " · ".join(x for x in (lesson.time, escape(lesson.meta), room_label(lesson.room)) if x)
    if details:
        lines.append(f"      {details}")
    return lines


def _minutes(minutes: int) -> str:
    hours, minutes = divmod(minutes, 60)
    return " ".join(part for part in (f"{hours} ч" if hours else "", f"{minutes} мин" if minutes else "") if part)


def when_next(day: Day, lesson: Lesson, now: datetime) -> str:
    """When the lesson found by `Schedule.next_lesson` starts: "⏳ Через 12 мин" if
    it's today, otherwise "📅 Завтра" or "📅 В понедельник"."""
    if day.index == now.weekday() and lesson.start > now.time():
        seconds = (lesson.start.hour * 60 + lesson.start.minute) * 60
        seconds -= now.hour * 3600 + now.minute * 60 + now.second
        return f"⏳ Через {_minutes(-(-seconds // 60))}"
    if day.index == (now.weekday() + 1) % 7:
        return "📅 Завтра"
    return f"📅 {_ON_DAY[day.index]}"


def render_next(schedule: Schedule, day: Day, lesson: Lesson, now: datetime, note: str = "") -> str:
    """The lesson found by `Schedule.next_lesson`, with when it starts."""
    lines = [note, ""] if note else []
    lines += [f"⏭ <b>Следующий урок · {_heading(schedule)}</b>", ""]
    lines += _lesson_lines(lesson)
    lines += ["", when_next(day, lesson, now)]
    return "\n".join(lines)


def render_week(schedule: Schedule) -> list[str]:
    """The whole week, compact (no breaks), split into as few messages as possible."""
    blocks = [f"🗓 <b>{_heading(schedule)} · расписание на неделю</b>"]
    for day in schedule.days:
        lines = [f"<b>{day.name.upper()}</b>"]
        if not day.lessons:
            lines.append("Уроков нет")
        for lesson in day.lessons:
            start = lesson.time.split("–")[0]
            line = f"<code>{lesson.num:>2}</code> {start} <b>{escape(lesson.subject)}</b>"
            details = " · ".join(x for x in (escape(lesson.meta), room_label(lesson.room)) if x)
            if details:
                line += f" — {details}"
            lines.append(line)
        blocks.append("\n".join(lines))
    return pack(blocks)


def _length(text: str) -> int:
    """How long Telegram counts a message: after parsing the HTML, so tags don't
    count and "&lt;" is one character, in UTF-16 units (an emoji can be two)."""
    return len(unescape(re.sub(r"<[^>]*>", "", text)).encode("utf-16-le")) // 2


def pack(blocks: list[str], sep: str = "\n\n") -> list[str]:
    """Join blocks into messages that fit Telegram's length limit."""
    messages: list[str] = []
    for block in blocks:
        if messages and _length(messages[-1] + sep + block) <= MAX_MESSAGE:
            messages[-1] += sep + block
        else:
            messages.append(block[:MAX_MESSAGE])
    return messages


# --- changes -------------------------------------------------------------------


@dataclass(frozen=True)
class Change:
    day: int
    num: int
    old: tuple[Lesson, ...]
    new: tuple[Lesson, ...]


def _slots(day: Day | None) -> dict[int, tuple[Lesson, ...]]:
    slots: dict[int, list[Lesson]] = {}
    for lesson in day.lessons if day else []:
        slots.setdefault(lesson.num, []).append(lesson)
    return {num: tuple(lessons) for num, lessons in slots.items()}


def _key(lessons: tuple[Lesson, ...]) -> tuple:
    return tuple((l.subject, l.meta, l.time, l.room) for l in lessons)


def diff(old: Schedule, new: Schedule) -> list[Change]:
    """Lesson-by-lesson differences, keyed by (day, lesson number)."""
    changes = []
    for index in range(len(DAY_NAMES)):
        old_slots, new_slots = _slots(old.day(index)), _slots(new.day(index))
        for num in sorted(old_slots.keys() | new_slots.keys()):
            before, after = old_slots.get(num, ()), new_slots.get(num, ())
            if _key(before) != _key(after):
                changes.append(Change(index, num, before, after))
    return changes


def _describe(lessons: tuple[Lesson, ...]) -> str:
    parts = []
    for l in lessons:
        details = " · ".join(x for x in (escape(l.meta), room_label(l.room)) if x)
        parts.append(f"{escape(l.subject)} ({details})" if details else escape(l.subject))
    return " / ".join(parts)


def _render_change(c: Change, kind: Kind) -> str:
    where = f"<b>{_SHORT_DAYS[c.day]}, {c.num} урок</b>"
    if not c.old:
        return f"➕ {where}: {_describe(c.new)}"
    if not c.new:
        return f"➖ {where}: <s>{_describe(c.old)}</s> — урока нет"
    if len(c.old) == len(c.new) == 1:
        o, n = c.old[0], c.new[0]
        if (o.subject, o.meta, o.time) == (n.subject, n.meta, n.time):
            before, after = (room_label(l.room) or "кабинет не указан" for l in (o, n))
            return f"🚪 {where}, {escape(n.subject)}: {before} → {after}"
        if o.subject == n.subject and o.meta == n.meta:
            return f"🕒 {where}, {escape(n.subject)}: {o.time} → {n.time}"
        if o.subject == n.subject:
            # meta is the teacher on a class timetable and the class on a teacher's
            icon = "🏫" if kind == "teacher" else "👤"
            return f"{icon} {where}, {escape(n.subject)}: {escape(o.meta)} → {escape(n.meta)}"
    return f"🔄 {where}: {_describe(c.old)} → {_describe(c.new)}"


def render_changes(old: Schedule, new: Schedule) -> str:
    changes = diff(old, new)
    lines = [f"🔔 <b>Расписание изменилось · {_heading(new)}</b>", ""]
    if not changes:
        lines.append("Изменилось время перемен или другие детали.")
    lines += [_render_change(c, new.kind) for c in changes[:MAX_CHANGES_SHOWN]]
    if len(changes) > MAX_CHANGES_SHOWN:
        lines.append(f"…и ещё {len(changes) - MAX_CHANGES_SHOWN}")
    lines += ["", "Новое расписание 👇"]
    return "\n".join(lines)
