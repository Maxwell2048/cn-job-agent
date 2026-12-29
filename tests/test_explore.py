"""按经历找岗位: directions proposed from the experiences library, and the run that searches for them."""
import json

import pytest
from langchain_core.messages import AIMessage
from langgraph.errors import GraphRecursionError
from sqlalchemy import select

from cn_job_agent.agents import discover as discover_module
from cn_job_agent.agents import explore as explore_module
from cn_job_agent.agents import planner, suggest
from cn_job_agent.agents.collect import load_profile as read_profile
from cn_job_agent.config import Settings, get_settings
from cn_job_agent.db.models import CollectionRun, JobSource, SearchProfile
from cn_job_agent.db.session import session_scope

from .test_collect import ScriptedChatModel, call
from .test_discover import fake_web, only_food

PROFILE = {"roles": [{"key": "agent", "label": "Agent 开发", "keywords": ["Agent"]}], "cities": ["北京"],
           "channels": ["campus"], "exclude_titles": [{"word": "产品经理", "unless": []}]}
FOOD = {"label": "食品研发", "fit": "strong", "why": "做过配方项目", "cites": ["E001"], "keywords": ["研发", "食品研发", "品控"]}
DATA = {"label": "数据分析", "fit": "possible", "why": "做过报表", "cites": ["E002"], "keywords": ["数据分析", "BI 工程师"]}


class SuggestLLM:
    model = "fake"
    prompt_char_budget = 200_000

    def __init__(self, *answers, error=None):
        self.answers, self.error, self.payloads = list(answers), error, []

    def generate_json(self, task, system, payload, schema=None, timeout_seconds=None, validate=None):
        assert task == "suggest_directions"
        self.payloads.append(payload)
        if self.error:
            raise self.error
        data = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        errors = validate(data) if validate else []
        if errors:
            exc = RuntimeError("；".join(errors))
            exc.error_type = "structure"
            raise exc
        return data


@pytest.fixture
def own_library(tmp_path, job_rag_home):
    folder = tmp_path / "experiences"
    folder.mkdir()
    (folder / "food.md").write_text(
        "# 配方项目\n\n## 背景\n课程项目\n\n## 我的工作 配方\n我设计了三种配方。\n结果：感官评分提高。\n"
        "相关能力：食品研发\n证据：[记录](https://example.com/secret)\n\n## 我的工作 报表\n我用 SQL 做了销售报表。\n", encoding="utf-8")
    (folder / "profile.md").write_text(
        "# 个人信息\n\n## 学历\n食品科学硕士\n\n## 工作权利\n签证编号 123456\n\n## 工作地点 Location\n某街 1 号\n", encoding="utf-8")
    return Settings(job_rag_home=job_rag_home, experiences_dir=folder, outputs_dir=tmp_path / "outputs")


# ---------------------------------------------------------------- the digest
def test_digest_keeps_the_work_and_leaves_private_sections_out(own_library):
    rows = suggest.digest(own_library)
    text = json.dumps(rows, ensure_ascii=False)
    assert "三种配方" in text and "食品研发" in text and "食品科学硕士" in text
    assert "123456" not in text and "某街" not in text and "example.com" not in text
    assert [r["id"] for r in rows] == [f"E{n:03d}" for n in range(1, len(rows) + 1)]


def test_digest_is_shortened_to_fit(own_library):
    long = "我做了很多事情。" * 400
    (own_library.experiences / "food.md").write_text(f"# 项目\n\n## 我的工作 甲\n{long}\n\n## 我的工作 乙\n{long}\n",
                                                     encoding="utf-8")
    rows = suggest.digest(own_library, max_chars=300)
    assert len(rows) >= 2 and sum(len(r["text"]) for r in rows) <= 300


def test_an_empty_library_says_so(own_library):
    for path in own_library.experiences.glob("*.md"):
        path.unlink()
    with pytest.raises(ValueError, match="经历库里还没有内容"):
        suggest.digest(own_library)


# ---------------------------------------------------------------- proposing directions
def test_suggest_returns_directions_with_their_evidence_and_keeps_them(own_library):
    llm = SuggestLLM({"directions": [FOOD, DATA]})
    result = suggest.suggest(own_library, llm, PROFILE)
    food = result["directions"][0]
    assert food["evidence"][0]["project"] == "配方项目" and food["new_keywords"] == food["keywords"]
    assert llm.payloads[0]["current_roles"] == [{"label": "Agent 开发", "keywords": ["Agent"]}]
    kept = suggest.latest(own_library)
    assert kept["directions"] == result["directions"] and kept["stale"] is False
    (own_library.experiences / "new.md").write_text("# 新项目\n\n## 我的工作\n做了检测。\n", encoding="utf-8")
    assert suggest.latest(own_library)["stale"] is True


@pytest.mark.parametrize("change, reason", [
    ({"cites": ["E999"]}, "编号不存在"),
    ({"cites": []}, "没有引用"),
    ({"keywords": ["工程师", "研发", "品控员"]}, "太宽"),
    ({"keywords": ["食品校招", "品控员", "食品研发"]}, "招聘用语"),
    ({"keywords": ["产品经理", "品控员", "食品研发"]}, "不要的岗位类型"),
    ({"label": "产品经理 / 产品规划"}, "不要的岗位类型"),
])
def test_unsupported_directions_are_sent_back(change, reason):
    problems = suggest.check({"directions": [{**FOOD, "keywords": ["食品研发", "品控员"], **change}]}, {"E001"}, PROFILE)
    assert reason in "".join(problems[0])


def test_what_still_fails_after_retries_is_dropped(own_library):
    bad = {**DATA, "cites": ["E999"]}
    result = suggest.suggest(own_library, SuggestLLM({"directions": [FOOD, bad]}), PROFILE)
    [only] = result["directions"]
    assert only["label"] == "食品研发" and "研发" not in only["keywords"]        # 研发 alone is too broad


def test_keywords_are_cut_to_the_part_titles_share():
    assert [suggest.stem(k) for k in ("后端开发工程师", "RAG 工程师", "算法工程师", "实施工程师", "数据开发")] == \
        ["后端开发", "RAG", "算法工程师", "实施工程师", "数据开发"]


def test_citations_are_few_and_spread_over_projects():
    by_id = {f"E{n:03d}": {"project": "甲" if n < 8 else "乙"} for n in range(1, 10)}
    assert suggest.pick_cites([*by_id, "E999"], by_id) == ["E001", "E008", "E002", "E009"]
    [d] = suggest.clean({"directions": [{**FOOD, "why": "做过配方（E001、E002）和报表"}]}, {"E001": {"project": "甲"}}, PROFILE)
    assert d["why"] == "做过配方和报表"


def test_an_excluded_direction_is_dropped_even_with_other_keywords():
    data = {"directions": [{**FOOD, "label": "产品经理方向", "keywords": ["产品规划", "需求分析"]}, FOOD]}
    assert [d["label"] for d in suggest.clean(data, {"E001": {"project": "甲"}}, PROFILE)] == ["食品研发"]


def test_a_model_that_is_down_is_not_asked_again(own_library):
    error = RuntimeError("down")
    error.error_type = "service_unavailable"
    llm = SuggestLLM(error=error)
    with pytest.raises(RuntimeError):
        suggest.suggest(own_library, llm, PROFILE)
    assert len(llm.payloads) == 1


def test_directions_join_the_profile_roles():
    roles = suggest.merge_roles(PROFILE["roles"], [{"label": "Agent 开发", "keywords": ["Agent", "智能体"]}, FOOD])
    assert roles[0]["keywords"] == ["Agent", "智能体"] and roles[1]["label"] == "食品研发"
    assert PROFILE["roles"][0]["keywords"] == ["Agent"]                         # the input is not changed


def test_the_planner_is_told_what_the_seeker_has_done():
    brief = planner.profile_brief({**PROFILE, "roles": [FOOD]})
    assert "做过配方项目" in brief
    assert "做过的事" not in planner.profile_brief(PROFILE)                      # an ordinary collection is unchanged


def test_picked_directions_are_checked():
    with pytest.raises(ValueError, match="太宽"):
        explore_module.normalize([{"label": "开发", "keywords": ["开发"]}], PROFILE)
    with pytest.raises(ValueError, match="至少一个关键词"):
        explore_module.normalize([{"label": "食品", "keywords": []}], PROFILE)


def test_directions_use_the_built_in_field_with_the_same_job_titles():
    agent = {"label": "Agent / 大模型应用开发", "keywords": ["后端开发", "算法工程师", "数据开发", "大模型"]}
    assert discover_module.fields_for_directions([agent])[0]["name"] == "计算机与软件"
    assert discover_module.fields_for_directions([{"label": "考古", "keywords": ["考古发掘"]}]) == []


class OneSiteAtATime:
    """A search agent that searches only the first site it is shown."""
    def __init__(self, broken_round=None):
        self.rounds, self.broken = [], broken_round

    def __call__(self, ws, model, max_steps, note):
        shown = [s["source"] for s in ws.list_sources()]
        self.rounds.append(shown)
        if len(self.rounds) == self.broken:
            raise GraphRecursionError("limit")
        ws.plan.append({"source": shown[0], "keyword": "x"})
        return []


class FakeWorkspace:
    profile, max_saves = {"channels": ["campus"]}, 100

    def __init__(self, n):
        self.collectors, self.plan, self.saved, self.per_source = {f"s{i}": i for i in range(n)}, [], [], None

    def list_sources(self):
        return [{"source": k, "cohort_status": "eligible", "channel": "campus"} for k in self.collectors]


def test_every_site_is_given_to_the_agent_and_skipped_ones_twice(monkeypatch):
    agent, ws = OneSiteAtATime(broken_round=2), FakeWorkspace(10)
    monkeypatch.setattr(planner, "run_agent", agent)
    trace = explore_module.search_all(ws, None)
    shown = [key for batch in agent.rounds for key in batch]
    assert set(shown) == set(ws.collectors) and max(map(len, agent.rounds)) == explore_module.SITES_PER_ROUND
    assert shown.count("s0") == 1 and shown.count("s1") == 2                # searched once; skipped, shown again
    assert len(ws.collectors) == 10 and "步数用完" in trace[0]["text"]


def test_parallel_feishu_searches_share_one_token():
    import time
    from concurrent.futures import ThreadPoolExecutor

    from cn_job_agent.collectors import FeishuCollector

    class Site:
        tokens = 0

        def request(self, method, url, json=None, headers=None):
            if url.endswith("csrf/token"):
                time.sleep(0.02)
                self.tokens += 1
                return {"data": {"token": f"t{self.tokens}"}}
            return {"code": 0, "data": {"job_post_list": [], "count": 0}}

    site = Site()
    collector = FeishuCollector(site, "https://x.jobs.feishu.cn", "feishu:x", "x", "某公司")
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(collector.search, "abcdef"))
    assert site.tokens == 1


# ---------------------------------------------------------------- the whole run
PICKED = [{"label": "食品研发", "keywords": ["研发管培生", "品控", "研发未来星"], "why": "做过配方项目"}]


@pytest.mark.pg
def test_agent_run_finds_a_company_then_searches_it(seeker, monkeypatch):
    only_food(monkeypatch)
    model = ScriptedChatModel(script=[
        call("probe_company", {"company": "蒙牛", "slugs": ["mengniu"], "urls": []}, 1),
        call("register_source", {"probe_id": "p1", "company": "蒙牛"}, 2),
        AIMessage(content="登记了蒙牛。"),
        call("search_jobs", {"source": "zhiye:mengniu", "keyword": "品控"}, 3),
        call("save_jobs", {"source": "zhiye:mengniu", "ids": ["102"], "reason": "做过配方，适合品控"}, 4),
        AIMessage(content="保存 1 个。"),
        AIMessage(content="国聘没有合适的。"),            # asked again about the site it skipped (国聘)
    ])
    events = []
    outcome = explore_module.explore(get_settings(), PICKED, mode="agent", database_url=seeker, http=fake_web(),
                                     chat_model=model, builtin={}, on_event=lambda _i, k, d: events.append(k))
    assert outcome.status == "done", outcome.error
    assert outcome.mode == "explore-agent" and [s["title"] for s in outcome.saved] == ["品控未来星"]
    assert events.index("directions") < events.index("register") < events.index("begin") < events.index("save")
    with session_scope(seeker) as s:
        run = s.get(CollectionRun, outcome.run_id)
        assert run.stats["directions"][0]["label"] == "食品研发"
        assert run.stats["discovery"]["registered"][0]["company"] == "蒙牛"


@pytest.mark.pg
def test_the_agent_cannot_save_a_title_the_profile_excludes(seeker):
    from cn_job_agent.collectors.zhiye import ZhiyeCollector
    site = ZhiyeCollector(fake_web(), "mengniu", "mengniu", "蒙牛", ("campus",))
    ws = planner.Workspace(seeker, {site.key: site}, {"cities": ["北京"], "channels": ["campus"],
                                                      "exclude_titles": [{"word": "人力资源", "unless": []}]}, None)
    ws.search_jobs(site.key, "未来星")
    result = ws.save_jobs(site.key, ["102", "103"])
    assert [s["title"] for s in result["saved"]] == ["品控未来星"] and "不要的岗位类型" in result["errors"][0]


@pytest.mark.pg
def test_a_company_that_was_not_found_twice_is_given_up(seeker):
    d = discover_module.Discovery(seeker, fake_web(), "食品科学校招", {"cities": []}, "test-run", builtin={})
    assert [d.probe_company("某公司", ["nosuchco"])["found"] for _ in range(2)] == [[], []]
    assert "不要再试" in d.probe_company("某公司", ["another"])["error"] and len(d.probed) == 2


@pytest.mark.pg
def test_running_out_of_steps_keeps_the_sites_whose_title_names_the_company(seeker):
    d = discover_module.Discovery(seeker, fake_web(), "食品", {"cities": []}, "test-run", builtin={}, directions=PICKED)
    model = ScriptedChatModel(script=[call("probe_company", {"company": c, "slugs": ["mengniu"], "urls": []}, i)
                                      for i, c in enumerate(("别的公司", "蒙牛", "某公司", "某公司"))])
    trace = discover_module.find_sites(d, model, max_steps=5)
    assert "步数用完" in trace[0]["text"]
    assert [(r["key"], r["company"]) for r in d.registered] == [("zhiye:mengniu", "蒙牛")]


@pytest.mark.pg
def test_without_a_model_the_picked_directions_are_searched_by_rules(seeker, monkeypatch):
    only_food(monkeypatch)
    monkeypatch.setattr(planner, "build_chat_model", lambda settings: (_ for _ in ()).throw(RuntimeError("offline")))
    outcome = explore_module.explore(get_settings(), PICKED, database_url=seeker, http=fake_web(), builtin={})
    assert outcome.status == "done" and outcome.mode == "explore-rules"
    assert sorted(s["title"] for s in outcome.saved) == ["品控未来星", "研发管培生"]
    with session_scope(seeker) as s:
        assert "zhiye:mengniu" in {r.key for r in s.scalars(select(JobSource))}
        fallbacks = [t for t in s.get(CollectionRun, outcome.run_id).trace if t["type"] == "fallback"]
        assert len(fallbacks) == 2


@pytest.mark.pg
def test_directions_are_proposed_first_when_none_are_picked(seeker, own_library, monkeypatch):
    only_food(monkeypatch)
    outcome = explore_module.explore(own_library, mode="rules", database_url=seeker, http=fake_web(), builtin={},
                                     get_llm=lambda: SuggestLLM({"directions": [{**FOOD, "keywords": ["品控", "研发管培生"]}]}))
    assert outcome.status == "done", outcome.error
    assert "品控未来星" in [s["title"] for s in outcome.saved]
    with session_scope(seeker) as s:
        assert s.get(CollectionRun, outcome.run_id).stats["directions"][0]["label"] == "食品研发"


@pytest.mark.pg
def test_api_proposes_directions_and_searches_the_picked_ones(world, own_library, monkeypatch):
    from contextlib import nullcontext

    from fastapi.testclient import TestClient
    from langgraph.checkpoint.memory import InMemorySaver

    from cn_job_agent.api import create_app

    from .conftest import FakeToolkit
    only_food(monkeypatch)
    llm = SuggestLLM({"directions": [{**FOOD, "keywords": ["食品研发", "品控"]}]})
    kit = FakeToolkit(world["url"], llm, world["embedder"], world["outputs"])
    app = create_app(own_library, toolkit=kit, checkpointer_factory=lambda: nullcontext(InMemorySaver()),
                     collect_options={"discover": {"http": fake_web(), "builtin": {}}}, serve_frontend=False)
    with TestClient(app) as client:
        assert client.get("/api/directions").json() == {"suggestion": None}
        job = client.post("/api/directions").json()["job"]
        app.state.manager.wait(job)
        events = app.state.manager.events_since(job, 0)[0]
        assert [e["node"] for e in events] == ["__start__", "suggested", "__end__"], events
        [direction] = client.get("/api/directions").json()["suggestion"]["directions"]
        assert direction["evidence"][0]["project"] == "配方项目"

        assert client.post("/api/explore", json={"directions": [{"label": "x", "keywords": ["开发"]}]}).status_code == 422
        r = client.post("/api/explore", json={"directions": [direction], "mode": "rules", "add_to_profile": True})
        assert r.status_code == 202, r.text
        collection_id = r.json()["collection_id"]
        app.state.manager.wait(collection_id)
        detail = client.get(f"/api/collections/{collection_id}").json()
        assert detail["status"] == "done" and detail["mode"] == "explore-rules" and detail["query"] == "食品研发"
        assert detail["directions"][0]["keywords"] == ["食品研发", "品控"]
    with session_scope(world["url"]) as s:
        roles = s.scalar(select(SearchProfile).where(SearchProfile.name == "default")).roles
        assert [r["label"] for r in roles] == ["Agent", "食品研发"] and "why" not in roles[1]
    assert read_profile(world["url"])["roles"][1]["keywords"] == ["食品研发", "品控"]
