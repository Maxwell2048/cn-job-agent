"""First-run setup: what is ready, and the steps the setup page can run itself.

Each check returns {"ok": bool, "title": str, "detail": str}; the page lists them in order and
offers the matching action next to any that is not ready. The same functions back the CLI.
"""
from pathlib import Path

from sqlalchemy import func, select, text

from .config import PROJECT_ROOT


def head_revision() -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    return ScriptDirectory.from_config(Config(str(PROJECT_ROOT / "alembic.ini"))).get_current_head()


def migrate(settings):
    from alembic import command
    from alembic.config import Config
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["database_url"] = settings.database_url
    command.upgrade(config, "head")
    from .agents.runner import setup_checkpointer
    setup_checkpointer(settings)


def seed(settings):
    from .db.session import session_scope
    from .seed.loader import load_seed, read_seed
    data = read_seed(settings.seed_path)
    with session_scope(settings.database_url) as session:
        return load_seed(session, data)


def embedder_cached(model_name: str) -> bool:
    try:
        from huggingface_hub import try_to_load_from_cache
    except ImportError:  # pragma: no cover - a dependency of sentence-transformers
        return False
    return isinstance(try_to_load_from_cache(model_name, "config.json"), str)


def bridge_model(settings) -> str:
    from .rag import bridge
    return bridge.search_module(settings.job_rag_home).MODEL


def download_embedder(settings) -> str:
    """Fetch the E5 model into the Hugging Face cache once, so later runs can stay offline."""
    from .rag.embedder import E5Embedder
    model = bridge_model(settings)
    E5Embedder(model, offline=False)
    return model


def index(settings, download=False):
    """Embed the experiences library into PostgreSQL; download the E5 model first if asked."""
    from .db.session import session_scope
    from .rag import bridge, store
    from .rag.embedder import E5Embedder
    model = bridge.search_module(settings.job_rag_home).MODEL
    embedder = E5Embedder(model, offline=settings.offline and not download)
    chunks = bridge.experience_chunks(settings.job_rag_home, settings.experiences, embedder.tokenizer)
    with session_scope(settings.database_url) as session:
        return store.index_chunks(session, embedder, chunks)


def _check(ok, title, detail, action=None):
    return {"ok": bool(ok), "title": title, "detail": detail, "action": None if ok else action}


def status(settings) -> dict:
    from . import llm
    from .db.models import Company, KbChunk, SearchProfile
    from .db.session import database_status, session_scope
    from .rag import bridge

    checks = {}
    db_ok, message = database_status(settings.database_url)
    revision = None
    counts = {"companies": 0, "chunks": 0, "profile": False}
    if db_ok:
        try:
            with session_scope(settings.database_url) as s:
                revision = s.execute(text("select version_num from alembic_version")).scalar()
                counts["companies"] = s.scalar(select(func.count()).select_from(Company)) or 0
                counts["chunks"] = s.scalar(select(func.count()).select_from(KbChunk)) or 0
                counts["profile"] = s.scalar(select(SearchProfile.id).where(SearchProfile.name == "default")) is not None
        except Exception:  # noqa: BLE001 - tables missing: not migrated yet
            revision = None
    head = head_revision()
    if not db_ok:
        from . import bundle
        if bundle.is_bundled():
            hint = "内置数据库没有启动：关掉程序窗口后重新打开「国内求职 Agent」。"
        else:
            hint = "确认 Docker Desktop 已启动，再运行 docker compose up -d db。"
        checks["database"] = _check(False, "数据库", f"{message}。{hint}")
    else:
        checks["database"] = _check(revision == head, "数据库",
                                    message if revision == head else f"{message}；需要升级到 {head}", "migrate")

    try:
        module = bridge.search_module(settings.job_rag_home)
        model_name = module.MODEL
        checks["rag_core"] = _check(True, "检索核心", f"{settings.job_rag_home}")
    except Exception as exc:  # noqa: BLE001
        model_name = None
        checks["rag_core"] = _check(False, "检索核心", str(exc))
    cached = bool(model_name) and embedder_cached(model_name)
    checks["embedder"] = _check(cached, "向量模型",
                                f"{model_name or '未知'}：{'已下载' if cached else '还没下载（约 470 MB，只需一次）'}",
                                "index")

    folder = Path(settings.experiences)
    files = sorted(folder.glob("*.md")) if folder.is_dir() else []
    if not files:
        detail = f"{folder}：{'文件夹不存在' if not folder.is_dir() else '里面还没有 .md 文件'}"
        checks["experiences"] = _check(False, "经历库", detail, "experiences")
    else:
        indexed = counts["chunks"] > 0
        checks["experiences"] = _check(indexed, "经历库",
                                       f"{folder}：{len(files)} 个文件，已入库 {counts['chunks']} 个片段"
                                       if indexed else f"{folder}：{len(files)} 个文件，还没入库", "index")

    try:
        resolved = llm.resolve(settings)
        checks["model"] = _check(True, "语言模型", f"{resolved.label} · {resolved.model}")
    except Exception as exc:  # noqa: BLE001
        checks["model"] = _check(False, "语言模型", str(exc), "model")

    checks["seed"] = _check(counts["companies"] > 0, "校招资料",
                            f"{counts['companies']} 家企业" if counts["companies"] else "还没导入", "seed")
    checks["profile"] = _check(counts["profile"], "求职画像",
                               "已设置" if counts["profile"] else "还没设置想找的岗位和城市", "profile")
    return {"ready": all(c["ok"] for c in checks.values()), "checks": checks,
            "experiences_dir": str(folder), "version": version()}


def version() -> str:
    from importlib.metadata import PackageNotFoundError
    from importlib.metadata import version as package_version
    try:
        return package_version("cn-job-agent")
    except PackageNotFoundError:  # the installed version runs from src/ without package metadata
        import re
        try:
            text = (PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        except OSError:
            return "dev"
        match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M)
        return match.group(1) if match else "dev"
