"""Settings, the LLM client factory (Ollama / OpenAI-compatible / Gemini), and tracing.
Agents call get_llm() once you implement them; offline tests inject mocks."""
import os
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv()

DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434/v1"
DEFAULT_OLLAMA_MODEL = "qwen2.5-coder:7b"
DEFAULT_GROQ_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"


def _infer_provider(provider: str, base_url: str, model: str) -> str:
    if provider:
        return provider
    if os.getenv("OLLAMA_BASE_URL") or os.getenv("OLLAMA_MODEL"):
        return "ollama"
    lower_url = base_url.lower()
    if "11434" in lower_url or "ollama" in lower_url:
        return "ollama"
    if (
        os.getenv("GROQ_API_KEY")
        or os.getenv("GROQ_BASE_URL")
        or os.getenv("GROQ_MODEL")
        or "groq.com" in lower_url
    ):
        return "groq"
    if base_url:
        return "openai"
    if os.getenv("OPENAI_API_KEY") and not (
        os.getenv("LLM_API_KEY") or os.getenv("GOOGLE_API_KEY")
    ):
        return "openai"
    if model.startswith(("llama", "qwen", "deepseek", "codellama", "mistral", "gemma")):
        return "ollama"
    return "gemini"


def _normalize_openai_base_url(base_url: str, default_url: str = "") -> str:
    url = (base_url or default_url).strip().rstrip("/")
    if not url:
        return ""
    if not url.endswith("/v1"):
        url = f"{url}/v1"
    return url


class Settings:
    def __init__(self):
        raw_provider = (os.getenv("LLM_PROVIDER") or "").strip().lower()
        self.llm_base_url = (
            os.getenv("LLM_BASE_URL")
            or os.getenv("GROQ_BASE_URL")
            or os.getenv("OLLAMA_BASE_URL")
            or ""
        ).strip()
        raw_model = (
            os.getenv("LLM_MODEL")
            or os.getenv("GROQ_MODEL")
            or os.getenv("OLLAMA_MODEL")
            or ""
        ).strip()
        self.llm_provider = _infer_provider(raw_provider, self.llm_base_url, raw_model)

        self.llm_api_key = (
            os.getenv("LLM_API_KEY")
            or os.getenv("GROQ_API_KEY")
            or os.getenv("GOOGLE_API_KEY")
            or os.getenv("OPENAI_API_KEY")
            or ""
        )
        default_model = {
            "ollama": DEFAULT_OLLAMA_MODEL,
            "groq": DEFAULT_GROQ_MODEL,
            "openai": DEFAULT_OPENAI_MODEL,
        }.get(self.llm_provider, DEFAULT_GEMINI_MODEL)
        self.llm_model = raw_model or default_model
        if self.llm_provider == "ollama" and not self.llm_base_url:
            self.llm_base_url = DEFAULT_OLLAMA_BASE_URL
        elif self.llm_provider == "groq" and not self.llm_base_url:
            self.llm_base_url = DEFAULT_GROQ_BASE_URL
        self.output_dir   = os.getenv("OUTPUT_DIR", "./out")
        self.kb_dir       = os.getenv("KB_DIR", "./kb/functions")
        self.chroma_dir   = os.getenv("CHROMA_DIR", "./.chroma")
        self.checkpoint_db = os.getenv(
            "CHECKPOINT_DB", "./.checkpoints/code_factory.sqlite")
        self.max_retries  = int(os.getenv("MAX_JUDGE_RETRIES", "2"))
        # email delivery channel (opt-in — empty means "skip email")
        self.smtp_host    = os.getenv("SMTP_HOST", "")
        self.smtp_port    = int(os.getenv("SMTP_PORT", "587"))
        self.smtp_user    = os.getenv("SMTP_USER", "")
        self.smtp_pass    = os.getenv("SMTP_PASS", "")
        self.smtp_to      = os.getenv("DELIVERY_EMAIL_TO", "")
        # cross-run memory store
        self.memory_dir   = os.getenv("MEMORY_DIR", "./.memory")


@lru_cache
def settings() -> "Settings":
    return Settings()


def get_llm(temperature: float = 0.0):
    """Build the configured LangChain chat model (Ollama, OpenAI-compatible, or Gemini).

    Imported lazily so offline tests can run without a key or network.
    """
    s = settings()
    provider = (getattr(s, "llm_provider", "") or "gemini").lower()
    base_url = getattr(s, "llm_base_url", "") or ""

    if provider in ("ollama", "groq", "openai", "openai-compatible"):
        import inspect
        from langchain_openai import ChatOpenAI

        if provider == "ollama":
            resolved_url = _normalize_openai_base_url(base_url, DEFAULT_OLLAMA_BASE_URL)
            api_key = s.llm_api_key or "ollama"
        elif provider == "groq":
            if not s.llm_api_key:
                raise RuntimeError(
                    "GROQ_API_KEY (or LLM_API_KEY) is not set — configure your Groq API key in .env."
                )
            resolved_url = (base_url or DEFAULT_GROQ_BASE_URL).rstrip("/")
            api_key = s.llm_api_key
        else:
            if not s.llm_api_key and not base_url:
                raise RuntimeError(
                    "LLM_API_KEY is not set — copy .env.example to .env and configure "
                    "your OpenAI-compatible API key (or set LLM_PROVIDER=ollama)."
                )
            resolved_url = base_url.rstrip("/") if base_url else None
            api_key = s.llm_api_key or "local"

        kwargs = {
            "model": s.llm_model,
            "api_key": api_key,
            "temperature": temperature,
            "timeout": 120,
            "max_retries": 3,
        }
        if resolved_url:
            kwargs["base_url"] = resolved_url
        if provider == "groq" and inspect.isclass(ChatOpenAI):
            class _GroqChatOpenAI(ChatOpenAI):
                """Prefer function_calling on Groq with json_schema fallback for long code payloads."""

                def with_structured_output(self, schema=None, **so_kwargs):
                    if "method" in so_kwargs:
                        return super().with_structured_output(schema, **so_kwargs)
                    primary = super().with_structured_output(
                        schema, method="function_calling", **so_kwargs
                    )
                    fallback = super().with_structured_output(
                        schema, method="json_schema", **so_kwargs
                    )
                    return primary.with_fallbacks([fallback])

            return _GroqChatOpenAI(**kwargs)
        return ChatOpenAI(**kwargs)

    from langchain_google_genai import ChatGoogleGenerativeAI
    if not s.llm_api_key:
        raise RuntimeError(
            "LLM_API_KEY is not set — copy .env.example to .env and configure "
            "your Gemini API key (or set GOOGLE_API_KEY)."
        )
    return ChatGoogleGenerativeAI(
        model=s.llm_model,
        google_api_key=s.llm_api_key,
        temperature=temperature,
        timeout=120,          # longer budget: structured-output calls can be slow
        max_retries=3,        # survive transient timeouts/slowness
    )


def get_callbacks():
    """Langfuse tracing callback (free cloud tier). Returns [] if keys are absent,
    so Step 0 is the only thing you need to finish to light up tracing."""
    if not (os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")):
        return []
    try:  # import path differs across langfuse versions
        try:
            from langfuse.langchain import CallbackHandler
        except Exception:
            from langfuse.callback import CallbackHandler
        return [CallbackHandler()]
    except Exception as e:
        print(f"[tracing] langfuse not active: {e}")
        return []
