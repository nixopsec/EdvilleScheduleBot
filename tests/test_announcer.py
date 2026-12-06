import asyncio
from datetime import time

from aiogram.exceptions import TelegramBadRequest, TelegramMigrateToChat
from aiogram.methods import SendMessage, SendWidget
from aiogram.types import ReplyKeyboardMarkup

from bot.announcer import Announcer, due
from bot.delivery import deliver
from bot.edville import Entity
from bot.storage import Storage, Subscription
from bot.widgets import WidgetPost
from tests.test_edville import at
from tests.test_render import schedule_9a

NINE_A = Entity("class", "9a", "9А")


def sub(**settings) -> Subscription:
    return Subscription(-100, "class", "9a", "9А", True, **settings)


class FakeBot:
    def __init__(self, migrated=None, refuse_widgets=""):
        self.sent: list[tuple[int, str, object]] = []
        self.widgets: list[int] = []  # chats that got a widget; its caption is in `sent`
        self.migrated = migrated or {}  # old group id -> supergroup id
        self.refuse_widgets = refuse_widgets  # Telegram's error for sendWidget, if any

    async def send_widget(self, chat_id, html, caption, reply_markup=None):
        if self.refuse_widgets:
            raise TelegramBadRequest(SendWidget(chat_id=chat_id, html=html), self.refuse_widgets)
        self.widgets.append(chat_id)
        self.sent.append((chat_id, caption, reply_markup))

    async def send_message(self, chat_id, text, reply_markup=None):
        if chat_id in self.migrated:
            raise TelegramMigrateToChat(SendMessage(chat_id=chat_id, text=text), "upgraded", self.migrated[chat_id])
        self.sent.append((chat_id, text, reply_markup))


def test_daily_timetable_on_school_days():
    s = schedule_9a()
    [text] = due(sub(daily=True), s, at(0, "07:29"), at(0, "07:30"))
    assert "Класс 9А · Понедельник" in text and "Завтрак" in text
    assert due(sub(daily=True), s, at(5, "07:00"), at(5, "08:00")) == []  # Saturday
    assert due(sub(daily=True, daily_time=time(8)), s, at(0, "07:29"), at(0, "07:30")) == []
    assert due(sub(), s, at(0, "07:00"), at(0, "17:00")) == []  # nothing turned on


def test_next_lesson_after_each_lesson():
    s = schedule_9a()
    posts = due(sub(next_lesson=True), s, at(0, "09:00"), at(0, "10:00"))
    assert len(posts) == 2  # lessons 1 and 2 end at 09:10 and 09:55
    assert "2️⃣ <b>Алгебра</b>" in posts[0] and "Через 5 мин" in posts[0]  # a double lesson: periods 2 and 3
    assert "3️⃣ <b>Алгебра</b>" in posts[1] and "Через 5 мин" in posts[1]

    [after_brunch] = due(sub(next_lesson=True), s, at(0, "10:30"), at(0, "10:45"))
    assert "Через 15 мин" in after_brunch  # lesson 3 ends 10:40, brunch, lesson 4 at 10:55


def test_after_the_last_lesson_the_next_is_tomorrow():
    s = schedule_9a()
    [text] = due(sub(next_lesson=True), s, at(0, "16:50"), at(0, "17:00"))
    assert "📅 Завтра" in text
    [text] = due(sub(next_lesson=True), s, at(4, "16:50"), at(4, "17:00"))
    assert "📅 В понедельник" in text


def test_each_post_falls_in_exactly_one_check():
    s, settings = schedule_9a(), sub(daily=True, next_lesson=True)
    assert len(due(settings, s, at(0, "09:00"), at(0, "09:10"))) == 1
    assert due(settings, s, at(0, "09:10"), at(0, "09:14")) == []


def test_posts_are_in_order_and_cross_midnight():
    s = schedule_9a()
    posts = due(sub(daily=True, daily_time=time(9, 10), next_lesson=True), s, at(6, "23:59"), at(7, "09:10"))
    assert len(posts) == 2
    assert "Понедельник" in posts[0] and "Следующий урок" in posts[1]


def test_announce_skips_the_keyboard_in_groups():
    db = Storage(":memory:")
    db.save_snapshot(schedule_9a())
    for chat_id in (-100, 5, 6):
        db.subscribe(chat_id, NINE_A)
    db.set_daily(-100, True, time(7, 30))
    db.set_daily(5, True, time(7, 30))
    bot = FakeBot()
    asyncio.run(Announcer(bot, db, at(0, "07:30").tzinfo).announce(at(0, "07:29"), at(0, "07:30")))
    markups = {chat_id: markup for chat_id, _, markup in bot.sent}
    assert markups.keys() == {-100, 5}  # chat 6 turned nothing on
    assert markups[-100] is None
    assert isinstance(markups[5], ReplyKeyboardMarkup)


def test_delivery_follows_group_upgrade():
    db = Storage(":memory:")
    db.subscribe(-1, NINE_A)
    bot = FakeBot(migrated={-1: -1001})
    asyncio.run(deliver(bot, db, -1, ["hello"]))
    assert [chat_id for chat_id, _, _ in bot.sent] == [-1001]
    assert db.get_subscription(-1) is None and db.get_subscription(-1001) is not None


def test_announce_sends_widgets_to_private_chats():
    db = Storage(":memory:")
    db.save_snapshot(schedule_9a())
    for chat_id in (-100, 5):
        db.subscribe(chat_id, NINE_A)
        db.set_daily(chat_id, True, time(7, 30))
        db.set_next_lesson(chat_id, True)
    bot = FakeBot()
    announcer = Announcer(bot, db, at(0, "07:30").tzinfo, widgets=True)
    asyncio.run(announcer.announce(at(0, "07:29"), at(0, "09:10")))
    assert bot.widgets == [5, 5]
    private = [text for chat_id, text, _ in bot.sent if chat_id == 5]
    assert private == [
        "📅 <b>Класс 9А · Понедельник</b> · 10 уроков, 08:30–16:55",
        "⏭ Следующий урок: <b>Алгебра</b>, 09:15",
    ]
    group = [text for chat_id, text, _ in bot.sent if chat_id == -100]
    assert group[0].startswith("📚 <b>Класс 9А · Понедельник</b>") and group[1].startswith("⏭ <b>Следующий урок")


def test_refused_widget_is_sent_as_text():
    db = Storage(":memory:")
    db.subscribe(5, NINE_A)
    bot = FakeBot(refuse_widgets="Bad Request: method not found")
    asyncio.run(deliver(bot, db, 5, [WidgetPost("<b>hi</b>", "caption", ("first", "second")), "after"]))
    assert [text for _, text, _ in bot.sent] == ["first", "second", "after"]
    assert db.get_subscription(5) is not None


def test_widget_to_a_missing_chat_forgets_it():
    db = Storage(":memory:")
    db.subscribe(5, NINE_A)
    bot = FakeBot(refuse_widgets="Bad Request: chat not found")
    asyncio.run(deliver(bot, db, 5, [WidgetPost("<b>hi</b>", "caption", ("text",))]))
    assert bot.sent == [] and db.get_subscription(5) is None


def test_announce_puts_in_the_students_electives():
    db = Storage(":memory:")
    db.save_snapshot(schedule_9a())
    db.subscribe(5, NINE_A)
    db.set_next_lesson(5, True)
    db.set_electives(5, ["s-digital-lab"])
    bot = FakeBot()
    asyncio.run(Announcer(bot, db, at(0, "11:30").tzinfo).announce(at(0, "11:30"), at(0, "11:36")))
    [(_, text, _)] = bot.sent  # lesson 4 ended at 11:35
    assert "5️⃣ <b>Digital Lab</b>" in text and "Арсен мырза · каб. А302" in text
