"""国内求职 Agent (cn-job-agent): multi-agent job search with evidence RAG on PostgreSQL + pgvector."""
import os
from pathlib import Path

__version__ = "1.2.2"

# The installed version ships the E5 embedding model in models/hub (Hugging Face cache layout).
# Point the cache there before huggingface_hub is imported, unless the user chose another cache.
_BUNDLED_MODELS = Path(__file__).resolve().parents[2] / "models" / "hub"
if _BUNDLED_MODELS.is_dir() and not os.environ.get("HF_HUB_CACHE") and not os.environ.get("HF_HOME"):
    os.environ["HF_HUB_CACHE"] = str(_BUNDLED_MODELS)
