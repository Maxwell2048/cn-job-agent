"""The campus-source discovery skill: probes, the source store, the skill registry and whole runs,
against a fake web (no network) shaped like the real zhiye, Feishu and 国聘 answers."""
import json

import httpx
import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import select

from cn_job_agent import skills, sources
from cn_job_agent.agents import discover as discover_module
from cn_job_agent.collectors import Http, build_collectors
from cn_job_agent.config import get_settings
from cn_job_agent.db.models import CollectionRun, Company, JobPosting, JobSource
from cn_job_agent.db.session import session_scope
from cn_job_agent.seed.loader import ProfileIn, load_profile

# ---------------------------------------------------------------- a fake web
MENGNIU = [  # (id, title, category id, cities)
    (101, "研发未来星（产品开发方向）", "2", ["内蒙古·呼和浩特市"]),
    (102, "品控未来星", "2", ["北京市"]),
    (103, "人力资源未来星", "2", ["北京市"]),
    (104, "研发实习生", "2", ["北京市"]),
    (201, "区域销售经理", "1", ["北京市"]),
]


def zhiye_rows(rows, body):
    wanted = body["Category"]
    keyword = body.get("KeyWords") or ""
    hits = [r for r in rows if r[2] in wanted and keyword in r[1]]
    return {"Code": 200, "Count": len(hits), "Data": [
        {"Id": i, "JobAdName": title, "CategoryId": int(cat), "Category": "校园招聘" if cat == "2" else "社会招聘",
         "LocNames": cities, "PostDate": "2026-12-01", "Duty": "负责乳制品研发", "Require": "食品科学相关专业"}
        for i, title, cat, cities in hits[body["PageIndex"] * body["PageSize"]:(body["PageIndex"] + 1) * body["PageSize"]]]}


IGUOPIN_ROWS = [
    {"job_id": 9001, "job_name": "研发管培生", "company_name": "白象食品股份有限公司", "contents": "负责方便食品研发",
     "district_list": [{"area_cn": "北京-朝阳区"}], "nature_cn": "校招", "status": 1, "major_cn": ["食品科学与工程"]},
    {"job_id": 9002, "job_name": "质量管理工程师", "company_name": "某汽车有限公司", "contents": "负责整车质量",
     "district_list": [{"area_cn": "北京-顺义区"}], "nature_cn": "校招", "status": 1},
]


def fake_web(requests=None):
    def handler(request):
        if requests is not None:
            requests.append(str(request.url))
        host, path = request.url.host, request.url.path
        if host == "mengniu.zhiye.com":
            if path.endswith("GetJobAdPageList"):
                return httpx.Response(200, json=zhiye_rows(MENGNIU, json.loads(request.content)))
            return httpx.Response(200, text="<html><title>蒙牛招聘官网</title></html>")
        if host.endswith(".zhiye.com"):           # not a tenant: an HTML error page, not JSON
            return httpx.Response(200, text="<html><title>Not Found</title></html>")
        if host.endswith(".jobs.feishu.cn"):
            return httpx.Response(404, text="site not exist")
        if host == "www.yili.com":
            return httpx.Response(200, text='<a href="https://yili.hotjob.cn/">校园招聘</a>')
        if host == "www.wens.com.cn":
            if path == "/join":
                return httpx.Response(200, text='<a href="https://app.mokahr.com/campus-recruitment/wens/92366#/">网申</a>')
            return httpx.Response(200, text='<a href="/join">加入我们</a><a href="/news">新闻</a>')
        if host == "gp-api.iguopin.com":
            if path.endswith("tree"):
                return httpx.Response(200, json={"code": 200, "data": [{"value": "000000", "children": [
                    {"value": "110000", "label": "北京", "children": [{"value": "110100", "label": "北京市"}]}]}]})
            body = json.loads(request.content)
            rows = [r for r in IGUOPIN_ROWS if body["search"]["keyword"] in r["job_name"] + r["contents"]]
            return httpx.Response(200, json={"code": 200, "data": {"list": rows if body["search"]["page"] == 1 else [],
                                                                    "total": len(rows)}})
        return httpx.Response(404)
    return Http(transport=httpx.MockTransport(handler), min_interval=0, retry_wait=0)


# ---------------------------------------------------------------- probes (no database)
def test_zhiye_probe_reports_the_site_and_its_open_postings():
    found = sources.probe_zhiye(fake_web(), "mengniu")
    assert found.key == "zhiye:mengniu" and found.automatable
    assert found.counts == {"campus": 4, "social": 1} and found.channels == ["campus", "social"]
    assert found.site_title == "蒙牛招聘官网" and found.samples[0].startswith("研发未来星")


def test_a_guess_that_is_not_a_tenant_is_not_found():
    http = fake_web()
    assert sources.probe_zhiye(http, "nosuchco") is None
    assert sources.probe_feishu(http, "nosuchco") is None
    assert sources.probe_zhiye(http, "../evil") is None        # only plain slugs are tried


def test_careers_pages_lead_to_platforms_one_link_deep():
    http = fake_web()
    yili = sources.inspect_page(http, "https://www.yili.com")
    assert [(f.platform, f.tenant, f.automatable) for f in yili] == [("hotjob", "yili", False)]
    wens = sources.inspect_page(http, "https://www.wens.com.cn")      # via its "加入我们" page
    assert [(f.platform, f.tenant, f.automatable) for f in wens] == [("moka", "wens", False)]
    assert sources.inspect_page(http, "javascript:alert(1)") == []


def test_probe_combines_guesses_and_pages_without_repeats():
    found = sources.probe(fake_web(), "蒙牛", ["mengniu", "MengNiu", "mn"], ["https://www.yili.com"])
    assert [f.key for f in found] == ["zhiye:mengniu", "hotjob:yili"]


def test_iguopin_employers_ranks_by_postings():
    employers = sources.iguopin_employers(fake_web(), "研发")
    assert employers[0][0] == "白象食品股份有限公司" and employers[0][1] == 1


def test_field_filter_drops_other_industries():
    http = fake_web()
    from cn_job_agent.collectors.iguopin import IguopinCollector
    narrowed = discover_module.FieldFilter(IguopinCollector(http, ["北京"]), ["食品", "乳"])
    titles = [j.title for j in narrowed.search("管理", limit=10) + narrowed.search("研发", limit=10)]
    assert titles == ["研发管培生"]                      # the car maker's 质量管理 is not a food job
    assert narrowed.key == "iguopin"


# ---------------------------------------------------------------- the skill itself (no database)
def test_skill_is_registered_with_its_tools_and_routes_requests():
    skill = skills.get("campus_sources")
    assert skill.title == "校招来源发现" and "probe_company" in skill.tools and "register_source" in skill.tools
    assert skills.route("食品科学校招") is skill and skills.route("今天天气怎么样") is None
    assert "probe_company" in skill.instructions


def test_built_in_fields_have_words_and_checked_sites():
    fields = skills.campus_fields()
    names = [f["name"] for f in fields]
    assert "食品科学与工程" in names and "计算机与软件" in names
    for f in fields:
        assert f["keywords"] and f["anchors"] and f["companies"], f["name"]
        for company in f["companies"]:
            assert company.get("zhiye") or company.get("feishu") or company.get("site"), company


@pytest.mark.parametrize("request_text, field, cities, bare", [
    ("食品科学校招", "食品科学与工程", [], "食品科学"),
    ("武汉计算机2027届校招", "计算机与软件", ["武汉"], "计算机"),
    ("环境工程校招", None, [], "环境工程"),
])
def test_request_parsing(request_text, field, cities, bare):
    matched = discover_module.field_for(request_text)
    assert (matched[0]["name"] if matched else None) == field
    assert discover_module.request_cities(request_text) == cities
    assert discover_module.bare_field(request_text) == bare


# ---------------------------------------------------------------- with the database
@pytest.fixture
def seeker(pg_url):
    with session_scope(pg_url) as s:
        s.query(JobPosting).filter(JobPosting.source.in_(["iguopin", "zhiye:mengniu"])).delete()
        s.query(JobSource).delete()
        s.query(Company).filter(Company.note.like("%校招来源发现%")).delete(synchronize_session=False)
        load_profile(s, ProfileIn.model_validate({
            "roles": [{"key": "agent", "label": "Agent 开发", "keywords": ["Agent"]}],
            "cities": ["北京"], "channels": ["campus"], "testamur_month": "2026-08"}))
    return pg_url


def only_food(monkeypatch):
    """The built-in food field cut to three companies, so a run probes a known, small set."""
    food = next(f for f in skills.campus_fields() if f["name"] == "食品科学与工程")
    trimmed = {**food, "companies": [{"name": "蒙牛", "zhiye": "mengniu"}, {"name": "伊利", "site": "https://www.yili.com"},
                                     {"name": "不存在的公司", "zhiye": "nosuchco"}]}
    monkeypatch.setattr(skills, "campus_fields", lambda: [trimmed])


@pytest.mark.pg
def test_register_keeps_a_site_and_collections_search_it(seeker):
    found = sources.probe_zhiye(fake_web(), "mengniu")
    with session_scope(seeker) as s:
        row = sources.register(s, found, "蒙牛", "食品科学与工程", found_by="test")
        again = sources.register(s, found, "蒙牛", "乳品", found_by="test")
        assert row.id == again.id and row.fields == ["食品科学与工程", "乳品"] and row.status == "active"
        company = s.scalar(select(Company).where(Company.key == row.company_key))
        assert company.name == "蒙牛" and company.portal == "https://mengniu.zhiye.com"
    collectors = build_collectors(fake_web(), ["北京"], database_url=seeker)
    assert "zhiye:mengniu" in collectors and collectors["zhiye:mengniu"].company_name == "蒙牛"
    assert "zhiye:mengniu" not in build_collectors(None, ())          # only with the database


@pytest.mark.pg
def test_rules_mode_finds_registers_and_searches(seeker, monkeypatch):
    only_food(monkeypatch)
    events = []
    outcome = discover_module.discover(get_settings(), "食品科学校招", mode="rules", database_url=seeker,
                                       http=fake_web(), on_event=lambda _id, kind, data: events.append((kind, data)))
    assert outcome.status == "done" and outcome.mode == "discover-rules"
    titles = sorted(s["title"] for s in outcome.saved)
    # 蒙牛's campus R&D and QC jobs in 北京 (not HR, not the intern, not the social sales job) and 国聘's food job.
    assert titles == ["品控未来星", "研发管培生"]
    with session_scope(seeker) as s:
        kept = {r.key: r.status for r in s.scalars(select(JobSource))}
        assert kept == {"zhiye:mengniu": "active", "hotjob:yili": "manual"}
        run = s.get(CollectionRun, outcome.run_id)
        found = run.stats["discovery"]
        assert found["field"] == "食品科学与工程" and found["cities"] == ["北京"]
        assert [p["company"] for p in found["probed"] if not p["found"]] == ["不存在的公司"]
        assert run.mode == "discover-rules" and run.status == "done"
    kinds = [k for k, _ in events]
    assert kinds.index("probe") < kinds.index("register") < kinds.index("begin") < kinds.index("search")


@pytest.mark.pg
def test_agent_mode_registers_only_what_it_probed(seeker, monkeypatch):
    from .test_collect import ScriptedChatModel, call
    only_food(monkeypatch)
    model = ScriptedChatModel(script=[
        call("field_hints", {}, 1),
        call("register_source", {"probe_id": "p9", "company": "编造的公司"}, 2),     # never probed: refused
        call("probe_company", {"company": "蒙牛", "slugs": ["mengniu"], "urls": []}, 3),
        call("register_source", {"probe_id": "p1", "company": "蒙牛"}, 4),
        call("search_jobs", {"source": "zhiye:mengniu", "keyword": "研发"}, 5),
        call("save_jobs", {"source": "zhiye:mengniu", "ids": ["101"], "reason": "乳品研发"}, 6),
        AIMessage(content="登记了蒙牛，保存 1 个岗位。"),
    ])
    outcome = discover_module.discover(get_settings(), "食品科学校招", mode="agent", database_url=seeker,
                                       http=fake_web(), chat_model=model)
    assert outcome.status == "done" and outcome.mode == "discover-agent"
    assert [s["title"] for s in outcome.saved] == ["研发未来星（产品开发方向）"]   # the model's own choice
    with session_scope(seeker) as s:
        assert [r.key for r in s.scalars(select(JobSource))] == ["zhiye:mengniu"]
        trace = s.get(CollectionRun, outcome.run_id).trace
        refused = next(t for t in trace if t["type"] == "tool_result" and t["tool"] == "register_source")
        assert "不是本次 probe_company 的结果" in refused["text"]


@pytest.mark.pg
def test_discovery_needs_a_request(seeker):
    with pytest.raises(ValueError):
        discover_module.discover(get_settings(), "  ", database_url=seeker, http=fake_web())


@pytest.mark.pg
def test_api_runs_the_skill_and_lists_sources(world, monkeypatch):
    from contextlib import nullcontext

    from fastapi.testclient import TestClient
    from langgraph.checkpoint.memory import InMemorySaver

    from cn_job_agent.api import create_app

    from .conftest import FakeLLM, FakeToolkit
    only_food(monkeypatch)
    with session_scope(world["url"]) as s:
        s.query(JobSource).delete()
    kit = FakeToolkit(world["url"], FakeLLM(), world["embedder"], world["outputs"])
    app = create_app(get_settings(), toolkit=kit, checkpointer_factory=lambda: nullcontext(InMemorySaver()),
                     collect_options={"chat_model": None, "discover": {"http": fake_web()}}, serve_frontend=False)
    with TestClient(app) as client:
        assert client.post("/api/discover", json={"request": " "}).status_code == 422
        r = client.post("/api/discover", json={"request": "全国食品科学校招", "mode": "rules"})
        assert r.status_code == 202
        collection_id = r.json()["collection_id"]
        app.state.manager.wait(collection_id)
        detail = client.get(f"/api/collections/{collection_id}").json()
        assert detail["status"] == "done" and detail["discovery"]["cities"] == []
        assert detail["source_names"]["zhiye:mengniu"] == "蒙牛"
        listed = client.get("/api/collections").json()
        assert next(c for c in listed if c["id"] == collection_id)["query"] == "全国食品科学校招"
        assert {s["key"] for s in client.get("/api/sources").json()} == {"zhiye:mengniu", "hotjob:yili"}
        assert client.get("/api/skills").json()[0]["name"] == "campus_sources"


def test_a_campus_portal_link_wins_over_the_social_one():
    html = ('<a href="https://app.mokahr.com/social-recruitment/wens/1">社招</a>'
            '<a href="https://app.mokahr.com/campus-recruitment/wens/2">校招</a>')
    [(platform, url, tenant, automatable)] = sources.platform_links(html)
    assert (platform, tenant, automatable) == ("moka", "wens", False) and "campus" in url


def test_title_check_names_the_company_by_its_core_name():
    assert discover_module.names_company("蒙牛招聘官网", "蒙牛乳业股份有限公司") is False   # 乳业 stays: be strict
    assert discover_module.names_company("蒙牛招聘官网", "蒙牛") is True
    assert discover_module.names_company("海天集团招聘官网", "海天味业") is False
    assert discover_module.names_company("招聘门户", "周黑鸭") is False


@pytest.mark.pg
def test_one_site_cannot_be_registered_for_two_companies(seeker, monkeypatch):
    from .test_collect import ScriptedChatModel, call
    only_food(monkeypatch)
    model = ScriptedChatModel(script=[
        call("probe_company", {"company": "蒙牛", "slugs": ["mengniu"], "urls": []}, 1),
        call("register_source", {"probe_id": "p1", "company": "蒙牛"}, 2),
        call("probe_company", {"company": "伊利", "slugs": ["mengniu"], "urls": []}, 3),   # a wrong guess answers
        call("register_source", {"probe_id": "p2", "company": "伊利"}, 4),
        AIMessage(content="完成"),
    ])
    outcome = discover_module.discover(get_settings(), "食品科学校招", mode="agent", database_url=seeker,
                                       http=fake_web(), chat_model=model)
    with session_scope(seeker) as s:
        assert {r.key: r.company_name for r in s.scalars(select(JobSource))} == {"zhiye:mengniu": "蒙牛"}
        results = [t for t in s.get(CollectionRun, outcome.run_id).trace
                   if t["type"] == "tool_result" and t["tool"] == "register_source"]
        assert "已经登记为「蒙牛」" in results[1]["text"]


def test_probe_results_say_whether_the_title_names_the_company(seeker):
    d = discover_module.Discovery(seeker, fake_web(), "食品科学校招", {"cities": []}, "test-run")
    [mengniu] = d.probe_company("蒙牛", ["mengniu"])["found"]
    [guess] = d.probe_company("伊利", ["mengniu"])["found"]
    assert mengniu["title_names_company"] is True and guess["title_names_company"] is False
