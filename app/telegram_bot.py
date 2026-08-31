"""
Telegram client wrapper.

Uses python-telegram-bot v21 (async). Handles:
  * lazy bot creation from the token in .env
  * retry with exponential backoff on network errors
  * respect for Telegram's own RetryAfter flood-control hints
  * a conservative per-minute send budget (~20 messages/min per channel)
  * DRY_RUN mode that logs the post instead of sending it
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

from telegram import Bot
from telegram.constants import ParseMode
from telegram.error import BadRequest, Forbidden, InvalidToken, NetworkError, RetryAfter, TimedOut

from app.config import get_settings
from app.formatter import TELEGRAM_MAX_CHARS
from app.logging_config import get_logger

logger = get_logger(__name__)

# Telegram allows ~20 messages/minute to the same chat. Stay under it.
MAX_MESSAGES_PER_MINUTE = 18


class TelegramPostError(RuntimeError):
    """Raised when a message could not be delivered."""


@dataclass
class SendResult:
    ok: bool
    message_id: int | None = None
    error: str = ""
    dry_run: bool = False


def _parse_mode(value: str) -> str:
    return ParseMode.MARKDOWN_V2 if value.upper().startswith("MARKDOWN") else ParseMode.HTML


class TelegramPoster:
    """Thin, rate-limit-aware wrapper around a single Bot instance."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self._bot: Bot | None = None
        self._send_times: list[float] = []

    # ------------------------------------------------------------------
    @property
    def bot(self) -> Bot:
        if self._bot is None:
            if not self.settings.telegram_bot_token:
                raise TelegramPostError("TELEGRAM_BOT_TOKEN is not set")
            try:
                self._bot = Bot(token=self.settings.telegram_bot_token)
            except InvalidToken as exc:  # pragma: no cover - config error
                raise TelegramPostError(f"Invalid TELEGRAM_BOT_TOKEN: {exc}") from exc
        return self._bot

    # ------------------------------------------------------------------
    async def _respect_rate_limit(self) -> None:
        """Sliding-window throttle so we never trip Telegram's flood limits."""
        now = time.monotonic()
        self._send_times = [t for t in self._send_times if now - t < 60]
        if len(self._send_times) >= MAX_MESSAGES_PER_MINUTE:
            wait_for = 60 - (now - self._send_times[0]) + 0.5
            logger.warning("Local rate limit reached; sleeping %.1fs", wait_for)
            await asyncio.sleep(max(0.0, wait_for))
            self._send_times = []
        self._send_times.append(time.monotonic())

    # ------------------------------------------------------------------
    async def send_message(self, text: str, chat_id: str | None = None) -> SendResult:
        """Send one message with retries. Never raises for expected failures."""
        chat = chat_id or self.settings.telegram_channel_id
        if not chat:
            return SendResult(False, error="TELEGRAM_CHANNEL_ID is not set")

        if len(text) > TELEGRAM_MAX_CHARS:
            logger.warning("Message too long (%d chars); truncating", len(text))
            text = text[: TELEGRAM_MAX_CHARS - 4] + "\n..."

        if self.settings.dry_run:
            logger.info("[DRY_RUN] Would post to %s:\n%s", chat, text)
            return SendResult(True, message_id=None, dry_run=True)

        attempts = max(1, self.settings.max_retries)
        delay = self.settings.retry_base_delay_seconds
        last_error = ""

        for attempt in range(1, attempts + 1):
            try:
                await self._respect_rate_limit()
                message = await self.bot.send_message(
                    chat_id=chat,
                    text=text,
                    parse_mode=_parse_mode(self.settings.telegram_parse_mode),
                    disable_web_page_preview=self.settings.disable_web_page_preview,
                )
                logger.info("Posted message %s to %s", message.message_id, chat)
                return SendResult(True, message_id=message.message_id)

            except RetryAfter as exc:
                wait_for = float(getattr(exc, "retry_after", delay)) + 1
                last_error = f"flood control: retry after {wait_for:.0f}s"
                logger.warning("Telegram flood control; sleeping %.0fs", wait_for)
                await asyncio.sleep(wait_for)

            except (TimedOut, NetworkError) as exc:
                last_error = f"network error: {exc}"
                if attempt < attempts:
                    sleep_for = delay * (2 ** (attempt - 1))
                    logger.warning(
                        "Telegram send failed (attempt %d/%d): %s - retrying in %.1fs",
                        attempt, attempts, exc, sleep_for,
                    )
                    await asyncio.sleep(sleep_for)

            except Forbidden as exc:
                # Bot removed from the channel / not an admin - retrying won't help.
                logger.error("Telegram rejected the post (permissions): %s", exc)
                return SendResult(False, error=f"forbidden: {exc}")

            except BadRequest as exc:
                # Almost always malformed markup - surface it, don't retry blindly.
                logger.error("Telegram BadRequest: %s", exc)
                return SendResult(False, error=f"bad request: {exc}")

            except Exception as exc:  # noqa: BLE001 - defensive
                last_error = f"unexpected error: {exc}"
                logger.error("Unexpected Telegram error: %s", exc, exc_info=True)
                if attempt < attempts:
                    await asyncio.sleep(delay * (2 ** (attempt - 1)))

        return SendResult(False, error=last_error or "unknown error")

    # ------------------------------------------------------------------
    async def verify(self) -> dict:
        """Sanity-check token + channel access at startup."""
        if self.settings.dry_run:
            return {"ok": True, "dry_run": True, "bot": None, "chat": None}
        me = await self.bot.get_me()
        info: dict = {"ok": True, "bot": me.username, "chat": None, "dry_run": False}
        try:
            chat = await self.bot.get_chat(self.settings.telegram_channel_id)
            info["chat"] = chat.username or chat.title or str(chat.id)
        except Exception as exc:  # noqa: BLE001 - non-fatal at startup
            info["ok"] = False
            info["error"] = str(exc)
            logger.warning("Could not read channel %s: %s", self.settings.telegram_channel_id, exc)
        return info

    async def close(self) -> None:
        if self._bot is not None:
            try:
                await self._bot.shutdown()
            except Exception:  # noqa: BLE001 - shutdown is best-effort
                pass


_poster: TelegramPoster | None = None


def get_poster() -> TelegramPoster:
    global _poster
    if _poster is None:
        _poster = TelegramPoster()
    return _poster
