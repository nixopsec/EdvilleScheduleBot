"""Bot API 10.4 HTML widgets: the timetable drawn inside the message itself.

A widget is a small HTML document that Telegram runs in a sandbox inside the
message bubble (https://core.telegram.org/bots/widgets). The bot sends two kinds:

* the timetable: day tabs, colour-coded lessons with rooms, the breaks, and a live
  line on top with the lesson that is on now (and how long it has left) or the next one;
* the next lesson: a card with a countdown that becomes a progress bar while the
  lesson is on.

Telegram's rules shape what is here. In production, widgets work only in the private
chat with the bot, so groups keep getting text. A widget can't scroll and is at most
600 px high, so lessons take one compact row each. The HTML must stay under 4096 bytes
after zlib compression, so the page is generated tight and checked before it's sent.
Every widget carries its text version, which is sent instead whenever the widget can't be.
"""

from __future__ import annotations

import json
import logging
import zlib
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from html import escape

from .edville import Break, Day, Lesson, Schedule
from .render import label, render_day, render_next, render_week, room_label, when_next

log = logging.getLogger(__name__)

MAX_HTML = 32768  # bytes of UTF-8
MAX_COMPRESSED = 4096  # bytes after zlib at level 9

_SHORT_DAYS = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")

# A subject keeps its colour everywhere (picked from its name), so "Алгебра" is the
# same colour on every day. Each colour is dark enough for a white lesson number on it.
_PALETTE = (
    "#e5484d", "#f76b15", "#30a46c", "#12a594", "#0891b2", "#0090ff",
    "#3e63dd", "#6e56cf", "#8e4ec6", "#d6409f", "#a18072", "#65a30d",
)


@dataclass(frozen=True)
class WidgetPost:
    """A widget message, and the text messages that say the same thing."""

    html: str
    caption: str
    fallback: tuple[str, ...]


Post = str | WidgetPost


def use_widgets(enabled: bool, chat_id: int) -> bool:
    """Whether a chat gets widgets. Telegram shows them only in private chats (positive ids)."""
    return enabled and chat_id > 0


def fits(html: str) -> bool:
    data = html.encode()
    return len(data) <= MAX_HTML and len(zlib.compress(data, 9)) <= MAX_COMPRESSED


def _post(html: str, caption: str, fallback: tuple[str, ...], what: str) -> WidgetPost | None:
    if fits(html):
        return WidgetPost(html, caption, fallback)
    log.warning("%s is too big for a widget (%d bytes), sending text", what, len(html.encode()))
    return None


def _color(subject: str) -> int:
    return zlib.crc32(subject.casefold().encode()) % len(_PALETTE)


def _minutes(t: time) -> int:
    return t.hour * 60 + t.minute


def _plural_lessons(n: int) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} урок"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return f"{n} урока"
    return f"{n} уроков"


def _offset(now: datetime) -> int:
    """The school's UTC offset in minutes. Widgets know only the device's clock."""
    offset = now.utcoffset()
    return int(offset.total_seconds() // 60) if offset else 0


# Shared by both widgets: the coloured lesson number, the room chip, the status box
# and its progress bar. Colours come from the chat's theme, so it suits light and dark.
_BASE_CSS = (
    "body{margin:0;font:14px/1.3 system-ui,sans-serif;color:var(--tg-theme-text-color)}"
    ".n{color:#fff;font-weight:700;text-align:center}"
    ".r{flex:none;max-width:45%;padding:0 6px;border-radius:6px;font-size:11px;font-weight:600;line-height:17px;"
    "background:var(--tg-theme-secondary-bg-color);color:var(--tg-theme-accent-text-color)}"
    ".r,.x{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}"
    ".h{font-weight:700;margin:0 4px 8px}"
    ".st{padding:6px 10px;border-radius:10px;background:var(--tg-theme-secondary-bg-color);"
    "font-variant-numeric:tabular-nums}"
    ".p{height:4px;margin-top:5px;border-radius:2px;background:var(--tg-theme-bg-color);overflow:hidden}"
    ".p i{display:block;height:100%;background:var(--tg-theme-button-color)}"
)

# Shared JS: q() finds an element, cl() sets or clears a class, dur() says "1 ч 5 мин",
# bar() draws the progress bar.
_BASE_JS = (
    "function q(s){return document.querySelector(s)}"
    "function cl(e,c,on){if(e)on?e.classList.add(c):e.classList.remove(c)}"
    "function dur(m){m=Math.max(1,Math.ceil(m));var h=Math.floor(m/60);m%=60;"
    "return(h?h+' ч':'')+(h&&m?' ':'')+(m?m+' мин':'')}"
    "function bar(f){return'<div class=\"p\"><i style=\"width:'+Math.round(f*100)+'%\"></i></div>'}"
)

# Line heights are in px so the height is known in advance: the busiest day (10 lessons
# and 4 breaks) with the status box is about 555 px, under the 600 px Telegram allows.
_TIMETABLE_CSS = _BASE_CSS + (
    "body{padding:8px 6px 6px}"
    ".h{font-size:15px;line-height:19px;margin-bottom:6px}"
    ".t{display:flex;gap:4px;margin-bottom:6px}"
    ".t button{flex:1;min-width:0;border:0;border-radius:9px;padding:5px 0;font:600 13px/16px system-ui,sans-serif;"
    "background:var(--tg-theme-secondary-bg-color);color:var(--tg-theme-text-color)}"
    ".t .on{background:var(--tg-theme-button-color);color:var(--tg-theme-button-text-color)}"
    ".t .td::after{content:' •'}"
    ".st{display:none;margin-bottom:4px;padding:5px 10px;font-size:13px;line-height:17px}"
    ".d{display:none}.st.on,.d.on{display:block}"
    ".l,.b{display:grid;grid-template-columns:22px 38px minmax(0,1fr);gap:8px;align-items:center;"
    "padding:3px 4px;border-radius:10px;line-height:17px}"
    ".b{padding:1px 4px;font-size:11px;line-height:13px;color:var(--tg-theme-hint-color)}"
    ".b span:first-child{text-align:center}"
    ".n{height:22px;border-radius:11px;font-size:12px;line-height:22px}"
    ".tm{font-size:12px;line-height:14px;font-variant-numeric:tabular-nums}"
    ".tm i{display:block;font-style:normal;color:var(--tg-theme-hint-color)}"
    ".s{display:flex;gap:6px;align-items:center}.s b{flex:1;min-width:0}"
    ".m{font-size:12px;line-height:15px;color:var(--tg-theme-hint-color)}"
    ".now{background:var(--tg-theme-secondary-bg-color)}.now .r{background:var(--tg-theme-bg-color)}"
    ".done b,.done .tm{color:var(--tg-theme-hint-color)}.done .n{background:var(--tg-theme-hint-color)}"
    ".e{padding:24px 0;text-align:center;color:var(--tg-theme-hint-color)}"
)

# L holds the timed lessons as [day, start, end] in minutes; lesson k is the row #lk.
# Every 15 s: dim the lessons that are over, highlight the one that's on, mark today's
# tab, and say in #st what's on now or next. On another day's tab that line starts with
# "Сегодня:", and tapping it goes back to today. F=1 opens on today, if it has lessons.
_TIMETABLE_JS = _BASE_JS + (
    "var D=-1,T=-1;"
    "function show(d){D=d;for(var i=0;i<7;i++){cl(q('#d'+i),'on',i==d);cl(q('#b'+i),'on',i==d)}tick()}"
    "function hm(m){return Math.floor(m/60)+':'+('0'+m%60).slice(-2)}"
    "function now(){var t=new Date(Date.now()+OFF*6e4);"
    "return[(t.getUTCDay()+6)%7,t.getUTCHours()*60+t.getUTCMinutes()+t.getUTCSeconds()/60]}"
    "function s(k){return'<b>'+q('#l'+k+' b').innerHTML+'</b>'}"
    "function tick(){var t=now(),w=t[0],m=t[1],c=-1,n=-1,a=0,i,l,h='';"
    "for(i=0;i<L.length;i++){l=L[i];var on=l[0]==w;"
    "if(on){a=1;if(l[1]<=m&&m<l[2])c=i;else if(l[1]>m&&(n<0||l[1]<L[n][1]))n=i}"
    "cl(q('#l'+i),'done',on&&l[2]<=m);cl(q('#l'+i),'now',on&&l[1]<=m&&m<l[2])}"
    "for(i=0;i<7;i++)cl(q('#b'+i),'td',i==w);"
    "if(c>=0){l=L[c];h='▶️ Сейчас '+s(c)+' · ещё '+dur(l[2]-m)+bar((m-l[1])/(l[2]-l[1]))}"
    "else if(n>=0)h='⏭ '+s(n)+' в '+hm(L[n][1])+' · через '+dur(L[n][1]-m);"
    "else if(a)h='✅ Уроки на сегодня закончились';"
    "T=a?w:-1;if(h&&w!=D)h='Сегодня: '+h;"
    "var e=q('#st');e.innerHTML=h;cl(e,'on',h)}"
    "try{D=START;if(F){var w=now()[0];for(var i=0;i<L.length;i++)if(L[i][0]==w){D=w;break}}"
    "show(D);setInterval(tick,15000)}catch(x){}"
    "try{TelegramWidget.ready()}catch(x){}"
)


def _break_row(item: Break) -> str:
    icon, _, name = item.name.partition(" ")
    if not name or icon[:1].isalnum():
        icon, name = "", item.name
    start, _, end = item.time.partition("–")
    text = f"{escape(name)} · до {escape(end)}" if end else escape(name)
    return f'<div class="b"><span>{escape(icon)}</span><span class="tm">{escape(start)}</span><span class="x">{text}</span></div>'


def _lesson_row(lesson: Lesson, row_id: str) -> str:
    start, _, end = lesson.time.partition("–")
    room = f'<span class="r">{escape(lesson.room)}</span>' if lesson.room else ""
    meta = f'<div class="m x">{escape(lesson.meta)}</div>' if lesson.meta else ""
    attr = f' id="{row_id}"' if row_id else ""
    return (
        f'<div class="l"{attr}><div class="n c{_color(lesson.subject)}">{lesson.num}</div>'
        f'<div class="tm">{escape(start)}<i>{escape(end)}</i></div>'
        f'<div><div class="s"><b class="x">{escape(lesson.subject)}</b>{room}</div>{meta}</div></div>'
    )


def _colors(subjects: set[str]) -> str:
    used = sorted({_color(s) for s in subjects})
    return "".join(f".c{i}{{background:{_PALETTE[i]}}}" for i in used)


def timetable_widget(
    schedule: Schedule, day_index: int, now: datetime, caption: str, fallback: tuple[str, ...], follow_today: bool = False
) -> WidgetPost | None:
    """The week with a tab per day, opened on `day_index` (on today, if it has lessons,
    when `follow_today`). None if the timetable is too big for a widget."""
    days = sorted(schedule.days, key=lambda d: d.index)
    if not days:
        return None
    if all(d.index != day_index for d in days):
        day_index = days[0].index
    timed: list[list[int]] = []
    tabs, sections = [], []
    for day in days:
        on = ' class="on"' if day.index == day_index else ""
        tabs.append(f'<button id="b{day.index}"{on} onclick="show({day.index})">{_SHORT_DAYS[day.index]}</button>')
        rows = []
        for item in day.items:
            if isinstance(item, Break):
                rows.append(_break_row(item))
                continue
            row_id = ""
            if item.start and item.end:
                row_id = f"l{len(timed)}"
                timed.append([day.index, _minutes(item.start), _minutes(item.end)])
            rows.append(_lesson_row(item, row_id))
        if not day.lessons:
            rows = ['<div class="e">Уроков нет 🎉</div>']
        cls = "d on" if day.index == day_index else "d"
        sections.append(f'<div id="d{day.index}" class="{cls}">{"".join(rows)}</div>')
    subjects = {lesson.subject for day in days for lesson in day.lessons}
    lessons = json.dumps(timed, separators=(",", ":"))
    script = f"var OFF={_offset(now)},START={day_index},F={int(follow_today)},L={lessons};"
    html = (
        f"<style>{_TIMETABLE_CSS}{_colors(subjects)}</style>"
        f'<div class="h x">📚 {label(schedule.kind, schedule.title)}</div>'
        f'<div class="t">{"".join(tabs)}</div>'
        '<div id="st" class="st" onclick="if(T>=0)show(T)"></div>'
        f"{''.join(sections)}"
        f"<script>{script}{_TIMETABLE_JS}</script>"
    )
    return _post(html, caption, fallback, f"the timetable of {schedule.kind} {schedule.slug}")


_NEXT_CSS = _BASE_CSS + (
    "body{padding:10px 12px 12px}"
    ".h{font-size:12px;color:var(--tg-theme-hint-color);font-weight:400;margin:0 0 8px}"
    ".c{display:flex;gap:12px;align-items:center}.c>div:last-child{flex:1;min-width:0}"
    ".n{flex:none;width:44px;height:44px;border-radius:14px;font-size:20px;line-height:44px}"
    ".s{font-size:17px;font-weight:700}"
    ".m{font-size:13px;color:var(--tg-theme-hint-color);margin-top:2px}"
    ".r{display:inline-block;margin-top:6px;max-width:100%}"
    ".st{margin-top:10px;font-weight:600}"
)

# S and E are when the lesson starts and ends (ms since the epoch). On the lesson's own
# day the box counts down to it, then shows how much of the lesson is left; on an earlier
# day it keeps what the bot wrote ("📅 Завтра").
_NEXT_JS = _BASE_JS + (
    "function day(t){return Math.floor((t+OFF*6e4)/864e5)}"
    "function tick(){var t=Date.now(),h;"
    "if(t>=E)h='✅ Урок закончился';"
    "else if(t>=S)h='▶️ Идёт · ещё '+dur((E-t)/6e4)+bar((t-S)/(E-S));"
    "else if(day(t)==day(S))h='⏳ Через '+dur((S-t)/6e4);"
    "if(h)q('#st').innerHTML=h}"
    "try{tick();setInterval(tick,15000)}catch(x){}"
    "try{TelegramWidget.ready()}catch(x){}"
)


def lesson_moment(day: Day, lesson: Lesson, now: datetime) -> tuple[datetime, datetime] | None:
    """When the lesson `Schedule.next_lesson(now)` found starts and ends."""
    if not (lesson.start and lesson.end):
        return None
    ahead = (day.index - now.weekday()) % 7
    if ahead == 0 and lesson.start <= now.time():
        ahead = 7  # the same weekday next week
    date = now.date() + timedelta(days=ahead)
    return (
        datetime.combine(date, lesson.start, now.tzinfo),
        datetime.combine(date, lesson.end, now.tzinfo),
    )


def next_widget(
    schedule: Schedule, day: Day, lesson: Lesson, now: datetime, caption: str, fallback: tuple[str, ...]
) -> WidgetPost | None:
    moment = lesson_moment(day, lesson, now)
    if moment is None:
        return None
    start, end = (int(m.timestamp() * 1000) for m in moment)
    details = " · ".join(escape(x) for x in (lesson.time, lesson.meta) if x)
    room = f'<span class="r x">🚪 {room_label(lesson.room)}</span>' if lesson.room else ""
    html = (
        f"<style>{_NEXT_CSS}{_colors({lesson.subject})}</style>"
        f'<div class="h x">⏭ Следующий урок · {label(schedule.kind, schedule.title)}</div>'
        f'<div class="c"><div class="n c{_color(lesson.subject)}">{lesson.num}</div>'
        f'<div><div class="s">{escape(lesson.subject)}</div><div class="m">{details}</div>{room}</div></div>'
        f'<div id="st" class="st">{when_next(day, lesson, now)}</div>'
        f"<script>var OFF={_offset(now)},S={start},E={end};{_NEXT_JS}</script>"
    )
    return _post(html, caption, fallback, f"the next lesson of {schedule.kind} {schedule.slug}")


# --- what to send ------------------------------------------------------------------


def _caption(note: str, line: str) -> str:
    return f"{note}\n{line}" if note else line


def _day_summary(day: Day) -> str:
    lessons = day.lessons
    if not lessons:
        return "уроков нет"
    times = [l.time for l in lessons if l.time]
    span = f", {times[0].split('–')[0]}–{times[-1].split('–')[-1]}" if times else ""
    return f"{_plural_lessons(len(lessons))}{span}"


def day_posts(schedule: Schedule, day: Day, now: datetime, note: str = "", widgets: bool = False) -> list[Post]:
    """One day's timetable: a widget opened on that day, or the text message."""
    text = render_day(schedule, day, note)
    if widgets:
        caption = _caption(note, f"📅 <b>{label(schedule.kind, schedule.title)} · {day.name}</b> · {_day_summary(day)}")
        if widget := timetable_widget(schedule, day.index, now, caption, (text,)):
            return [widget]
    return [text]


def week_posts(schedule: Schedule, now: datetime, note: str = "", widgets: bool = False) -> list[Post]:
    """The week: a widget opened on today, or the text messages."""
    texts = render_week(schedule)
    if widgets:
        caption = _caption(note, f"🗓 <b>{label(schedule.kind, schedule.title)} · расписание на неделю</b>")
        fallback = tuple([note, *texts] if note else texts)
        if widget := timetable_widget(schedule, now.weekday(), now, caption, fallback, follow_today=True):
            return [widget]
    return [note, *texts] if note else texts


def next_posts(
    schedule: Schedule, day: Day, lesson: Lesson, now: datetime, note: str = "", widgets: bool = False
) -> list[Post]:
    """The next lesson: a widget with a live countdown, or the text message."""
    text = render_next(schedule, day, lesson, now, note)
    if widgets:
        where = f", {room_label(lesson.room)}" if lesson.room else ""
        start = lesson.time.split("–")[0]
        caption = _caption(note, f"⏭ Следующий урок: <b>{escape(lesson.subject)}</b>, {start}{where}")
        if widget := next_widget(schedule, day, lesson, now, caption, (text,)):
            return [widget]
    return [text]
