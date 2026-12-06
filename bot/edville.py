"""Client for the EdVille timetable site, edville-time.netlify.app.

The site is a single page that draws the timetable in the browser from one JSON
document holding every lesson in the school. That document exists twice:

* a copy built into the page (`<script id="seed">`), made when the site was last
  deployed. It also says where the live copy is (`cloud.url`);
* the live copy at `<cloud.url>/edv.json`, a Firebase Realtime Database that the
  timetable admins edit from the site.

The bot downloads both the way a visitor's browser does (`pick_state` follows the
page's own rule for which copy to show), and `Timetable` lays out each class's
and teacher's week the way the site draws it. One download answers every class
and teacher. The rest of the bot talks to the site only through `EdvilleClient`,
so if the site changes again, this is the only file that has to.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from datetime import time as dtime
from typing import Literal

import aiohttp

Kind = Literal["class", "teacher"]

DAY_NAMES = ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье")
SCHOOL_DAYS = 5  # the site shows Monday to Friday

# What the site shows between lessons when the timetable doesn't set its own
# meals (DEFM in the page's script). "a" is the lesson they follow, 0 = before the first.
DEFAULT_MEALS = (
    {"n": "Завтрак", "e": "🌅", "t": "08:00–08:30", "a": 0},
    {"n": "Бранч", "e": "🥐", "t": "10:40–10:55", "a": 3},
    {"n": "Полдник", "e": "🍎", "t": "16:05–16:15", "a": 10},
)
LUNCH = "🍽 Обед"

_TIME_RE = re.compile(r"(\d{1,2}:\d{2})\s*[–—-]\s*(\d{1,2}:\d{2})")
_SEED_RE = re.compile(r'<script[^>]*\bid="seed"[^>]*>(.*?)</script>', re.S)


class EdvilleError(Exception):
    """The timetable site could not be reached or returned something unexpected."""


class NotFound(EdvilleError):
    pass


class ParseError(EdvilleError):
    pass


@dataclass(frozen=True)
class Entity:
    """A class or a teacher that has its own timetable."""

    kind: Kind
    slug: str
    title: str


@dataclass(frozen=True)
class Lesson:
    num: int
    time: str
    subject: str
    meta: str  # the teachers on a class's timetable, the class on a teacher's
    room: str = ""  # "А206", "Б202, Б204" for a class split into groups, "" if the site gives none

    @property
    def start(self) -> dtime | None:
        m = re.match(r"(\d{1,2}):(\d{2})", self.time)
        return dtime(int(m[1]), int(m[2])) if m else None

    @property
    def end(self) -> dtime | None:
        m = _TIME_RE.fullmatch(self.time)
        return dtime(*map(int, m[2].split(":"))) if m else None


@dataclass(frozen=True)
class Break:
    name: str
    time: str


@dataclass(frozen=True)
class Day:
    index: int  # 0 = Monday
    items: tuple[Lesson | Break, ...]

    @property
    def name(self) -> str:
        return DAY_NAMES[self.index]

    @property
    def lessons(self) -> list[Lesson]:
        return [item for item in self.items if isinstance(item, Lesson)]


@dataclass(frozen=True)
class Schedule:
    kind: Kind
    slug: str
    title: str
    days: tuple[Day, ...]
    # The time of lesson 1, 2, ... on this timetable ("" where the site gives none).
    # Lets a lesson be put into a period that is free on some day (see electives.py).
    bells: tuple[str, ...] = ()

    def day(self, index: int) -> Day | None:
        return next((d for d in self.days if d.index == index), None)

    def next_lesson(self, now: datetime) -> tuple[Day, Lesson] | None:
        """The first lesson starting after `now`, looking up to a week ahead.

        Only lessons count; breakfast, brunch, lunch and snack are skipped. A
        lesson already in progress is not "next".
        """
        for step in range(8):  # step 7 is the same weekday next week
            day = self.day((now.weekday() + step) % 7)
            if day is None:
                continue
            for lesson in sorted((l for l in day.lessons if l.start), key=lambda l: l.start):
                if step > 0 or lesson.start > now.time():
                    return day, lesson
        return None

    def fingerprint(self) -> str:
        payload = json.dumps(self.to_dict()["days"], ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(payload.encode()).hexdigest()

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "slug": self.slug,
            "title": self.title,
            "days": [
                {
                    "index": day.index,
                    "items": [
                        {"type": "lesson" if isinstance(item, Lesson) else "break", **asdict(item)}
                        for item in day.items
                    ],
                }
                for day in self.days
            ],
            "bells": list(self.bells),
        }

    @classmethod
    def from_dict(cls, data: dict) -> Schedule:
        days = []
        for day in data["days"]:
            items: list[Lesson | Break] = []
            for raw in day["items"]:
                fields = {k: v for k, v in raw.items() if k != "type"}
                items.append(Lesson(**fields) if raw["type"] == "lesson" else Break(**fields))
            days.append(Day(day["index"], tuple(items)))
        return cls(data["kind"], data["slug"], data["title"], tuple(days), tuple(data.get("bells") or ()))


# --- names and ids -------------------------------------------------------------

# Class letters are Cyrillic look-alikes of Latin ones: "11С" is 11c, "9В" is 9b.
_LOOKALIKES = str.maketrans("АВЕКМНОРСТХ", "abekmhopctx")
_TRANSLIT = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh", "з": "z",
    "и": "i", "й": "i", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh",
    "щ": "shch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    "ә": "a", "ғ": "g", "қ": "q", "ң": "n", "ө": "o", "ұ": "u", "ү": "u", "һ": "h", "і": "i",
})


def slugify(kind: Kind, name: str) -> str:
    """A short ASCII id for a class or teacher ("11С" -> "11c", "Яна Мустюкова" ->
    "yana-mustyukova"). Short enough for Telegram's 64-byte button data."""
    if kind == "class":
        name = name.translate(_LOOKALIKES)
    slug = re.sub(r"[^a-z0-9]+", "-", name.casefold().translate(_TRANSLIT)).strip("-")
    return slug[:40].rstrip("-") or "x"


def _order(name: str) -> tuple:
    """Sort like the site: Cyrillic names first, and "9А" before "10А"."""
    name = name.casefold()
    cyrillic = re.match(r"[\W\d_]*[а-яёәғқңөұүһі]", name) is not None
    return not cyrillic, [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", name)]


def _clean(name: object) -> str:
    return " ".join(str(name).split())


def _norm_time(text: object) -> str:
    m = _TIME_RE.search(str(text or ""))
    return f"{m.group(1)}–{m.group(2)}" if m else ""


def _rooms(text: object) -> tuple[str, ...]:
    """A lesson's rooms. The site keeps them in one string, "Б202, Б204" when the
    class is split into groups; "" or "-" means no room (PE, walks, clubs)."""
    return tuple(room for room in (_clean(r) for r in str(text or "").split(",")) if re.search(r"\w", room))


def _entities(kind: Kind, names: set[str]) -> list[Entity]:
    entities, taken = [], set()
    for name in sorted(names, key=_order):
        slug = base = slugify(kind, name)
        n = 2
        while slug in taken:  # two names spelled the same in Latin letters
            slug, n = f"{base}-{n}", n + 1
        taken.add(slug)
        entities.append(Entity(kind, slug, name))
    return entities


# --- the timetable --------------------------------------------------------------


@dataclass(frozen=True)
class _Entry:
    """One lesson as the site stores it."""

    day: int  # 0 = Monday
    slot: int  # bell period, which is also the lesson number the site shows
    length: int  # 2 for a double lesson
    subject: str
    classes: tuple[str, ...]
    teachers: tuple[str, ...]
    rooms: tuple[str, ...]

    def room(self, kind: Kind, name: str) -> str:
        """Where `name` has this lesson. When several teachers share a lesson, the
        site gives each of them a room, in the same order as the teachers, so a
        teacher sees only their own room and a class sees all of them."""
        if kind == "teacher" and len(self.rooms) == len(self.teachers) > 1:
            return self.rooms[self.teachers.index(name)]
        return ", ".join(self.rooms)


class Timetable:
    """The whole school's timetable, as the site has it.

    The parts of the site's data this reads:

    - `lessons`: `{day, slot, len, subj, classes, teachers, room}`;
    - `bells`: the time of each period, `{"1": "08:30–09:10", ...}`;
    - `lunch`: each class's lunch group (1 or 2). Lunch takes the place of period
      `cfg.l1` or `cfg.l2`, at `lunchT["1"]` or `lunchT["2"]`; `cfg.max` is the
      number of periods;
    - `meals`: `[{n: name, e: emoji, t: time, a: after which period}]`;
    - `rows`: the courses each class takes (`cls`) and who teaches them (`t`).
      The site lists classes and teachers from these as well as from the lessons.
    """

    def __init__(self, state: dict):
        try:
            self._lessons = [
                _Entry(
                    day=int(raw["day"]),
                    slot=int(raw["slot"]),
                    length=max(1, int(raw.get("len") or 1)),
                    subject=_clean(raw["subj"]),
                    classes=tuple(_clean(c) for c in raw.get("classes") or ()),
                    teachers=tuple(_clean(t) for t in raw.get("teachers") or ()),
                    rooms=_rooms(raw.get("room")),
                )
                for raw in state["lessons"]
            ]
            cfg = state.get("cfg") or {}
            self._bells = {int(k): _norm_time(v) for k, v in (state.get("bells") or {}).items()}
            self._periods = int(cfg.get("max") or 0)
            lunch_times = state.get("lunchT") or {}
            self._lunch = {
                group: (int(cfg.get(f"l{group}") or 0), _norm_time(lunch_times.get(str(group))))
                for group in (1, 2)
            }
            self._lunch_group = {_clean(c): 2 if str(g) == "2" else 1 for c, g in (state.get("lunch") or {}).items()}
            self._meals = [
                (int(m.get("a") or 0), Break(_clean(f"{m.get('e') or ''} {m.get('n') or ''}"), _norm_time(m.get("t"))))
                for m in state.get("meals") or DEFAULT_MEALS
            ]
            rows = state.get("rows") or []
            classes = {_clean(r.get("cls") or "") for r in rows}
            teachers = {_clean(t) for r in rows for t in str(r.get("t") or "").split(",")}
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise ParseError(f"unexpected timetable data: {e!r}") from e
        if not self._lessons:
            # More likely a broken copy than a school with no lessons; treating it
            # as a change would tell everyone their lessons were cancelled.
            raise ParseError("the timetable has no lessons")
        classes |= {c for e in self._lessons for c in e.classes}
        teachers |= {t for e in self._lessons for t in e.teachers}
        self._entities = {
            "class": _entities("class", classes - {""}),
            "teacher": _entities("teacher", teachers - {""}),
        }

    def entities(self, kind: Kind) -> list[Entity]:
        return self._entities[kind]

    def entity(self, kind: Kind, slug: str) -> Entity | None:
        return next((e for e in self._entities[kind] if e.slug == slug), None)

    def match(self, kind: Kind, name: str) -> Entity | None:
        """The class or teacher called `name`, or spelled the same in other
        letters ("Куанышулы Сапар" is "Kuanyshuly Sapar")."""
        entities = self._entities[kind]
        name = _clean(name)
        exact = next((e for e in entities if e.title == name), None)
        return exact or next((e for e in entities if slugify(kind, e.title) == slugify(kind, name)), None)

    def schedule(self, kind: Kind, slug: str) -> Schedule:
        entity = self.entity(kind, slug)
        if entity is None:
            raise NotFound(f"no {kind} {slug!r} on the site")
        name = entity.title
        mine = [e for e in self._lessons if name in (e.classes if kind == "class" else e.teachers)]
        lunch = self._lunch[self._lunch_group.get(name, 1)] if kind == "class" else None
        days = tuple(
            Day(index, self._day(kind, name, [e for e in mine if e.day == index], lunch))
            for index in range(SCHOOL_DAYS)
        )
        lunch_period = lunch[0] if lunch else 0
        bells = tuple(self._bells.get(p, "") for p in range(1, self._periods + 1) if p != lunch_period)
        return Schedule(kind, entity.slug, entity.title, days, bells)

    def _day(
        self, kind: Kind, name: str, entries: list[_Entry], lunch: tuple[int, str] | None
    ) -> tuple[Lesson | Break, ...]:
        """One day, laid out like a column of the site's grid: meals and the
        class's lunch in between the periods.

        Lunch takes a bell period, but it isn't a lesson, so a class's lessons
        after it are numbered without it: with lunch in period 6, the lesson in
        period 7 is the 6th. Teachers have no lunch on their timetable (it
        depends on the class), so their lessons keep the bell period's number."""
        if not entries:
            return ()
        periods: dict[int, list[_Entry]] = {}
        for e in entries:
            for period in range(e.slot, e.slot + e.length):  # a double lesson takes two periods
                periods.setdefault(period, []).append(e)
        # If the site puts a lesson in the lunch period anyway, renumbering would
        # give two periods the same number, so the bell numbers stay.
        skipped = lunch[0] if lunch and lunch[0] not in periods else 0

        items: list[Lesson | Break] = self._meals_after(0)
        for period in range(1, max(self._periods, *periods) + 1):
            if lunch and period == lunch[0]:
                items.append(Break(LUNCH, lunch[1]))
            num = period - 1 if skipped and period > skipped else period
            lessons = [
                Lesson(
                    num,
                    self._bells.get(period, ""),
                    e.subject,
                    ", ".join(e.teachers) if kind == "class" else _classes(e.classes),
                    e.room(kind, name),
                )
                for e in periods.get(period, ())
            ]
            items += sorted(lessons, key=lambda l: (l.subject, l.meta, l.room))
            items += self._meals_after(period)
        return tuple(items)

    def _meals_after(self, period: int) -> list[Break]:
        return [meal for after, meal in self._meals if after == period]


def _classes(classes: tuple[str, ...]) -> str:
    return f"класс {classes[0]}" if len(classes) == 1 else "классы " + ", ".join(classes)


# --- where the data comes from ---------------------------------------------------


def parse_page(html: str) -> dict:
    """The copy of the timetable built into the site's page."""
    m = _SEED_RE.search(html)
    if m is None:
        raise ParseError("no timetable data on the page")
    try:
        seed = json.loads(m.group(1) or "{}")
    except json.JSONDecodeError as e:
        raise ParseError(f"the page's timetable data is not JSON: {e}") from e
    if not isinstance(seed, dict):
        raise ParseError("the page's timetable data is not an object")
    return seed


def live_url(seed: dict) -> str | None:
    """Where the live copy is, if the page names one."""
    cloud = seed.get("cloud")
    url = cloud.get("url") if isinstance(cloud, dict) else None
    if not isinstance(url, str) or not re.match(r"https?://", url):
        return None
    return url.rstrip("/") + "/edv.json"


def _number(value: object) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0


def pick_state(seed: dict, live: object) -> dict:
    """The copy a visitor sees, following the page's `cloudPull`: the live one,
    unless the database is empty, or the page was deployed with edits (`upd`)
    that are newer (`from`) than everything in the database."""
    if not isinstance(live, dict) or not live.get("data"):
        return seed
    upd = seed.get("upd")
    if upd and live.get("upd") != upd and _number(live.get("ts")) <= _number(seed.get("from")):
        return seed
    try:
        state = json.loads(live["data"])
    except (TypeError, json.JSONDecodeError) as e:
        raise ParseError(f"the live timetable is not JSON: {e}") from e
    if not isinstance(state, dict):
        raise ParseError("the live timetable is not an object")
    return state


# --- HTTP client -------------------------------------------------------------


class EdvilleClient:
    PAGE_TTL = 600  # the page itself only changes when the site is redeployed
    LIST_TTL = 600  # the list of classes and teachers rarely changes

    def __init__(self, base_url: str, timeout: float = 20):
        self.base_url = base_url.rstrip("/")
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session: aiohttp.ClientSession | None = None
        self._page: tuple[float, dict] | None = None
        self._timetable: tuple[float, Timetable] | None = None
        self._lock = asyncio.Lock()  # one download at a time; others wait for its result

    async def __aenter__(self) -> EdvilleClient:
        return self

    async def __aexit__(self, *exc) -> None:
        await self.close()

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def _get(self, url: str) -> str:
        if self._session is None:
            self._session = aiohttp.ClientSession(
                timeout=self._timeout, headers={"User-Agent": "EdvilleScheduleBot/2.0"}
            )
        try:
            async with self._session.get(url) as resp:
                if resp.status == 404:
                    raise NotFound(url)
                resp.raise_for_status()
                return await resp.text()
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            raise EdvilleError(f"GET {url} failed: {e!r}") from e

    async def _seed(self) -> dict:
        if self._page and time.monotonic() - self._page[0] < self.PAGE_TTL:
            return self._page[1]
        seed = parse_page(await self._get(self.base_url + "/"))
        self._page = (time.monotonic(), seed)
        return seed

    async def timetable(self, max_age: float = 60) -> Timetable:
        """The timetable, downloaded at most `max_age` seconds ago (0 = now)."""
        async with self._lock:
            if self._timetable and time.monotonic() - self._timetable[0] < max_age:
                return self._timetable[1]
            seed = await self._seed()
            live = None
            url = live_url(seed)
            if url:
                text = await self._get(url)
                try:
                    live = json.loads(text)
                except json.JSONDecodeError as e:
                    raise ParseError(f"{url} did not return JSON: {e}") from e
            timetable = Timetable(pick_state(seed, live))
            self._timetable = (time.monotonic(), timetable)
            return timetable

    async def list_entities(self, kind: Kind) -> list[Entity]:
        return (await self.timetable(self.LIST_TTL)).entities(kind)

    async def list_classes(self) -> list[Entity]:
        return await self.list_entities("class")

    async def list_teachers(self) -> list[Entity]:
        return await self.list_entities("teacher")

    async def get_schedule(self, kind: Kind, slug: str, max_age: float = 60) -> Schedule:
        """A class's or teacher's week. `max_age=0` forces a fresh download."""
        return (await self.timetable(max_age)).schedule(kind, slug)
