"""Feishu, Workday and the self-hosted site collectors against canned responses shaped like the real APIs (no network)."""
import json

import httpx
import pytest

from cn_job_agent.collectors import (FEISHU_SITES, FEISHU_SOCIAL_SITES, SITE_COLLECTORS, ZHIYE_OWN_DOMAIN, AlibabaCollector,
                                     AmazonCollector, BaiduCollector, FeishuCollector, Http, JDCollector,
                                     KuaishouCollector, MeituanCollector, OppoCollector, PddCollector, SiteError,
                                     WorkdayCollector, XiaohongshuCollector, ZhiyeCollector, build_collectors)
from cn_job_agent.collectors.base import millis_to_date, norm_cities, strip_html


def http_with(handler):
    return Http(transport=httpx.MockTransport(handler), min_interval=0, retry_wait=0)


def body(request):
    return json.loads(request.content) if request.content else {}


# ---------------------------------------------------------------- helpers
@pytest.mark.parametrize("names, cities", [
    (["湖北省·武汉市", "北京市"], ["武汉", "北京"]),
    (["深圳市,上海", "上海市"], ["深圳", "上海"]),
    (["Beijing", "Shanghai"], ["北京", "上海"]),
    (["北京、杭州", ""], ["北京", "杭州"]),
])
def test_norm_cities(names, cities):
    assert norm_cities(names) == cities


def test_strip_html_keeps_lines():
    assert strip_html("- Python<br/>- SQL&nbsp;and Git<ul><li>Docker</li></ul>") == "- Python\n- SQL and Git\n- Docker"
    assert strip_html("plain 文本") == "plain 文本"


def test_millis_to_date_uses_china_time():
    assert millis_to_date(1783072886645) == "2026-07-03"
    assert millis_to_date("2026-11-25 16:59:17") == "2026-11-25"
    assert millis_to_date(None) == ""


def test_transient_errors_are_retried_once_and_refusals_are_not():
    calls = []

    def flaky(request):
        calls.append(1)
        return httpx.Response(503) if len(calls) == 1 else httpx.Response(200, json={"ok": True})

    assert http_with(flaky).request("GET", "https://example.com/a") == {"ok": True} and len(calls) == 2

    refused = []

    def forbidden(request):
        refused.append(1)
        return httpx.Response(403)

    with pytest.raises(SiteError):
        http_with(forbidden).request("GET", "https://example.com/b")
    assert len(refused) == 1


def test_registry_builds_every_site_with_unique_keys():
    collectors = build_collectors(Http())
    # Tencent, 14 zhiye tenants, own-domain zhiye, Feishu, the self-hosted sites, Workday, one university, 国聘,
    # and the social sources: 国聘社招, the Feishu social portals, 腾讯社招 and 小红书社招.
    assert len(collectors) == (1 + 14 + len(ZHIYE_OWN_DOMAIN) + len(FEISHU_SITES) + len(SITE_COLLECTORS) + 1 + 1 + 1
                               + 1 + len(FEISHU_SOCIAL_SITES) + 2)
    for c in collectors.values():
        # University career sites and 国聘 list many employers, so they have no company key of their own.
        assert c.key and c.company_name and hasattr(c, "search") and hasattr(c, "detail")
        assert c.company_key or getattr(c, "announcements", False) or getattr(c, "aggregator", False)


# ---------------------------------------------------------------- Feishu
def test_feishu_gets_a_token_then_pages_the_campus_portal():
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.path.endswith("/csrf/token"):
            return httpx.Response(200, json={"code": 0, "data": {"token": "tok"}})
        assert request.headers["x-csrf-token"] == "tok" and request.headers["website-path"] == "campus"
        b = body(request)
        assert b["keyword"] == "Agent"
        rows = [{"id": str(700 + i + b["offset"]), "title": f"【27届校招】Agent 工程师 {i}",
                 "description": "📋 职位描述\n负责 Agent", "requirement": "熟悉 <b>Python</b>",
                 "city_list": [{"name": "深圳"}, {"name": "北京"}], "publish_time": 1783072886645,
                 "recruit_type": {"name": "正式", "parent": {"name": "校招"}}} for i in range(20 if b["offset"] == 0 else 3)]
        return httpx.Response(200, json={"code": 0, "data": {"job_post_list": rows, "count": 23}})

    c = FeishuCollector(http_with(handler), "https://xiaopeng.jobs.feishu.cn", "feishu:xpeng", "xpeng", "小鹏")
    jobs = c.search("Agent", limit=40)
    assert len(jobs) == 23 and sum(r.url.path.endswith("/csrf/token") for r in seen) == 1   # one token per collector
    job = c.detail(jobs[0])
    assert job.url == "https://xiaopeng.jobs.feishu.cn/campus/position/700/detail"
    assert job.cities == ["深圳", "北京"] and job.posted_at == "2026-07-03" and job.category == "校招·正式"
    assert "职位要求：\n熟悉 Python" in job.jd_text and "<b>" not in job.jd_text


def test_feishu_error_code_raises():
    def handler(request):
        if request.url.path.endswith("/csrf/token"):
            return httpx.Response(200, json={"code": 0, "data": {"token": "t"}})
        return httpx.Response(200, json={"code": -9000003, "message": "bad"})

    with pytest.raises(SiteError):
        FeishuCollector(http_with(handler), "https://x.jobs.feishu.cn", "feishu:x", "x", "X").search("Agent")


# ---------------------------------------------------------------- zhiye on its own domain
def test_zhiye_own_domain_sends_the_portal_id_and_links_to_the_site():
    def handler(request):
        assert request.url.host == "hr-campus.vivo.com" and body(request)["PortalId"] == "p-1"
        return httpx.Response(200, json={"Code": 200, "Count": 1, "Data": [{
            "Id": "v1", "JobAdName": "软件工程师-27届", "LocNames": ["深圳市"], "Category": "校园招聘",
            "CategoryId": 2, "PostDate": "2026-06-17T10:00:00", "Duty": "开发", "Require": "Python"}]})

    c = ZhiyeCollector(http_with(handler), "vivo", "vivo", "vivo", base_url="https://hr-campus.vivo.com", portal_id="p-1")
    [job] = c.search("软件")
    assert job.source == "zhiye:vivo" and job.url == "https://hr-campus.vivo.com/" and job.cities == ["深圳"]


# ---------------------------------------------------------------- self-hosted sites
def test_alibaba_reads_the_cookie_lists_batches_and_puts_the_cohort_remark_in_the_jd():
    def handler(request):
        if request.url.path == "/campus/position":
            return httpx.Response(200, text="<html></html>", headers={"set-cookie": "XSRF-TOKEN=x1; Path=/"})
        assert request.url.params["_csrf"] == "x1" and request.headers["x-xsrf-token"] == "x1"
        if request.url.path.endswith("listBatch"):
            return httpx.Response(200, json={"success": True, "content": {"graduate": [
                {"id": 100000760001, "name": "阿里巴巴2027届应届生", "remark": "招聘对象：2026年11月1日-2027年10月31日毕业的海内外应届生"}]}})
        b = body(request)
        assert b["batchId"] == "100000760001" and b["key"] == "Agent"
        return httpx.Response(200, json={"success": True, "content": {"totalCount": 1, "datas": [{
            "id": 1999, "name": "AI应用工程师", "workLocations": ["杭州", "北京"], "modifyTime": 1788437212000,
            "description": "负责 Agent 应用", "requirement": "熟悉 RAG"}]}})

    [job] = AlibabaCollector(http_with(handler)).search("Agent")
    assert job.cities == ["杭州", "北京"] and job.category == "阿里巴巴2027届应届生"
    assert "招聘对象：2026年11月1日-2027年10月31日毕业" in job.jd_text and "职位要求：\n熟悉 RAG" in job.jd_text
    assert job.url.endswith("/campus/position?batchId=100000760001")


def test_meituan_maps_rows_and_links_to_the_detail_page():
    def handler(request):
        b = body(request)
        assert b["keywords"] == "Agent" and b["page"] == {"pageNo": 1, "pageSize": 20}
        return httpx.Response(200, json={"status": 1, "data": {"page": {"totalCount": 1}, "list": [{
            "jobUnionId": "4533842729", "name": "【北斗】AI Agent工程师", "cityList": [{"name": "北京市"}],
            "jobFamily": "技术类", "jobFamilyGroup": "软件", "jobDuty": "构建 Code Agent", "jobRequirement": "精通 Python",
            "refreshTime": 1780475181000}]}})

    [job] = MeituanCollector(http_with(handler)).search("Agent")
    assert job.url.startswith("https://zhaopin.meituan.com/web/position/detail?jobUnionId=4533842729")
    assert job.cities == ["北京"] and job.category == "技术类·软件" and "岗位要求：\n精通 Python" in job.jd_text


def test_jd_pages_from_zero_and_reads_cities_from_requirements():
    pages = []

    def handler(request):
        b = body(request)
        pages.append(b["pageIndex"])
        assert b["parameter"]["positionName"] == "开发"
        n = 20 if b["pageIndex"] == 0 else 2
        rows = [{"publishId": 9000 + i + 100 * b["pageIndex"], "positionName": "前端开发工程师", "publishTime": 1784814548000,
                 "jobDirection": "技术方向", "jobCategory": "研发类", "workContent": "开发页面", "qualification": "熟悉 JS",
                 "requirementVoList": [{"workCity": "北京市-北京市"}, {"workCity": "广东省-深圳市"}]} for i in range(n)]
        return httpx.Response(200, json={"success": True, "body": {"totalNumber": 22, "items": rows}})

    jobs = JDCollector(http_with(handler)).search("开发", limit=40)
    assert pages == [0, 1] and len(jobs) == 22
    assert jobs[0].cities == ["北京", "深圳"] and jobs[0].url == "https://campus.jd.com/#/details?id=9000"


def test_kuaishou_searches_by_name():
    def handler(request):
        assert body(request)["name"] == "Agent"
        return httpx.Response(200, json={"code": 0, "result": {"total": 1, "list": [{
            "id": 14076, "name": "AI Agent产品设计工程师", "workLocationDicts": [{"name": "北京"}],
            "description": "设计 Agent", "positionDemand": "本科", "releaseTime": "2026-08-14 10:00:00",
            "positionNatureCode": "fulltime"}]}})

    [job] = KuaishouCollector(http_with(handler)).search("Agent")
    assert job.posted_at == "2026-08-14" and "职位要求：\n本科" in job.jd_text and "name=AI%20Agent" in job.url


def test_xiaohongshu_baidu_and_pdd_map_their_fields():
    def handler(request):
        host = request.url.host
        if host == "job.xiaohongshu.com":
            return httpx.Response(200, json={"success": True, "data": {"total": 1, "list": [{
                "positionId": 19237, "positionName": "Agent开发", "workplace": "北京市，上海市", "publishTime": "2026-11-16",
                "duty": "Agent 研发", "qualification": "本科", "jobType": "后端开发", "jobProjectName": "2027校招"}]}})
        if host == "talent.baidu.com":
            assert b"keyWord=Agent" in request.content and b"recruitType=GRADUATE" in request.content
            return httpx.Response(200, json={"status": "ok", "data": {"total": "1", "list": [{
                "postId": "74d8", "name": "上海-Agent Harness 研发工程师(J100779)", "workPlace": "上海市",
                "publishDate": "2026-07-08", "workContent": "构建 Harness", "serviceCondition": "理解 ReAct",
                "projectType": "校招", "postType": "技术"}]}})
        return httpx.Response(200, json={"success": True, "result": {"total": "1", "list": [{
            "id": "f45d", "name": "后端开发工程师", "workLocationName": "上海", "releaseTime": 1794212574000,
            "jobDuty": "开发服务", "recruitTypeName": "技术类", "jobName": "研发", "graduationYear": "2027"}]}})

    http = http_with(handler)
    [x] = XiaohongshuCollector(http).search("Agent")
    assert x.cities == ["北京", "上海"] and x.url == "https://job.xiaohongshu.com/campus/position/19237"
    [b] = BaiduCollector(http).search("Agent")
    assert b.cities == ["上海"] and "职责要求：\n理解 ReAct" in b.jd_text
    [p] = PddCollector(http).search("开发")
    assert "届别：2027届" in p.jd_text and p.posted_at


def test_oppo_lists_once_and_matches_titles_locally():
    calls = []

    def handler(request):
        calls.append(1)
        rows = [{"idRecruitPosition": 1, "positionName": "AI应用开发工程师", "workCityName": "深圳市,上海",
                 "positionDesc": "开发", "knowledgeSkill": "Python", "releaseTime": "2026-07-15", "projectName": "2027届校招"},
                {"idRecruitPosition": 2, "positionName": "射频工程师", "workCityName": "东莞市",
                 "positionDesc": "射频", "knowledgeSkill": "通信", "releaseTime": "2026-07-15"}]
        return httpx.Response(200, json={"code": 0, "data": {"records": rows, "total": 2}})

    c = OppoCollector(http_with(handler))
    [job] = c.search("AI应用")
    assert job.cities == ["深圳", "上海"] and job.url.endswith("/campus/post/1")
    assert c.search("射频")[0].external_id == "2" and len(calls) == 1


def test_amazon_marks_student_programmes_as_campus():
    def handler(request):
        assert request.url.params["country"] == "CHN" and request.headers["accept-encoding"] == "gzip"
        return httpx.Response(200, json={"error": None, "hits": 2, "jobs": [
            {"id_icims": "1", "title": "SDE Intern - 2027", "city": "Beijing", "business_category": "studentprograms",
             "job_path": "/en/jobs/1/sde", "description": "Build<br/>services", "basic_qualifications": "- CS degree"},
            {"id_icims": "2", "title": "Senior SDE", "city": "Shanghai", "business_category": "aws",
             "job_path": "/en/jobs/2/x", "description": "Lead", "basic_qualifications": "- 5+ years"}]})

    campus, social = AmazonCollector(http_with(handler)).search("software")
    assert (campus.channel, social.channel) == ("campus", "social") and campus.cities == ["北京"]
    assert "Build\nservices" in campus.jd_text and campus.url == "https://www.amazon.jobs/en/jobs/1/sde"


def test_workday_reads_the_jd_from_the_detail():
    def handler(request):
        if request.method == "POST":
            assert body(request)["searchText"] == "software China"
            return httpx.Response(200, json={"total": 1, "jobPostings": [{
                "title": "NVIDIA 2027 New College Graduate: Software", "externalPath": "/job/China-Shanghai/NCG_JR1",
                "bulletFields": ["JR1"], "locationsText": "3 Locations"}]})
        assert request.url.path.endswith("/NVIDIAExternalCareerSite/job/China-Shanghai/NCG_JR1")
        return httpx.Response(200, json={"jobPostingInfo": {
            "jobDescription": "<p>Write CUDA</p><ul><li>C++</li></ul>", "location": "China, Shanghai",
            "additionalLocations": ["China, Beijing"], "startDate": "2026-08-21"}})

    c = WorkdayCollector(http_with(handler), "nvidia.wd5.myworkdayjobs.com", "nvidia", "NVIDIAExternalCareerSite",
                         "workday:nvidia", "nvidia", "英伟达")
    [job] = c.search("software")
    assert job.channel == "campus" and job.external_id == "JR1"
    job = c.detail(job)
    assert job.cities == ["上海", "北京"] and job.posted_at == "2026-08-21" and "Write CUDA\n- C++" in job.jd_text


@pytest.mark.parametrize("cls, reply", [
    (MeituanCollector, {"status": 0, "message": "busy"}),
    (JDCollector, {"success": False}),
    (KuaishouCollector, {"code": 1}),
    (BaiduCollector, {"status": "error"}),
])
def test_site_error_answers_raise(cls, reply):
    with pytest.raises(SiteError):
        cls(http_with(lambda r: httpx.Response(200, json=reply))).search("Agent")


# ---------------------------------------------------------------- university career sites
HUST_LIST = """<ul><li><span class="n1">[<a href="/searchJob.do?type=2&fbsj=">招聘信息</a>]
<a href="https://mp.weixin.qq.com/s/x" title="外站公告" target="_blank">外站公告</a><br></span><span class="n2">[2026-11-25]</span></li>
<li><span class="n1">[<a href="/searchJob.do?type=2&fbsj=">招聘信息</a>]
<a href="/zpinfo1/2472061.htm" title="杭州地铁运营有限公司2027届校园招聘公告" target="_blank" class=''>杭州地铁运营有限公司2027届校园招聘公告</a><br>
</span><span class="n2">[2026-11-27]</span></li></ul>"""
HUST_PAGE = """<div class="nyrtit"><h4>标题</h4></div><div class="arc-con clearfix wow"><div class="content">
<!-- 1.单位简介 --><p>一、公司简介</p><p>杭州地铁运营有限公司负责运营维护。</p><p>四、招聘岗位：信息技术岗，计算机相关专业，熟悉 Python。</p>
</div></div><div class="footer">版权所有</div>"""


def test_hust_lists_its_own_announcements_and_reads_the_text():
    from cn_job_agent.collectors import HustCollector
    from cn_job_agent.collectors.universities import company_from_title

    def handler(request):
        if request.url.path == "/searchJob.do":
            assert request.url.params["type"] == "2"
            return httpx.Response(200, text=HUST_LIST)
        assert request.url.path == "/zpinfo1/2472061.htm"
        return httpx.Response(200, text=HUST_PAGE)

    c = HustCollector(http_with(handler))
    [job] = c.search("")
    assert job.external_id == "2472061" and job.posted_at == "2026-11-27" and job.channel == "campus"
    job = c.detail(job)
    assert job.company_name == "杭州地铁运营有限公司" and "熟悉 Python" in job.jd_text
    assert "-->" not in job.jd_text and "版权所有" not in job.jd_text and "单位简介" not in job.jd_text
    assert c.detail(job) is job                      # the text is read once
    assert company_from_title("紫金矿业 2027 届全球校园招聘简章") == "紫金矿业"
    assert company_from_title("MicFind(深圳）2027届校园招聘-电气工程") == "MicFind(深圳）"
