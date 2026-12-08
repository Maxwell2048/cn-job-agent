"""The web API end to end: FastAPI TestClient, PostgreSQL, the real job graph
with a fake model, background jobs and Server-Sent Events."""
import json
from contextlib import nullcontext

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from cn_job_agent.api import create_app
from cn_job_agent.config import get_settings
from cn_job_agent.db.models import AgentRun
from cn_job_agent.db.session import session_scope

from .conftest import FakeLLM
from .test_collect import FakeSite, job
from .conftest import FakeToolkit

pytestmark = pytest.mark.pg


@pytest.fixture
def client(world):
    saver = InMemorySaver()
    kit = FakeToolkit(world["url"], FakeLLM(), world["embedder"], world["outputs"])
    site = FakeSite("good", "acme", "极光科技", [job("good", "acme", 7, "Agent开发工程师", ["深圳"])])
    app = create_app(get_settings(), toolkit=kit, checkpointer_factory=lambda: nullcontext(saver),
                     collect_options={"collectors": {"good": site}, "chat_model": None}, serve_frontend=False)
    with TestClient(app) as c:
        c.manager = app.state.manager
        yield c


def add(client, text, **meta):
    r = client.post("/api/postings", json={"text": text, **meta})
    assert r.status_code == 201, r.text
    return r.json()["posting"]["id"]


def events(client, path):
    with client.stream("GET", path) as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        return [json.loads(line[6:]) for line in r.iter_lines() if line.startswith("data: ")]


def test_add_posting_validates_and_deduplicates(client):
    text = "AI 应用工程师\n岗位要求：\n- Python 开发\n- 向量检索 RAG\n"
    first = client.post("/api/postings", json={"text": text, "city": "深圳", "channel": "social"}).json()
    again = client.post("/api/postings", json={"text": text}).json()
    assert first["created"] and not again["created"] and again["posting"]["id"] == first["posting"]["id"]
    assert client.post("/api/postings", json={"text": "太短"}).status_code == 422


def test_run_in_background_with_live_events(client):
    pid = add(client, "全栈工程师 API\n岗位要求：\n- Python 开发\n- 向量检索 RAG\n- Kubernetes 集群运维\n",
              city="深圳", channel="social")
    r = client.post(f"/api/postings/{pid}/runs", json={})
    assert r.status_code == 202
    run_id = r.json()["run_id"]
    client.manager.wait(run_id)

    run = client.get(f"/api/runs/{run_id}").json()
    assert run["status"] == "done" and run["score"] == 67 and len(run["matches"]) == 3
    assert {m["verdict"] for m in run["matches"]} == {"direct", "insufficient"}
    nodes = [e["node"] for e in events(client, f"/api/runs/{run_id}/events")]
    assert nodes[0] == "__start__" and nodes[-1] == "__end__"
    assert {"rule_screen", "extract", "decide", "summarize", "finalize"} <= set(nodes)
    assert nodes.count("match_one") == 3
    assert "匹配报告" in client.get(f"/api/runs/{run_id}/report").text

    posting = client.get(f"/api/postings/{pid}").json()
    assert posting["status"] == "matched" and posting["latest"]["id"] == run_id and posting["jd_text"]
    assert any(p["id"] == pid for p in client.get("/api/postings", params={"q": "全栈工程师 API"}).json())


def test_rejudge_over_the_api(client):
    pid = add(client, "后端 rejudge\n岗位要求：\n- Python 开发\n", city="深圳", channel="social")
    run_id = client.post(f"/api/postings/{pid}/runs", json={}).json()["run_id"]
    client.manager.wait(run_id)
    assert client.post("/api/runs/no-such-run/rejudge").status_code == 404
    r = client.post(f"/api/runs/{run_id}/rejudge")
    assert r.status_code == 409 and "没有判断失败" in r.json()["detail"]

    from cn_job_agent.db.models import RequirementMatch
    from cn_job_agent.db.session import session_scope
    with session_scope(client.manager.toolkit.database_url) as s:
        s.query(RequirementMatch).filter_by(run_id=run_id).update({"verdict": None})
    path = client.manager.toolkit.outputs_dir / run_id / "result.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    for m in saved["matches"]:
        m.update(verdict=None, errors=["请求 'judge_evidence' 在 3 次尝试后仍失败"])
    path.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")

    job = client.post(f"/api/runs/{run_id}/rejudge").json()["job"]
    client.manager.wait(job)
    nodes = [e for e in events(client, f"/api/jobs/{job}/events")]
    assert [e["node"] for e in nodes] == ["__start__", "rejudge", "rejudged", "__end__"]
    assert nodes[2]["tried"] == nodes[2]["fixed"] == 1
    assert client.get(f"/api/runs/{run_id}").json()["matches"][0]["verdict"] == "direct"


def no_new_postings(client):
    """Earlier tests may leave postings nobody ran; the batch tests start without them."""
    from cn_job_agent.db.models import JobPosting
    from cn_job_agent.db.session import session_scope
    with session_scope(client.manager.toolkit.database_url) as s:
        s.query(JobPosting).filter_by(status="new").update({"status": "failed"})


def test_batch_runs_new_postings_in_order(client):
    no_new_postings(client)
    assert client.post("/api/batch", json={}).status_code == 404            # nothing to run yet
    ids = [add(client, f"批次岗位 {i}\n岗位要求：\n- Python 开发\n- 向量检索 RAG\n", city="深圳", channel="social")
           for i in range(3)]
    assert client.get("/api/batch").json() == {"batch": None, "pending": 3}
    assert client.post("/api/batch", json={"limit": 0}).status_code == 422

    first = client.post("/api/batch", json={"limit": 2}).json()             # 分批：the oldest two
    assert first["total"] == 2
    client.manager.wait(first["key"])
    nodes = events(client, f"/api/jobs/{first['key']}/events")
    results = [e for e in nodes if e["node"] == "batch_result"]
    assert [e["posting_id"] for e in results] == ids[:2] and {e["status"] for e in results} == {"done"}
    assert [e["done"] for e in results] == [1, 2] and results[0]["score"] is not None
    assert nodes[-2]["node"] == "batch_done" and nodes[-2]["counts"] == {"done": 2} and not nodes[-2]["stopped"]
    assert client.get(f"/api/runs/{results[0]['run_id']}").json()["status"] == "done"
    assert client.get("/api/batch").json() == {"batch": None, "pending": 1}

    rest = client.post("/api/batch", json={}).json()                         # 全部运行
    assert rest["total"] == 1
    client.manager.wait(rest["key"])
    assert client.get(f"/api/postings/{ids[2]}").json()["status"] == "matched"
    assert client.post("/api/batch/stop").status_code == 409


def test_batch_stops_after_the_current_posting(client, monkeypatch):
    no_new_postings(client)
    ids = [add(client, f"停止岗位 {i}\n岗位要求：\n- Python 开发\n", city="深圳", channel="social") for i in range(3)]
    manager = client.manager
    original = manager._execute

    def execute_then_stop(run_id, payload):
        original(run_id, payload)
        manager.stop_batch()                                  # pressed while the first posting runs
    monkeypatch.setattr(manager, "_execute", execute_then_stop)
    batch = client.post("/api/batch", json={}).json()
    manager.wait(batch["key"])
    done = [e for e in events(client, f"/api/jobs/{batch['key']}/events") if e["node"] == "batch_done"][0]
    assert done["stopped"] and done["done"] == 1
    assert [client.get(f"/api/postings/{i}").json()["status"] for i in ids] == ["matched", "new", "new"]
    manager.batch = {"key": "b-busy", "total": 1, "auto_approve": False}     # never two batches at once
    assert client.post("/api/batch", json={}).status_code == 409
    assert client.get("/api/batch").json()["batch"]["key"] == "b-busy"
    manager.batch = None


def test_review_pauses_and_resumes_over_the_api(client):
    pid = add(client, "后端 API\n- 要求日语N1\n- Python 开发\n", city="深圳", channel="social")
    run_id = client.post(f"/api/postings/{pid}/runs", json={}).json()["run_id"]
    client.manager.wait(run_id)
    run = client.get(f"/api/runs/{run_id}").json()
    assert run["status"] == "interrupted" and run["decision"] == "review"
    assert any(f["code"] == "language" for f in run["screening"]["flags"])
    [listed] = [p for p in client.get("/api/postings", params={"status": "review"}).json() if p["id"] == pid]
    assert "外语" in listed["latest_run"]["note"]          # the list says why it stopped
    assert "__interrupt__" in [e["node"] for e in events(client, f"/api/runs/{run_id}/events")]

    assert client.post(f"/api/runs/{run_id}/resume", json={"approve": True}).status_code == 202
    client.manager.wait(run_id)
    assert client.get(f"/api/runs/{run_id}").json()["status"] == "done"
    assert client.post(f"/api/runs/{run_id}/resume", json={"approve": True}).status_code == 409


def test_collection_in_background(client):
    r = client.post("/api/collections", json={"mode": "rules"})
    collection_id = r.json()["collection_id"]
    client.manager.wait(collection_id)
    detail = client.get(f"/api/collections/{collection_id}").json()
    assert detail["status"] == "done" and detail["mode"] == "rules"
    stream = events(client, f"/api/collections/{collection_id}/events")
    kinds = [e["node"] for e in stream]
    assert "search" in kinds and kinds[-1] == "__end__"
    begin = next(e for e in stream if e["node"] == "begin")       # what the progress bar counts against
    assert begin["mode"] == "rules" and begin["sources"] >= 1 and begin["planned_searches"] >= 1
    assert kinds.index("begin") < kinds.index("search")
    assert client.post("/api/collections", json={"mode": "magic"}).status_code == 422


def test_collection_is_visible_before_its_worker_starts(client, monkeypatch):
    """The page opens the collection right after starting it; a queued collection used to answer 404
    ("没有这次采集", shown in red) until a worker picked it up."""
    import threading
    from cn_job_agent.api import jobs
    gate = threading.Event()
    monkeypatch.setattr(jobs.collect_module, "collect", lambda *a, **k: gate.wait(10))
    collection_id = client.post("/api/collections", json={"mode": "rules"}).json()["collection_id"]
    try:
        detail = client.get(f"/api/collections/{collection_id}")
        assert detail.status_code == 200 and detail.json()["status"] == "running"
    finally:
        gate.set()
        client.manager.wait(collection_id)


def test_overview_companies_graph_and_insights(client):
    overview = client.get("/api/overview").json()
    assert overview["companies"] >= 1 and overview["profile"]["cities"]
    companies = client.get("/api/companies", params={"city": ["深圳"]}).json()
    acme = next(c for c in companies if c["key"] == "acme")
    assert acme["programs"][0]["verdict"] == "eligible" and acme["programs"][0]["city_match"] == "city"
    graph = client.get("/api/graph").json()
    ids = {n["id"] for n in graph["nodes"]}
    assert {"rule_screen", "extract", "decide", "human_review", "match_one", "finalize"} <= ids
    assert any(e["conditional"] for e in graph["edges"])
    assert "by_category" in client.get("/api/insights").json()


def test_model_endpoint_never_returns_the_key(client):
    body = client.get("/api/model").text
    key = get_settings().llm_api_key
    assert "api_key" not in body and (key is None or key.get_secret_value() not in body)


def test_errors_and_report_path_guard(client, world):
    assert client.post("/api/postings/999999/runs", json={}).status_code == 404
    assert client.get("/api/runs/nope").status_code == 404
    pid = add(client, "路径测试 API\n- Python 开发\n", city="深圳", channel="social")
    run_id = client.post(f"/api/postings/{pid}/runs", json={}).json()["run_id"]
    client.manager.wait(run_id)
    with session_scope(world["url"]) as s:
        s.get(AgentRun, run_id).report_path = "C:/Windows/win.ini"      # outside the outputs folder
    assert client.get(f"/api/runs/{run_id}/report").status_code == 404


def test_insights_list_skill_gaps_only(client, world):
    from cn_job_agent.db.models import RequirementMatch
    pid = add(client, "缺口测试 API\n- Python 开发\n", city="深圳", channel="social")
    run_id = client.post(f"/api/postings/{pid}/runs", json={}).json()["run_id"]
    client.manager.wait(run_id)
    with session_scope(world["url"]) as s:
        for i, (text, category) in enumerate([("熟悉 Kubernetes", "technical_skill"), ("2027届应届毕业生", "education"),
                                              ("能接受出差", "other"), ("工作地点深圳", "location")]):
            s.add(RequirementMatch(run_id=run_id, requirement_id=f"X{i}", text=text, category=category,
                                   importance="required", verdict="insufficient"))
    gaps = [g["text"] for g in client.get("/api/insights").json()["top_gaps"]]
    assert "熟悉 Kubernetes" in gaps
    assert not {"2027届应届毕业生", "能接受出差", "工作地点深圳"} & set(gaps)


def test_profile_setup_page_reads_and_saves_the_profile(client):
    current = client.get("/api/profile").json()["profile"]
    assert current["roles"] and current["exclude_titles"] == [] and current["materials_omit"] == []
    form = {
        "roles": [{"label": "产品经理", "keywords": ["产品经理", "AI 产品", " "]}, {"label": "  ", "keywords": []}],
        "cities": ["上海", " "], "channels": ["campus", "social_entry"], "testamur_month": "2026-06",
        "experience_years": 1, "education": {"degree": "bachelor", "undergrad_tier": "211", "qs_rank": None},
        "exclude_titles": [{"word": "销售", "unless": []}, {"word": " ", "unless": []}],
        "materials_omit": [{"words": ["实习"], "reason": "没有实习经历"}, {"words": [""], "reason": "空"}],
    }
    saved = client.put("/api/profile", json=form)
    assert saved.status_code == 200, saved.text
    profile = saved.json()["profile"]
    assert profile["roles"] == [{"key": "role1", "label": "产品经理", "keywords": ["产品经理", "AI 产品"]}]
    assert profile["cities"] == ["上海"] and profile["testamur_month"] == "2026-06"
    assert profile["exclude_titles"] == [{"word": "销售", "unless": []}]
    assert profile["materials_omit"] == [{"words": ["实习"], "reason": "没有实习经历"}]
    assert client.get("/api/overview").json()["profile"]["roles"][0]["label"] == "产品经理"


@pytest.mark.parametrize("change, message", [
    ({"roles": []}, "岗位方向"),
    ({"roles": [{"label": "数据分析", "keywords": []}]}, "关键词"),
    ({"cities": []}, "城市"),
    ({"channels": ["somewhere"]}, "渠道"),
    ({"education": {"degree": "diploma"}}, "学历"),
])
def test_profile_setup_rejects_incomplete_forms(client, change, message):
    form = {"roles": [{"label": "数据分析", "keywords": ["数据分析"]}], "cities": ["上海"], "channels": ["campus"],
            **change}
    response = client.put("/api/profile", json=form)
    assert response.status_code == 422 and message in response.json()["detail"]


# ---------------------------------------------------------------- setup page: model choice and first-run checks
@pytest.fixture
def setup_client(world, tmp_path, monkeypatch):
    from cn_job_agent import ui_settings
    monkeypatch.delenv("CN_LLM_PROVIDER", raising=False)
    monkeypatch.setattr(ui_settings, "COMMON_PORTS", ())
    settings = get_settings().model_copy(update={"state_dir": tmp_path / "state", "database_url": world["url"],
                                                 "llm_config": None})
    kit = FakeToolkit(world["url"], FakeLLM(), world["embedder"], world["outputs"])
    app = create_app(settings, toolkit=kit, checkpointer_factory=lambda: nullcontext(InMemorySaver()),
                     serve_frontend=False)
    with TestClient(app) as c:
        c.settings = settings
        yield c


def test_setup_page_switches_to_a_detected_local_model(setup_client, job_rag_home):
    import threading
    from http.server import HTTPServer

    from .test_ui_settings import Models
    setup_client.settings.job_rag_home = job_rag_home
    httpd = HTTPServer(("127.0.0.1", 0), Models)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}/v1"
    try:
        r = setup_client.put("/api/model", json={"provider": "local", "base_url": base, "model": "demo-35b"})
        assert r.status_code == 200, r.text
        assert setup_client.get("/api/model").json()["model"] == "demo-35b"
        options = setup_client.get("/api/model/options").json()
        assert {"base_url": base, "models": [{"id": "demo-35b", "loaded": True},
                                             {"id": "demo-small", "loaded": False}]} in options["local"]
        assert options["saved"]["local_model"] == "demo-35b" and not options["env_locked"]
    finally:
        httpd.shutdown()


def test_setup_page_rejects_unsafe_or_unknown_models(setup_client):
    remote = setup_client.put("/api/model", json={"provider": "local", "base_url": "http://10.1.2.3:8080/v1",
                                                  "model": "x"})
    assert remote.status_code == 422
    assert setup_client.put("/api/model", json={"provider": "nope", "model": "x"}).status_code == 422
    options = setup_client.get("/api/model/options").json()
    assert "api_key" not in options["saved"]


def test_setup_status_lists_every_check(setup_client):
    body = setup_client.get("/api/setup").json()
    assert set(body["checks"]) == {"database", "rag_core", "embedder", "experiences", "model", "seed", "profile"}
    assert body["checks"]["database"]["ok"] and body["checks"]["seed"]["ok"] and body["checks"]["profile"]["ok"]
    assert all({"ok", "title", "detail", "action"} <= set(c) for c in body["checks"].values())
