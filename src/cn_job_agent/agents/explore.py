"""按经历找岗位: from the experiences library to saved postings, in one collection run.

    1. directions   what to look for: picked by the seeker, or proposed here (agents/suggest.py)
    2. companies    the campus-source discovery skill finds and registers new recruiting sites for them
    3. search       the search planner looks on every site, old and new, with the directions' titles;
                    it is told what the seeker has done, not only the keywords

Steps 2 and 3 each fall back to their rules mode when the model fails (mode "auto"), so a step
that breaks does not lose the other. Proposing directions always needs a model.

The run is a collection_runs row (mode "explore-agent" / "explore-rules"); stats["directions"] keeps
the directions, stats["discovery"] the companies that were checked.
"""
from datetime import datetime, timezone

from langgraph.errors import GraphRecursionError

from ..collectors import Http, build_collectors
from ..db.models import CollectionRun
from ..db.session import session_scope
from . import discover as discover_module
from . import planner, suggest
from .collect import CollectionOutcome, default_max_searches, load_profile, new_collection_id, open_run, planned_work

MODES = ("auto", "agent", "rules")
# Postings the agent may save per site: without a limit the first few big sites used up the whole run,
# and the companies found a minute earlier were never searched.
PER_SOURCE = 3
# Sites given to the agent at a time. Shown all 40, it stopped after anything from 3 to 12 of them.
SITES_PER_ROUND = 8
MAX_PROBES = 30


def normalize(directions, profile):
    """Directions as the web page or CLI sends them, checked: [{key, label, keywords, why}]."""
    out = []
    for i, d in enumerate(directions or [], 1):
        label = (d.get("label") or "").strip()[:40]
        keywords = list(dict.fromkeys(k.strip() for k in d.get("keywords") or [] if k and k.strip()))
        bad = [f"「{k}」{suggest.keyword_error(k, profile)}" for k in keywords if suggest.keyword_error(k, profile)]
        if bad:
            raise ValueError("关键词不能用：" + "；".join(bad))
        if not label or not keywords:
            raise ValueError("每个方向都要有名字和至少一个关键词")
        out.append({"key": f"exp{i}", "label": label, "keywords": keywords[:20], "why": (d.get("why") or "").strip()[:300]})
    if len(out) > 8:
        raise ValueError("一次最多找 8 个方向")
    return out


def title(directions):
    return "、".join(d["label"] for d in directions)


SEARCH_NOTE = (f"\n每个来源最多保存 {PER_SOURCE} 个，挑和求职者做过的事最贴近的。list_sources 列出的来源每个都要搜。"
               "\n每个方向的岗位分开调用 save_jobs，reason 写明这些岗位和求职者做过的哪件事对得上。")


def search_all(ws, chat_model):
    """The search agent, a few sites at a time until every site was searched; a site it skipped gets one more
    round. Stops early when the run has saved all it may."""
    everything, trace = ws.collectors, []
    pending = [(s["source"], 1) for s in planner.eligible_sources(ws)]
    ws.per_source = PER_SOURCE
    try:
        while pending and len(ws.saved) < ws.max_saves:
            batch, pending = pending[:SITES_PER_ROUND], pending[SITES_PER_ROUND:]
            ws.collectors = {key: everything[key] for key, _ in batch}      # all the agent can see this round
            try:
                trace += planner.run_agent(ws, chat_model, max_steps=60, note=SEARCH_NOTE)
            except GraphRecursionError:                                     # what it saved so far is kept
                trace.append({"type": "answer", "text": "这一批来源的步数用完，换下一批。"})
            searched = {p["source"] for p in ws.plan}
            pending += [(key, 2) for key, tries in batch if key not in searched and tries == 1]
    finally:
        ws.collectors = everything
    return trace


def _step(mode, name, agent, rules, trace):
    """Run one step with the model, or by rules; returns the mode used."""
    if mode in ("auto", "agent"):
        try:
            trace += agent()
            return "agent"
        except Exception as exc:  # noqa: BLE001 - model offline, no tool support, or a failed step
            if mode == "agent":
                raise
            trace.append({"type": "fallback", "text": f"{name}：Agent 模式不可用，改用规则模式：{exc.__class__.__name__}: "
                                                      f"{str(exc)[:300]}"})
    trace += rules() or []
    return "rules"


def explore(settings, directions=None, mode="auto", database_url=None, http=None, chat_model=None, get_llm=None,
            run_id=None, on_event=None, builtin=None, max_saves=100, outputs_dir=None):
    """Returns a CollectionOutcome. `directions` None: propose them first and search them all."""
    if mode not in MODES:
        raise ValueError("mode 必须是 auto、agent 或 rules")
    url = database_url or settings.database_url
    profile = load_profile(url)
    directions = normalize(directions, profile)
    run_id = run_id or new_collection_id()
    open_run(url, run_id, f"explore-{mode}", {"directions": directions})
    emit = (lambda kind, data: on_event(run_id, kind, data)) if on_event else (lambda kind, data: None)
    own_http = http is None
    http = http or Http()
    trace, used, status, error, d, ws = [], mode, "done", "", None, None
    try:
        if not directions:
            emit("phase", {"text": "正在读经历库，推荐岗位方向"})
            if get_llm is None:
                from .matching import build_llm
                llm = build_llm(settings)
            else:
                llm = get_llm()
            directions = normalize(suggest.suggest(settings, llm, profile, outputs_dir)["directions"], profile)
            trace.append({"type": "directions", "text": "；".join(f"{x['label']}（{'、'.join(x['keywords'])}）"
                                                                 for x in directions)})
        emit("directions", {"directions": directions})
        model = {}

        def chat():
            if "model" not in model:
                model["model"] = chat_model or planner.build_chat_model(settings)
            return model["model"]

        # -------------------------------------------------- new companies
        emit("phase", {"text": "正在找招这些方向的新企业"})
        d = discover_module.Discovery(url, http, title(directions), profile, run_id, on_event=emit, builtin=builtin,
                                      directions=directions, max_probes=MAX_PROBES)
        _step(mode, "找新企业", lambda: discover_module.find_sites(d, chat()),
              lambda: discover_module.register_known(d), trace)

        # -------------------------------------------------- every site, old and new
        wanted = {**profile, "roles": directions}
        collectors = dict(builtin) if builtin is not None else \
            build_collectors(http, profile.get("cities") or (), database_url=url)
        for key, collector in d.ws.collectors.items():
            collectors.setdefault(key, collector)
        fresh = [r["key"] for r in d.registered if r["key"] in collectors]       # searched first
        collectors = {**{k: collectors[k] for k in fresh}, **collectors}
        ws = planner.Workspace(url, collectors, wanted, run_id, max_saves=max_saves,
                               max_searches=default_max_searches(wanted, collectors), on_event=emit)

        def search_agent():
            chat_model_ = chat()
            emit("begin", planned_work(ws, "agent"))
            return search_all(ws, chat_model_)

        def search_rules():
            emit("begin", planned_work(ws, "rules"))
            return planner.run_rules(ws)

        used = _step(mode, "搜索岗位", search_agent, search_rules, trace)
    except Exception as exc:  # noqa: BLE001 - recorded on the run
        status, error = "failed", f"{exc.__class__.__name__}: {exc}"
    finally:
        if own_http:
            http.close()
        with session_scope(url) as s:
            run = s.get(CollectionRun, run_id)
            run.mode, run.status, run.error = f"explore-{used}", status, error
            run.plan = ws.plan if ws else []
            run.stats = {**(ws.stats() if ws else {}), "saved_ids": ws.saved if ws else [],
                         "changed_ids": ws.changed if ws else [], "directions": directions,
                         "discovery": d.summary() if d else None}
            run.trace = trace
            run.finished_at = datetime.now(timezone.utc)
    return CollectionOutcome(run_id, f"explore-{used}", status, ws.stats() if ws else {},
                             ws.saved if ws else [], ws.plan if ws else [], error)
