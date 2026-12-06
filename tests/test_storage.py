import sqlite3
from datetime import time

import pytest

from bot.edville import Entity
from bot.storage import Storage
from tests.test_render import schedule_9a

NINE_A = Entity("class", "9a", "9А")
FIVE = Entity("class", "5a", "5А")


def test_database_from_before_the_settings_still_works(tmp_path):
    path = tmp_path / "bot.sqlite3"
    old = sqlite3.connect(path)
    old.executescript(
        """CREATE TABLE subscriptions (
               chat_id INTEGER PRIMARY KEY, kind TEXT NOT NULL, slug TEXT NOT NULL, title TEXT NOT NULL,
               notify INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
           INSERT INTO subscriptions (chat_id, kind, slug, title) VALUES (1, 'class', '9a', '9А');"""
    )
    old.close()

    db = Storage(path)
    sub = db.get_subscription(1)
    assert (sub.slug, sub.notify, sub.daily, sub.daily_time, sub.next_lesson) == ("9a", True, False, time(7, 30), False)
    db.set_daily(1, True, time(8, 15))
    [sub] = db.announcing()
    assert sub.daily_time == time(8, 15)


def test_electives_are_kept_per_chat(tmp_path):
    path = tmp_path / "bot.sqlite3"
    old = sqlite3.connect(path)  # from before electives
    old.executescript(
        """CREATE TABLE subscriptions (
               chat_id INTEGER PRIMARY KEY, kind TEXT NOT NULL, slug TEXT NOT NULL, title TEXT NOT NULL,
               notify INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
           INSERT INTO subscriptions (chat_id, kind, slug, title) VALUES (1, 'class', '9a', '9А');"""
    )
    old.close()
    db = Storage(path)
    assert db.get_subscription(1).electives == frozenset()
    db.subscribe(2, NINE_A)
    db.set_electives(1, ["s-sat", "s-tedx", "s-sat"])
    assert db.get_subscription(1).electives == {"s-sat", "s-tedx"}
    db.subscribe(1, NINE_A)  # picking the class again keeps them
    assert {s.chat_id: s.electives for s in db.subscribers("class", "9a")} == {1: {"s-sat", "s-tedx"}, 2: set()}
    db.set_electives(1, [])
    assert db.get_subscription(1).electives == frozenset()


def test_announcing_lists_chats_with_scheduled_posts():
    db = Storage(":memory:")
    for chat_id in (1, 2, 3):
        db.subscribe(chat_id, NINE_A)
    db.set_daily(1, True, time(7, 30))
    db.set_next_lesson(2, True)
    assert [s.chat_id for s in db.announcing()] == [1, 2]


def test_move_chat():
    db = Storage(":memory:")
    db.subscribe(-1, NINE_A)
    db.move_chat(-1, -1001)
    assert db.get_subscription(-1) is None and db.get_subscription(-1001).slug == "9a"

    # If the supergroup already picked a timetable, that choice is kept.
    db.subscribe(-2, NINE_A)
    db.subscribe(-1002, FIVE)
    db.move_chat(-2, -1002)
    assert db.get_subscription(-2) is None and db.get_subscription(-1002).slug == "5a"


@pytest.mark.parametrize("version", [0, 2, 3, 4, 5])  # the old site; before rooms; lunch numbered; lunch listed or not
def test_older_snapshots_are_dropped_once(tmp_path, version):
    path = tmp_path / "bot.sqlite3"
    db = Storage(path)
    db.subscribe(1, NINE_A)
    db.save_snapshot(schedule_9a())
    db.close()
    old = sqlite3.connect(path)  # as an older version left it
    old.execute(f"PRAGMA user_version = {version}")
    old.close()

    db = Storage(path)
    assert db.get_snapshot("class", "9a") is None
    assert db.get_subscription(1).slug == "9a"
    db.save_snapshot(schedule_9a())
    db.close()
    assert Storage(path).get_snapshot("class", "9a") == schedule_9a()  # only the first time


def test_relink():
    db = Storage(":memory:")
    old = Entity("teacher", "kuanyshuly", "Куанышулы Сапар")
    db.subscribe(1, old)
    db.subscribe(2, NINE_A)
    db.save_snapshot(schedule_9a())
    assert set(db.followed()) == {old, NINE_A}

    db.relink("teacher", "kuanyshuly", Entity("teacher", "kuanyshuly-sapar", "Kuanyshuly Sapar"))
    assert (db.get_subscription(1).slug, db.get_subscription(1).title) == ("kuanyshuly-sapar", "Kuanyshuly Sapar")
    assert set(db.watched()) == {("class", "9a"), ("teacher", "kuanyshuly-sapar")}
    assert db.get_snapshot("class", "9a") is not None
