import asyncio
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from bot.edville import (
    Break,
    Day,
    EdvilleClient,
    EdvilleError,
    Lesson,
    NotFound,
    ParseError,
    Schedule,
    Timetable,
    live_url,
    parse_page,
    pick_state,
    slugify,
)

FIXTURES = Path(__file__).parent / "fixtures"


def site_data() -> dict:
    """The timetable as the site had it on 22 Nov 2026, trimmed to what the bot reads."""
    return json.loads((FIXTURES / "site.json").read_text())


def timetable() -> Timetable:
    return Timetable(site_data())


# --- classes and teachers ---


def test_class_list():
    classes = timetable().entities("class")
    assert [(c.slug, c.title) for c in classes][:3] == [("1a", "1А"), ("2a", "2А"), ("3a", "3А")]
    assert [c.title for c in classes][-5:] == ["10А", "10В", "11А", "11В", "11С"]
    assert all(c.kind == "class" for c in classes)


def test_teacher_list():
    teachers = timetable().entities("teacher")
    titles = [t.title for t in teachers]
    assert titles[0] == "Адиль Егинбай"  # Cyrillic names first, like the site
    assert titles.index("Әбілмансұр Қазыбек") < titles.index("Dana Beisenbayeva")
    assert ("yana-mustyukova", "Яна Мустюкова") in [(t.slug, t.title) for t in teachers]


@pytest.mark.parametrize(
    "kind, name, slug",
    [
        ("class", "11С", "11c"),  # Cyrillic С that stands for C
        ("class", "9В", "9b"),
        ("teacher", "Жанар Құдайбергенова", "zhanar-qudaibergenova"),
        ("teacher", "Эльдар Закенаев", "eldar-zakenaev"),
        ("teacher", "Study Time 10A", "study-time-10a"),
        ("teacher", "  Адиль   Егинбай ", "adil-eginbai"),
    ],
)
def test_slugs(kind, name, slug):
    assert slugify(kind, name) == slug


def test_slugs_are_short_and_unique():
    data = site_data()
    data["lessons"][0]["teachers"] = ["Куанышулы Сапар", "Kuanyshuly Sapar", "Ж" * 100]
    slugs = [t.slug for t in Timetable(data).entities("teacher")]
    assert "kuanyshuly-sapar" in slugs and "kuanyshuly-sapar-2" in slugs
    assert len(slugs) == len(set(slugs)) and max(map(len, slugs)) <= 40


def test_match_by_name():
    tt = timetable()
    assert tt.match("teacher", "Яна Мустюкова").slug == "yana-mustyukova"
    assert tt.match("teacher", "Куанышулы Сапар").title == "Kuanyshuly Sapar"  # same name in Latin letters
    assert tt.match("class", "11С").slug == "11c"
    assert tt.match("teacher", "Малика") is None


# --- timetables ---


def test_class_schedule():
    s = timetable().schedule("class", "9a")
    assert (s.kind, s.slug, s.title) == ("class", "9a", "9А")
    assert [d.name for d in s.days] == ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница"]

    monday = s.day(0)
    assert monday.items[0] == Break("🌅 Завтрак", "08:00–08:30")
    assert monday.lessons[0] == Lesson(1, "08:30–09:10", "Физическая культура", "Рахат Кенесбеков")
    # 9А has lunch in bell period 7. Lunch isn't a lesson, so the lesson after it is the 7th.
    assert [l.num for l in monday.lessons] == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert [i.name for i in monday.items if isinstance(i, Break)] == ["🌅 Завтрак", "🥐 Бранч", "🍽 Обед", "🍎 Полдник"]
    lunch = monday.items.index(Break("🍽 Обед", "13:10–13:50"))
    assert monday.items[lunch - 1].num == 6 and monday.items[lunch + 1] == Lesson(7, "13:55–14:35", "Химия", "Кунсулу Базарбаева")
    assert s.bells[6] == "13:55–14:35" and len(s.bells) == 10  # 11 bell periods, one of them lunch


def test_double_lesson_takes_two_periods():
    monday = timetable().schedule("class", "9a").day(0)
    assert [(l.num, l.time, l.subject) for l in monday.lessons[1:3]] == [
        (2, "09:15–09:55", "Алгебра"),
        (3, "10:00–10:40", "Алгебра"),
    ]


def test_first_lunch_group():
    s = timetable().schedule("class", "5a")
    monday = s.day(0)
    lunch = monday.items.index(Break("🍽 Обед", "12:20–13:10"))
    after = monday.items[lunch + 1]
    assert (monday.items[lunch - 1].num, after.num, after.time) == (5, 6, "13:10–13:50")
    assert [l.num for l in monday.lessons] == list(range(1, len(monday.lessons) + 1))
    assert "12:25–13:05" not in s.bells  # bell period 6 is lunch


def test_lesson_in_the_lunch_period_keeps_bell_numbers():
    data = site_data()
    data["lessons"].append({"day": 0, "slot": 7, "subj": "Шахматы", "classes": ["9А"], "teachers": ["X"]})
    nums = [l.num for l in Timetable(data).schedule("class", "9a").day(0).lessons]
    assert nums == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]  # no two periods share a number


def test_teachers_keep_bell_period_numbers():
    s = timetable().schedule("teacher", "kunsulu-bazarbaeva")
    assert [(l.num, l.time) for l in s.day(0).lessons][0] == (7, "13:10–13:50")


def test_teacher_schedule_lists_classes():
    tt = timetable()
    s = tt.schedule("teacher", "zhasulanbek-bakhtiyar")
    assert s.title == "Жасұланбек Бахтияр"
    assert s.day(0).lessons[0] == Lesson(1, "08:30–09:10", "Геометрия", "класс 11В")
    assert not any(isinstance(i, Break) and i.name == "🍽 Обед" for d in s.days for i in d.items)  # lunch is per class
    assert tt.schedule("teacher", "gregory-herne").day(0).lessons[0].meta == "классы 11А, 11В, 11С"


def test_days_without_lessons_are_empty():
    s = timetable().schedule("teacher", "quinton-tyler")
    assert [len(d.items) for d in s.days[:4]] == [0, 0, 0, 0]
    assert [l.subject for l in s.day(4).lessons] == ["PBL"]


def test_unknown_slug():
    with pytest.raises(NotFound):
        timetable().schedule("class", "5")


def test_meals_set_by_the_timetable():
    data = site_data()
    data["meals"] = [{"n": "Обед для всех", "e": "🍲", "t": "12:00 - 12:30", "a": 4}]
    monday = Timetable(data).schedule("class", "9a").day(0)
    breaks = [i for i in monday.items if isinstance(i, Break)]
    assert breaks == [Break("🍲 Обед для всех", "12:00–12:30"), Break("🍽 Обед", "13:10–13:50")]


def with_rooms() -> Timetable:
    """The fixture was saved before the bot read rooms; these are as the site sets them."""
    data = site_data()
    rooms = {
        ("История Казахстана", "9А"): "А206",
        ("Физическая культура", "9А"): "-",  # the site's "no room"
        ("English", "11А"): "А208,А305, А304",  # one room per teacher, in the teachers' order
    }
    for lesson in data["lessons"]:
        if lesson["day"] == 0:
            room = rooms.get((lesson["subj"], lesson["classes"][0]))
            if room:
                lesson["room"] = room
    return Timetable(data)


def test_rooms():
    tt = with_rooms()
    monday = tt.schedule("class", "9a").day(0)
    assert monday.lessons[3] == Lesson(4, "10:55–11:35", "История Казахстана", "Дамир Иманов", "А206")
    assert monday.lessons[0].room == ""  # "-"
    assert monday.lessons[1].room == ""  # no room on the site at all

    # Split into groups: the class sees every room, each teacher only their own.
    assert {l.room for l in tt.schedule("class", "11a").day(0).lessons if l.subject == "English"} == {
        "А208, А305, А304"
    }
    for slug, room in [("gregory-herne", "А208"), ("kuanyshuly-sapar", "А305"), ("kospanova-ayaulym", "А304")]:
        english = [l for l in tt.schedule("teacher", slug).day(0).lessons if l.subject == "English"]
        assert [(l.num, l.room) for l in english] == [(3, room), (4, room)]


def test_rooms_that_dont_match_the_teachers_are_all_shown():
    data = site_data()
    english = next(l for l in data["lessons"] if l["day"] == 0 and l["subj"] == "English" and "11А" in l["classes"])
    english["room"] = "А208"  # one room for three teachers
    s = Timetable(data).schedule("teacher", "kospanova-ayaulym")
    assert {l.room for l in s.day(0).lessons if l.subject == "English"} == {"А208"}


def test_snapshot_saved_before_rooms():
    s = with_rooms().schedule("class", "9a")
    data = s.to_dict()
    for day in data["days"]:
        for item in day["items"]:
            item.pop("room", None)
    old = Schedule.from_dict(data)
    assert old.day(0).lessons[3].room == "" and old.fingerprint() != s.fingerprint()


@pytest.mark.parametrize(
    "data",
    [{}, {"lessons": []}, {"lessons": [{"day": "Пн", "slot": 1, "subj": "x"}]}, {"lessons": "x"}],
)
def test_broken_data(data):
    with pytest.raises(ParseError):
        Timetable(data)


def test_roundtrip_and_fingerprint():
    s = timetable().schedule("class", "9a")
    restored = Schedule.from_dict(s.to_dict())
    assert restored == s
    assert restored.fingerprint() == s.fingerprint()
    assert timetable().schedule("class", "9b").fingerprint() != s.fingerprint()


# --- next lesson ---


def at(day: int, hhmm: str) -> datetime:
    """A moment in the week of 12 Oct 2026, which starts on a Monday (day 0)."""
    hour, minute = map(int, hhmm.split(":"))
    return datetime(2026, 10, 12 + day, hour, minute, tzinfo=ZoneInfo("Asia/Almaty"))


def next_of(schedule, day, hhmm):
    found_day, lesson = schedule.next_lesson(at(day, hhmm))
    return found_day.index, lesson.num, lesson.start.strftime("%H:%M")


@pytest.mark.parametrize(
    "day, now, expected",
    [
        (0, "07:00", (0, 1, "08:30")),  # before school
        (0, "08:15", (0, 1, "08:30")),  # during breakfast
        (0, "08:30", (0, 2, "09:15")),  # lesson 1 just started, so it's not "next"
        (0, "10:10", (0, 4, "10:55")),  # during lesson 3: brunch is skipped
        (0, "10:45", (0, 4, "10:55")),  # during brunch
        (0, "13:20", (0, 7, "13:55")),  # during lunch; the lesson after it is the 7th
        (0, "16:30", (1, 1, "08:30")),  # during the last lesson -> tomorrow
        (4, "17:00", (0, 1, "08:30")),  # Friday evening -> Monday
        (5, "12:00", (0, 1, "08:30")),  # Saturday -> Monday
        (6, "23:59", (0, 1, "08:30")),  # Sunday night -> Monday
    ],
)
def test_next_lesson_for_class(day, now, expected):
    assert next_of(timetable().schedule("class", "9a"), day, now) == expected


def test_next_lesson_skips_free_periods_for_teachers():
    s = timetable().schedule("teacher", "zhasulanbek-bakhtiyar")
    assert next_of(s, 0, "10:45") == (0, 6, "12:25")


def test_next_lesson_with_late_start():
    s = timetable().schedule("teacher", "kunsulu-bazarbaeva")
    assert next_of(s, 0, "08:00") == (0, 7, "13:10")


def test_no_lessons_at_all():
    s = timetable().schedule("class", "9a")
    empty = Schedule(s.kind, s.slug, s.title, tuple(Day(d.index, ()) for d in s.days))
    assert empty.next_lesson(at(0, "09:00")) is None


# --- the page and the live copy ---


def page(seed: dict) -> str:
    return f'<html><body><script id="seed" type="application/json">{json.dumps(seed)}</script><script>…</script>'


def live(state: dict, ts: int = 2000, upd: str = "") -> dict:
    return {"ts": ts, "by": "admin@example.com", "upd": upd, "data": json.dumps(state)}


def test_parse_page():
    assert parse_page(page({"lessons": [1]})) == {"lessons": [1]}
    with pytest.raises(ParseError):
        parse_page("<html>maintenance</html>")
    with pytest.raises(ParseError):
        parse_page('<script id="seed" type="application/json">{"lessons": </script>')


def test_live_url():
    assert live_url({"cloud": {"url": "https://x.firebaseio.com/"}}) == "https://x.firebaseio.com/edv.json"
    assert live_url({"cloud": {"url": ""}}) is None
    assert live_url({"cloud": {"url": "file:///etc/passwd"}}) is None
    assert live_url({}) is None


def test_visitors_see_the_live_copy():
    seed, edited = {"lessons": ["deployed"]}, {"lessons": ["edited"]}
    assert pick_state(seed, live(edited)) == edited
    assert pick_state(seed, None) == seed  # empty database
    assert pick_state(seed, {"ts": 1}) == seed
    # A deploy with edits newer than the database shows the deployed copy...
    newer = {**seed, "upd": "u7", "from": 3000}
    assert pick_state(newer, live(edited, ts=2000)) == newer
    # ...until someone saves to the database after it, or the database has those edits.
    assert pick_state(newer, live(edited, ts=4000)) == edited
    assert pick_state(newer, live(edited, ts=2000, upd="u7")) == edited
    with pytest.raises(ParseError):
        pick_state(seed, {"ts": 1, "data": "{not json"})


class FakeSite:
    """The site's page and its database, served on localhost."""

    def __init__(self, seed: dict, db: object):
        self.seed, self.db = seed, db
        self.hits = {"page": 0, "db": 0}
        self.db_down = False

    async def _page(self, request):
        self.hits["page"] += 1
        cloud = {"url": f"{request.url.origin()}/firebase"}
        return web.Response(text=page({**self.seed, "cloud": cloud}), content_type="text/html")

    async def _db(self, request):
        self.hits["db"] += 1
        if self.db_down:
            return web.Response(status=503)
        return web.json_response(self.db)

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/", self._page)
        app.router.add_get("/firebase/edv.json", self._db)
        return app


def with_site(site: FakeSite, test) -> None:
    async def run():
        server = TestServer(site.app())
        await server.start_server()
        try:
            async with EdvilleClient(str(server.make_url("/"))) as client:
                await test(client)
        finally:
            await server.close()

    asyncio.run(run())


def test_client_reads_the_live_copy():
    deployed = site_data()
    edited = site_data()
    edited["lessons"] = [l for l in edited["lessons"] if not (l["day"] == 0 and "9А" in l["classes"])]
    site = FakeSite(deployed, live(edited))

    async def test(client):
        assert (await client.get_schedule("class", "9a")).day(0).lessons == []
        assert len(await client.list_classes()) == 14
        await client.get_schedule("teacher", "yana-mustyukova")
        assert site.hits == {"page": 1, "db": 1}  # one download answers everything

        await client.timetable(max_age=0)
        assert site.hits == {"page": 1, "db": 2}  # the page is kept for a while

        site.db_down = True
        with pytest.raises(EdvilleError):
            await client.timetable(max_age=0)

    with_site(site, test)


def test_client_uses_the_page_when_the_database_is_empty():
    site = FakeSite(site_data(), None)

    async def test(client):
        assert (await client.get_schedule("class", "9a")).day(0).lessons[0].subject == "Физическая культура"
        with pytest.raises(NotFound):
            await client.get_schedule("class", "5")

    with_site(site, test)
