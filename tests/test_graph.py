"""The LangGraph job graph end to end, against PostgreSQL, with job_rag_starter's
real jd_parser and EvidenceMatcher driven by a fake model."""
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from sqlalchemy import select

from cn_job_agent.agents import postings, runner
from cn_job_agent.config import get_settings
from cn_job_agent.db.models import AgentRun, JobPosting, RequirementMatch
from cn_job_agent.db.session import session_scope

from .conftest import FakeLLM, FakeToolkit

pytestmark = pytest.mark.pg


def add(world, text, **meta):
    with session_scope(world["url"]) as s:
        posting, _ = postings.add_posting(s, text, **meta)
        return posting.id


def toolkit(world, llm=None):
    return FakeToolkit(world["url"], llm or FakeLLM(), world["embedder"], world["outputs"])


def test_pass_path_matches_every_requirement(world):
    pid = add(world, "AI 应用工程师\n岗位要求：\n- Python 开发\n- 向量检索 RAG\n- Kubernetes 集群运维\n",
              company_name="极光科技（深圳）有限公司", city="深圳", channel="social")
    kit = toolkit(world)
    outcome = runner.start(kit, InMemorySaver(), pid)
    assert outcome.status == "done", outcome.error
    assert outcome.screening["decision"] == "pass"
    assert outcome.summary["counts"] == {"direct": 2, "related": 0, "insufficient": 1, "error": 0}
    assert outcome.summary["score"] == 67
    with session_scope(world["url"]) as s:
        rows = s.scalars(select(RequirementMatch).where(RequirementMatch.run_id == outcome.run_id)).all()
        assert sorted(r.verdict for r in rows) == ["direct", "direct", "insufficient"]
        assert all(e["quote"] for r in rows for e in r.evidence)
        run = s.get(AgentRun, outcome.run_id)
        nodes = [t["node"] for t in run.trace]
        assert {"rule_screen", "extract", "decide", "summarize", "finalize"} <= set(nodes)
        assert nodes.count("match_one") == 3
        assert s.get(JobPosting, pid).status == "matched"
        assert s.get(JobPosting, pid).company.key == "acme"
    report = open(outcome.report_path, encoding="utf-8").read()
    assert "直接支持" in report and "证据缺口" in report and "Kubernetes" in report


def test_hard_flag_rejects_without_judging(world):
    pid = add(world, "Java 工程师\n- 5年以上Java开发经验\n", city="深圳", channel="social")
    llm = FakeLLM()
    outcome = runner.start(toolkit(world, llm), InMemorySaver(), pid)
    assert outcome.status == "rejected"
    assert "judge_evidence" not in llm.tasks
    with session_scope(world["url"]) as s:
        assert s.get(JobPosting, pid).status == "screened_out"
    assert "硬性不符" in open(outcome.report_path, encoding="utf-8").read()


def test_force_matches_a_rejected_posting(world):
    pid = add(world, "后端\n- 5年以上Python开发经验\n", city="深圳", channel="social")
    outcome = runner.start(toolkit(world), InMemorySaver(), pid, force=True)
    assert outcome.status == "done"


def test_review_pauses_and_resumes_from_postgres(world):
    """Interrupt in one process, resume in another: both only share the database."""
    pid = add(world, "全栈开发\n- 要求日语N1\n- Python 开发\n", city="深圳", channel="social")
    url = world["url"].replace("postgresql+psycopg://", "postgresql://", 1)
    with PostgresSaver.from_conn_string(url) as saver:
        saver.setup()
        paused = runner.start(toolkit(world), saver, pid)
    assert paused.status == "interrupted"
    assert paused.interrupt["flags"][0]["code"] == "language"
    with session_scope(world["url"]) as s:
        assert s.get(AgentRun, paused.run_id).status == "interrupted"
        assert s.get(JobPosting, pid).status == "review"
    with pytest.raises(ValueError):
        with PostgresSaver.from_conn_string(url) as saver:
            runner.resume(toolkit(world), saver, paused.run_id)          # needs an answer
    with PostgresSaver.from_conn_string(url) as saver:                    # a fresh connection and graph
        done = runner.resume(toolkit(world), saver, paused.run_id, approve=True)
    assert done.status == "done"
    assert done.summary["counts"]["direct"] >= 1
    assert "你已确认继续" in open(done.report_path, encoding="utf-8").read()


def test_declined_review_ends_the_run(world):
    pid = add(world, "数据分析\n- 要求日语N1\n", city="深圳", channel="social")
    saver = InMemorySaver()
    paused = runner.start(toolkit(world), saver, pid)
    declined = runner.resume(toolkit(world), saver, paused.run_id, approve=False)
    assert declined.status == "rejected"


def test_auto_approve_skips_the_pause(world):
    pid = add(world, "运维\n- 要求日语N1\n", city="深圳", channel="social")
    assert runner.start(toolkit(world), InMemorySaver(), pid, auto_approve=True).status == "done"


def test_extraction_failure_is_a_failed_run(world):
    pid = add(world, "某岗位\n- Python 开发\n", city="深圳", channel="social")
    outcome = runner.start(toolkit(world, FakeLLM(fail_extraction=True)), InMemorySaver(), pid)
    assert outcome.status == "failed"
    with session_scope(world["url"]) as s:
        assert s.get(JobPosting, pid).status == "failed"


def test_campus_posting_uses_the_cohort_window(world):
    pid = add(world, "2027届校园招聘 Agent 开发\n- Python 开发\n", company_name="极光科技", city="深圳")
    outcome = runner.start(toolkit(world), InMemorySaver(), pid)
    window = [f for f in outcome.screening["flags"] if f["code"] == "cohort_window"]
    assert window and window[0]["severity"] == "info"


def test_same_jd_is_saved_once(world):
    assert add(world, "重复的 JD\n- Python\n") == add(world, "重复的 JD\r\n- Python\r\n")


def test_compiling_the_graph_builds_nothing_expensive():
    """LangGraph inspects node closures at compile time; that must not load models."""
    from cn_job_agent.agents.graph import build_graph
    kit = runner.Toolkit(get_settings(), database_url="postgresql+psycopg://unused@127.0.0.1:1/none")
    build_graph(kit).get_graph().draw_mermaid()
    assert kit._built == {}


def test_location_requirements_are_left_to_screening(world):
    class LocationLLM(FakeLLM):
        def generate_json(self, task, system_prompt, payload, *args, **kwargs):
            data = super().generate_json(task, system_prompt, payload, *args, **kwargs)
            if task == "extract_requirements":
                for item in data["requirements"]:
                    if "工作地点" in item["text"]:
                        item["category"] = "location"
            return data

    pid = add(world, "某岗位\n- 工作地点深圳\n- Python 开发\n", city="深圳", channel="social")
    outcome = runner.start(toolkit(world, LocationLLM()), InMemorySaver(), pid)
    assert outcome.summary["requirements"] == 1
    assert "由筛选处理的要求" in open(outcome.report_path, encoding="utf-8").read()


class FlakyLLM(FakeLLM):
    """Fails the evidence judgment of requirements that mention Kubernetes while `broken`."""
    broken = True

    def generate_json(self, task, system_prompt, payload, schema=None, timeout_seconds=None, validate=None):
        if task == "judge_evidence" and self.broken and "Kubernetes" in payload["requirement"]["text"]:
            from cn_job_agent.rag import bridge
            local_llm = bridge.load(get_settings().job_rag_home, "local_llm")
            raise local_llm.LLMError("请求 'judge_evidence' 在 3 次尝试后仍失败：$：缺少必需字段 'evidence'")
        return super().generate_json(task, system_prompt, payload, schema, timeout_seconds, validate)


def test_rejudge_retries_only_the_failed_requirements(world):
    import json
    pid = add(world, "AI 应用工程师\n岗位要求：\n- Python 开发\n- Kubernetes 集群 RAG\n- 向量检索 RAG\n",
              city="深圳", channel="social")
    llm = FlakyLLM()
    kit = toolkit(world, llm)
    outcome = runner.start(kit, InMemorySaver(), pid)
    assert outcome.status == "done" and outcome.summary["counts"]["error"] == 1
    assert runner.failed_count(world["url"], outcome.run_id) == 1
    with session_scope(world["url"]) as s:
        before = {r.requirement_id: (r.verdict, r.reason) for r in
                  s.scalars(select(RequirementMatch).where(RequirementMatch.run_id == outcome.run_id))}

    llm.broken = False
    llm.tasks.clear()
    events = []
    assert runner.rejudge(kit, outcome.run_id, on_event=events.append) == {"tried": 1, "fixed": 1}
    assert llm.tasks == ["judge_evidence"]                       # only the failed one was judged again
    assert [(e["done"], e["total"], e["verdict"]) for e in events] == [(1, 1, "direct")]
    with session_scope(world["url"]) as s:
        rows = s.scalars(select(RequirementMatch).where(RequirementMatch.run_id == outcome.run_id)).all()
        after = {r.requirement_id: (r.verdict, r.reason) for r in rows}
        assert all(r.verdict for r in rows) and not any(r.errors for r in rows)
        assert {k: v for k, v in after.items() if before[k][0]} == {k: v for k, v in before.items() if v[0]}
        run = s.get(AgentRun, outcome.run_id)
        assert run.summary["counts"]["error"] == 0 and run.summary["counts"]["direct"] == 3
        assert [t["node"] for t in run.trace].count("rejudge") == 1
        assert s.get(JobPosting, pid).status == "matched"
    saved = json.loads((world["outputs"] / outcome.run_id / "result.json").read_text(encoding="utf-8"))
    assert all(m["verdict"] for m in saved["matches"]) and saved["summary"]["counts"]["error"] == 0
    assert runner.rejudge(kit, outcome.run_id) == {"tried": 0, "fixed": 0}


def test_rejudge_needs_a_finished_run(world):
    with pytest.raises(LookupError):
        runner.rejudge(toolkit(world), "no-such-run")
    pid = add(world, "Java 工程师\n- 5年以上Java开发经验\n", city="深圳", channel="social")
    outcome = runner.start(toolkit(world), InMemorySaver(), pid)
    assert outcome.status == "rejected"
    with pytest.raises(ValueError, match="完成了证据匹配"):
        runner.rejudge(toolkit(world), outcome.run_id)


def test_posting_counts_move_when_a_run_starts(world):
    """The posting leaves 还没运行 / 等你确认 as soon as its run starts, not when it ends."""
    pid = add(world, "全栈开发\n- 要求日语N1\n- Python 开发\n", city="深圳", channel="social")
    kit = toolkit(world)
    saver = InMemorySaver()
    run_id, payload = runner.create_run(kit, pid)
    with session_scope(world["url"]) as s:
        assert s.get(JobPosting, pid).status == "running"
    paused = runner.execute(kit, saver, run_id, payload)
    assert paused.status == "interrupted"
    runner.prepare_resume(kit, run_id, approve=True)                      # 批准，继续匹配 clicked
    with session_scope(world["url"]) as s:
        assert s.get(JobPosting, pid).status == "running"
        assert s.get(AgentRun, run_id).status == "running"


def test_runs_cut_off_by_closing_the_app_can_be_retried(world):
    pid = add(world, "后端开发\n- Python 开发\n", city="深圳", channel="social")
    kit = toolkit(world)
    saver = InMemorySaver()
    run_id, payload = runner.create_run(kit, pid)                         # the app closed here
    assert runner.recover_interrupted(world["url"]) >= 1                 # earlier tests may leave some too
    with session_scope(world["url"]) as s:
        run = s.get(AgentRun, run_id)
        assert run.status == "failed" and "从断点重试" in run.error
        assert s.get(JobPosting, pid).status == "failed"
    assert runner.recover_interrupted(world["url"]) == 0
    runner.prepare_resume(kit, run_id)                                    # 从断点重试
    assert runner.execute(kit, saver, run_id, payload).status == "done"
    with session_scope(world["url"]) as s:
        assert s.get(JobPosting, pid).status == "matched"
