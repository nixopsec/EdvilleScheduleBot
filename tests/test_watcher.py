import asyncio
import copy
from zoneinfo import ZoneInfo

from aiogram.exceptions import TelegramForbiddenError
from aiogram.methods import SendMessage

from bot.edville import EdvilleError, Entity, Timetable
from bot.storage import Storage
from bot.watcher import ScheduleWatcher
from tests.test_edville import site_data

NINE_A = Entity("class", "9a", "9А")
BAKHTIYAR = Entity("teacher", "zhasulanbek-bakhtiyar", "Жасұланбек Бахтияр")


class FakeEdville:
    def __init__(self):
        self.data = site_data()
        self.down = False

    async def timetable(self, max_age=60):
        if self.down:
            raise EdvilleError("site is down")
        return Timetable(self.data)

    def schedule(self, kind, slug):
        return Timetable(self.data).schedule(kind, slug)

    def edit(self, day, slot, name, **changes):
        """What an admin does on the site: change a lesson of class or teacher `name`."""
        self.data = copy.deepcopy(self.data)
        lesson = next(
            l for l in self.data["lessons"]
            if l["day"] == day and l["slot"] == slot and (name in l["classes"] or name in l["teachers"])
        )
        lesson.update(changes)


class FakeBot:
    def __init__(self, blocked=()):
        self.sent: list[tuple[int, str]] = []
        self.widgets: list[tuple[int, str]] = []  # (chat, caption)
        self.blocked = set(blocked)

    async def send_widget(self, chat_id, html, caption, **kwargs):
        self.widgets.append((chat_id, caption))

    async def send_message(self, chat_id, text, **kwargs):
        if chat_id in self.blocked:
            raise TelegramForbiddenError(SendMessage(chat_id=chat_id, text=text), "bot was blocked by the user")
        self.sent.append((chat_id, text))


def make(blocked=(), widgets=False):
    db = Storage(":memory:")
    site = FakeEdville()
    bot = FakeBot(blocked)
    watcher = ScheduleWatcher(bot, site, db, interval=60, timezone=ZoneInfo("Asia/Almaty"), widgets=widgets)
    return watcher, db, site, bot


def poll(watcher):
    asyncio.run(watcher.check_all())


def test_first_poll_only_stores_snapshot():
    watcher, db, site, bot = make()
    db.subscribe(1, NINE_A)
    poll(watcher)
    assert db.get_snapshot("class", "9a") == site.schedule("class", "9a")
    assert bot.sent == []


def test_change_is_announced_once_it_settles():
    watcher, db, site, bot = make()
    db.subscribe(1, NINE_A)
    db.subscribe(2, NINE_A)
    poll(watcher)

    site.edit(0, 4, "9А", subj="Геометрия")
    poll(watcher)
    assert bot.sent == []  # first sighting: wait in case the admin is mid-edit

    poll(watcher)
    assert {chat for chat, _ in bot.sent} == {1, 2}
    assert "Пн, 4 урок" in bot.sent[0][1] and "Геометрия" in bot.sent[0][1]
    assert db.get_snapshot("class", "9a") == site.schedule("class", "9a")

    bot.sent.clear()
    poll(watcher)
    assert bot.sent == []  # no repeat notifications


def test_edit_in_progress_does_not_notify():
    watcher, db, site, bot = make()
    db.subscribe(1, NINE_A)
    poll(watcher)
    for subject in ["Г", "Ге", "Гео"]:
        site.edit(0, 4, "9А", subj=subject)
        poll(watcher)
    assert bot.sent == []


def test_reverted_change_is_not_announced():
    watcher, db, site, bot = make()
    db.subscribe(1, NINE_A)
    poll(watcher)
    original = site.data
    site.edit(0, 4, "9А", subj="Геометрия")
    poll(watcher)
    site.data = original
    poll(watcher)
    poll(watcher)
    assert bot.sent == []


def test_other_classes_changing_is_not_announced():
    watcher, db, site, bot = make()
    db.subscribe(1, NINE_A)
    poll(watcher)
    site.edit(0, 1, "9В", subj="Геометрия")
    poll(watcher)
    poll(watcher)
    assert bot.sent == []


def test_site_down_is_ignored():
    watcher, db, site, bot = make()
    db.subscribe(1, NINE_A)
    poll(watcher)
    site.down = True
    poll(watcher)
    poll(watcher)
    assert bot.sent == []
    assert db.get_snapshot("class", "9a") is not None


def test_muted_and_blocked_users():
    watcher, db, site, bot = make(blocked={2})
    db.subscribe(1, NINE_A)
    db.subscribe(2, NINE_A)
    db.subscribe(3, NINE_A)
    db.set_notify(3, False)
    poll(watcher)
    site.edit(0, 4, "9А", subj="Геометрия")
    poll(watcher)
    poll(watcher)
    assert {chat for chat, _ in bot.sent} == {1}
    assert db.get_subscription(2) is None  # blocked the bot -> forgotten
    assert db.get_subscription(3) is not None  # muted but still remembered


def test_teacher_timetable_changes_are_announced():
    watcher, db, site, bot = make()
    db.subscribe(1, BAKHTIYAR)
    poll(watcher)
    site.edit(0, 1, "Жасұланбек Бахтияр", classes=["9В"])
    poll(watcher)
    poll(watcher)
    [(chat, text)] = bot.sent
    assert chat == 1 and "Жасұланбек Бахтияр" in text and "класс 11В → класс 9В" in text


def test_followers_of_an_old_id_are_moved_to_the_same_name():
    watcher, db, site, bot = make()
    # Ids the previous site used, as stored by an older version of the bot.
    db.subscribe(1, Entity("teacher", "kuanyshuly", "Куанышулы Сапар"))
    db.subscribe(2, Entity("teacher", "zhanar-dajbergenova", "Жанар Құдайбергенова"))
    db.subscribe(3, NINE_A)
    poll(watcher)
    assert (db.get_subscription(1).slug, db.get_subscription(1).title) == ("kuanyshuly-sapar", "Kuanyshuly Sapar")
    assert db.get_subscription(2).slug == "zhanar-qudaibergenova"
    assert db.get_subscription(3).slug == "9a"
    assert db.get_snapshot("teacher", "kuanyshuly-sapar") is not None
    assert bot.sent == []


def test_followers_of_a_name_that_is_gone_are_kept():
    watcher, db, site, bot = make()
    db.subscribe(1, Entity("teacher", "malika", "Малика"))
    poll(watcher)
    poll(watcher)
    assert db.get_subscription(1).slug == "malika"
    assert bot.sent == []


def test_private_chats_get_the_new_week_as_a_widget():
    watcher, db, site, bot = make(widgets=True)
    db.subscribe(1, NINE_A)
    db.subscribe(-100, NINE_A)  # a group: Telegram shows no widgets there
    poll(watcher)
    site.edit(0, 4, "9А", subj="Геометрия")
    poll(watcher)
    poll(watcher)
    [(chat, changes)] = [sent for sent in bot.sent if sent[0] == 1]
    assert changes.startswith("🔔") and "Пн, 4 урок" in changes and changes.endswith("Новое расписание 👇")
    assert bot.widgets == [(1, "🗓 <b>Класс 9А · расписание на неделю</b>")]
    group = [text for chat, text in bot.sent if chat == -100]
    assert len(group) == 1 and "Пн, 4 урок" in group[0] and "расписание на неделю" in group[0]  # packed text


def test_each_student_is_told_about_their_own_timetable():
    watcher, db, site, bot = make()
    db.subscribe(1, NINE_A)
    db.subscribe(2, NINE_A)
    db.set_electives(2, ["s-digital-lab"])  # Mondays and Wednesdays at 11:40
    poll(watcher)

    # Who teaches Monday's electives changed: only chat 1 sees that lesson.
    site.edit(0, 5, "9А", teachers=["Арсен Каскаров"])
    poll(watcher)
    poll(watcher)
    assert {chat for chat, _ in bot.sent} == {1}

    bot.sent.clear()
    site.edit(0, 4, "9А", subj="Геометрия")
    poll(watcher)
    poll(watcher)
    [mine] = [text for chat, text in bot.sent if chat == 2]
    assert "Пн, 4 урок" in mine and "Digital Lab" in mine and "Элективы (STEM" not in mine.split("ВТОРНИК")[0]
