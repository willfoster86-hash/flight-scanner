"""Sends messages to Telegram and/or email. Each is used only if its secrets are set."""
from __future__ import annotations

import html
import os
import smtplib
import ssl
from email.message import EmailMessage

import requests

from .history import History

TELEGRAM_API = "https://api.telegram.org/bot{token}/{method}"


def esc(text) -> str:
    return html.escape(str(text), quote=False)


class Notifier:
    """Sends a message (written in simple Telegram HTML) to every channel that is set up."""

    def __init__(self, history: History, dry_run: bool = False):
        self.history = history
        self.dry_run = dry_run
        self.tg_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        self.tg_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip() or (history.get_meta("telegram_chat_id") or "")
        self.smtp_host = os.environ.get("SMTP_HOST", "").strip()
        self.smtp_user = os.environ.get("SMTP_USER", "").strip()
        self.smtp_password = os.environ.get("SMTP_PASSWORD", "")
        self.email_to = os.environ.get("EMAIL_TO", "").strip() or self.smtp_user
        self.sent_to: list[str] = []

    @property
    def channels(self) -> list[str]:
        out = []
        if self.tg_token:
            out.append("Telegram")
        if self.smtp_host and self.smtp_user and self.smtp_password:
            out.append("email")
        return out

    def send(self, subject: str, body_html: str) -> None:
        print(f"\n===== {subject} =====\n{body_html}\n")
        if self.dry_run:
            return
        if self.tg_token:
            self._telegram(body_html)
        if "email" in self.channels:
            self._email(subject, body_html)

    # --- Telegram ---------------------------------------------------------
    def _tg(self, method: str, **payload):
        url = TELEGRAM_API.format(token=self.tg_token, method=method)
        resp = requests.post(url, json=payload, timeout=30)
        data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
        if not data.get("ok"):
            raise RuntimeError(f"Telegram {method} failed: {data.get('description') or resp.status_code}")
        return data["result"]

    def find_telegram_chat(self) -> str | None:
        """Finds your chat number from the last message you sent the bot, and remembers it."""
        updates = self._tg("getUpdates", limit=100)
        for upd in reversed(updates):
            msg = upd.get("message") or upd.get("my_chat_member") or {}
            chat = msg.get("chat") or {}
            if chat.get("id"):
                self.tg_chat = str(chat["id"])
                self.history.set_meta("telegram_chat_id", self.tg_chat)
                print(f"Found Telegram chat {self.tg_chat} and saved it.")
                return self.tg_chat
        return None

    def _telegram(self, body_html: str) -> None:
        try:
            if not self.tg_chat and not self.find_telegram_chat():
                print("Telegram: no chat found yet. Open your bot in Telegram and send it any message, then run again.")
                return
            self._tg("sendMessage", chat_id=self.tg_chat, text=body_html[:4000],
                     parse_mode="HTML", disable_web_page_preview=True)
            self.sent_to.append("Telegram")
        except Exception as exc:
            print(f"Telegram: could not send ({exc})")

    # --- Email --------------------------------------------------------------
    def _email(self, subject: str, body_html: str) -> None:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = self.smtp_user
        msg["To"] = self.email_to
        plain = html.unescape(body_html.replace("<b>", "").replace("</b>", "").replace("<i>", "").replace("</i>", ""))
        msg.set_content(plain)
        msg.add_alternative(f"<html><body style='font-family:sans-serif'>{body_html.replace(chr(10), '<br>')}</body></html>", subtype="html")
        port = int(os.environ.get("SMTP_PORT", "465"))
        try:
            if port == 465:
                with smtplib.SMTP_SSL(self.smtp_host, port, context=ssl.create_default_context(), timeout=30) as s:
                    s.login(self.smtp_user, self.smtp_password)
                    s.send_message(msg)
            else:
                with smtplib.SMTP(self.smtp_host, port, timeout=30) as s:
                    s.starttls(context=ssl.create_default_context())
                    s.login(self.smtp_user, self.smtp_password)
                    s.send_message(msg)
            self.sent_to.append("email")
        except Exception as exc:
            print(f"Email: could not send ({exc.__class__.__name__})")
