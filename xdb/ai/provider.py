"""Talks to an AI model. Two providers are supported:

    ollama     (default)  a model running on your own computer. Free, private, no key. Works on a CPU laptop.
    anthropic             Claude through the Messages API. Used automatically when a key is set
                          in XDB_AI_KEY or ANTHROPIC_API_KEY (and XDB_AI_PROVIDER is not set).

Settings (all optional environment variables):
    XDB_AI_PROVIDER   ollama | anthropic
    XDB_AI_KEY        API key (ANTHROPIC_API_KEY also works)
    XDB_AI_MODEL      model name (default: llama3.2:3b for ollama, claude-sonnet-5-5 for anthropic)
    XDB_OLLAMA_URL    default http://localhost:11434
    XDB_AI_TIMEOUT    seconds to wait for an answer (default 180 for ollama, 60 for anthropic)

The key is never printed, logged, or put in an error message.
"""
import os

import requests

from ..errors import XdbError

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"
DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_OLLAMA_MODEL = "llama3.2:3b"
DEFAULT_OLLAMA_URL = "http://localhost:11434"

OLLAMA_HELP = (
    "Install Ollama (free) from https://ollama.com/download, start it, then run once:\n"
    "    ollama pull llama3.2:3b\n"
    "Then try again. (To use online Claude instead, set ANTHROPIC_API_KEY.)"
)


class AIError(XdbError):
    """The AI could not be reached or refused. The message is safe to show."""


def _timeout(default=60.0):
    try:
        return float(os.environ.get("XDB_AI_TIMEOUT", default))
    except ValueError:
        return default


def _api_key():
    return (os.environ.get("XDB_AI_KEY") or os.environ.get("ANTHROPIC_API_KEY") or "").strip()


def provider_name():
    chosen = (os.environ.get("XDB_AI_PROVIDER") or "").strip().lower()
    if chosen:
        return chosen
    return "anthropic" if _api_key() else "ollama"


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, key, model=None):
        self._key = key
        self.model = model or os.environ.get("XDB_AI_MODEL") or DEFAULT_MODEL

    def complete(self, system, messages, max_tokens=1500):
        body = {"model": self.model, "max_tokens": max_tokens, "system": system, "messages": messages}
        headers = {"x-api-key": self._key, "anthropic-version": ANTHROPIC_VERSION,
                   "content-type": "application/json"}
        try:
            resp = requests.post(ANTHROPIC_URL, headers=headers, json=body, timeout=_timeout())
        except requests.Timeout:
            raise AIError("The AI took too long to answer. Try again, or ask a shorter question.")
        except requests.RequestException:
            raise AIError("Could not reach the AI service. Check your internet connection.")
        if resp.status_code in (401, 403):
            raise AIError("The AI key was rejected. Check ANTHROPIC_API_KEY (or XDB_AI_KEY).")
        if resp.status_code == 429:
            raise AIError("The AI service says you are sending too many requests. Wait a moment and retry.")
        if resp.status_code != 200:
            raise AIError(f"The AI service returned an error (HTTP {resp.status_code}).")
        try:
            parts = resp.json()["content"]
            return "".join(p.get("text", "") for p in parts if p.get("type") == "text")
        except (ValueError, KeyError, TypeError):
            raise AIError("The AI answer could not be understood.")


class OllamaProvider:
    name = "ollama"

    def __init__(self, url=None, model=None):
        self.url = (url or os.environ.get("XDB_OLLAMA_URL") or DEFAULT_OLLAMA_URL).rstrip("/")
        self.model = model or os.environ.get("XDB_AI_MODEL") or DEFAULT_OLLAMA_MODEL

    def complete(self, system, messages, max_tokens=1500):
        body = {"model": self.model, "stream": False, "format": "json",     # format=json keeps small models tidy
                "options": {"temperature": 0, "num_predict": max_tokens},
                "messages": [{"role": "system", "content": system}] + list(messages)}
        try:
            resp = requests.post(self.url + "/api/chat", json=body, timeout=_timeout(180.0))
        except requests.Timeout:
            raise AIError("The local model took too long to answer.")
        except requests.RequestException:
            raise AIError(f"Could not reach Ollama at {self.url}. Is it running?\n" + OLLAMA_HELP)
        if resp.status_code != 200:
            raise AIError(f"Ollama returned an error (HTTP {resp.status_code}). "
                          f"Did you run 'ollama pull {self.model}'?")
        try:
            return resp.json()["message"]["content"]
        except (ValueError, KeyError, TypeError):
            raise AIError("The local model's answer could not be understood.")


def get_provider():
    """The configured provider, or raises AIError with setup instructions."""
    name = provider_name()
    if name == "ollama":
        return OllamaProvider()
    if name != "anthropic":
        raise AIError(f"Unknown XDB_AI_PROVIDER '{name}'. Use 'ollama' or 'anthropic'.")
    key = _api_key()
    if not key:
        raise AIError("XDB_AI_PROVIDER is 'anthropic' but no key is set. Set ANTHROPIC_API_KEY, "
                      "or use the free local option: set XDB_AI_PROVIDER=ollama")
    return AnthropicProvider(key)


def status_text():
    name = provider_name()
    if name == "ollama":
        p = OllamaProvider()
        return (f"AI: Ollama (local) - model {p.model} at {p.url}. Your schema stays on this computer.\n"
                "If 'ask' says it cannot reach Ollama, install it from https://ollama.com/download "
                f"and run: ollama pull {p.model}")
    if name != "anthropic":
        return f"AI: unknown provider '{name}'. Use 'ollama' or 'anthropic'."
    if not _api_key():
        return "AI: provider is 'anthropic' but no key is set. Set ANTHROPIC_API_KEY or use XDB_AI_PROVIDER=ollama."
    model = os.environ.get("XDB_AI_MODEL") or DEFAULT_MODEL
    return (f"AI: Claude (online) - model {model}. A key is set.\n"
            "Only table and column names/types are sent. Your row data is never sent.")
