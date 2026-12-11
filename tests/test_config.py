"""Offline tests for provider-neutral LLM gateway configuration."""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

import config


def _clear_provider_env(monkeypatch):
    for var in (
        "LLM_PROVIDER",
        "LLM_BASE_URL",
        "LLM_MODEL",
        "LLM_API_KEY",
        "GROQ_API_KEY",
        "GROQ_BASE_URL",
        "GROQ_MODEL",
        "OLLAMA_BASE_URL",
        "OLLAMA_MODEL",
        "GOOGLE_API_KEY",
        "OPENAI_API_KEY",
    ):
        monkeypatch.delenv(var, raising=False)


def test_settings_read_provider_neutral_environment(monkeypatch):
    _clear_provider_env(monkeypatch)
    monkeypatch.setenv("LLM_API_KEY", "generic-key")
    monkeypatch.setenv("LLM_MODEL", "gemini-test-model")

    settings = config.Settings()

    assert settings.llm_api_key == "generic-key"
    assert settings.llm_model == "gemini-test-model"


def test_settings_fall_back_to_google_api_key(monkeypatch):
    _clear_provider_env(monkeypatch)
    monkeypatch.setenv("GOOGLE_API_KEY", "google-key")

    settings = config.Settings()

    assert settings.llm_provider == "gemini"
    assert settings.llm_api_key == "google-key"
    assert settings.llm_model == "gemini-2.5-flash"


def test_settings_configure_local_ollama(monkeypatch):
    _clear_provider_env(monkeypatch)
    monkeypatch.setenv("LLM_PROVIDER", "ollama")

    settings = config.Settings()

    assert settings.llm_provider == "ollama"
    assert settings.llm_model == "qwen2.5-coder:7b"
    assert settings.llm_base_url == "http://localhost:11434/v1"


def test_settings_infer_ollama_from_ollama_env(monkeypatch):
    _clear_provider_env(monkeypatch)
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    monkeypatch.setenv("OLLAMA_MODEL", "llama3.1:8b")

    settings = config.Settings()

    assert settings.llm_provider == "ollama"
    assert settings.llm_model == "llama3.1:8b"
    assert settings.llm_base_url == "http://127.0.0.1:11434"


def test_settings_infer_groq_from_groq_env(monkeypatch):
    _clear_provider_env(monkeypatch)
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test-key")
    monkeypatch.setenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")

    settings = config.Settings()

    assert settings.llm_provider == "groq"
    assert settings.llm_api_key == "gsk-test-key"
    assert settings.llm_base_url == "https://api.groq.com/openai/v1"
    assert settings.llm_model == "openai/gpt-oss-120b"


def test_get_llm_requires_a_key(monkeypatch):
    monkeypatch.setattr(config, "settings", lambda: SimpleNamespace(
        llm_api_key="",
        llm_model="gemini-2.5-flash",
    ))

    with pytest.raises(RuntimeError, match="Gemini API key"):
        config.get_llm()


def test_get_llm_passes_gemini_configuration(monkeypatch):
    captured = {}

    def fake_chat_gemini(**kwargs):
        captured.update(kwargs)
        return "mock-llm"

    monkeypatch.setattr(config, "settings", lambda: SimpleNamespace(
        llm_api_key="local-test-key",
        llm_model="gemini-2.5-flash",
    ))
    monkeypatch.setattr("langchain_google_genai.ChatGoogleGenerativeAI", fake_chat_gemini)

    assert config.get_llm(temperature=0.2) == "mock-llm"
    assert captured == {
        "model": "gemini-2.5-flash",
        "google_api_key": "local-test-key",
        "temperature": 0.2,
        "timeout": 120,
        "max_retries": 3,
    }


def test_get_llm_passes_ollama_configuration(monkeypatch):
    captured = {}

    def fake_chat_openai(**kwargs):
        captured.update(kwargs)
        return "mock-ollama-llm"

    monkeypatch.setattr(config, "settings", lambda: SimpleNamespace(
        llm_provider="ollama",
        llm_base_url="http://localhost:11434",
        llm_api_key="",
        llm_model="qwen2.5-coder:7b",
    ))
    monkeypatch.setattr("langchain_openai.ChatOpenAI", fake_chat_openai)

    assert config.get_llm(temperature=0.1) == "mock-ollama-llm"
    assert captured == {
        "model": "qwen2.5-coder:7b",
        "api_key": "ollama",
        "base_url": "http://localhost:11434/v1",
        "temperature": 0.1,
        "timeout": 120,
        "max_retries": 3,
    }


def test_get_llm_passes_openai_compatible_configuration(monkeypatch):
    captured = {}

    def fake_chat_openai(**kwargs):
        captured.update(kwargs)
        return "mock-openai-llm"

    monkeypatch.setattr(config, "settings", lambda: SimpleNamespace(
        llm_provider="openai",
        llm_base_url="https://api.z.ai/api/coding/paas/v4/",
        llm_api_key="z-key",
        llm_model="glm-4.6",
    ))
    monkeypatch.setattr("langchain_openai.ChatOpenAI", fake_chat_openai)

    assert config.get_llm() == "mock-openai-llm"
    assert captured == {
        "model": "glm-4.6",
        "api_key": "z-key",
        "base_url": "https://api.z.ai/api/coding/paas/v4",
        "temperature": 0.0,
        "timeout": 120,
        "max_retries": 3,
    }


def test_get_llm_passes_groq_configuration(monkeypatch):
    captured = {}

    def fake_chat_openai(**kwargs):
        captured.update(kwargs)
        return "mock-groq-llm"

    monkeypatch.setattr(config, "settings", lambda: SimpleNamespace(
        llm_provider="groq",
        llm_base_url="https://api.groq.com/openai/v1",
        llm_api_key="gsk-test-key",
        llm_model="openai/gpt-oss-120b",
    ))
    monkeypatch.setattr("langchain_openai.ChatOpenAI", fake_chat_openai)

    assert config.get_llm() == "mock-groq-llm"
    assert captured == {
        "model": "openai/gpt-oss-120b",
        "api_key": "gsk-test-key",
        "base_url": "https://api.groq.com/openai/v1",
        "temperature": 0.0,
        "timeout": 120,
        "max_retries": 3,
    }
