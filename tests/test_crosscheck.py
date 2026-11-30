"""Cross-check agent: verbatim quotes, majority votes, and what it does to a run."""
from datetime import date

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from cn_job_agent.agents import crosscheck, postings, runner
from cn_job_agent.db.models import JobPosting
from cn_job_agent.db.session import session_scope

from .conftest import FakeLLM, FakeToolkit

TODAY = date(2026, 11, 26)
PROFILE = {"cities": ["深圳"], "experience_years": 0, "testamur_month": "2026-08",
           "education": {"degree": "master", "undergrad_tier": "other", "qs_rank": 77}}
JD = "AI 应用工程师\n岗位要求：\n- Python 开发\n- 仅限 2027 年 1 月后毕业的在校学生\n"
POSTING = {"jd_text": JD, "title": "AI 应用工程师", "company_name": "极光科技"}
STUDENT = {"kind": "student_only", "quote": "仅限 2027 年 1 月后毕业的在校学生", "reason": "候选人已毕业"}


@pytest.mark.parametrize("quote, ok", [
    ("仅限 2027 年 1 月后毕业的在校学生", True),
    ("仅限2027年1月后毕业的在校学生", True),          # whitespace differs
    ("Python开发", True),
    ("需要 3 年以上经验", False),                      # not in the JD
    ("仅", False),                                     # too short to mean anything
])
def test_quote_in(quote, ok):
    assert crosscheck.quote_in(quote, JD) is ok


def test_full_width_punctuation_is_ignored():
    assert crosscheck.quote_in("本科及以上(计算机相关)", "要求：本科及以上（计算机相关）专业")


def test_combine_needs_half_the_votes():
    a = {"kind": "degree", "quote": "q", "reason": "r"}
    b = {"kind": "city", "quote": "q2", "reason": "r2"}
    confirmed, split, counts = crosscheck.combine([[a, b], [a], []], 3)
    assert set(confirmed) == {"degree"} and set(split) == {"city"} and counts == {"degree": 2, "city": 1}
    confirmed, split, _ = crosscheck.combine([[a]], 1)
    assert set(confirmed) == {"degree"} and not split


def test_review_drops_unverifiable_quotes_and_flags_confirmed_ones():
    invented = {"kind": "experience_years", "quote": "3 年以上大模型经验", "reason": "编的"}
    llm = FakeLLM(blockers=[STUDENT, invented])
    result = crosscheck.review(llm, POSTING, PROFILE, TODAY, votes=3)
    assert llm.tasks == ["cross_check"] * 3 and result["votes"] == 3 and result["dropped_quotes"] == 3
    [flag] = result["flags"]
    assert flag["severity"] == "soft" and flag["code"] == "crosscheck_student_only"
    assert flag["quote"] == STUDENT["quote"] and "3/3" in flag["message"]


def test_a_minority_view_is_only_an_info_note():
    llm = FakeLLM(blockers=lambda vote: [STUDENT] if vote == 0 else [])
    [flag] = crosscheck.review(llm, POSTING, PROFILE, TODAY, votes=3)["flags"]
    assert flag["severity"] == "info" and "1/3" in flag["message"]


def test_the_variants_differ_between_votes():
    seen = []

    class Recorder(FakeLLM):
        def generate_json(self, task, system_prompt, payload, schema=None, timeout_seconds=None, validate=None):
            seen.append(system_prompt)
            assert payload["candidate"]["今天"] == "2026-11-26" and payload["candidate"]["学位证月份"] == "2026-08"
            return super().generate_json(task, system_prompt, payload, schema, timeout_seconds, validate)

    crosscheck.review(Recorder(), POSTING, PROFILE, TODAY, votes=3)
    assert len(set(seen)) == 3


def test_failed_votes_are_reported_not_counted_as_clean():
    result = crosscheck.review(FakeLLM(blockers=RuntimeError("model down")), POSTING, PROFILE, TODAY, votes=2)
    assert result["votes"] == 0 and len(result["errors"]) == 2
    assert [f["code"] for f in result["flags"]] == ["crosscheck_failed"]
    assert result["flags"][0]["severity"] == "soft"


# ---------------------------------------------------------------- in the graph
def add(world, text, **meta):
    with session_scope(world["url"]) as s:
        posting, _ = postings.add_posting(s, text, **meta)
        return posting.id


@pytest.mark.pg
def test_a_confirmed_blocker_pauses_a_passed_posting(world):
    pid = add(world, JD, company_name="极光科技", city="深圳", channel="social")
    llm = FakeLLM(blockers=[STUDENT])
    kit = FakeToolkit(world["url"], llm, world["embedder"], world["outputs"], votes=1)
    outcome = runner.start(kit, InMemorySaver(), pid)
    assert outcome.status == "interrupted"
    assert outcome.screening["decision"] == "review"
    assert any(f["code"] == "crosscheck_student_only" for f in outcome.screening["flags"])
    assert "judge_evidence" not in llm.tasks
    with session_scope(world["url"]) as s:
        assert s.get(JobPosting, pid).status == "review"


@pytest.mark.pg
def test_a_clean_cross_check_goes_on_to_matching(world):
    pid = add(world, "AI 应用工程师\n- Python 开发\n", company_name="极光科技", city="深圳", channel="social")
    llm = FakeLLM()
    outcome = runner.start(FakeToolkit(world["url"], llm, world["embedder"], world["outputs"], votes=2),
                           InMemorySaver(), pid)
    assert outcome.status == "done" and llm.tasks.count("cross_check") == 2 and "judge_evidence" in llm.tasks


@pytest.mark.pg
def test_cross_check_can_be_switched_off(world):
    pid = add(world, JD, company_name="极光科技", city="深圳", channel="social")
    llm = FakeLLM(blockers=[STUDENT])
    kit = FakeToolkit(world["url"], llm, world["embedder"], world["outputs"], cross_check=False)
    outcome = runner.start(kit, InMemorySaver(), pid)
    assert outcome.status == "done" and "cross_check" not in llm.tasks


@pytest.mark.parametrize("line, severity", [
    ("具有互联网企业的AI应用相关工作经验", "info"),     # no number of years
    ("2年以上后端开发经验", "info"),                   # within the 2-year slack
    ("3年以上后端开发经验", "soft"),
])
def test_reviewer_experience_items_follow_the_slack(line, severity):
    jd = f"岗位要求：\n- {line}\n"
    item = {"kind": "experience_years", "quote": line, "reason": "候选人没有全职经验"}
    [flag] = crosscheck.review(FakeLLM(blockers=[item]), {**POSTING, "jd_text": jd}, PROFILE, TODAY)["flags"]
    assert flag["code"] == "crosscheck_experience_years" and flag["severity"] == severity


def test_city_settled_by_the_rules_is_not_re_judged():
    jd = "岗位要求：Python 开发\n工作地点：北京、上海、杭州\n"
    city = {"kind": "city", "quote": "工作地点：北京、上海、杭州", "reason": "不在目标城市"}
    posting = {"jd_text": jd, "title": "AI 应用工程师", "company_name": "极光科技", "city": "北京、上海、杭州"}
    profile = {**PROFILE, "cities": ["苏州", "杭州"]}
    result = crosscheck.review(FakeLLM(blockers=[city]), posting, profile, TODAY, votes=3)
    assert result["flags"] == [] and result["settled_by_rules"] == ["city"]
    # A city outside the targets is still the reviewer's to report.
    elsewhere = {**posting, "city": "北京、上海", "jd_text": jd.replace("、杭州", "")}
    city_out = {**city, "quote": "工作地点：北京、上海"}
    [flag] = crosscheck.review(FakeLLM(blockers=[city_out]), elsewhere, profile, TODAY, votes=1)["flags"]
    assert flag["code"] == "crosscheck_city" and flag["severity"] == "soft"
