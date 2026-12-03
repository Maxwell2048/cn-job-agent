"""Social-hiring sources (docs/social_sources_2026-12-02.md) against canned responses shaped like the real
APIs, and the planner's rules for them (no network, no database)."""
import json

import httpx
import pytest

from cn_job_agent.agents.planner import Workspace
from cn_job_agent.agents.screening import HARD, INFO, rule_flags
from cn_job_agent.collectors import (FEISHU_SOCIAL_SITES, FeishuCollector, Http, IguopinCollector,
                                     TencentSocialCollector, XiaohongshuSocialCollector, build_collectors)
from cn_job_agent.collectors.base import ListedJob
from cn_job_agent.collectors.tencent import tencent_date


def http_with(handler):
    return Http(transport=httpx.MockTransport(handler), min_interval=0, retry_wait=0)


def body(request):
    return json.loads(request.content) if request.content else {}


# ---------------------------------------------------------------- Tencent social
def tencent_post(i, valid=True, years="", city="深圳"):
    return {"PostId": f"20599{i}", "RecruitPostName": f"后端开发工程师 {i}", "LocationName": city, "BGName": "CSIG",
            "CategoryName": "技术", "Responsibility": "负责后端服务", "LastUpdateTime": "2026年12月02日",
            "IsValid": valid, "RequireWorkYearsName": years}


def test_tencent_social_pages_the_query_api_and_skips_invalid_posts():
    seen = []

    def handler(request):
        seen.append(request)
        assert request.url.path == "/tencentcareer/api/post/Query"
        assert request.url.params["keyword"] == "后端" and request.url.params["area"] == "cn"
        page = int(request.url.params["pageIndex"])
        rows = [tencent_post(page * 100 + i) for i in range(20)] if page == 1 else \
            [tencent_post(201, years="1-3年"), tencent_post(202, valid=False)]
        return httpx.Response(200, json={"Code": 200, "Data": {"Count": 22, "Posts": rows}})

    jobs = TencentSocialCollector(http_with(handler)).search("后端", limit=40)
    assert len(seen) == 2 and len(jobs) == 21
    job = jobs[-1]
    assert job.source == "tencent:social" and job.channel == "social" and job.company_key == "tencent"
    assert job.cities == ["深圳"] and job.posted_at == "2026-12-02" and job.category == "CSIG·技术"
    assert job.url == "https://careers.tencent.com/jobdesc.html?postId=20599201"
    assert job.brief()["experience"] == "1-3年" and "experience" not in jobs[0].brief()


def test_tencent_social_detail_writes_the_stated_experience_into_the_jd():
    def handler(request):
        assert request.url.path == "/tencentcareer/api/post/ByPostId" and request.url.params["postId"] == "7"
        return httpx.Response(200, json={"Code": 200, "Data": {
            "RecruitPostName": "数据工程师", "LocationName": "深圳", "Responsibility": "负责数仓",
            "Requirement": "熟悉 SQL", "ImportantItem": "有 Spark 经验", "RequireWorkYearsName": "三年以上工作经验"}})

    job = ListedJob(source="tencent:social", external_id="7", company_key="tencent", title="x", channel="social")
    TencentSocialCollector(http_with(handler)).detail(job)
    assert "经验要求：三年以上工作经验" in job.jd_text
    assert "岗位要求：\n熟悉 SQL" in job.jd_text and "加分项：\n有 Spark 经验" in job.jd_text


@pytest.mark.parametrize("text, date", [("2026年12月02日", "2026-12-02"), ("2026年1月5日", "2026-01-05"), ("", "")])
def test_tencent_date(text, date):
    assert tencent_date(text) == date


# ---------------------------------------------------------------- 小红书 social
def test_xiaohongshu_social_asks_for_social_postings():
    def handler(request):
        assert body(request)["recruitType"] == "social"
        return httpx.Response(200, json={"success": True, "data": {"total": 1, "list": [{
            "positionId": 22250, "positionName": "数据工程", "workplace": "上海市，杭州市", "publishTime": "2026-09-09",
            "duty": "搭建数据管道", "qualification": "本科及以上，1 年以上数据经验", "jobType": "大模型"}]}})

    [job] = XiaohongshuSocialCollector(http_with(handler)).search("数据")
    assert job.source == "xiaohongshu:social" and job.channel == "social" and job.cities == ["上海", "杭州"]
    assert job.url == "https://job.xiaohongshu.com/social/position/22250"
    assert "1 年以上数据经验" in job.jd_text


# ---------------------------------------------------------------- 字节 social (Feishu "society" portal)
def test_bytedance_social_uses_the_society_portal_and_experienced_pages():
    def handler(request):
        assert request.headers["website-path"] == "society"
        if request.url.path.endswith("/csrf/token"):
            return httpx.Response(200, json={"code": 0, "data": {"token": "t"}})
        return httpx.Response(200, json={"code": 0, "data": {"count": 1, "job_post_list": [{
            "id": "74", "title": "后端开发工程师", "description": "负责服务端", "requirement": "熟悉 Go",
            "city_list": [{"name": "杭州"}], "recruit_type": {"name": "正式", "parent": {"name": "社招"}}}]}})

    base, key, company, name, portal, path = FEISHU_SOCIAL_SITES[0]
    c = FeishuCollector(http_with(handler), base, key, company, name, portal=portal, page_path=path)
    [job] = c.search("后端")
    assert c.channel == "social" and c.label == "字节跳动社招"
    assert job.channel == "social" and job.url == "https://jobs.bytedance.com/experienced/position/74/detail"


# ---------------------------------------------------------------- 国聘 social
def test_iguopin_social_sends_the_social_nature_code_and_keeps_the_experience_field():
    def handler(request):
        assert body(request)["search"]["nature"] == ["113Fc6wc"]
        return httpx.Response(200, json={"code": 200, "data": {"total": 1, "list": [{
            "job_id": "s1", "job_name": "运维工程师", "nature_cn": "社招", "experience_cn": "1-3年", "status": 1,
            "district_list": [{"area_cn": "苏州-工业园区"}], "contents": "负责系统运维"}]}})

    c = IguopinCollector(http_with(handler), (), channels=("social",), key="iguopin:social")
    [job] = c.search("运维")
    assert c.key == "iguopin:social" and c.channel == "social" and c.label == "国聘社招"
    assert job.channel == "social" and job.experience == "1-3年" and "经验要求：1-3年" in job.jd_text


# ---------------------------------------------------------------- registry and planner rules
def test_registry_adds_the_social_sources_next_to_the_campus_ones():
    collectors = build_collectors(Http(), ["苏州"])
    social = {k for k, c in collectors.items() if getattr(c, "channel", "campus") == "social"}
    assert social == {"iguopin:social", "feishu:bytedance:social", "tencent:social", "xiaohongshu:social"}
    assert collectors["iguopin"].channel == "campus" and collectors["iguopin:social"].cities == ["苏州"]
    assert collectors["feishu:bytedance"].channel == "campus"


@pytest.mark.parametrize("line, severity", [
    ("经验要求：三年以上工作经验", HARD), ("经验要求：5-10年", HARD), ("经验要求：1-3年", INFO), ("经验要求：两年以上", INFO)])
def test_screening_reads_the_experience_line_the_collectors_write(line, severity):
    """Collection keeps postings whatever their stated experience (2026-12-03); screening judges the JD,
    including the 经验要求 line that 国聘 and 腾讯 postings carry, with the 2-year slack."""
    text = f"后端开发工程师\n\n公司：腾讯\n工作地点：深圳\n{line}\n\n岗位职责：\n负责后端服务\n"
    flags = rule_flags({"jd_text": text, "city": "深圳", "channel": "social"}, {"experience_years": 0})
    assert [f["severity"] for f in flags if f["code"] == "experience"] == [severity]


def test_social_postings_are_not_saved_for_a_campus_only_profile():
    ws = Workspace("", {}, {"channels": ["campus"]}, "r")
    ws.seen[("tencent:social", "1")] = ListedJob(source="tencent:social", external_id="1", company_key="tencent",
                                                 title="后端", channel="social")
    result = ws.save_jobs("tencent:social", ["1"])
    assert result["saved"] == [] and "社招" in result["errors"][0]


def test_employer_test_postings_are_never_saved():
    ws = Workspace("", {}, {"channels": ["campus", "social_entry"]}, "r")
    ws.seen[("iguopin:social", "9")] = ListedJob(source="iguopin:social", external_id="9", company_key="",
                                                 title="技术支持工程师1113（测试勿投递）", channel="social")
    result = ws.save_jobs("iguopin:social", ["9"])
    assert result["saved"] == [] and "测试岗位" in result["errors"][0]
