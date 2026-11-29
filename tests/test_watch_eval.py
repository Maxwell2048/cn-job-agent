"""Incremental refresh, the watch cycle and its digest, and the evaluation set (PostgreSQL)."""
import contextlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import pytest
import yaml
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import text

from cn_job_agent.agents import evaluate, postings, watch
from cn_job_agent.collectors import ListedJob
from cn_job_agent.db.models import AgentRun, JobPosting
from cn_job_agent.db.session import session_scope

from .conftest import FakeLLM, FakeToolkit

pytestmark = pytest.mark.pg

GOOD = "AI 应用工程师\n岗位要求：\n- Python 开发\n"
STUDENT_JD = "Agent 实习转正\n岗位要求：\n- Python 开发\n- 仅限 2027 年 1 月后毕业的在校学生\n"
SENIOR = "Java 工程师\n- 5年以上Java开发经验\n"
STUDENT = {"kind": "student_only", "quote": "仅限 2027 年 1 月后毕业的在校学生", "reason": "候选人已毕业"}


@pytest.fixture(autouse=True)
def empty_postings(world):
    """The test database lives for the whole session; these tests count postings, so each starts empty."""
    with session_scope(world["url"]) as s:
        s.execute(text("TRUNCATE job_postings, agent_runs, requirement_matches RESTART IDENTITY CASCADE"))


def add(world, jd, **meta):
    with session_scope(world["url"]) as s:
        posting, _ = postings.add_posting(s, jd, company_name="极光科技", city="深圳", channel="social", **meta)
        return posting.id


def kit(world, llm=None):
    return FakeToolkit(world["url"], llm or FakeLLM(blockers=[STUDENT]), world["embedder"], world["outputs"])


# ---------------------------------------------------------------- refresh_listed
def test_a_listing_again_stamps_seen_and_a_changed_jd_requeues(world):
    pid = add(world, GOOD, source="zhiye:acme", external_id="J1")
    other = add(world, SENIOR, source="zhiye:acme", external_id="J2")
    with session_scope(world["url"]) as s:
        s.get(JobPosting, pid).status = "matched"
    now = datetime(2026, 11, 29, 9, tzinfo=timezone.utc)
    listed = [ListedJob("zhiye:acme", "J1", "acme", "AI 应用工程师", jd_text=GOOD + "- 熟悉 RAG\n"),
              ListedJob("zhiye:acme", "J2", "acme", "Java 工程师", jd_text=SENIOR)]
    with session_scope(world["url"]) as s:
        changed = postings.refresh_listed(s, "zhiye:acme", listed, now)
    assert changed == [pid]
    with session_scope(world["url"]) as s:
        p, o = s.get(JobPosting, pid), s.get(JobPosting, other)
        assert p.status == "new" and "熟悉 RAG" in p.jd_text and p.jd_changed_at == now and p.last_seen_at == now
        assert o.status == "new" and o.jd_changed_at is None and o.last_seen_at == now


# ---------------------------------------------------------------- watch cycle and digest
@dataclass
class FakeCollect:
    stats: dict = field(default_factory=lambda: {"searches": 3, "saved": 0, "jd_changed": 0, "errors": 0})
    run_id: str = "c-1"
    mode: str = "rules"


def test_one_cycle_processes_new_postings_and_writes_both_lists(world, tmp_path):
    good, student, senior = add(world, GOOD), add(world, STUDENT_JD), add(world, SENIOR)
    settings = kit(world).settings.model_copy(update={"outputs_dir": tmp_path})
    lines = []
    digest, path = watch.cycle(settings, collect_fn=lambda settings, mode, max_saves: FakeCollect(), toolkit=kit(world),
                               checkpointer_factory=lambda: contextlib.nullcontext(InMemorySaver()),
                               since=datetime.now(timezone.utc) - timedelta(minutes=5), on_line=lines.append)
    assert [m["posting_id"] for m in digest.matches] == [good]
    assert [d["posting_id"] for d in digest.decisions] == [student]
    assert "仅限在校生" in digest.decisions[0]["why"][0] and digest.decisions[0]["quotes"] == [STUDENT["quote"]]
    with session_scope(world["url"]) as s:
        assert s.get(JobPosting, senior).status == "screened_out"
    text = path.read_text(encoding="utf-8")
    assert "新的高置信匹配（1）" in text and "需要你判断（1）" in text and "Agent 实习转正" in text
    assert any("完成匹配 1" in line and "等你确认 1" in line and "筛掉 1" in line for line in lines)


def test_an_offline_model_leaves_postings_for_the_next_cycle(world, tmp_path):
    pid = add(world, GOOD)

    class Offline(FakeToolkit):
        def get_llm(self):
            raise RuntimeError("18081 离线")

    toolkit = Offline(world["url"], FakeLLM(), world["embedder"], world["outputs"])
    settings = toolkit.settings.model_copy(update={"outputs_dir": tmp_path})
    digest, _ = watch.cycle(settings, collect_fn=lambda settings, mode, max_saves: FakeCollect(), toolkit=toolkit,
                            on_line=lambda line: None)
    assert any("模型不可用" in n for n in digest.notes)
    with session_scope(world["url"]) as s:
        assert s.get(JobPosting, pid).status == "new"


def test_a_failed_collection_still_processes_and_reports(world, tmp_path):
    add(world, GOOD)

    def broken(settings, mode, max_saves):
        raise ConnectionError("network down")

    settings = kit(world).settings.model_copy(update={"outputs_dir": tmp_path})
    digest, _ = watch.cycle(settings, collect_fn=broken, toolkit=kit(world),
                            checkpointer_factory=lambda: contextlib.nullcontext(InMemorySaver()),
                            since=datetime.now(timezone.utc) - timedelta(minutes=5), on_line=lambda line: None)
    assert digest.notes[0].startswith("采集失败") and len(digest.matches) == 1


def test_stale_recommendations_are_listed(world):
    pid = add(world, GOOD, source="zhiye:acme", external_id="J9")
    with session_scope(world["url"]) as s:
        p = s.get(JobPosting, pid)
        p.status, p.last_seen_at = "matched", datetime(2026, 10, 1, tzinfo=timezone.utc)
    digest = watch.build_digest(world["url"], datetime(2026, 11, 28, tzinfo=timezone.utc),
                                now=datetime(2026, 11, 29, tzinfo=timezone.utc))
    assert [x["posting_id"] for x in digest.stale] == [pid]
    assert "可能已下线" in watch.render(digest)


def test_watch_loops_until_the_cycle_count(monkeypatch, world):
    calls, sleeps = [], []
    monkeypatch.setattr(watch, "cycle", lambda settings, since, on_line, **kw: calls.append(since))
    assert watch.watch(kit(world).settings, interval_hours=2, cycles=2, sleep=sleeps.append,
                       on_line=lambda line: None) == 2
    assert len(calls) == 2 and sleeps == [7200] and calls[1] > calls[0]


# ---------------------------------------------------------------- evaluation set
def test_export_keeps_labels_and_score_counts_precision_and_recall(world, tmp_path):
    good, student, senior = add(world, GOOD), add(world, STUDENT_JD), add(world, SENIOR)
    path = tmp_path / "labels.yaml"
    assert evaluate.export_labels(world["url"], path) == (3, 3)
    items = evaluate.load_labels(path)
    labels = {good: "fit", student: "fit", senior: "no_fit"}
    for item in items:
        item["label"] = labels[item["posting_id"]]
    path.write_text(yaml.safe_dump(items, allow_unicode=True), encoding="utf-8")
    assert evaluate.export_labels(world["url"], path) == (0, 3)          # nothing new, labels kept
    assert {i["posting_id"]: i["label"] for i in evaluate.load_labels(path)} == labels

    with session_scope(world["url"]) as s:
        s.get(JobPosting, good).status = "matched"
        s.get(JobPosting, student).status = "screened_out"
        s.get(JobPosting, senior).status = "matched"
    report = evaluate.score_current(world["url"], evaluate.load_labels(path))
    assert report["recommended"] == 2 and report["precision"] == 0.5 and report["recall"] == 0.5
    assert {m["kind"] for m in report["mistakes"]} == {"错误推荐", "漏掉的合适岗位"}


def test_an_invalid_label_is_refused(tmp_path):
    path = tmp_path / "labels.yaml"
    path.write_text(yaml.safe_dump([{"posting_id": 1, "label": "maybe"}]), encoding="utf-8")
    with pytest.raises(ValueError):
        evaluate.load_labels(path)


def test_rescreen_scores_without_touching_postings_or_runs(world, tmp_path):
    good, student, senior = add(world, GOOD), add(world, STUDENT_JD), add(world, SENIOR)
    items = [{"posting_id": good, "label": "fit", "title": "a"}, {"posting_id": student, "label": "no_fit", "title": "b"},
             {"posting_id": senior, "label": "no_fit", "title": "c"}]
    report, out = evaluate.rescreen(kit(world), items, tmp_path)
    assert report["precision"] == 1.0 and report["recall"] == 1.0 and report["review_rate"] == round(1 / 3, 3)
    assert report["confusion"] == {"fit→recommend": 1, "no_fit→reject": 1, "no_fit→review": 1}
    assert out.is_file() and report["votes"] == 1
    with session_scope(world["url"]) as s:
        assert {s.get(JobPosting, i).status for i in (good, student, senior)} == {"new"}
        assert s.query(AgentRun).count() == 0
