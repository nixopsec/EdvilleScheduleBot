# EdVille Schedule Bot

A Telegram bot that shows the EdVille timetable from
[edville-time.netlify.app](https://edville-time.netlify.app)
to students and teachers, and sends them the new timetable whenever theirs changes.

## What it does

- `/start` asks **"Вы ученик или учитель?"**
  - **Students** pick their class from the classes listed on the site.
  - **Teachers** pick their name from a paged list (◀️ 1/3 ▶️) or type part of their
    surname to search. Search ignores case and Kazakh letters, so "кудайбергенова"
    finds "Құдайбергенова". The site's placeholder entries ("Study Time 9A",
    "Sport Activity 2", "Драма 3", i.e. any name containing a digit) are hidden.
  - Every list has a "⬅️ Назад" button that returns to the first question.
- After the pick, the bot sends the week's timetable and shows a menu:
  **⏭ Следующий урок · 📅 Сегодня · ➡️ Завтра · 🗓 Неделя · 🔁 Сменить класс / Сменить учителя**.
  A student sees each lesson's teacher; a teacher sees each lesson's class. Both see
  the room ("каб. А206"), when the site gives one.
- **Electives and AP.** The site has one lesson for all electives, "Элективы (STEM / Art /
  Гуманитарное / Спорт)" at 11:40 Monday to Thursday. When a student picks a class that has
  electives (grades 5–11), the bot first asks which ones they take: a checkbox list of the
  electives for their grade (5–7 and 8–11 have different ones, IELTS is per grade) and, for
  grades 10–11, the AP courses, each with its days ("⚽ Футбол · Вт"). After "Готово ➡️" each
  chosen course is shown at its time in place of "Элективы" (e.g. "Футбол — Рахат мырза ·
  Спортзал"). AP courses after school take the place of Study Time or a club, or fill a free
  period. A day with none of their courses is shown as on the site. If the site has a real
  lesson at the same time, both are shown. `/electives` (or 🎯 Мои элективы in `/settings`)
  changes the list. The daily post, next lesson and change notifications use it too.
- **⏭ Следующий урок** (or `/next`) shows the first lesson that starts after the current
  time, with a countdown ("⏳ Через 12 мин"). Breakfast, brunch, lunch and snack are
  skipped, a lesson already in progress doesn't count, and teachers' free periods are
  skipped. After the last lesson it shows the next school day's first lesson
  ("📅 Завтра", "📅 В понедельник").
- Every few minutes it checks each timetable that someone follows. When one changes,
  its followers get a list of what changed (e.g. `🔄 Пн, 3 урок: Алгебра → Геометрия`,
  `🚪 Пн, 4 урок, История Казахстана: каб. А206 → каб. А302`, or
  `🏫 Пн, 2 урок, Физика: класс 7А → класс 9А` for a teacher), followed by the new week.
- `/change` starts over with the student/teacher question. `/stop` turns notifications
  off and `/start` turns them back on.
- `/settings` turns on posts the bot sends by itself, each with a ✅ checkbox:
  - **📅 Расписание на день**: the day's timetable at a chosen time (07:30 by default,
    ⏪ / ⏩ move it by 15 minutes). Sent only on days that have lessons.
  - **⏭ Следующий урок**: the next lesson as soon as each lesson ends ("⏳ Через 5 мин").
    After the last lesson of the day this is the next school day's first lesson.
  - **🔔 Изменения в расписании**: the change notifications described above.

  The first two are off until someone turns them on. `/today`, `/next` and the other
  commands work whatever the settings are.

### In a group chat

Add the bot to a class's group chat and it asks which class the chat follows (there is
no student/teacher question). After an admin picks one, it shows the `/settings` panel.

- Anyone in the group can use `/today`, `/next`, `/tomorrow`, `/week` and `/settings`
  to look. Only the group's admins can pick the class, press the settings buttons,
  `/change` or `/stop`.
- No menu keyboard in groups: it would pop up for every member. Use the commands
  (`/help` lists them).
- Works with BotFather's default privacy mode on, since the bot only needs commands
  and button presses. In a group with several bots, `/today@your_bot` always reaches
  this one.
- When Telegram turns a group into a supergroup (the chat gets a new id), the bot
  moves the group's class and settings to the new chat.

### Interactive timetable (HTML widgets)

In a private chat the bot draws the timetable inside the message, using the HTML widgets
of Bot API 10.4 (`sendWidget`):

- **📅 Сегодня, ➡️ Завтра, 🗓 Неделя**, the timetable after a change and the daily post are
  one widget with a tab per day (Пн–Пт). It opens on the day asked for (🗓 Неделя opens on
  today), and a tap on another tab shows that day. Each lesson is a compact row: a number in
  the subject's colour (the same colour for that subject every day), start and end time,
  the subject, the teacher (or class) and a room chip. Breaks and meals sit between them.
- A live line on top says what's happening today, e.g. "▶️ Сейчас **Алгебра** · ещё 12 мин"
  with a progress bar, or "⏭ **Химия** в 13:55 · через 5 мин". Lessons that are over are
  greyed out and the current one is highlighted. On another day's tab the line starts with
  "Сегодня:", and tapping it goes back to today. It updates every 15 seconds by itself, using
  the school's time zone, so it stays right whenever the message is looked at.
- **⏭ Следующий урок** is a card with the lesson's colour, room and teacher, and a countdown
  ("⏳ Через 12 мин") that turns into "▶️ Идёт · ещё 25 мин" with a progress bar once it starts.
- Colours come from the user's Telegram theme, so it looks right in light and dark mode.
- The caption under each widget ("📅 Класс 9А · Понедельник · 10 уроков, 08:30–16:55") is
  what notifications and the chat list show.

Telegram allows widgets only in private chats for now, so group chats keep getting the text
messages. Widgets also can't be forwarded (Telegram protects them). If Telegram refuses a
widget, or a timetable is too big for one, the bot sends the text version instead.
Set `WIDGETS=0` to always send text.

The bot replies in Russian, the same language as the site, and addresses everyone as "вы".

## Setup

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy its token.
2. Install and configure:

   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   cp .env.example .env        # then put your token in BOT_TOKEN
   ```

3. Run:

   ```bash
   .venv/bin/python -m bot
   ```

The bot uses long polling, so it needs no public URL. It only needs to stay running.
Any always-on machine or VPS works, and so does a PythonAnywhere "Always-on task"
on a paid account.

Settings (in `.env`):

| Variable        | Default                                        | Meaning                              |
|-----------------|------------------------------------------------|--------------------------------------|
| `BOT_TOKEN`     | (required)                                     | Token from @BotFather                |
| `POLL_INTERVAL` | `180`                                          | Seconds between change checks        |
| `DB_PATH`       | `data/bot.sqlite3`                             | SQLite file with users and snapshots |
| `TIMEZONE`      | `Asia/Almaty`                                  | "Today", "tomorrow" and post times   |
| `SITE_URL`      | `https://edville-time.netlify.app`             | Timetable site                       |
| `WIDGETS`       | `1`                                            | `0` sends text instead of widgets    |

## How it works

```
bot/
  edville.py    "API" for the timetable site: downloads its data, lays out each class's and teacher's week
  electives.py  the electives and AP courses (from the school's spreadsheets) and putting a student's into their week
  storage.py    SQLite: which chat follows which timetable, and the last known version of each
  render.py     Telegram message formatting and the lesson-by-lesson diff
  widgets.py    the timetable and next lesson as HTML widgets, with text as the fallback
  watcher.py    background loop that detects changes and notifies subscribers
  announcer.py  background loop that posts the day's timetable and the next lesson
  delivery.py   sending a text or a widget; forgets chats that blocked the bot
  handlers.py   commands, buttons, pickers, teacher search, /settings, group admin checks
  keyboards.py  inline and reply keyboards
  __main__.py   wiring and startup
```

**Where the timetable comes from.** The site is a single page that draws the
timetable in the browser from one JSON document with every lesson in the school.
A copy of it is built into the page (`<script id="seed">`), and the live copy,
which the timetable admins edit, is in a Firebase Realtime Database whose address
the page names (`cloud.url`, read from `<cloud.url>/edv.json`). `bot/edville.py`
downloads both the way a visitor's browser does and shows the same copy the page
would. It lays out each week like the site's grid: lessons are numbered by bell
period, a double lesson takes two periods, the meals come from the timetable (or
the site's defaults), and each class's lunch takes the period of its lunch group.
Everything else goes through `EdvilleClient`, so if the site changes again, only
that file needs to.

Classes and teachers get ids made from their names (`11С` → `11c`, `Яна Мустюкова`
→ `yana-mustyukova`). If a followed id disappears, e.g. because the site now spells
a name in Latin letters, its followers are moved to the class or teacher with the
same name.

**Change detection.** Each check downloads the timetable once (it has every class
and teacher in it) and compares each followed timetable to the stored snapshot. A new version is announced only after it appears on
**two checks in a row**. Otherwise a timetable admin editing cells one at a time
would send students a notification after every cell. With the default 3-minute
interval, students hear about a change 3–6 minutes after the last edit. If the
site is down or returns an unexpected page, that check is skipped, so an outage
never looks like "all lessons removed". Users who block the bot are removed from
the list.

If the site is down when someone asks for their timetable, the bot shows the last
saved copy with a warning.

**Scheduled posts.** Every 20 seconds the announcer sends whatever fell due since its
previous check, so each post goes out once. It reads the snapshots the watcher keeps,
so it downloads nothing. Posts that fall due while the bot is stopped are skipped,
not sent late.

**Widgets.** A widget is one HTML document (with inline CSS and JavaScript) that Telegram
runs in a sandbox inside the message. `bot/widgets.py` builds it from the same `Schedule`
as the text messages, with these limits from Telegram in mind:

- at most 4096 bytes after zlib compression (32 KB raw). The busiest real timetable is about
  3.4 KB, and anything bigger is sent as text;
- at most 600 px high, and nothing scrolls, so each lesson is one fixed-height row. The
  busiest day (10 lessons and 4 breaks) is about 555 px;
- no network and only the device's clock, so the page carries the school's UTC offset and,
  for the next lesson, its start and end times.

The widget's text version goes with it, and `delivery.send` sends that text if
`sendWidget` fails (an old Bot API server, for example). Widgets need aiogram 3.34 or newer.

## Notes on the site's data

- Lunch takes a bell period but isn't a lesson, so a class's lessons after lunch are
  numbered without it: in the first lunch group the lesson at 13:10 is the 6th, in the
  second the one at 13:55 is the 7th. Teachers teach classes from both groups, so their
  lessons keep the bell period's number. If the site puts a lesson in a class's lunch
  period anyway, that class keeps the bell numbers too, so that no two lessons share a number.
- The electives and AP courses aren't on the site, only in two spreadsheets the school sends
  around ("Элективы расписание.xlsx", "AP расписание.xlsx"). `COURSES` in `bot/electives.py`
  is a copy of them; update it when they change. A student's ticks are kept by course id, so
  keep the ids when editing a course. The AP sheet doesn't say which grades take AP; the bot
  offers it to grades 10 and 11 (`AP` in that file).
- Rooms come from each lesson's `room`. A lesson whose class is split between several
  teachers has one room per teacher, in the teachers' order ("А208, А305, А304"). The
  class sees all of them, and each teacher sees only their own. PE, walks and clubs
  usually have no room (`""` or `"-"`), and then none is shown.
- When the bot switched from the old site (edvilletimetable.pythonanywhere.com), when it
  started showing rooms, and when lunch stopped counting as a lesson number, the saved
  snapshots were dropped once. So none of these was announced as a timetable change.

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

The tests run offline against a saved copy of the site's data in `tests/fixtures/site.json`
(re-create it from the page's `<script id="seed">` if the site's format changes), and the
download code against a fake site served on localhost. The saved copy predates rooms, so
the room tests add rooms to a few lessons themselves.
They cover the timetable layout, putting electives and AP courses into a student's week,
picking the copy a visitor sees, formatting and diffs, the
widgets (size limits, escaping, captions, the text fallback), the change watcher (settling,
outages, muted and blocked users, teachers, moved ids), the scheduled posts, the database
upgrades, and the full student, teacher and group-chat conversations driven through
aiogram's dispatcher.
