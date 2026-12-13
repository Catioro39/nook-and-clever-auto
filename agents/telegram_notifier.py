"""
Telegram Bot Notifier for Nook & Clever Autonomous Cloud Crew.
Sends concise status reports, model-fallback warnings, publish confirmations,
and error alerts via the official Telegram Bot API.
Reads TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from environment or local .env.
"""

from __future__ import annotations

import os
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent


def _get_env(key: str) -> str:
    val = os.environ.get(key, "").strip()
    if val:
        return val
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith(f"{key}="):
                raw = line.split("=", 1)[1].strip().strip('"').strip("'")
                if raw and not raw.startswith("YOUR_"):
                    return raw
    return ""


def send_telegram(message: str, level: str = "INFO") -> bool:
    """
    Send a message to Telegram. Never raises if credentials are missing or network fails
    so notifications cannot crash the main pipeline.
    level: INFO | WARN | ERROR | SUCCESS
    """
    token = _get_env("TELEGRAM_BOT_TOKEN")
    chat_id = _get_env("TELEGRAM_CHAT_ID")
    icons = {"INFO": "ℹ️", "WARN": "⚠️", "ERROR": "🚨", "SUCCESS": "✅"}
    prefix = icons.get(level.upper(), "ℹ️")
    formatted = f"{prefix} *Nook & Clever Crew*\n\n{message}"

    if not token or not chat_id:
        print(f"[Telegram] Skipped (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set). Preview:\n{formatted}\n")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        resp = requests.post(
            url,
            json={
                "chat_id": chat_id,
                "text": formatted[:4000],
                "parse_mode": "Markdown",
                "disable_web_page_preview": True,
            },
            timeout=12,
        )
        if resp.status_code != 200:
            # Fallback without Markdown in case of unescaped special characters
            resp = requests.post(
                url,
                json={
                    "chat_id": chat_id,
                    "text": formatted.replace("*", "").replace("`", "")[:4000],
                    "disable_web_page_preview": True,
                },
                timeout=12,
            )
        if resp.status_code != 200:
            print(f"[Telegram] API returned HTTP {resp.status_code}: {resp.text[:300]}")
            return False
        print(f"[Telegram] Sent ({level}) notification to chat {chat_id}.")
        return True
    except Exception as exc:
        print(f"[Telegram] Failed to send notification: {exc}")
        return False
