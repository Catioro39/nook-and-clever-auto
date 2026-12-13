"""
Resilient Gemini API Client with Retry + Exponential Backoff + Automatic Model Fallback
and Telegram Alerting when primary models fail or rate-limit.

Uses pure `requests` against Google's official Generative Language REST API (zero fragile SDK drift).
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
from pathlib import Path

import requests

from agents.telegram_notifier import send_telegram

ROOT = Path(__file__).resolve().parent.parent
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"

DEFAULT_TEXT_MODELS = [
    "gemini-2.5-pro",
    "gemini-2.5-flash",
    "gemini-2.0-flash",
]

DEFAULT_IMAGE_MODELS = [
    "imagen-3.0-generate-002",
    "gemini-2.5-flash-image",
    "gemini-2.0-flash-exp-image-generation",
]


def _get_api_key() -> str:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if key:
        return key
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("GEMINI_API_KEY="):
                raw = line.split("=", 1)[1].strip().strip('"').strip("'")
                if raw and not raw.startswith("YOUR_"):
                    return raw
    return ""


def _parse_model_list(env_var: str, default: list[str]) -> list[str]:
    raw = os.environ.get(env_var, "").strip()
    if not raw:
        return list(default)
    return [m.strip() for m in raw.split(",") if m.strip()]


def _extract_json_block(text: str) -> dict:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


def generate_json_with_fallback(
    prompt: str,
    system_instruction: str = "",
    retries_per_model: int = 3,
) -> tuple[dict, str]:
    """
    Calls Gemini models in priority order with exponential backoff retries.
    Returns (parsed_json_dict, model_used).
    Sends a Telegram warning if fallback occurred, or error alert if all models fail.
    """
    api_key = _get_api_key()
    if not api_key:
        msg = "GEMINI_API_KEY não configurada. Adicione nos Secrets do GitHub ou no arquivo .env."
        send_telegram(msg, level="ERROR")
        raise RuntimeError(msg)

    models = _parse_model_list("GEMINI_TEXT_MODELS", DEFAULT_TEXT_MODELS)
    primary_model = models[0]
    errors: list[str] = []

    for model_idx, model in enumerate(models):
        url = f"{GEMINI_API_BASE}/models/{model}:generateContent?key={api_key}"
        payload: dict = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.7,
                "responseMimeType": "application/json",
            },
        }
        if system_instruction:
            payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}

        for attempt in range(1, retries_per_model + 1):
            try:
                resp = requests.post(url, json=payload, timeout=90)
                if resp.status_code in (429, 500, 502, 503, 504):
                    raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:180]}")
                if resp.status_code == 404:
                    # Model unavailable on this key/tier -> skip remaining retries for this model
                    errors.append(f"{model}: 404 Not Found")
                    break
                resp.raise_for_status()
                data = resp.json()
                text = data["candidates"][0]["content"]["parts"][0]["text"]
                parsed = _extract_json_block(text)

                if model_idx > 0:
                    send_telegram(
                        f"Modelo primário `{primary_model}` indisponível/instável.\n"
                        f"Fallback automático funcionou com `{model}` (tentativa {attempt}).",
                        level="WARN",
                    )
                return parsed, model
            except Exception as exc:
                err_msg = f"{model} (tentativa {attempt}/{retries_per_model}): {exc}"
                print(f"[GeminiClient] {err_msg}")
                errors.append(err_msg)
                if attempt < retries_per_model:
                    wait_s = 3 * (2 ** (attempt - 1))  # 3s, 6s, 12s
                    time.sleep(wait_s)

    summary = "\n".join(f"- {e}" for e in errors[-6:])
    send_telegram(
        f"Falha total ao gerar conteúdo no Gemini após tentar todos os modelos ({', '.join(models)}):\n{summary}",
        level="ERROR",
    )
    raise RuntimeError(f"All Gemini text models failed: {errors}")


def generate_image_with_fallback(
    prompt: str,
    output_path: Path,
    retries_per_model: int = 2,
) -> tuple[bool, str]:
    """
    Generates a vertical 2:3 editorial photo using Imagen 3 or Gemini Image models,
    with retries and model fallback. Returns (success, model_used_or_reason).
    """
    api_key = _get_api_key()
    if not api_key:
        return False, "missing_api_key"

    models = _parse_model_list("GEMINI_IMAGE_MODELS", DEFAULT_IMAGE_MODELS)
    errors: list[str] = []

    for model in models:
        for attempt in range(1, retries_per_model + 1):
            try:
                if model.startswith("imagen-"):
                    url = f"{GEMINI_API_BASE}/models/{model}:predict?key={api_key}"
                    payload = {
                        "instances": [{"prompt": prompt}],
                        "parameters": {
                            "sampleCount": 1,
                            "aspectRatio": "3:4",
                            "outputOptions": {"mimeType": "image/jpeg"},
                        },
                    }
                    resp = requests.post(url, json=payload, timeout=90)
                    if resp.status_code == 404:
                        errors.append(f"{model}: 404")
                        break
                    resp.raise_for_status()
                    b64 = resp.json()["predictions"][0]["bytesBase64Encoded"]
                else:
                    url = f"{GEMINI_API_BASE}/models/{model}:generateContent?key={api_key}"
                    payload = {
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]},
                    }
                    resp = requests.post(url, json=payload, timeout=90)
                    if resp.status_code == 404:
                        errors.append(f"{model}: 404")
                        break
                    resp.raise_for_status()
                    parts = resp.json()["candidates"][0]["content"]["parts"]
                    b64 = next(
                        p["inlineData"]["data"]
                        for p in parts
                        if "inlineData" in p and p["inlineData"].get("data")
                    )

                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_bytes(base64.b64decode(b64))
                return True, model
            except Exception as exc:
                err_msg = f"{model} (tentativa {attempt}): {exc}"
                print(f"[GeminiImage] {err_msg}")
                errors.append(err_msg)
                if attempt < retries_per_model:
                    time.sleep(4 * attempt)

    send_telegram(
        f"Nenhum modelo de imagem Gemini/Imagen respondeu para `{output_path.name}`. "
        f"Usando foto editorial reserva da biblioteca para não travar a semana.\nDetalhes: {errors[-1] if errors else 'n/a'}",
        level="WARN",
    )
    return False, "fallback_library_photo"


def generate_vision_json_with_fallback(
    prompt: str,
    image_path: Path,
    system_instruction: str = "",
    retries_per_model: int = 2,
) -> tuple[dict, str]:
    """
    Multimodal Gemini Vision call (image + text -> strict JSON audit) with retry & model fallback.
    Used by the QA & Vision Verifier agent to confirm a photo actually matches the DIY guide.
    """
    api_key = _get_api_key()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY missing for multimodal vision check")

    ext = image_path.suffix.lower().lstrip(".")
    mime = "image/jpeg" if ext in ("jpg", "jpeg") else f"image/{ext}"
    img_b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")

    models = _parse_model_list("GEMINI_TEXT_MODELS", DEFAULT_TEXT_MODELS)
    errors: list[str] = []

    for model in models:
        url = f"{GEMINI_API_BASE}/models/{model}:generateContent?key={api_key}"
        payload: dict = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"inlineData": {"mimeType": mime, "data": img_b64}},
                        {"text": prompt},
                    ],
                }
            ],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json",
            },
        }
        if system_instruction:
            payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}

        for attempt in range(1, retries_per_model + 1):
            try:
                resp = requests.post(url, json=payload, timeout=90)
                if resp.status_code in (429, 500, 502, 503, 504):
                    raise RuntimeError(f"HTTP {resp.status_code}")
                if resp.status_code == 404:
                    errors.append(f"{model}: 404")
                    break
                resp.raise_for_status()
                text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                return _extract_json_block(text), model
            except Exception as exc:
                errors.append(f"{model} (try {attempt}): {exc}")
                if attempt < retries_per_model:
                    time.sleep(3 * attempt)

    raise RuntimeError(f"All Gemini vision models failed: {errors}")
