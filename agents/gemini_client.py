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
    "gemini-3-pro-image-preview",
    "gemini-2.5-flash-image",
    "gemini-2.0-flash-exp-image-generation",
    "imagen-3.0-generate-002",
]

# Primary Nano Banana retry waits (seconds): immediate retry (5s) -> 1 min (60s) -> 2 min (120s)
DEFAULT_PRIMARY_IMAGE_RETRY_DELAYS = [5, 60, 120]


def _sanitize_error(exc: Exception, max_len: int = 160) -> str:
    """Strip API keys from exception text before logging or sending to Telegram."""
    msg = re.sub(r"([?&]key=)[^&\s'\"]+", r"\1***", str(exc))
    return msg[:max_len]


def discover_live_models(api_key: str) -> tuple[list[str], list[str]]:
    """
    Query Google's /v1beta/models endpoint so the client NEVER breaks when model
    versions roll forward (e.g. Gemini 2.5 -> 3.0 -> 4.0 or Imagen 3 -> 4).
    Returns (text_models_ranked, image_models_ranked).
    """
    try:
        resp = requests.get(f"{GEMINI_API_BASE}/models?key={api_key}&pageSize=100", timeout=20)
        resp.raise_for_status()
        raw_models = resp.json().get("models", [])
    except Exception as exc:
        print(f"[GeminiClient] Live model discovery failed: {exc}")
        return [], []

    text_models: list[str] = []
    image_models: list[str] = []
    skip_tokens = ("embedding", "aqa", "tts", "audio", "robotics", "veo", "lyria", "learnlm")

    for m in raw_models:
        name = m.get("name", "").replace("models/", "").strip()
        methods = m.get("supportedGenerationMethods", [])
        low = name.lower()
        if not name or any(tok in low for tok in skip_tokens):
            continue
        if ("imagen" in low and "predict" in methods) or ("image" in low and "generateContent" in methods):
            image_models.append(name)
        elif low.startswith("gemini") and "generateContent" in methods and "image" not in low:
            text_models.append(name)

    def text_rank(m: str) -> tuple:
        low = m.lower()
        # Prefer newer versions first, prefer flash/pro stable over exp/preview
        ver = re.search(r"gemini-(\d+(?:\.\d+)?)", low)
        v_num = float(ver.group(1)) if ver else 0.0
        is_pro = 1 if "pro" in low else 0
        is_flash = 1 if "flash" in low and "lite" not in low else 0
        is_exp = 1 if ("exp" in low or "preview" in low) else 0
        return (-v_num, is_exp, -(is_pro * 2 + is_flash), m)

    def img_rank(m: str) -> tuple:
        low = m.lower()
        # Prefer Nano Banana (gemini-*-image*) newest version first, then Imagen newest version
        is_nano_banana = 0 if ("gemini" in low and "image" in low) else 1
        ver = re.search(r"(?:gemini|imagen)-(\d+(?:\.\d+)?)", low)
        v_num = float(ver.group(1)) if ver else 0.0
        is_pro = 1 if "pro" in low else 0
        return (is_nano_banana, -v_num, -is_pro, m)

    text_models.sort(key=text_rank)
    image_models.sort(key=img_rank)
    if text_models:
        print(f"[GeminiClient] Discovered live text models: {text_models[:6]}")
    if image_models:
        print(f"[GeminiClient] Discovered live image models: {image_models[:4]}")
    return text_models, image_models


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

    discovered_text, _ = discover_live_models(api_key)
    env_or_default = _parse_model_list("GEMINI_TEXT_MODELS", DEFAULT_TEXT_MODELS)
    models: list[str] = []
    for dm in discovered_text + env_or_default:
        if dm not in models:
            models.append(dm)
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


def _parse_int_list(env_var: str, default: list[int]) -> list[int]:
    raw = os.environ.get(env_var, "").strip()
    if not raw:
        return list(default)
    vals = []
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            vals.append(int(part))
    return vals or list(default)


def _generate_via_pollinations_flux(prompt: str, output_path: Path) -> bool:
    """Free zero-key Flux 2:3 vertical fallback when Gemini/Imagen free tier has 0 image quota."""
    from urllib.parse import quote
    clean_prompt = re.sub(r"\s+", " ", prompt).strip()[:420]
    url = (
        f"https://image.pollinations.ai/prompt/{quote(clean_prompt)}"
        f"?width=1000&height=1500&model=flux&nologo=true&enhance=true"
    )
    for attempt in range(1, 3):
        try:
            resp = requests.get(url, timeout=90, headers={"User-Agent": "NookAndCleverCrew/2.0"})
            resp.raise_for_status()
            if len(resp.content) > 15_000 and resp.headers.get("Content-Type", "").startswith("image/"):
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_bytes(resp.content)
                return True
        except Exception as exc:
            print(f"[PollinationsFlux] attempt {attempt} failed: {exc}")
            time.sleep(4)
    return False


def generate_image_with_fallback(
    prompt: str,
    output_path: Path,
    retries_per_model: int = 2,
    fast_retry: bool = False,
) -> tuple[bool, str]:
    """
    Generates a vertical 2:3 editorial photo prioritizing the newest live Nano Banana
    (`gemini-*-image*`) model first.
    For the primary live model (when fast_retry=False):
      - Attempt 1: immediate
      - Attempt 2: immediate retry (5s)
      - Attempt 3: wait 1 minute (60s)
      - Attempt 4: wait 2 minutes (120s)
    If Google returns a hard 0-quota/billing error, skips waiting immediately and
    falls back to the next model -> free Pollinations Flux -> library fallback.
    """
    api_key = _get_api_key()
    if not api_key:
        return False, "missing_api_key"

    _, discovered_img = discover_live_models(api_key)
    env_or_default = _parse_model_list("GEMINI_IMAGE_MODELS", DEFAULT_IMAGE_MODELS)
    models: list[str] = []
    for m in discovered_img + env_or_default:
        if m not in models:
            models.append(m)

    primary_delays = [5] if fast_retry else _parse_int_list("GEMINI_IMAGE_RETRY_DELAYS", DEFAULT_PRIMARY_IMAGE_RETRY_DELAYS)
    errors: list[str] = []
    primary_tried_live = False

    for model in models:
        is_primary_candidate = not primary_tried_live
        delays = primary_delays if is_primary_candidate else [4] * max(0, retries_per_model - 1)
        total_attempts = 1 + len(delays)

        for attempt in range(1, total_attempts + 1):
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
                    primary_tried_live = True
                    if resp.status_code == 429 and ("limit: 0" in resp.text.lower() or "free_tier" in resp.text.lower()):
                        errors.append(f"{model}: free-tier quota 0")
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
                    primary_tried_live = True
                    if resp.status_code == 429 and ("limit: 0" in resp.text.lower() or "free_tier" in resp.text.lower()):
                        errors.append(f"{model}: free-tier quota 0")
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
                if not is_primary_candidate:
                    send_telegram(
                        f"Modelo principal de imagem indisponível; foto `{output_path.name}` gerada via fallback `{model}`.",
                        level="WARN",
                    )
                return True, model
            except Exception as exc:
                short_err = _sanitize_error(exc)
                err_msg = f"{model} (tentativa {attempt}/{total_attempts}): {short_err}"
                print(f"[GeminiImage] {err_msg}")
                errors.append(err_msg)
                if attempt < total_attempts:
                    wait_s = delays[attempt - 1]
                    if wait_s >= 60:
                        mins = round(wait_s / 60)
                        send_telegram(
                            f"Nano Banana (`{model}`) falhou na tentativa {attempt}/{total_attempts} para `{output_path.name}`.\n"
                            f"Motivo: `{short_err}`\n"
                            f"Aguardando *{mins} min* para tentar novamente antes de trocar de modelo.",
                            level="WARN",
                        )
                    print(f"[GeminiImage] Waiting {wait_s}s before retry {attempt + 1}/{total_attempts} on {model}...")
                    time.sleep(wait_s)

    primary_err = errors[0] if errors else "n/a"
    last_err = errors[-1] if errors else "n/a"
    err_summary = primary_err if primary_err == last_err else f"{primary_err} | {last_err}"

    # Free Flux fallback so weekly guides still get unique on-topic photography even on Gemini free tier
    if _generate_via_pollinations_flux(prompt, output_path):
        send_telegram(
            f"Gemini/Nano Banana sem cota de imagem para `{output_path.name}`.\n"
            f"Foto exclusiva gerada via fallback gratuito `pollinations-flux` (será auditada pelo Agente QA).\n"
            f"Detalhes: `{err_summary}`",
            level="WARN",
        )
        return True, "pollinations-flux"

    send_telegram(
        f"Nenhum modelo de imagem respondeu para `{output_path.name}`. "
        f"Usando foto editorial reserva da biblioteca.\nDetalhes: `{err_summary}`",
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

    discovered_text, _ = discover_live_models(api_key)
    env_or_default = _parse_model_list("GEMINI_TEXT_MODELS", DEFAULT_TEXT_MODELS)
    models: list[str] = []
    for dm in discovered_text + env_or_default:
        if dm not in models:
            models.append(dm)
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
