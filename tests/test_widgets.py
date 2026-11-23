import re
import zlib
from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo

from bot import widgets
from bot.widgets import (
    WidgetPost,
    day_posts,
    lesson_moment,
    next_posts,
    next_widget,
    timetable_widget,
    use_widgets,
    week_posts,
)
from tests.test_edville import at, with_rooms
from tests.test_render import edit_lesson, schedule_9a

ALMATY = ZoneInfo("Asia/Almaty")


def schedule_with_rooms():
    return with_rooms().schedule("class", "9a")


def week_widget(schedule, day=0, now=None, follow_today=False) -> str:
    widget = timetable_widget(schedule, day, now or at(0, "10:43"), "caption", ("text",), follow_today)
    assert widget is not None
    return widget.html


def test_only_private_chats_get_widgets():
    assert use_widgets(True, 5)
    assert not use_widgets(True, -100)  # groups: Telegram shows widgets only in private chats
    assert not use_widgets(False, 5)


def test_timetable_widget_has_tabs_lessons_rooms_and_breaks():
    html = week_widget(schedule_with_rooms())
    assert "📚 Класс 9А" in html
    assert '<button id="b0" class="on" onclick="show(0)">Пн</button>' in html
    assert '<button id="b4" onclick="show(4)">Пт</button>' in html
    assert '<div id="d0" class="d on">' in html and '<div id="d1" class="d">' in html
    assert '<b class="x">История Казахстана</b><span class="r">А206</span>' in html
    assert '<div class="m x">Дамир Иманов</div>' in html
    assert "<span>🍽</span><span class=\"tm\">13:10</span><span class=\"x\">Обед · до 13:50</span>" in html
    assert "var OFF=300,START=0,F=0," in html  # Almaty is UTC+5


def test_lessons_are_listed_for_the_live_highlight():
    html = week_widget(schedule_9a())
    lessons = re.search(r"L=(\[.*?\]\]);", html)[1]
    assert lessons.startswith("[[0,510,550],[0,555,595],")  # Monday 08:30–09:10, 09:15–09:55
    first = '<div class="l" id="l0"><div class="n c'
    assert first in html and html.index(first) < html.index('id="l1"')


def test_a_subject_has_one_colour():
    html = week_widget(schedule_9a())
    colours = set(re.findall(r'<div class="n (c\d+)">\d+</div><div class="tm">[^<]*<i>[^<]*</i></div><div><div class="s"><b class="x">Алгебра<', html))
    assert len(colours) == 1
    assert f".{colours.pop()}{{background:#" in html


def test_widget_opens_on_the_requested_day():
    html = week_widget(schedule_9a(), day=2)
    assert '<button id="b2" class="on"' in html and "START=2,F=0" in html
    assert "START=0" in week_widget(schedule_9a(), day=6)  # Sunday isn't on the timetable: Monday
    assert "F=1" in week_widget(schedule_9a(), follow_today=True)


def test_widget_html_is_escaped():
    s = edit_lesson(schedule_9a(), 0, 1, subject="<script>alert(1)</script>", meta="A & B")
    html = week_widget(s)
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html and "A &amp; B" in html
    assert html.count("<script>") == 1  # only the widget's own


def test_every_timetable_fits_telegram_limits():
    t = with_rooms()
    for kind in ("class", "teacher"):
        for entity in t.entities(kind):
            html = week_widget(t.schedule(kind, entity.slug))
            data = html.encode()
            assert len(data) <= 32768 and len(zlib.compress(data, 9)) <= 4096, entity


def test_too_big_falls_back_to_text(monkeypatch):
    monkeypatch.setattr(widgets, "MAX_COMPRESSED", 100)
    s = schedule_9a()
    [post] = day_posts(s, s.day(0), at(0, "07:30"), widgets=True)
    assert isinstance(post, str) and "Класс 9А · Понедельник" in post


def test_day_posts():
    s = schedule_9a()
    [widget] = day_posts(s, s.day(0), at(0, "07:30"), widgets=True)
    assert isinstance(widget, WidgetPost)
    assert widget.caption == "📅 <b>Класс 9А · Понедельник</b> · 10 уроков, 08:30–16:55"
    assert '<button id="b0" class="on"' in widget.html
    assert widget.fallback[0].startswith("📚 <b>Класс 9А · Понедельник</b>")

    [widget] = day_posts(s, s.day(1), at(0, "07:30"), "Сегодня уроков нет 🎉", widgets=True)
    assert widget.caption.startswith("Сегодня уроков нет 🎉\n📅 <b>Класс 9А · Вторник</b>")

    [text] = day_posts(s, s.day(0), at(0, "07:30"))
    assert text.startswith("📚 <b>Класс 9А · Понедельник</b>")


def test_lesson_counts():
    assert [widgets._plural_lessons(n) for n in (1, 3, 5, 11, 21, 22)] == [
        "1 урок", "3 урока", "5 уроков", "11 уроков", "21 урок", "22 урока",
    ]


def test_week_posts():
    s = schedule_9a()
    [widget] = week_posts(s, at(2, "09:00"), "⚠️ Сайт не отвечает", widgets=True)
    assert widget.caption == "⚠️ Сайт не отвечает\n🗓 <b>Класс 9А · расписание на неделю</b>"
    assert "START=2,F=1" in widget.html
    assert widget.fallback[0] == "⚠️ Сайт не отвечает" and "расписание на неделю" in widget.fallback[1]

    texts = week_posts(s, at(2, "09:00"), "⚠️ Сайт не отвечает")
    assert texts[0] == "⚠️ Сайт не отвечает" and "расписание на неделю" in texts[1]


def test_next_lesson_widget():
    s = schedule_with_rooms()
    now = at(0, "10:43")
    [widget] = next_posts(s, *s.next_lesson(now), now, widgets=True)
    assert widget.caption == "⏭ Следующий урок: <b>История Казахстана</b>, 10:55, каб. А206"
    assert '<div class="s">История Казахстана</div><div class="m">10:55–11:35 · Дамир Иманов</div>' in widget.html
    assert "🚪 каб. А206" in widget.html
    assert '<div id="st" class="st">⏳ Через 12 мин</div>' in widget.html
    start = int(datetime(2026, 10, 12, 10, 55, tzinfo=ALMATY).timestamp() * 1000)
    end = int(datetime(2026, 10, 12, 11, 35, tzinfo=ALMATY).timestamp() * 1000)
    assert f"var OFF=300,S={start},E={end};" in widget.html
    assert "⏳ Через 12 мин" in widget.fallback[0]


def test_next_lesson_on_a_later_day():
    s = schedule_9a()
    now = at(4, "17:00")  # Friday after school
    day, lesson = s.next_lesson(now)
    assert lesson_moment(day, lesson, now) == (
        datetime(2026, 10, 19, 8, 30, tzinfo=ALMATY),
        datetime(2026, 10, 19, 9, 10, tzinfo=ALMATY),
    )
    assert "📅 В понедельник" in next_widget(s, day, lesson, now, "c", ("t",)).html

    mondays_only = replace(s, days=(s.day(0),))
    now = at(0, "17:00")
    day, lesson = mondays_only.next_lesson(now)
    assert lesson_moment(day, lesson, now)[0] == datetime(2026, 10, 19, 8, 30, tzinfo=ALMATY)  # next week
