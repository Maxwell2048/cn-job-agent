"""国聘 collector against canned responses shaped like gp-api.iguopin.com (no network)."""
import json

import httpx
import pytest

from cn_job_agent.collectors import Http, IguopinCollector, SiteError, build_collectors
from cn_job_agent.collectors.iguopin import area_city, wage

TREE = {"code": 200, "msg": "OK", "data": [{"value": "000000", "name": "中国", "children": [
    {"value": "110000", "name": "北京", "children": [{"value": "110100", "name": "北京市", "label": "北京"}]},
    {"value": "420000", "name": "湖北省", "children": [{"value": "420100", "name": "武汉市", "label": "武汉"}]},
    {"value": "440000", "name": "广东省", "children": [{"value": "440300", "name": "深圳市", "label": "深圳"}]},
]}]}


def row(job_id, name="后端开发工程师", areas=("武汉-洪山区",), nature="校招", end="2026-12-31 23:59:59", **extra):
    return {"job_id": job_id, "job_name": name, "company_name": "某集团有限公司",
            "company_info": {"show_name": "某集团有限公司", "nature_cn": "国企"},
            "department_cn": "某集团数字科技有限公司", "nature_cn": nature, "recruitment_type_cn": "校园招聘",
            "education_cn": "硕士", "experience_cn": "应届生", "major_cn": ["计算机类", "软件工程", "计算机类"],
            "min_wage": 10000, "max_wage": 15000, "wage_unit_cn": "元/月", "months": 14, "is_negotiable": False,
            "amount": 2, "end_time": end, "refresh_time": "2026-11-20 10:00:00", "status": 1,
            "district_list": [{"area_cn": a} for a in areas],
            "contents": "岗位职责：\n1. 负责后端服务开发。\n任职要求：\n1. 熟悉 Python。", **extra}


def collector(pages, cities=("武汉", "深圳"), seen=None):
    seen = seen if seen is not None else []

    def handler(request):
        seen.append(request)
        if request.url.path.endswith("/districts/v1/tree"):
            return httpx.Response(200, json=TREE)
        assert request.url.path.endswith("/jobs/v1/recom-job")
        number = json.loads(request.content)["search"]["page"]
        rows, total = pages[number - 1]
        return httpx.Response(200, json={"code": 200, "msg": "OK",
                                         "data": {"total": total, "page": number, "page_size": 20, "list": rows}})

    http = Http(transport=httpx.MockTransport(handler), min_interval=0, retry_wait=0)
    return IguopinCollector(http, cities, today="2026-11-30"), seen


@pytest.mark.parametrize("area, city", [
    ("武汉-洪山区", "武汉"), ("中国-北京-北京市-东城区", "北京"), ("雄安新区", "雄安新区"), ("深圳", "深圳"), ("", ""),
])
def test_area_city(area, city):
    assert area_city(area) == city


def test_wage_text():
    assert wage({"min_wage": 10000, "max_wage": 15000, "wage_unit_cn": "元/月", "months": 14}) == "10000-15000元/月，14薪"
    assert wage({"min_wage": 0, "max_wage": 0, "is_negotiable": True}) == "面议"
    assert wage({"min_wage": 8000, "max_wage": 8000, "months": 12}) == "8000元/月"


def test_one_search_covers_every_target_city_and_campus_only():
    c, seen = collector([([row("1")], 1)])
    jobs = c.search("开发")
    search = json.loads(seen[-1].content)["search"]
    assert search["district"] == ["000000.420000.420100", "000000.440000.440300"]
    assert search["nature"] == ["115xW5oQ"] and search["keyword"] == "开发" and search["page_size"] == 20
    assert seen[-1].headers["Device"] == "pc" and seen[-1].headers["Subsite"] == "iguopin"
    assert len(jobs) == 1


def test_row_becomes_a_job_with_the_employer_and_full_jd():
    c, _ = collector([([row("226756132897556635", areas=("武汉-洪山区", "中国-北京-北京市-东城区"))], 1)])
    job = c.search("开发")[0]
    assert job.source == "iguopin" and job.external_id == "226756132897556635" and job.company_key == ""
    assert job.company_name == "某集团有限公司" and job.cities == ["武汉", "北京"]
    assert job.url == "https://www.iguopin.com/job/detail?id=226756132897556635"
    assert job.channel == "campus" and job.category == "校招" and job.posted_at == "2026-11-20"
    for text in ("单位：某集团有限公司（国企）", "用人部门：某集团数字科技有限公司", "工作地点：武汉-洪山区、中国-北京-北京市-东城区",
                 "学历要求：硕士", "专业要求：计算机类、软件工程", "薪资：10000-15000元/月，14薪", "报名截止：2026-12-31 23:59:59",
                 "职位介绍：", "熟悉 Python"):
        assert text in job.jd_text
    assert c.detail(job) is job          # the list row already had the JD: no second request


def test_duplicates_closed_and_expired_postings_are_skipped():
    rows = [row("1"), row("1"), row("2", status=0), row("3", end="2026-11-29 23:59:59"), row("4", end="")]
    c, _ = collector([(rows, 5)])
    assert [j.external_id for j in c.search("开发")] == ["1", "4"]


def test_pages_until_the_total_is_read():
    first = [row(str(i)) for i in range(20)]
    c, seen = collector([(first, 23), ([row(str(i)) for i in range(20, 23)], 23)])
    assert len(c.search("开发", limit=40)) == 23
    assert [json.loads(r.content)["search"]["page"] for r in seen if r.url.path.endswith("recom-job")] == [1, 2]


def test_empty_jd_fails_in_detail():
    c, _ = collector([([row("9", contents="")], 1)])
    job = c.search("开发")[0]
    with pytest.raises(SiteError):
        c.detail(job)


def test_unknown_city_is_an_error_and_no_cities_means_nationwide():
    c, _ = collector([([row("1")], 1)], cities=("火星",))
    with pytest.raises(SiteError, match="火星"):
        c.search("开发")
    c, seen = collector([([row("1")], 1)], cities=())
    c.search("开发")
    assert "district" not in json.loads(seen[-1].content)["search"]
    assert not any(r.url.path.endswith("/districts/v1/tree") for r in seen)


def test_registry_passes_the_target_cities():
    collectors = build_collectors(Http(), ["武汉", "杭州"])
    assert collectors["iguopin"].cities == ["武汉", "杭州"]
