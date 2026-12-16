"""
Telegram Remote Control for Nook & Clever Autonomous Cloud Crew.
Zero-dependency (Python stdlib only) so GitHub Actions can evaluate Telegram commands
in <1 second BEFORE installing Playwright/Chromium/FFmpeg.

Reads TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from environment or local .env.
Updates config/autopilot.json and enforces pause gates for 'weekly' and 'daily' workflows.

Supported commands (from the authorized chat only):
  /pausar          - Pauses both weekly guide generation and daily API publishing
  /pausar_semanal  - Pauses only the weekly guide/pin factory
  /pausar_pins     - Pauses only the daily Pinterest API publisher
  /retomar         - Resumes all paused automations
  /status          - Reports current autopilot state and published guide count
  /ajuda           - Shows available commands
"""

from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AUTOPILOT_PATH = ROOT / "config" / "autopilot.json"
CONTENT_DIR = ROOT / "content" / "projects"

DEFAULT_STATE = {
    "paused": False,
    "pause_weekly": False,
    "pause_daily_publish": False,
    "last_update_id": 0,
    "updated_at_utc": "",
    "updated_by_command": "",
}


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


def load_state(path: Path = AUTOPILOT_PATH) -> dict:
    if not path.exists():
        return dict(DEFAULT_STATE)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        merged = dict(DEFAULT_STATE)
        merged.update(data)
        return merged
    except Exception:
        return dict(DEFAULT_STATE)


def save_state(state: dict, path: Path = AUTOPILOT_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _tg_call(token: str, method: str, payload: dict | None = None) -> dict | None:
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        print(f"[TelegramControl] API call '{method}' failed: {exc}")
        return None


def send_reply(token: str, chat_id: str, text: str) -> bool:
    if not token or not chat_id:
        return False
    res = _tg_call(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": text[:4000],
            "disable_web_page_preview": True,
        },
    )
    return bool(res and res.get("ok"))


def _format_status(state: dict) -> str:
    guides_count = len(list(CONTENT_DIR.glob("*.json"))) if CONTENT_DIR.exists() else 0
    reserve_dir = ROOT / "content" / "reserve"
    reserve_count = len(list(reserve_dir.glob("*.json"))) if reserve_dir.exists() else 0
    g_status = "⏸️ PAUSADO" if state.get("paused") else "▶️ ATIVO"
    w_status = "⏸️ PAUSADO" if (state.get("paused") or state.get("pause_weekly")) else "▶️ ATIVO"
    d_status = "⏸️ PAUSADO" if (state.get("paused") or state.get("pause_daily_publish")) else "▶️ ATIVO"
    updated = state.get("updated_at_utc") or "nunca alterado"
    last_cmd = state.get("updated_by_command") or "nenhum"
    return (
        "Nook & Clever — Status do Autopilot\n\n"
        f"• Geral: {g_status}\n"
        f"• Fábrica Semanal (Guias): {w_status}\n"
        f"• Publicador Diário (API): {d_status}\n"
        f"• Guias publicados no site: {guides_count}\n"
        f"• Guias no Cofre Reserva: {reserve_count}\n"
        f"• Último comando: {last_cmd} ({updated})\n\n"
        "Obs.: O RSS Auto-Publish dentro do Pinterest precisa ser pausado lá nas configurações da sua conta Pinterest."
    )


def _help_text() -> str:
    return (
        "Comandos do Nook & Clever Crew:\n\n"
        "/pausar — Pausa fábrica semanal + publicador diário\n"
        "/pausar_semanal — Pausa só a geração semanal de guias\n"
        "/pausar_pins — Pausa só a postagem diária via API\n"
        "/retomar — Reativa todas as automações\n"
        "/status — Mostra o estado atual do autopilot\n"
        "/ajuda — Lista estes comandos\n\n"
        "Nota: O comando entra em vigor automaticamente na próxima checagem do GitHub Actions."
    )


def apply_command(cmd: str, state: dict) -> tuple[bool, str | None]:
    """
    Mutates state in-place for a recognized command.
    Returns (changed_pause_flag, reply_message).
    """
    norm = cmd.strip().split()[0].split("@")[0].lower() if cmd.strip() else ""
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    if norm in {"/pausar", "/pause", "/stop"}:
        state["paused"] = True
        state["updated_at_utc"] = now_iso
        state["updated_by_command"] = norm
        return True, (
            "⏸️ Autopilot PAUSADO.\n\n"
            "As automações semanais e diárias vão pular a execução até você enviar /retomar."
        )

    if norm in {"/pausar_semanal", "/pause_weekly"}:
        state["pause_weekly"] = True
        state["updated_at_utc"] = now_iso
        state["updated_by_command"] = norm
        return True, "⏸️ Fábrica Semanal PAUSADA. O publicador diário continua normal."

    if norm in {"/pausar_pins", "/pause_pins"}:
        state["pause_daily_publish"] = True
        state["updated_at_utc"] = now_iso
        state["updated_by_command"] = norm
        return True, "⏸️ Publicador Diário (API) PAUSADO. A fábrica semanal continua normal."

    if norm in {"/retomar", "/resume", "/ativar"}:
        state["paused"] = False
        state["pause_weekly"] = False
        state["pause_daily_publish"] = False
        state["updated_at_utc"] = now_iso
        state["updated_by_command"] = norm
        return True, "▶️ Autopilot RETOMADO! Todos os agendamentos voltaram ao normal."

    if norm in {"/status"}:
        return False, _format_status(state)

    if norm in {"/ajuda", "/help", "/start"}:
        return False, _help_text()

    return False, None


def sync_telegram_commands(state_path: Path = AUTOPILOT_PATH) -> tuple[dict, list[str]]:
    """
    Poll Telegram getUpdates for new commands from the authorized chat_id,
    apply them in order, save state if changed, and reply to each recognized command.
    """
    state = load_state(state_path)
    token = _get_env("TELEGRAM_BOT_TOKEN")
    chat_id = _get_env("TELEGRAM_CHAT_ID")
    applied: list[str] = []

    if not token or not chat_id:
        print("[TelegramControl] TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not configured; using local state.")
        return state, applied

    offset = int(state.get("last_update_id") or 0) + 1
    query = urllib.parse.urlencode({"offset": offset, "timeout": 0, "limit": 50})
    resp = _tg_call(token, f"getUpdates?{query}")
    if not resp or not resp.get("ok"):
        return state, applied

    updates = resp.get("result") or []
    max_uid = int(state.get("last_update_id") or 0)
    last_reply: str | None = None

    for upd in sorted(updates, key=lambda u: u.get("update_id", 0)):
        uid = int(upd.get("update_id", 0))
        if uid > max_uid:
            max_uid = uid

        msg = upd.get("message") or upd.get("edited_message") or {}
        sender_chat_id = str((msg.get("chat") or {}).get("id", ""))
        text = (msg.get("text") or "").strip()

        if sender_chat_id != str(chat_id) or not text.startswith("/"):
            continue

        _, reply = apply_command(text, state)
        if reply:
            applied.append(text.split()[0].lower())
            last_reply = reply

    state_changed = max_uid > int(state.get("last_update_id") or 0) or bool(applied)
    if state_changed:
        state["last_update_id"] = max_uid
        save_state(state, state_path)

    if last_reply:
        send_reply(token, chat_id, last_reply)

    return state, applied


def is_gate_open(gate: str, state: dict) -> bool:
    if state.get("paused"):
        return False
    if gate == "weekly" and state.get("pause_weekly"):
        return False
    if gate == "daily" and state.get("pause_daily_publish"):
        return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Telegram remote pause/resume gate for Nook & Clever")
    parser.add_argument("--sync", action="store_true", help="Only sync Telegram commands and reply")
    parser.add_argument(
        "--gate",
        choices=["weekly", "daily"],
        help="Evaluate whether the given workflow should run and write GITHUB_OUTPUT",
    )
    args = parser.parse_args()

    state, applied = sync_telegram_commands()
    print(f"[TelegramControl] Commands applied: {applied or 'none'} | State: paused={state['paused']}, weekly={state['pause_weekly']}, daily={state['pause_daily_publish']}")

    should_run = True
    if args.gate:
        should_run = is_gate_open(args.gate, state)
        if not should_run:
            print(f"[TelegramControl] Gate '{args.gate}' is PAUSED. Skipping workflow execution.")
        else:
            print(f"[TelegramControl] Gate '{args.gate}' is OPEN. Proceeding.")

    gh_output = os.environ.get("GITHUB_OUTPUT", "").strip()
    if gh_output:
        with open(gh_output, "a", encoding="utf-8") as fh:
            fh.write(f"should_run={'true' if should_run else 'false'}\n")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
