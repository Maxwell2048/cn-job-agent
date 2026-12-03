"""Rules-mode keyword and title decisions, and the per-site save budget (no database)."""
import pytest

from cn_job_agent.agents.planner import Workspace, excluded_title, matched_keywords, profile_brief, role_keywords

PROFILE = {"roles": [{"key": "support", "label": "技术支持", "keywords": ["技术支持", "IT 支持", "Python 后端"]}]}


def test_broad_parts_of_keywords_are_not_searched_alone():
    words = role_keywords(PROFILE)
    assert "支持" not in words and "IT" not in words
    assert {"技术支持", "IT 支持", "Python", "后端"} <= set(words)
    assert matched_keywords("销售工程师（生命信息与支持产品）", words) == []
    assert matched_keywords("技术支持工程师（IT方向）", words) == ["技术支持"]


# A profile that does not want product or non-technical operations roles (the seeker's own choice).
NO_PM = {"exclude_titles": [{"word": "产品经理", "unless": []},
                            {"word": "运营", "unless": ["开发", "工程师", "技术", "运维", "研发", "数据", "算法"]}]}


@pytest.mark.parametrize("title, excluded", [
    ("Agent开发实习生", True), ("Data Intern", True), ("技术支持工程师1113（测试勿投递）", True),
    ("技术支持工程师", False), ("【2027】数据分析工程师-武汉", False), ("AI全栈开发工程师", False),
    # From the profile's exclude_titles.
    ("AI Agent 产品经理", True), ("智能体-商业化产品经理-CodeBuddy/WorkBuddy", True),
    ("AI产品运营专家（企业智能体方向） - 火山引擎", True), ("智能体验运营", True),
    # ... and its `unless` words: operations titles that name technical work stay.
    ("运营开发", False), ("技术运营", False), ("服务运营 - 综合运维", False),
    ("校招-Agent应用开发工程师（销售运营）", False),
    # Seniority is left to the JD (2026-12-03): these are kept and screened on the experience they ask for.
    ("技术支持部负责人（储能）", False), ("中级嵌入式软件开发工程师", False), ("Senior SDE", False),
    ("高级后端研发工程师-Flow", False), ("大模型应用架构师-Dev Infra", False),
])
def test_title_exclusions(title, excluded):
    assert excluded_title(title, NO_PM) is excluded


@pytest.mark.parametrize("title", ["AI Agent 产品经理", "智能体验运营", "产品运营专家"])
def test_role_types_are_kept_when_the_profile_does_not_exclude_them(title):
    """A seeker looking for product or operations roles gets them: nothing beyond internships and test
    postings is excluded by default."""
    assert excluded_title(title, {}) is False and excluded_title(title) is False


def test_the_agent_is_told_the_profiles_exclusions():
    brief = profile_brief({**NO_PM, "roles": [], "cities": ["深圳"], "channels": ["campus"]})
    assert "含「产品经理」" in brief and "除非也含开发、工程师" in brief
    assert "不要的岗位类型" not in profile_brief({"roles": [], "cities": ["深圳"], "channels": ["campus"]})


def test_the_save_budget_is_shared_per_site():
    ws = Workspace("", {}, {}, "r", max_saves=10)
    ws.per_source = 2
    ws.saved = [{"source": "a"}, {"source": "a"}]
    ws.seen[("a", "3")] = object()
    result = ws.save_jobs("a", ["3"])
    assert result["saved"] == [] and "按网站平均分配" in result["errors"][0]


def test_default_search_cap_leaves_room_for_every_keyword_on_every_site():
    from cn_job_agent.agents.collect import default_max_searches
    many = {"roles": [{"key": "x", "label": "x", "keywords": [f"关键词{i}" for i in range(30)]}]}
    assert default_max_searches(many, {"a": 1, "b": 2}) == 60
    assert default_max_searches(PROFILE, {"a": 1, "b": 2}) == 50     # never below 25 per site
