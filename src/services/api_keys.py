"""Check an AI provider key by listing its models: no text is generated, so the check costs
nothing and does not depend on one model being available. Called from a worker thread."""
from typing import Optional

GEMINI, GROQ = "gemini", "groq"
GROQ_MODELS_URL = "https://api.groq.com/openai/v1/models"
GEMINI_TIMEOUT_MS = 15000
GROQ_TIMEOUT_S = 8

BAD_KEY = "Key មិនត្រឹមត្រូវ ឬគ្មានសិទ្ធិប្រើ"
NO_CONNECTION = "ភ្ជាប់អ៊ីនធឺណិតមិនបាន"
MAX_DETAIL = 160


class KeyCheckError(Exception):
    """The key was refused, or the provider could not be reached; str() is for the user."""


def _refused(status: Optional[int], detail: str) -> KeyCheckError:
    if status in (401, 403) or (status == 400 and "api key" in detail.lower()):
        return KeyCheckError(BAD_KEY)
    return KeyCheckError(" ".join(f"{status or ''} {detail}".split())[:MAX_DETAIL])


def _check_gemini(key: str) -> None:
    from google import genai
    from google.genai import errors, types
    try:
        client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=GEMINI_TIMEOUT_MS))
        next(iter(client.models.list(config={"page_size": 1})), None)
    except errors.APIError as exc:
        raise _refused(getattr(exc, "code", None), str(getattr(exc, "message", "") or exc)) from exc
    except Exception as exc:                  # httpx or httpx2, whichever the SDK picked
        if type(exc).__module__.split(".")[0] not in ("httpx", "httpx2", "httpcore", "httpcore2"):
            raise
        raise KeyCheckError(NO_CONNECTION) from exc


def _check_groq(key: str) -> None:
    import requests
    try:
        resp = requests.get(GROQ_MODELS_URL, headers={"Authorization": f"Bearer {key}"}, timeout=GROQ_TIMEOUT_S)
    except requests.RequestException as exc:
        raise KeyCheckError(NO_CONNECTION) from exc
    if resp.status_code != 200:
        raise _refused(resp.status_code, resp.text)


def check_key(provider: str, key: str) -> None:
    """Returns when the provider accepts the key; raises KeyCheckError when it does not."""
    {GEMINI: _check_gemini, GROQ: _check_groq}[provider](key)
