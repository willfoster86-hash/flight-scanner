"""Sends messages to Telegram and/or email. Each is used only if its secrets are set."""
from __future__ import annotations

import html
import os
import re
import smtplib
import ssl
from email.message import EmailMessage

import requests

from .history import History

TELEGRAM_API = "https://api.telegram.org/bot{token}/{method}"
RESEND_API = "https://api.resend.com/emails"
# Resend's shared test sender. It can only send to the address you signed up to Resend with,
# which is exactly what we want here, and it needs no domain of your own.
RESEND_FROM = "Flight Scanner <onboarding@resend.dev>"


def esc(text) -> str:
    return html.escape(str(text), quote=False)


class Notifier:
    """Sends a message (written in simple Telegram HTML) to every channel that is set up."""

    def __init__(self, history: History, dry_run: bool = False):
        self.history = history
        self.dry_run = dry_run
        self.tg_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        self.tg_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        self.tg_chat_found = False
        self.smtp_host = os.environ.get("SMTP_HOST", "").strip()
        self.smtp_user = os.environ.get("SMTP_USER", "").strip()
        self.smtp_password = os.environ.get("SMTP_PASSWORD", "")
        self.resend_key = os.environ.get("RESEND_API_KEY", "").strip()
        self.email_to = os.environ.get("EMAIL_TO", "").strip() or self.smtp_user
        self.sent_to: list[str] = []

    @property
    def channels(self) -> list[str]:
        out = []
        if self.tg_token:
            out.append("Telegram")
        if (self.resend_key and self.email_to) or (self.smtp_host and self.smtp_user and self.smtp_password):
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
        """Finds your chat from the last message you sent the bot.

        The chat number is not saved or printed, because this project's files and
        run logs are public. The first message tells you the number instead, so
        you can store it as the TELEGRAM_CHAT_ID secret.
        """
        updates = self._tg("getUpdates", limit=100)
        for upd in reversed(updates):
            msg = upd.get("message") or upd.get("my_chat_member") or {}
            chat = msg.get("chat") or {}
            if chat.get("id"):
                self.tg_chat = str(chat["id"])
                self.tg_chat_found = True
                print("Found your Telegram chat.")
                return self.tg_chat
        return None

    def _telegram(self, body_html: str) -> None:
        try:
            if not self.tg_chat and not self.find_telegram_chat():
                print("Telegram: no chat found yet. Open your bot in Telegram and send it any message, then run again.")
                return
            if self.tg_chat_found:
                body_html += (f"\n\n<i>Setup tip: add a GitHub secret named TELEGRAM_CHAT_ID with the value "
                              f"{esc(self.tg_chat)} so I can always find this chat.</i>")
            self._tg("sendMessage", chat_id=self.tg_chat, text=body_html[:4000],
                     parse_mode="HTML", disable_web_page_preview=True)
            self.sent_to.append("Telegram")
        except Exception as exc:
            print(f"Telegram: could not send ({exc})")

    # --- Email --------------------------------------------------------------
    @staticmethod
    def _email_bodies(body_html: str) -> tuple[str, str]:
        with_urls = re.sub(r'<a href="([^"]*)">([^<]*)</a>', r"\2: \1", body_html)
        plain = html.unescape(re.sub(r"<[^>]+>", "", with_urls))
        rich = (
            "<html><body style='font-family:system-ui,sans-serif;font-size:15px;line-height:1.5'>"
            + body_html.replace("\n", "<br>")
            + "</body></html>"
        )
        return plain, rich

    def _email(self, subject: str, body_html: str) -> None:
        if self.resend_key and self.email_to:
            self._resend(subject, body_html)
        else:
            self._smtp(subject, body_html)

    def _resend(self, subject: str, body_html: str) -> None:
        plain, rich = self._email_bodies(body_html)
        try:
            resp = requests.post(
                RESEND_API,
                headers={"Authorization": f"Bearer {self.resend_key}"},
                json={"from": RESEND_FROM, "to": [self.email_to], "subject": subject, "html": rich, "text": plain},
                timeout=30,
            )
            if resp.status_code >= 300:
                try:
                    reason = resp.json().get("message", "")
                except ValueError:
                    reason = ""
                print(f"Email: Resend refused it (HTTP {resp.status_code}) {reason}")
                return
            self.sent_to.append("email")
        except requests.RequestException as exc:
            print(f"Email: could not reach Resend ({exc.__class__.__name__})")

    def _smtp(self, subject: str, body_html: str) -> None:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = self.smtp_user
        msg["To"] = self.email_to
        plain, rich = self._email_bodies(body_html)
        msg.set_content(plain)
        msg.add_alternative(rich, subtype="html")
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
