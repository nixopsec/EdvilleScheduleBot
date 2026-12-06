"""Background task that polls followed timetables and notifies on changes."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone, tzinfo

from aiogram import Bot

from .delivery import deliver
from .edville import EdvilleClient, EdvilleError, Kind, NotFound, Schedule, Timetable
from .electives import personalize
from .keyboards import chat_menu
from .render import pack, render_changes, render_week
from .storage import Storage
from .widgets import Post, WidgetPost, use_widgets, week_posts

log = logging.getLogger(__name__)


class ScheduleWatcher:
    def __init__(
        self,
        bot: Bot,
        edville: EdvilleClient,
        db: Storage,
        interval: int,
        timezone: tzinfo = timezone.utc,
        widgets: bool = False,
    ):
        self.bot = bot
        self.edville = edville
        self.db = db
        self.interval = interval
        self.timezone = timezone
        self.widgets = widgets  # send the new timetable to private chats as a widget
        # A new version is only announced once it has been seen on two polls in
        # a row. The timetable admin edits cells one by one, and without this a
        # half-finished edit would send students several notifications.
        self._pending: dict[tuple[Kind, str], str] = {}

    async def run(self) -> None:
        while True:
            try:
                await self.check_all()
            except Exception:
                log.exception("timetable check failed")
            await asyncio.sleep(self.interval)

    async def check_all(self) -> None:
        # One download has every class and teacher in it.
        try:
            timetable = await self.edville.timetable(max_age=0)
        except EdvilleError:
            log.warning("could not fetch the timetable", exc_info=True)
            return
        self.relink(timetable)
        for kind, slug in self.db.watched():
            try:
                schedule = timetable.schedule(kind, slug)
            except NotFound:
                log.warning("%s %s is not on the site", kind, slug)
                continue
            await self.check(schedule)

    def relink(self, timetable: Timetable) -> None:
        """Followers of an id the site no longer has are moved to whoever has the
        same name now (ids are made from names, so they change when the site
        spells a name differently, e.g. in Latin letters)."""
        for old in self.db.followed():
            if timetable.entity(old.kind, old.slug):
                continue
            new = timetable.match(old.kind, old.title)
            if new:
                log.info("%s %s (%s) is now %s (%s)", old.kind, old.slug, old.title, new.slug, new.title)
                self.db.relink(old.kind, old.slug, new)

    async def check(self, new: Schedule) -> None:
        kind, slug = new.kind, new.slug
        key = (kind, slug)
        old = self.db.get_snapshot(kind, slug)
        if old is None:
            self.db.save_snapshot(new)
            return
        fingerprint = new.fingerprint()
        if fingerprint == old.fingerprint():
            self._pending.pop(key, None)
            return
        if self._pending.get(key) != fingerprint:
            self._pending[key] = fingerprint
            log.info("%s %s changed, waiting for it to settle", kind, slug)
            return

        del self._pending[key]
        self.db.save_snapshot(new)
        log.info("%s %s changed, notifying subscribers", kind, slug)
        await self.notify(old, new)

    async def notify(self, old: Schedule, new: Schedule) -> None:
        # Each student sees the timetable with their own electives in it, so chats
        # with the same electives share the messages.
        made: dict[tuple[frozenset[str], bool], list[Post]] = {}
        for sub in self.db.subscribers(new.kind, new.slug):
            key = (sub.electives, use_widgets(self.widgets, sub.chat_id))
            if key not in made:
                made[key] = self.posts(personalize(old, sub.electives), personalize(new, sub.electives), key[1])
            if made[key]:
                await deliver(self.bot, self.db, sub.chat_id, made[key], chat_menu(sub.chat_id, new.kind))
                await asyncio.sleep(0.05)  # stay well under Telegram's ~30 messages/second

    def posts(self, old: Schedule, new: Schedule, widgets: bool) -> list[Post]:
        """The list of changes, then the new week: as a widget in private chats,
        otherwise packed into as few text messages as possible. Nothing if what
        changed is hidden from this chat, e.g. who teaches the electives it doesn't take."""
        if old.fingerprint() == new.fingerprint():
            return []
        changes = render_changes(old, new)
        if widgets:
            week = week_posts(new, datetime.now(self.timezone), widgets=True)
            if isinstance(week[0], WidgetPost):
                return [changes, *week]
        return pack([changes, *render_week(new)])
