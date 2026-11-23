"""Sending messages: one post at a time, and posts nobody asked for (change
notifications and scheduled posts)."""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramMigrateToChat,
    TelegramNotFound,
    TelegramRetryAfter,
)
from aiogram.types import ReplyKeyboardMarkup

from .storage import Storage
from .widgets import Post

log = logging.getLogger(__name__)


async def send(bot: Bot, chat_id: int, post: Post, reply_markup: ReplyKeyboardMarkup | None = None) -> None:
    """Send a text message or a widget. If Telegram refuses the widget (an older Bot
    API server, a chat that can't have widgets), its text version is sent instead."""
    if isinstance(post, str):
        await bot.send_message(chat_id, post, reply_markup=reply_markup)
        return
    try:
        await bot.send_widget(chat_id=chat_id, html=post.html, caption=post.caption, reply_markup=reply_markup)
        return
    except (TelegramBadRequest, TelegramNotFound) as e:
        if "chat not found" in str(e).lower():
            raise
        log.warning("Telegram refused a widget for chat %s (%s), sending text instead", chat_id, e)
    for text in post.fallback:
        await bot.send_message(chat_id, text, reply_markup=reply_markup)


async def deliver(
    bot: Bot, db: Storage, chat_id: int, posts: list[Post], reply_markup: ReplyKeyboardMarkup | None = None
) -> None:
    """Send `posts` in order. Chats that are gone are forgotten, and one
    failing chat never raises, so the caller can go on to the next one."""
    for post in posts:
        for _ in range(3):
            try:
                await send(bot, chat_id, post, reply_markup)
                break
            except TelegramRetryAfter as e:
                await asyncio.sleep(e.retry_after)
            except TelegramMigrateToChat as e:
                log.info("chat %s became supergroup %s", chat_id, e.migrate_to_chat_id)
                db.move_chat(chat_id, e.migrate_to_chat_id)
                chat_id = e.migrate_to_chat_id
            except TelegramForbiddenError as e:
                # Blocked the bot, removed it from the group, or deleted their account.
                log.info("dropping chat %s: %s", chat_id, e)
                db.unsubscribe(chat_id)
                return
            except TelegramBadRequest as e:
                if "chat not found" in str(e).lower():
                    log.info("dropping chat %s: %s", chat_id, e)
                    db.unsubscribe(chat_id)
                else:
                    log.exception("could not send to chat %s", chat_id)
                return
            except Exception:
                log.exception("could not send to chat %s", chat_id)
                return
        else:
            log.warning("gave up sending to chat %s after repeated retries", chat_id)
            return
