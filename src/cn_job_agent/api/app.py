"""FastAPI app: the job agents behind a local web UI.

    cn-agent serve            http://127.0.0.1:8100  (API under /api, the React app at /)

Long work (a job-graph run, a collection) starts in a background thread and
returns its id at once; the browser follows progress over Server-Sent Events
(/api/runs/{id}/events, /api/collections/{id}/events). The server binds to
localhost and never returns the model API key.
"""
import asyncio
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import or_, select

from .. import llm as llm_module
from .. import setup_steps, ui_settings
from ..agents import postings as postings_module
from ..agents import runner
from ..agents.graph import build_graph
from ..config import PROJECT_ROOT, get_settings
from ..db.models import AgentRun, CollectionRun, JobPosting
from ..db.session import session_scope
from . import views
from .jobs import JobManager

FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"


class NewPosting(BaseModel):
    text: str = Field(min_length=20)
    title: str = ""
    company: str = ""
    city: str = ""
    url: str = ""
    channel: str = ""


class RunOptions(BaseModel):
    force: bool = False
    auto_approve: bool = False


class ModelChoice(BaseModel):
    provider: str
    model: str = ""
    base_url: str = ""
    api_key: str = ""


class FolderBody(BaseModel):
    path: str = Field(min_length=1)
    create: bool = False


class BatchBody(BaseModel):
    limit: int | None = Field(None, ge=1, le=10000)      # None: every posting not run yet
    auto_approve: bool = False


class ResumeBody(BaseModel):
    approve: bool | None = None


class ProfileBody(BaseModel):
    """What the setup page sends; checked against the same schema as profile.local.yaml."""
    roles: list[dict] = Field(default_factory=list)
    cities: list[str] = Field(default_factory=list)
    channels: list[str] = Field(default_factory=list)
    testamur_month: str = ""
    cscse_cert_date: str = ""
    birth_date: str = ""
    experience_years: int = Field(0, ge=0, le=50)
    education: dict = Field(default_factory=dict)
    exclude_titles: list[dict] = Field(default_factory=list)
    materials_omit: list[dict] = Field(default_factory=list)


def profile_errors(exc):
    """A pydantic ValidationError as short Chinese lines for the form."""
    names = {"roles": "岗位方向", "cities": "城市", "channels": "渠道", "testamur_month": "学位证书月份",
             "cscse_cert_date": "留服认证日期", "birth_date": "出生日期", "experience_years": "工作年限",
             "education": "学历", "exclude_titles": "不要的岗位类型", "materials_omit": "材料里不写的内容"}
    lines = []
    for error in exc.errors():
        where = names.get(str(error["loc"][0]), str(error["loc"][0])) if error["loc"] else "画像"
        lines.append(f"{where}：{error['msg'].removeprefix('Value error, ')}")
    return "；".join(lines)


class CollectBody(BaseModel):
    mode: str = "auto"


class DiscoverBody(BaseModel):
    request: str
    mode: str = "auto"


class DirectionBody(BaseModel):
    label: str
    keywords: list[str] = Field(default_factory=list)
    why: str = ""


class ExploreBody(BaseModel):
    directions: list[DirectionBody] = Field(default_factory=list)      # empty: propose them first
    mode: str = "auto"
    add_to_profile: bool = False


def create_app(settings=None, toolkit=None, checkpointer_factory=None, collect_options=None, workers=2,
               serve_frontend=True):
    settings = settings or get_settings()
    toolkit = toolkit or runner.Toolkit(settings)
    url = toolkit.database_url
    manager = JobManager(settings, toolkit, checkpointer_factory or (lambda: runner.postgres_checkpointer(settings)),
                         collect_options, workers)

    @asynccontextmanager
    async def lifespan(app):
        runner.recover_interrupted(url)
        yield
        manager.shutdown()

    app = FastAPI(title="cn-job-agent", version=setup_steps.version(), lifespan=lifespan)
    app.state.manager = manager

    # ---------------------------------------------------------------- overview
    @app.get("/api/overview")
    def overview():
        with session_scope(url) as s:
            return views.overview(s)

    @app.get("/api/profile")
    def get_profile():
        with session_scope(url) as s:
            return {"profile": views.profile_form(views.load_profile(s))}

    @app.put("/api/profile")
    def put_profile(body: ProfileBody):
        """Save the setup page's profile to the database (profile.local.yaml is not touched;
        `cn-agent profile` loads that file and replaces what was saved here)."""
        from pydantic import ValidationError

        from ..seed.loader import ProfileIn, load_profile
        data = body.model_dump()
        roles = [r for r in data["roles"] if (r.get("label") or "").strip()]
        for i, role in enumerate(roles, 1):
            role["label"] = role["label"].strip()
            role["key"] = role.get("key") or f"role{i}"
            role["keywords"] = [k.strip() for k in role.get("keywords") or [] if k and k.strip()]
        data["roles"] = roles
        data["cities"] = [c.strip() for c in data["cities"] if c and c.strip()]
        data["exclude_titles"] = [x for x in data["exclude_titles"] if (x.get("word") or "").strip()]
        data["materials_omit"] = [x for x in data["materials_omit"] if any((w or "").strip() for w in x.get("words") or [])]
        for key in ("testamur_month", "cscse_cert_date", "birth_date"):
            data[key] = data[key] or None
        if not roles:
            raise HTTPException(422, "岗位方向：至少填一个岗位方向和它的搜索关键词")
        if not data["cities"]:
            raise HTTPException(422, "城市：至少填一个目标城市")
        if not data["channels"]:
            raise HTTPException(422, "渠道：至少选一个")
        if any(not r["keywords"] for r in roles):
            raise HTTPException(422, "岗位方向：每个方向至少填一个搜索关键词")
        try:
            profile = ProfileIn.model_validate(data)
        except ValidationError as exc:
            raise HTTPException(422, profile_errors(exc)) from exc
        with session_scope(url) as s:
            row = load_profile(s, profile)
            return {"profile": views.profile_form(row)}

    @app.get("/api/model")
    def model():
        return current_model()

    # ---------------------------------------------------------------- setup: model choice, checks, first-run steps
    def current_model():
        try:
            resolved = llm_module.resolve(settings)
        except Exception as exc:  # noqa: BLE001 - shown in the UI
            return {"ok": False, "provider": settings.llm_provider, "error": str(exc)}
        return {"ok": True, "provider": resolved.provider, "label": resolved.label, "model": resolved.model,
                "host": resolved.host, "cloud": resolved.cloud, "privacy": resolved.privacy_note()}

    @app.get("/api/model/options")
    def model_options():
        saved = ui_settings.load(settings.state_dir)
        providers = []
        for key, p in llm_module.PROVIDERS.items():
            has_key = bool(saved.get("llm_api_key")) if saved.get("llm_provider") == key else False
            if not has_key and (settings.llm_provider or "").strip().lower() == key:
                has_key = settings.llm_api_key is not None or any(os.environ.get(n) for n in p.key_env)
            providers.append({"key": key, "label": p.label, "base_url": p.base_url, "has_key": has_key})
        return {"current": current_model(), "providers": providers, "local": ui_settings.discover(settings),
                "saved": {k: v for k, v in saved.items() if k != "llm_api_key"},
                "env_locked": ui_settings.env_locked()}

    @app.put("/api/model")
    def set_model(body: ModelChoice):
        if ui_settings.env_locked():
            raise HTTPException(409, "这次启动用环境变量 CN_LLM_PROVIDER 指定了模型，不能在网页上改；去掉它再启动")
        provider = body.provider.strip().lower()
        if provider == llm_module.LOCAL:
            if not body.base_url or not body.model:
                raise HTTPException(422, "选一个正在运行的本机模型")
            if not ui_settings.is_loopback(ui_settings.normalize(body.base_url)):
                raise HTTPException(422, "本机模型地址必须是 http://127.0.0.1:端口")
            changes = {"llm_provider": "local", "local_base_url": ui_settings.normalize(body.base_url),
                       "local_model": body.model}
        elif provider in llm_module.PROVIDERS:
            if not body.model.strip():
                raise HTTPException(422, "填写模型名（以服务商文档为准）")
            changes = {"llm_provider": provider, "llm_model": body.model.strip(),
                       "llm_base_url": body.base_url.strip()}
            if body.api_key.strip():
                changes["llm_api_key"] = body.api_key.strip()
        else:
            raise HTTPException(422, f"未知的模型服务：{provider}")
        # Try the choice on a copy first; save only what resolves.
        trial = ui_settings.apply(settings.model_copy(), {**ui_settings.load(settings.state_dir), **changes})
        if provider != llm_module.LOCAL and "llm_api_key" not in changes and trial.llm_api_key is None:
            trial.llm_api_key = settings.llm_api_key if settings.llm_provider == provider else None
        try:
            llm_module.resolve(trial)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(422, str(exc)) from exc
        if provider != llm_module.LOCAL and "llm_api_key" not in changes and trial.llm_api_key is not None:
            changes["llm_api_key"] = trial.llm_api_key.get_secret_value()
        ui_settings.save(settings.state_dir, changes)
        for field in ("llm_provider", "llm_model", "llm_base_url", "llm_api_key", "llm_config"):
            setattr(settings, field, getattr(trial, field))
        toolkit.reset_models()
        return current_model()

    @app.post("/api/model/test")
    def test_model():
        try:
            result = llm_module.ping(settings)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(422, str(exc)) from exc
        return {name: {"ok": ok, "detail": detail} for name, (ok, detail) in result.items()}

    @app.get("/api/setup")
    def setup_status():
        return setup_steps.status(settings)

    @app.put("/api/setup/experiences")
    def set_experiences(body: FolderBody):
        folder = Path(body.path.strip().strip('"')).expanduser()
        if not folder.is_absolute():
            raise HTTPException(422, "请填完整路径，例如 D:\求职\经历库")
        if body.create:
            folder.mkdir(parents=True, exist_ok=True)
        if not folder.is_dir():
            raise HTTPException(422, f"文件夹不存在：{folder}")
        ui_settings.save(settings.state_dir, {"experiences_dir": str(folder)})
        settings.experiences_dir = folder
        return setup_steps.status(settings)

    @app.post("/api/setup/{step}")
    def run_setup_step(step: str):
        try:
            if step == "migrate":
                setup_steps.migrate(settings)
            elif step == "seed":
                setup_steps.seed(settings)
            elif step == "index":
                setup_steps.index(settings, download=True)
            else:
                raise HTTPException(404, f"没有这个步骤：{step}")
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 - shown on the setup page
            raise HTTPException(422, f"{exc.__class__.__name__}: {exc}") from exc
        return setup_steps.status(settings)

    @app.get("/api/insights")
    def insights():
        with session_scope(url) as s:
            return views.insights(s)

    @app.get("/api/graph")
    def graph():
        """The compiled job graph's real topology, for the trace diagram."""
        drawn = build_graph(toolkit).get_graph()
        return {"nodes": [{"id": n} for n in drawn.nodes],
                "edges": [{"source": e.source, "target": e.target, "conditional": e.conditional} for e in drawn.edges]}

    # ---------------------------------------------------------------- postings
    @app.get("/api/postings")
    def list_postings(status: str | None = None, q: str | None = None, limit: int = Query(200, le=1000)):
        with session_scope(url) as s:
            query = select(JobPosting).order_by(JobPosting.id.desc()).limit(limit)
            if status:
                query = query.where(JobPosting.status == status)
            if q:
                like = f"%{q}%"
                query = query.where(or_(JobPosting.title.ilike(like), JobPosting.company_name.ilike(like),
                                        JobPosting.city.ilike(like)))
            return [views.posting_brief(p) for p in s.scalars(query)]

    @app.post("/api/postings", status_code=201)
    def add_posting(body: NewPosting):
        with session_scope(url) as s:
            try:
                posting, created = postings_module.add_posting(
                    s, body.text, source="web", title=body.title, company_name=body.company, city=body.city,
                    url=body.url, channel=body.channel if body.channel in ("campus", "social") else "")
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            return {"created": created, "posting": views.posting_brief(posting)}

    @app.get("/api/postings/{posting_id}")
    def get_posting(posting_id: int):
        with session_scope(url) as s:
            posting = s.get(JobPosting, posting_id)
            if posting is None:
                raise HTTPException(404, "没有这个岗位")
            profile = views.profile_dict(views.load_profile(s))
            latest = views.latest_run(posting)
            company = None
            if posting.company:
                company = {"key": posting.company.key, "name": posting.company.name, "portal": posting.company.portal,
                           "programs": [views.program_row(p, profile) for p in posting.company.programs]}
            return {**views.posting_brief(posting), "jd_text": posting.jd_text, "company_detail": company,
                    "runs": [views.run_brief(r) for r in sorted(posting.runs, key=lambda r: r.started_at,
                                                                  reverse=True)],
                    "latest": views.run_detail(latest) if latest else None}

    @app.post("/api/postings/{posting_id}/runs", status_code=202)
    def start_run(posting_id: int, body: RunOptions = RunOptions()):
        try:
            return {"run_id": manager.run_posting(posting_id, body.force, body.auto_approve)}
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    # ---------------------------------------------------------------- batches
    @app.get("/api/batch")
    def batch_state():
        """The batch running now (or null) and how many postings have not been run."""
        return {"batch": manager.current_batch(), "pending": len(runner.pending_postings(url, 1_000_000))}

    @app.post("/api/batch", status_code=202)
    def start_batch(body: BatchBody):
        try:
            return manager.start_batch(body.limit, body.auto_approve)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/batch/stop")
    def stop_batch():
        if not manager.stop_batch():
            raise HTTPException(409, "现在没有在运行的批次")
        return {"stopping": True}

    # ---------------------------------------------------------------- runs
    @app.get("/api/runs")
    def list_runs(limit: int = Query(50, le=500)):
        with session_scope(url) as s:
            runs = s.scalars(select(AgentRun).order_by(AgentRun.started_at.desc()).limit(limit))
            return [{**views.run_brief(r), "posting_id": r.posting_id, "posting_title": r.posting.title} for r in runs]

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str):
        with session_scope(url) as s:
            run = s.get(AgentRun, run_id)
            if run is None:
                raise HTTPException(404, "没有这个运行")
            return views.run_detail(run)

    @app.post("/api/runs/{run_id}/resume", status_code=202)
    def resume_run(run_id: str, body: ResumeBody):
        try:
            return {"run_id": manager.resume(run_id, body.approve)}
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get("/api/runs/{run_id}/report", response_class=PlainTextResponse)
    def run_report(run_id: str):
        with session_scope(url) as s:
            run = s.get(AgentRun, run_id)
            path = Path(run.report_path) if run and run.report_path else None
        outputs = Path(toolkit.outputs_dir).resolve()      # reports are only served from here
        if path is None or not path.resolve().is_relative_to(outputs) or not path.is_file():
            raise HTTPException(404, "这个运行还没有报告")
        return path.read_text(encoding="utf-8")

    @app.get("/api/runs/{run_id}/events")
    async def run_events(run_id: str, start: int = 0):
        return sse(run_id, start, lambda: _run_finished(run_id))

    def _run_finished(run_id):
        with session_scope(url) as s:
            run = s.get(AgentRun, run_id)
            return run is None or run.status != "running"

    # ---------------------------------------------------------------- materials (Chinese resume, greeting)
    MATERIAL_FILES = {"resume_zh.docx", "resume_zh.md", "greeting.txt"}

    @app.post("/api/runs/{run_id}/materials", status_code=202)
    def generate_materials(run_id: str):
        try:
            return {"job": manager.generate_materials(run_id)}
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get("/api/runs/{run_id}/materials")
    def get_materials(run_id: str):
        from ..agents import materials as materials_module
        folder = materials_module.latest(toolkit.outputs_dir, run_id)
        if folder is None:
            raise HTTPException(404, "还没有生成申请材料")
        data = json.loads((folder / "materials.json").read_text(encoding="utf-8"))
        data.pop("folder", None)                                  # no local paths in responses
        return {**data, "version": folder.name, "files": sorted(f.name for f in folder.iterdir()
                                                                 if f.name in MATERIAL_FILES)}

    @app.get("/api/runs/{run_id}/materials/{name}")
    def material_file(run_id: str, name: str):
        from ..agents import materials as materials_module
        folder = materials_module.latest(toolkit.outputs_dir, run_id)
        if folder is None or name not in MATERIAL_FILES or not (folder / name).is_file():
            raise HTTPException(404, "没有这个文件")
        return FileResponse(folder / name, filename=f"{run_id}-{name}")

    @app.post("/api/runs/{run_id}/interview", status_code=202)
    def generate_interview(run_id: str):
        try:
            return {"job": manager.generate_interview(run_id)}
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/runs/{run_id}/rejudge", status_code=202)
    def rejudge_run(run_id: str):
        """Judge again the requirements whose evidence judgment failed (model output unusable)."""
        try:
            return {"job": manager.rejudge(run_id)}
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get("/api/runs/{run_id}/interview")
    def get_interview(run_id: str):
        from ..agents import interview as interview_module
        folder = interview_module.latest(toolkit.outputs_dir, run_id)
        if folder is None:
            raise HTTPException(404, "还没有生成面试准备")
        data = json.loads((folder / "interview.json").read_text(encoding="utf-8"))
        data.pop("folder", None)
        return {**data, "version": folder.name}

    @app.get("/api/runs/{run_id}/interview/interview.md")
    def interview_file(run_id: str):
        from ..agents import interview as interview_module
        folder = interview_module.latest(toolkit.outputs_dir, run_id)
        if folder is None or not (folder / "interview.md").is_file():
            raise HTTPException(404, "没有这个文件")
        return FileResponse(folder / "interview.md", filename=f"{run_id}-interview.md")

    @app.get("/api/jobs/{key}/events")
    async def job_events(key: str, start: int = 0):
        return sse(key, start, lambda: True)

    # ---------------------------------------------------------------- collections
    @app.get("/api/collections")
    def list_collections(limit: int = Query(20, le=200)):
        with session_scope(url) as s:
            return [views.collection_brief(c) for c in
                    s.scalars(select(CollectionRun).order_by(CollectionRun.started_at.desc()).limit(limit))]

    @app.post("/api/collections", status_code=202)
    def start_collection(body: CollectBody):
        try:
            return {"collection_id": manager.start_collection(body.mode)}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/discover", status_code=202)
    def start_discovery(body: DiscoverBody):
        """The campus-source discovery skill: find the companies and recruiting sites for a field, then search them."""
        try:
            return {"collection_id": manager.start_discovery(body.request, body.mode)}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/directions")
    def get_directions():
        """The last directions proposed from the experiences library, or null."""
        from ..agents import suggest
        return {"suggestion": suggest.latest(settings, toolkit.outputs_dir)}

    @app.post("/api/directions", status_code=202)
    def propose_directions():
        """Read the experiences library and propose job directions; follow /api/jobs/{job}/events."""
        try:
            return {"job": manager.start_suggestion()}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/explore", status_code=202)
    def start_exploration(body: ExploreBody):
        """Find new companies for the directions, then search every site for them."""
        try:
            return {"collection_id": manager.start_exploration([d.model_dump() for d in body.directions], body.mode,
                                                               body.add_to_profile)}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/sources")
    def list_sources():
        """Recruiting sites the discovery skill found and kept: searched ones and manual links."""
        from .. import sources
        from ..db.models import JobSource
        with session_scope(url) as s:
            return [sources.source_brief(r) for r in s.scalars(select(JobSource).order_by(JobSource.verified_at.desc()))]

    @app.get("/api/skills")
    def list_skills():
        from .. import skills
        return [s.brief() for s in skills.load().values()]

    @app.get("/api/collections/{collection_id}")
    def get_collection(collection_id: str):
        with session_scope(url) as s:
            run = s.get(CollectionRun, collection_id)
            if run is None:
                raise HTTPException(404, "没有这次采集")
            return views.collection_detail(run, s)

    @app.get("/api/collections/{collection_id}/events")
    async def collection_events(collection_id: str, start: int = 0):
        return sse(collection_id, start, lambda: True)

    # ---------------------------------------------------------------- companies
    @app.get("/api/companies")
    def list_companies(city: list[str] | None = Query(None), all: bool = False):
        with session_scope(url) as s:
            return views.companies(s, city, all)

    # ---------------------------------------------------------------- server-sent events
    def sse(key, start, finished_elsewhere):
        """Events of one run or collection. Work started by another process (the CLI)
        has no events here: the stream then just reports the end once it is over."""
        async def stream():
            index, idle = max(0, start), 0
            while True:
                events, finished = manager.events_since(key, index)
                for event in events:
                    index += 1
                    yield f"id: {index}\ndata: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"
                if finished and not events:
                    break
                if not events and not manager.known(key) and await asyncio.to_thread(finished_elsewhere):
                    yield f"data: {json.dumps({'node': '__end__'})}\n\n"
                    break
                if not events:
                    idle += 1
                    if idle % 30 == 0:
                        yield ": keepalive\n\n"
                await asyncio.sleep(0.5)
        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ---------------------------------------------------------------- React app
    if serve_frontend and (FRONTEND_DIST / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                raise HTTPException(404)
            file = (FRONTEND_DIST / path).resolve()
            if path and file.is_file() and file.is_relative_to(FRONTEND_DIST.resolve()):
                return FileResponse(file)
            return FileResponse(FRONTEND_DIST / "index.html")

    return app
