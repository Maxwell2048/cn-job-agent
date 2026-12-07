"""Settings chosen in the web UI (state/settings.json), and local model discovery.

The setup page writes the model choice and the experiences folder here, so a new user
never has to edit .env. Precedence, highest first:

  real environment variables (CN_LLM_PROVIDER=... for one run)  >  state/settings.json  >  .env

A local model is found by asking each candidate endpoint for /v1/models: the endpoints in the
RAG core's config.local.json, the saved one, and the ports common local servers use
(llama.cpp, Ollama, LM Studio, vLLM, SGLang ...). The chosen model is pinned in
state/local_model.json, a copy of the RAG core's local config with that one endpoint.
"""
import json
import os
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

FILE = "settings.json"
LOCAL_FILE = "local_model.json"
# llama.cpp servers, Ollama, LM Studio, vLLM, text-generation-webui, SGLang
COMMON_PORTS = (18080, 18081, 18082, 8080, 11434, 1234, 8000, 8001, 5000, 30000)
SAVED_FIELDS = ("llm_provider", "llm_model", "llm_base_url", "llm_api_key",
                "local_base_url", "local_model", "experiences_dir")
ENV_FOR = {"llm_provider": "CN_LLM_PROVIDER", "llm_model": "CN_LLM_MODEL", "llm_base_url": "CN_LLM_BASE_URL",
           "llm_api_key": "CN_LLM_API_KEY", "experiences_dir": "CN_EXPERIENCES_DIR"}
# Used when the RAG core has neither config.local.json nor its example: a plain OpenAI-compatible server.
LOCAL_DEFAULTS = {
    "adapter": "openai_http", "temperature": 0, "context_budget": 32768, "max_output_tokens": 8192,
    "chars_per_token": 1, "timeout_seconds": 300, "response_format": "json_object",
    "extra_body": {"chat_template_kwargs": {"enable_thinking": False}},
}


def load(state_dir) -> dict:
    path = Path(state_dir) / FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if k in SAVED_FIELDS and v not in (None, "")}


def save(state_dir, changes: dict) -> dict:
    """Merge `changes` into the saved settings; a value of None or "" removes that key."""
    data = load(state_dir)
    for key, value in changes.items():
        if key not in SAVED_FIELDS:
            continue
        if value in (None, ""):
            data.pop(key, None)
        else:
            data[key] = value
    Path(state_dir).mkdir(parents=True, exist_ok=True)
    path = Path(state_dir) / FILE
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def env_locked() -> bool:
    """True when this process got its model from real environment variables (a one-off run)."""
    return bool(os.environ.get("CN_LLM_PROVIDER", "").strip())


def apply(settings, saved=None):
    """Overlay the saved choices on `settings` (in place) and return it."""
    saved = load(settings.state_dir) if saved is None else saved
    from pydantic import SecretStr
    for key in ("llm_provider", "llm_model", "llm_base_url", "llm_api_key", "experiences_dir"):
        if key not in saved or os.environ.get(ENV_FOR[key], "").strip():
            continue
        if key.startswith("llm_") and env_locked():
            continue
        value = saved[key]
        if key == "llm_api_key":
            value = SecretStr(value)
        elif key == "experiences_dir":
            value = Path(value)
        setattr(settings, key, value)
    provider = (settings.llm_provider or "local").strip().lower()
    if provider == "local" and saved.get("local_base_url") and saved.get("local_model") and not env_locked() \
            and not os.environ.get("CN_LLM_CONFIG", "").strip():
        settings.llm_config = pin_local(settings, saved["local_base_url"], saved["local_model"])
    return settings


# ---------------------------------------------------------------- local model discovery
def is_loopback(base_url: str) -> bool:
    try:
        parts = urlsplit(base_url)
        return parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost", "::1") and bool(parts.port)
    except ValueError:
        return False


def normalize(base_url: str) -> str:
    base = base_url.strip().rstrip("/")
    return base if base.endswith("/v1") else base + "/v1"


def probe(base_url: str, timeout: float = 1.5):
    """The models an OpenAI-compatible server reports, or None when nothing answers there."""
    request = urllib.request.Request(normalize(base_url) + "/models", headers={"Authorization": "Bearer local"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError):
        return None
    entries = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        return None
    models = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            continue
        status = entry.get("status")
        status = status.get("value") if isinstance(status, dict) else status
        # Servers that do not report a status serve every model they list.
        models.append({"id": entry["id"], "loaded": status in (None, "loaded", "ready", "running")})
    return models


def core_local_config(settings) -> dict:
    """The RAG core's config.local.json, raw (its tuned extra_body and budgets), else LOCAL_DEFAULTS.
    The pinned file itself is skipped, so re-pinning never builds on an earlier pin."""
    path = Path(settings.llm_config or Path(settings.job_rag_home) / "config.local.json")
    if path.name == LOCAL_FILE:
        path = Path(settings.job_rag_home) / "config.local.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        data = None
    if isinstance(data, dict) and data.get("adapter"):
        return data
    return json.loads(json.dumps(LOCAL_DEFAULTS))


def candidates(settings) -> list:
    seen, out = set(), []

    def add(url):
        if url and is_loopback(url):
            key = normalize(url)
            if key not in seen:
                seen.add(key)
                out.append(key)

    saved = load(settings.state_dir)
    add(saved.get("local_base_url", ""))
    config = core_local_config(settings)
    for entry in config.get("local_model_endpoints") or []:
        if isinstance(entry, dict):
            add(entry.get("base_url", ""))
    add(config.get("base_url", ""))
    add(settings.llm_base_url or "")
    for port in COMMON_PORTS:
        add(f"http://127.0.0.1:{port}/v1")
    return out


def discover(settings) -> list:
    """Every candidate endpoint that answers, with its models: [{base_url, models: [{id, loaded}]}]."""
    urls = candidates(settings)
    with ThreadPoolExecutor(max_workers=len(urls) or 1) as pool:
        results = list(pool.map(probe, urls))
    return [{"base_url": url, "models": models} for url, models in zip(urls, results) if models]


def pin_local(settings, base_url: str, model: str) -> Path:
    """Write state/local_model.json: the RAG core's local config pinned to one endpoint and model."""
    config = core_local_config(settings)
    config.pop("diagnostics_dir", None)
    base = normalize(base_url)
    config.update({"base_url": base, "model": model,
                   "local_model_endpoints": [{"base_url": base, "model": model}]})
    Path(settings.state_dir).mkdir(parents=True, exist_ok=True)
    path = Path(settings.state_dir) / LOCAL_FILE
    path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def auto_local(settings):
    """When no local config exists at all: the first loaded model any candidate endpoint serves."""
    for endpoint in discover(settings):
        for model in endpoint["models"]:
            if model["loaded"]:
                return pin_local(settings, endpoint["base_url"], model["id"])
    return None
