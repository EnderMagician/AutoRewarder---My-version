"""LLM-backed search-query generation (bring-your-own-key).

Given a target count and a locale, ask a cloud LLM to produce fresh, natural
web-search queries written in the user's language. The app ships no AI SDK;
every call goes over plain HTTP with the ``requests`` library already listed
in ``requirements.txt``.

Robustness is the priority: this is a set-and-forget / scheduled tool, so
``generate_queries`` **never raises**. Every failure path — missing or invalid
key, quota / rate-limit, offline, timeout, malformed response — returns an
empty list and logs the cause, letting the caller fall back to the static
query file.
"""

import json
import re

import requests

from ..errors import redact, short_error
from .locale import language_name

# Provider -> default model used when the user leaves the model field blank.
# The model stays editable in the UI so users can track newer models without a
# code change.
DEFAULT_MODELS = {
    "openai": "gpt-5.4-nano",
    "openai-compatible": "",
    "anthropic": "claude-haiku-4-5",
    "gemini": "gemini-3.1-flash-lite",
}

SUPPORTED_PROVIDERS = tuple(DEFAULT_MODELS.keys())

_TIMEOUT = 30  # seconds, per request
_LIST_TIMEOUT = 15  # seconds; the model lookup is interactive (Settings)
_ANTHROPIC_VERSION = "2023-06-01"


def _max_tokens(count):
    """Rough output-token budget for `count` short JSON-array queries."""
    return min(8192, 512 + count * 30)


def _build_prompt(count, loc, interests=None, avoid=None):
    """
    Phrase the generation instruction in the user's language.

    With `interests` (short descriptions from the account's search profile),
    the queries are about those subjects, in short runs of related searches,
    instead of a mix of everyday topics. `avoid` lists recent searches the
    model must not repeat.
    """
    lang = language_name(loc)
    avoid_clause = ""
    if avoid:
        avoid_clause = (
            "Avoid repeating or closely paraphrasing these recent searches: "
            f"{'; '.join(avoid)}. "
        )
    if interests:
        listed = "; ".join(interests)
        return (
            f"Generate {count} realistic web search queries that one person "
            f"would type into a search engine over a day. This person is into: "
            f"{listed}. Write them in {lang} (locale {loc}). Spread them across "
            f"those interests, and group them in short runs of 1 to 3 related "
            f"searches about the same specific thing (a boss, a character, a "
            f"film, a chapter, a question), the way someone digs into a topic. "
            f"Use real names and details. Keep each query short and natural "
            f"(about 2 to 8 words), mostly lowercase, with no numbering, no "
            f"quotes and no explanations. {avoid_clause}"
            f"Return ONLY a JSON array of {count} distinct strings."
        )
    return (
        f"Generate {count} realistic, varied web search queries that a typical "
        f"person would type into a search engine. Write them in {lang} "
        f"(locale {loc}). Mix everyday topics: news, weather, recipes, sports, "
        f"shopping, how-to, entertainment, technology, health and local "
        f"interests. Keep each query short and natural (about 2 to 6 words), "
        f"with no numbering, no quotes and no explanations. {avoid_clause}"
        f"Return ONLY a JSON array of {count} distinct strings."
    )


def _http_error_reason(status):
    """Short, user-facing reason for a non-2xx provider response."""
    if status in (401, 403):
        return "invalid or unauthorized API key"
    if status == 429:
        return "rate limit or quota exceeded"
    if status == 402:
        return "billing / quota exhausted"
    return f"HTTP {status}"


def _log_http_error(logger, provider, resp, api_key=""):
    """Translate a non-2xx response into a clear, actionable, redacted log line."""
    if not logger:
        return
    reason = _http_error_reason(resp.status_code)
    snippet = redact((resp.text or "").replace("\n", " "), (api_key,))[:200]
    logger(f"[WARNING] LLM ({provider}) request failed: {reason}. {snippet}")


_VERSION_PATH_RE = re.compile(r"/v\d+(?:alpha|beta)?(?:/|$)", re.IGNORECASE)


def _normalize_base_url(base_url):
    """Normalize a base URL, keeping explicit versioned paths like /v1beta/openai or /api/v4."""
    url = (base_url or "").strip().rstrip("/")
    if not url:
        return ""
    if _VERSION_PATH_RE.search(url):
        return url
    return f"{url}/v1"


def _call_openai(prompt, model, api_key, max_tokens, logger):
    """OpenAI Chat Completions. Returns the model's text answer or ''."""
    resp = requests.post(
        "https://api.openai.com/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 1.0,
            "max_completion_tokens": max_tokens,
        },
        timeout=_TIMEOUT,
    )
    if resp.status_code != 200:
        _log_http_error(logger, "openai", resp, api_key)
        return ""
    data = resp.json()
    return data["choices"][0]["message"]["content"] or ""


def _call_openai_compatible(prompt, base_url, model, api_key, max_tokens, logger):
    """OpenAI-compatible Chat Completions. Returns the model's text answer or ''."""
    resp = requests.post(
        f"{_normalize_base_url(base_url)}/chat/completions",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 1.0,
            "max_tokens": max_tokens,
        },
        timeout=_TIMEOUT,
    )
    if resp.status_code != 200:
        _log_http_error(logger, "openai-compatible", resp, api_key)
        return ""
    data = resp.json()
    return data["choices"][0]["message"]["content"] or ""


def _call_anthropic(prompt, model, api_key, max_tokens, logger):
    """Anthropic Messages API. Returns the model's text answer or ''."""
    resp = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": api_key,
            "anthropic-version": _ANTHROPIC_VERSION,
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "max_tokens": max_tokens,
            "temperature": 1.0,
            "messages": [{"role": "user", "content": prompt}],
        },
        timeout=_TIMEOUT,
    )
    if resp.status_code != 200:
        _log_http_error(logger, "anthropic", resp, api_key)
        return ""
    data = resp.json()
    blocks = data.get("content", [])
    return "".join(b.get("text", "") for b in blocks if isinstance(b, dict))


def _call_gemini(prompt, model, api_key, max_tokens, logger):
    """Google Gemini generateContent. Returns the model's text answer or ''."""
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent"
    )
    resp = requests.post(
        url,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        json={
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 1.0,
                "maxOutputTokens": max_tokens,
            },
        },
        timeout=_TIMEOUT,
    )
    if resp.status_code != 200:
        _log_http_error(logger, "gemini", resp, api_key)
        return ""
    data = resp.json()
    candidates = data.get("candidates") or [{}]
    parts = candidates[0].get("content", {}).get("parts", [])
    return "".join(p.get("text", "") for p in parts if isinstance(p, dict))


_DISPATCH = {
    "openai": _call_openai,
    "openai-compatible": _call_openai_compatible,
    "anthropic": _call_anthropic,
    "gemini": _call_gemini,
}


def _extract_queries(text, count):
    """Parse a JSON array of strings out of the model's text answer.

    Handles code fences and prose containing brackets (e.g. ``[en-US]``) by
    trying JSONDecoder starting at each ``[`` until a list of strings parses.
    """
    if not text:
        return []

    decoder = json.JSONDecoder()
    data = None
    pos = 0
    while True:
        start = text.find("[", pos)
        if start == -1:
            break
        try:
            candidate, _end = decoder.raw_decode(text, start)
        except (ValueError, TypeError):
            pos = start + 1
            continue
        if isinstance(candidate, list) and any(isinstance(x, str) for x in candidate):
            data = candidate
            break
        pos = start + 1

    if not isinstance(data, list):
        return []

    out = []
    for item in data:
        if isinstance(item, str):
            query = item.strip().strip('"').strip()
            if query:
                out.append(query)

    # De-duplicate while preserving order, then cap at the requested count.
    return list(dict.fromkeys(out))[:count]


def generate_queries(
    count,
    locale,
    provider="openai",
    model="",
    api_key="",
    base_url="",
    logger=None,
    interests=None,
    avoid=None,
):
    """Generate up to `count` search queries in `locale`'s language via an LLM.

    Args:
        count (int): number of queries to request.
        locale (str): BCP-47 locale (e.g. ``"fr-FR"``) driving the language.
        provider (str): one of ``openai`` / ``openai-compatible`` /
            ``anthropic`` / ``gemini``.
        model (str): model id; falls back to the provider default when blank.
        api_key (str): the user's own API key.
        logger (callable, optional): logging function.
        interests (list[str], optional): subjects from the account's search
            profile to focus the queries on.
        avoid (list[str], optional): already-used queries the model must not repeat.

    Returns:
        list[str]: query strings, or ``[]`` on any failure. Never raises.
    """
    try:
        count = int(count)
    except (TypeError, ValueError):
        return []
    api_key = (api_key or "").strip()
    if count <= 0 or not api_key:
        return []

    provider = (provider or "openai").strip().lower()
    caller = _DISPATCH.get(provider)
    if caller is None:
        if logger:
            logger(f"[WARNING] LLM: unsupported provider '{provider}'.")
        return []

    model = (model or "").strip() or DEFAULT_MODELS[provider]
    base_url = (base_url or "").strip()
    if provider == "openai-compatible":
        if not base_url:
            if logger:
                logger("[WARNING] LLM (openai-compatible): base URL is required.")
            return []
        if not model:
            if logger:
                logger("[WARNING] LLM (openai-compatible): model is required.")
            return []

    prompt = _build_prompt(count, locale, interests, avoid)

    try:
        if provider == "openai-compatible":
            text = caller(prompt, base_url, model, api_key, _max_tokens(count), logger)
        else:
            text = caller(prompt, model, api_key, _max_tokens(count), logger)
    except requests.RequestException as e:
        if logger:
            logger(
                f"[WARNING] LLM ({provider}) network error: "
                f"{short_error(e, secrets=(api_key,))}"
            )
        return []
    except (KeyError, IndexError, ValueError, TypeError, AttributeError) as e:
        if logger:
            logger(
                f"[WARNING] LLM ({provider}) unexpected response: "
                f"{short_error(e, secrets=(api_key,))}"
            )
        return []

    queries = _extract_queries(text, count)
    if not queries and logger:
        logger(f"[WARNING] LLM ({provider}) returned no usable queries.")
    return queries


# ---------------------------------------------------------------------------
# Model discovery (Settings > Search terms > "Load models")
# ---------------------------------------------------------------------------

# OpenAI's /v1/models mixes chat models with audio, image, embedding and
# moderation endpoints. Keep the chat families and drop the obvious non-chat
# variants; the user can still type any id through the "Custom" option.
_OPENAI_CHAT_PREFIXES = ("gpt-", "o1", "o3", "o4", "chatgpt-")
_OPENAI_NON_CHAT_MARKERS = (
    "realtime",
    "audio",
    "tts",
    "transcribe",
    "whisper",
    "image",
    "dall-e",
    "sora",
    "embedding",
    "moderation",
    "computer-use",
    "embed",
    "guard",
)
_MAX_LIST_PAGES = 10


class _ListError(Exception):
    """A provider answered, but not with a usable model list."""


def _check_list_response(resp):
    if resp.status_code != 200:
        raise _ListError(_http_error_reason(resp.status_code))


def _is_openai_chat_model(model_id):
    mid = model_id.lower()
    if not mid.startswith(_OPENAI_CHAT_PREFIXES):
        return False
    return not any(marker in mid for marker in _OPENAI_NON_CHAT_MARKERS)


def _numeric_created(value):
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return float(value)
    return 0


def _list_openai(api_key):
    resp = requests.get(
        "https://api.openai.com/v1/models",
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=_LIST_TIMEOUT,
    )
    _check_list_response(resp)
    rows = []
    for m in resp.json().get("data", []):
        mid = m.get("id") if isinstance(m, dict) else None
        if mid and _is_openai_chat_model(mid):
            rows.append((_numeric_created(m.get("created")), mid))
    # Newest first, then alphabetical for models sharing a timestamp.
    rows.sort(key=lambda r: (-r[0], r[1]))
    return [{"id": mid, "label": mid} for _, mid in rows]


def _is_openai_compatible_chat_model(model_id):
    mid = model_id.lower()
    return not any(marker in mid for marker in _OPENAI_NON_CHAT_MARKERS)


def _list_openai_compatible(base_url, api_key):
    if not (base_url or "").strip():
        raise _ListError("base URL is required")
    url = f"{_normalize_base_url(base_url)}/models"
    resp = requests.get(
        url,
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=_LIST_TIMEOUT,
    )
    _check_list_response(resp)
    rows = []
    for m in resp.json().get("data", []):
        mid = m.get("id") if isinstance(m, dict) else None
        if mid and _is_openai_compatible_chat_model(mid):
            rows.append((_numeric_created(m.get("created")), mid))

    rows.sort(key=lambda r: (-r[0], r[1]))
    return [{"id": mid, "label": mid} for _, mid in rows]


def _list_anthropic(api_key):
    rows = []
    after_id = None
    for _ in range(_MAX_LIST_PAGES):
        params = {"limit": 100}
        if after_id:
            params["after_id"] = after_id
        resp = requests.get(
            "https://api.anthropic.com/v1/models",
            headers={
                "x-api-key": api_key,
                "anthropic-version": _ANTHROPIC_VERSION,
            },
            params=params,
            timeout=_LIST_TIMEOUT,
        )
        _check_list_response(resp)
        body = resp.json()
        for m in body.get("data", []):
            if not isinstance(m, dict) or not m.get("id"):
                continue
            rows.append(
                (
                    m.get("created_at") or "",
                    m["id"],
                    m.get("display_name") or m["id"],
                )
            )
        after_id = body.get("last_id")
        if not body.get("has_more") or not after_id:
            break
    # created_at is ISO-8601, so a plain string sort is chronological.
    rows.sort(key=lambda r: (r[0], r[1]), reverse=True)
    return [{"id": mid, "label": label} for _, mid, label in rows]


def _list_gemini(api_key):
    rows = []
    page_token = None
    for _ in range(_MAX_LIST_PAGES):
        params = {"pageSize": 100}
        if page_token:
            params["pageToken"] = page_token
        resp = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": api_key},
            params=params,
            timeout=_LIST_TIMEOUT,
        )
        _check_list_response(resp)
        body = resp.json()
        for m in body.get("models", []):
            if not isinstance(m, dict):
                continue
            # Only models that answer generateContent can produce queries;
            # this drops embeddings, AQA, TTS and image-only variants.
            if "generateContent" not in (m.get("supportedGenerationMethods") or []):
                continue
            name = m.get("name") or ""
            mid = name.split("/", 1)[1] if name.startswith("models/") else name
            if mid:
                rows.append((mid, m.get("displayName") or mid))
        page_token = body.get("nextPageToken")
        if not page_token:
            break
    # Ids embed the version ("gemini-3.1-..." > "gemini-2.5-..."), so a
    # reverse sort puts the newest families first.
    rows.sort(reverse=True)
    return [{"id": mid, "label": label} for mid, label in rows]


_LIST_DISPATCH = {
    "openai": _list_openai,
    "openai-compatible": _list_openai_compatible,
    "anthropic": _list_anthropic,
    "gemini": _list_gemini,
}


def list_models(provider, api_key, base_url="", logger=None):
    """List the chat models `api_key` can use at `provider`.

    Meant for the Settings UI, so the outcome is returned rather than logged
    and the function **never raises**.

    Returns:
        dict: ``{"ok": True, "models": [{"id", "label"}, ...]}`` on success,
        ``{"ok": False, "models": [], "error": "<reason>"}`` otherwise.
    """
    provider = (provider or "").strip().lower()
    api_key = (api_key or "").strip()
    lister = _LIST_DISPATCH.get(provider)
    if lister is None:
        return {
            "ok": False,
            "models": [],
            "error": f"Unsupported provider '{provider}'.",
        }
    if not api_key:
        return {"ok": False, "models": [], "error": "Enter an API key first."}

    try:
        if provider == "openai-compatible":
            models = lister(base_url, api_key)
        else:
            models = lister(api_key)
    except _ListError as e:
        reason = short_error(e, secrets=(api_key,))
        return {
            "ok": False,
            "models": [],
            "error": reason[:1].upper() + reason[1:] + ".",
        }
    except requests.RequestException as e:
        if logger:
            logger(
                f"[WARNING] LLM ({provider}) model list: network error: "
                f"{short_error(e, secrets=(api_key,))}"
            )
        return {
            "ok": False,
            "models": [],
            "error": "Network error. Check your connection.",
        }
    except (KeyError, IndexError, ValueError, TypeError, AttributeError) as e:
        if logger:
            logger(
                f"[WARNING] LLM ({provider}) model list: unexpected response: "
                f"{short_error(e, secrets=(api_key,))}"
            )
        return {
            "ok": False,
            "models": [],
            "error": "Unexpected response from the provider.",
        }

    if not models:
        return {
            "ok": False,
            "models": [],
            "error": "No chat model returned for this key.",
        }
    return {"ok": True, "models": models}
