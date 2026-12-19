"""Translation providers and Ollama lifecycle helpers for Sani on Windows."""

import json
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed


LANGUAGES = (
    ("ja", "Japanese (日本語)"),
    ("en", "English"),
    ("zh-CN", "Simplified Chinese (简体中文)"),
    ("ko", "Korean"),
    ("vi", "Vietnamese (Tiếng Việt)"),
)
GOOGLE_TRANSLATE_URL = "https://translate.googleapis.com/translate_a/single"
GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_MODEL = "gemma3:latest"
DEFAULT_KEEP_ALIVE = "5m"


class RateLimitError(RuntimeError):
    """Raised when Google Translate returns HTTP 429."""


def _http_error_message(error: urllib.error.HTTPError) -> str:
    try:
        payload = json.loads(error.read().decode("utf-8"))
        detail = payload.get("error")
        if isinstance(detail, dict):
            detail = detail.get("message")
        if detail:
            return str(detail)
    except (AttributeError, UnicodeDecodeError, ValueError):
        pass
    return f"HTTP {error.code}"


def translate_google(text: str, language: str) -> str:
    query = urllib.parse.urlencode(
        {"client": "gtx", "sl": "auto", "tl": language, "dt": "t", "q": text}
    )
    request = urllib.request.Request(
        f"{GOOGLE_TRANSLATE_URL}?{query}",
        headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en-US,en;q=0.9"},
    )
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 429:
            raise RateLimitError("Google Translate rate-limited the request") from error
        raise RuntimeError(f"Google Translate error: {_http_error_message(error)}") from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise RuntimeError("Could not connect to Google Translate") from error
    except (ValueError, TypeError) as error:
        raise RuntimeError("Invalid Google Translate response") from error

    try:
        result = "".join(part[0] or "" for part in payload[0] if part).strip()
    except (IndexError, KeyError, TypeError) as error:
        raise RuntimeError("Invalid Google Translate response") from error
    if not result:
        raise RuntimeError("Google Translate returned no translation")
    return result


def translate_gemini(
    text: str,
    api_key: str,
    model: str = DEFAULT_GEMINI_MODEL,
) -> dict[str, str]:
    targets = ", ".join(f'"{code}" ({name})' for code, name in LANGUAGES)
    prompt = (
        f"Translate the following text into these languages: {targets}. "
        "Return ONLY a valid JSON object mapping each language code to its natural translation, "
        "with no extra commentary or markdown.\n\n"
        f"Text:\n{text}"
    )
    body = json.dumps(
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "temperature": 0.1,
            },
        }
    ).encode("utf-8")
    url = GEMINI_API_URL.format(model=urllib.parse.quote(model, safe="-_."))
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"Gemini API error: {_http_error_message(error)}") from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise RuntimeError("Could not connect to Gemini API") from error
    except (ValueError, TypeError) as error:
        raise RuntimeError("Invalid Gemini response") from error

    try:
        content = payload["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(content)
        if not isinstance(parsed, dict):
            raise TypeError("Expected a JSON object")
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise RuntimeError("Invalid Gemini response") from error

    return {
        code: value.strip()
        for code, _name in LANGUAGES
        if isinstance((value := parsed.get(code)), str) and value.strip()
    }


def translate_ollama(
    text: str,
    base_url: str = DEFAULT_OLLAMA_URL,
    model: str = DEFAULT_OLLAMA_MODEL,
    keep_alive: str = DEFAULT_KEEP_ALIVE,
) -> dict[str, str]:
    translations = {}
    errors = []
    for code, target in LANGUAGES:
        prompt = (
            "You are a professional translator. Detect the source language automatically; do not "
            "assume the input is English. Translate the entire input into "
            f"{target}. Do not explain or summarize. Return only a JSON object with one string "
            'property named "translation".\n\n'
            f"Text:\n{text}"
        )
        request = urllib.request.Request(
            f"{base_url.rstrip('/')}/api/chat",
            data=json.dumps(
                {
                    "model": model,
                    "stream": False,
                    "format": "json",
                    "keep_alive": keep_alive,
                    "options": {"temperature": 0.1},
                    "messages": [{"role": "user", "content": prompt}],
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                payload = json.load(response)
            content = payload["message"]["content"]
            parsed = json.loads(content)
            value = parsed["translation"]
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Empty translation")
        except urllib.error.HTTPError as error:
            errors.append(f"{target}: {_http_error_message(error)}")
            continue
        except urllib.error.URLError as error:
            errors.append(f"{target}: could not connect to Ollama")
            continue
        except (KeyError, TypeError, ValueError, TimeoutError) as error:
            errors.append(f"{target}: invalid response ({error})")
            continue
        translations[code] = value.strip()

    if errors and not translations:
        raise RuntimeError("Ollama translation failed: " + "; ".join(errors))
    return translations


def translate_all(
    text: str,
    provider: str,
    *,
    ollama_url: str = DEFAULT_OLLAMA_URL,
    ollama_model: str = DEFAULT_OLLAMA_MODEL,
    gemini_api_key: str = "",
    gemini_model: str = DEFAULT_GEMINI_MODEL,
) -> tuple[dict[str, str], dict[str, str]]:
    if provider == "ollama":
        try:
            results = translate_ollama(text, ollama_url, ollama_model)
            return results, {
                code: "Ollama did not return a translation"
                for code, _name in LANGUAGES
                if code not in results
            }
        except RuntimeError as error:
            return {}, {code: str(error) for code, _name in LANGUAGES}

    results = {}
    errors = {}
    rate_limited = []
    with ThreadPoolExecutor(max_workers=len(LANGUAGES)) as executor:
        futures = {
            executor.submit(translate_google, text, code): (code, name)
            for code, name in LANGUAGES
        }
        for future in as_completed(futures):
            code, name = futures[future]
            try:
                results[code] = future.result()
            except RateLimitError:
                rate_limited.append(code)
            except RuntimeError as error:
                errors[code] = str(error)

    if rate_limited and gemini_api_key:
        try:
            fallback = translate_gemini(text, gemini_api_key, gemini_model)
        except RuntimeError as error:
            for code in rate_limited:
                errors[code] = f"Google rate-limited; Gemini fallback failed: {error}"
        else:
            for code in rate_limited:
                if code in fallback:
                    results[code] = fallback[code]
                else:
                    errors[code] = "Gemini did not return a translation"
    else:
        for code in rate_limited:
            errors[code] = "Google Translate rate-limited this request"
    return results, errors


def list_ollama_models(base_url: str = DEFAULT_OLLAMA_URL) -> list[str]:
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/tags",
        headers={"Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"Ollama model scan failed: {_http_error_message(error)}") from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise RuntimeError("Could not connect to Ollama to scan models") from error
    except (ValueError, TypeError) as error:
        raise RuntimeError("Invalid Ollama model list response") from error

    try:
        entries = payload["models"]
        if not isinstance(entries, list):
            raise TypeError("Expected a model list")
        return sorted(
            {
                entry["name"]
                for entry in entries
                if isinstance(entry, dict)
                and isinstance(entry.get("name"), str)
                and entry["name"].strip()
                and not entry.get("remote_model")
                and isinstance(entry.get("size"), int)
                and entry["size"] > 0
            }
        )
    except (KeyError, TypeError) as error:
        raise RuntimeError("Invalid Ollama model list response") from error


def preload_ollama_model(
    base_url: str,
    model: str,
    keep_alive: str = DEFAULT_KEEP_ALIVE,
) -> None:
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/generate",
        data=json.dumps(
            {
                "model": model,
                "prompt": " ",
                "stream": False,
                "keep_alive": keep_alive,
                "options": {"num_predict": 1},
            }
        ).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"Ollama model load failed: {_http_error_message(error)}") from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise RuntimeError("Could not connect to Ollama to load the model") from error
    except (ValueError, TypeError) as error:
        raise RuntimeError("Invalid Ollama model load response") from error
    if not isinstance(payload, dict) or payload.get("error"):
        detail = (
            payload.get("error", "invalid response")
            if isinstance(payload, dict)
            else "invalid response"
        )
        raise RuntimeError(f"Ollama model load failed: {detail}")


def unload_ollama_models(base_url: str) -> None:
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/ps",
        headers={"Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"Ollama model scan failed: {_http_error_message(error)}") from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise RuntimeError("Could not connect to Ollama to free model memory") from error
    except (ValueError, TypeError) as error:
        raise RuntimeError("Invalid Ollama running-model response") from error
    if not isinstance(payload, dict) or not isinstance(payload.get("models"), list):
        raise RuntimeError("Invalid Ollama running-model response")

    for entry in payload["models"]:
        if not isinstance(entry, dict):
            raise RuntimeError("Invalid Ollama running-model response")
        model = entry.get("name") or entry.get("model")
        if not isinstance(model, str) or not model.strip():
            raise RuntimeError("Invalid Ollama running-model response")
        unload = urllib.request.Request(
            f"{base_url.rstrip('/')}/api/generate",
            data=json.dumps({"model": model, "keep_alive": 0}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(unload, timeout=90) as response:
                result = json.load(response)
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"Could not unload {model}: {_http_error_message(error)}") from error
        except (urllib.error.URLError, TimeoutError) as error:
            raise RuntimeError(f"Could not unload Ollama model {model}") from error
        except (ValueError, TypeError) as error:
            raise RuntimeError("Invalid Ollama model unload response") from error
        if not isinstance(result, dict) or result.get("error"):
            detail = (
                result.get("error", "invalid response")
                if isinstance(result, dict)
                else "invalid response"
            )
            raise RuntimeError(f"Could not unload Ollama model {model}: {detail}")
