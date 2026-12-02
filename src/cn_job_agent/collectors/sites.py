"""Self-hosted company job sites with a public list API (no login, no captcha, no signature).

Each class calls the same JSON endpoint the company's own careers page calls
in the browser, as checked on 2026-11-28 (docs/source_survey_2026-11-28.md).
List rows of all of them except Workday already carry the duties and
requirements, so `detail` only checks that text is there. Where the site
opens job pages from script and has no stable link, `url` is the list page
and the site's own id stays in `external_id`.
"""
from urllib.parse import quote

from .base import ListedJob, SiteError, compose_jd, millis_to_date, norm_cities, strip_html

PAGE_SIZE = 20


class ListApiCollector:
    """Shared paging loop: subclasses implement `page(keyword, number)` -> (rows, total) and `to_job(row)`."""

    key = company_key = company_name = ""
    first_page = 1

    def __init__(self, http):
        self.http = http

    def page(self, keyword, number):
        raise NotImplementedError

    def to_job(self, row):
        raise NotImplementedError

    def search(self, keyword, limit=40):
        jobs, number, seen = [], self.first_page, 0
        while len(jobs) < limit:
            rows, total = self.page(keyword, number)
            jobs += [self.to_job(row) for row in rows]
            seen += len(rows)
            if len(rows) < PAGE_SIZE or (total is not None and seen >= int(total)):
                break
            number += 1
        return jobs[:limit]

    def detail(self, job):
        if not job.jd_text:
            raise SiteError(f"{self.company_name}岗位 {job.external_id} 没有职责和要求文本")
        return job

    def jd(self, job, sections, extra_lines=()):
        job.jd_text = compose_jd(job.title, self.company_name, [
            f"公司：{self.company_name}",
            f"工作地点：{'、'.join(job.cities)}" if job.cities else "",
            *extra_lines,
        ], [(heading, strip_html(body)) for heading, body in sections])
        return job

    def fail(self, data):
        raise SiteError(f"{self.company_name}搜索返回异常：{str(data)[:200]}")


class AlibabaCollector(ListApiCollector):
    """campus-talent.alibaba.com: the page sets an XSRF-TOKEN cookie; positions are searched per graduate batch."""

    key, company_key, company_name = "alibaba", "alibaba", "阿里巴巴"
    BASE = "https://campus-talent.alibaba.com"

    def __init__(self, http):
        super().__init__(http)
        self._batches = None

    def _post(self, path, body):
        token = self.http.cookie("XSRF-TOKEN")
        if not token:
            self.http.visit(f"{self.BASE}/campus/position")
            token = self.http.cookie("XSRF-TOKEN")
            if not token:
                raise SiteError("阿里巴巴校招页面没有返回 XSRF-TOKEN")
        data = self.http.request("POST", f"{self.BASE}{path}", params={"_csrf": token}, json=body,
                                 headers={"x-xsrf-token": token})
        if not data.get("success"):
            self.fail(data)
        return data.get("content") or {}

    def batches(self):
        if self._batches is None:
            content = self._post("/searchCondition/listBatch",
                                 {"channel": "campus_group_official_site", "language": "zh"})
            self._batches = [b for b in content.get("graduate") or []]
        return self._batches

    def search(self, keyword, limit=40):
        jobs = []
        for batch in self.batches():
            self._batch = batch
            jobs += super().search(keyword, limit - len(jobs))
            if len(jobs) >= limit:
                break
        return jobs[:limit]

    def page(self, keyword, number):
        content = self._post("/position/search", {"channel": "campus_group_official_site", "language": "zh",
                                                  "batchId": str(self._batch["id"]), "pageIndex": number,
                                                  "pageSize": PAGE_SIZE, "key": keyword})
        return content.get("datas") or [], content.get("totalCount")

    def to_job(self, row):
        job = ListedJob(source=self.key, external_id=str(row["id"]), company_key=self.company_key,
                        title=row.get("name", ""), cities=norm_cities(row.get("workLocations") or []),
                        url=f"{self.BASE}/campus/position?batchId={self._batch['id']}",
                        posted_at=millis_to_date(row.get("publishTime") or row.get("modifyTime")),
                        category=row.get("batchName") or self._batch.get("name", ""))
        # The batch remark ("招聘对象：2026年11月1日-2027年10月31日毕业") is the cohort rule the screening agent needs.
        remark = self._batch.get("remark") or ""
        return self.jd(job, [("职位描述", row.get("description")), ("职位要求", row.get("requirement"))],
                       [remark] if remark else [])


class MeituanCollector(ListApiCollector):
    key, company_key, company_name = "meituan", "meituan", "美团"
    BASE = "https://zhaopin.meituan.com"

    def page(self, keyword, number):
        data = self.http.request("POST", f"{self.BASE}/api/official/job/getJobList", json={
            "page": {"pageNo": number, "pageSize": PAGE_SIZE}, "jobShareType": "1", "keywords": keyword,
            "cityList": [], "department": [], "jfJgList": [], "jobType": [{"code": "1", "subCode": []}],
            "typeCode": [], "specialCode": []})
        if data.get("status") != 1:
            self.fail(data)
        payload = data.get("data") or {}
        return payload.get("list") or [], (payload.get("page") or {}).get("totalCount")

    def to_job(self, row):
        job = ListedJob(source=self.key, external_id=str(row["jobUnionId"]), company_key=self.company_key,
                        title=row.get("name", ""), cities=norm_cities(c.get("name", "") for c in row.get("cityList") or []),
                        url=f"{self.BASE}/web/position/detail?jobUnionId={row['jobUnionId']}&highlightType=campus",
                        posted_at=millis_to_date(row.get("refreshTime")),
                        category="·".join(x for x in (row.get("jobFamily"), row.get("jobFamilyGroup")) if x))
        return self.jd(job, [("岗位职责", row.get("jobDuty")), ("岗位要求", row.get("jobRequirement"))])


class JDCollector(ListApiCollector):
    key, company_key, company_name = "jd", "jd", "京东"
    BASE = "https://campus.jd.com"
    first_page = 0          # pageIndex counts from 0; page 1 is the second page

    def page(self, keyword, number):
        data =self.http.request("POST", f"{self.BASE}/api/wx/position/page", params={"type": "present"}, json={
            "pageSize": PAGE_SIZE, "pageIndex": number,
            "parameter": {"positionName": keyword, "planIdList": [], "jobDirectionCodeList": [],
                          "workCityCodeList": [], "positionDeptList": []}})
        if not data.get("success"):
            self.fail(data)
        body = data.get("body") or {}
        return body.get("items") or [], body.get("totalNumber")

    def to_job(self, row):
        cities = []
        for req in row.get("requirementVoList") or []:
            cities += [c.split("-")[-1] for c in (req.get("workCity") or "").replace("，", ",").split(",") if c]
        job = ListedJob(source=self.key, external_id=str(row["publishId"]), company_key=self.company_key,
                        title=row.get("positionName", ""), cities=norm_cities(cities or [row.get("workCity") or ""]),
                        url=f"{self.BASE}/#/details?id={row['publishId']}",
                        posted_at=millis_to_date(row.get("publishTime")),
                        category="·".join(x for x in (row.get("jobDirection"), row.get("jobCategory")) if x))
        return self.jd(job, [("工作内容", row.get("workContent")), ("任职资格", row.get("qualification"))])


class KuaishouCollector(ListApiCollector):
    key, company_key, company_name = "kuaishou", "kuaishou", "快手"
    BASE = "https://campus.kuaishou.cn"

    def page(self, keyword, number):
        data = self.http.request("POST", f"{self.BASE}/recruit/campus/e/api/v1/open/positions/simple", json={
            "pageNum": number, "pageSize": PAGE_SIZE, "recruitSubProjectCodes": [], "name": keyword})
        if data.get("code") != 0:
            self.fail(data)
        result = data.get("result") or {}
        return result.get("list") or [], result.get("total")

    def to_job(self, row):
        job = ListedJob(source=self.key, external_id=str(row["id"]), company_key=self.company_key,
                        title=row.get("name", ""),
                        cities=norm_cities(c.get("name", "") for c in row.get("workLocationDicts") or []),
                        url=f"{self.BASE}/#/campus/jobs?name={quote(row.get('name', ''))}",
                        posted_at=str(row.get("releaseTime") or "")[:10],
                        category=row.get("positionNatureCode") or "")
        return self.jd(job, [("职位描述", row.get("description")), ("职位要求", row.get("positionDemand"))])


class XiaohongshuCollector(ListApiCollector):
    key, company_key, company_name = "xiaohongshu", "xiaohongshu", "小红书"
    BASE = "https://job.xiaohongshu.com"
    channel = "campus"

    def page(self, keyword, number):
        data = self.http.request("POST", f"{self.BASE}/websiterecruit/position/pageQueryPosition", json={
            "recruitType": self.channel, "pageNum": number, "pageSize": PAGE_SIZE, "positionName": keyword})
        if not data.get("success"):
            self.fail(data)
        payload = data.get("data") or {}
        return payload.get("list") or [], payload.get("total")

    def to_job(self, row):
        places = (row.get("workplace") or "").replace("，", ",").split(",")
        job = ListedJob(source=self.key, external_id=str(row["positionId"]), company_key=self.company_key,
                        title=row.get("positionName", ""), cities=norm_cities(places),
                        url=f"{self.BASE}/{self.channel}/position/{row['positionId']}", channel=self.channel,
                        posted_at=str(row.get("publishTime") or "")[:10],
                        category="·".join(x for x in (row.get("jobProjectName"), row.get("jobType")) if x))
        return self.jd(job, [("工作职责", row.get("duty")), ("任职要求", row.get("qualification"))])



class XiaohongshuSocialCollector(XiaohongshuCollector):
    """The same list API with recruitType "social" (checked 2026-12-02); rows state no years, the JD does."""
    key, label, channel = "xiaohongshu:social", "小红书社招", "social"

class BaiduCollector(ListApiCollector):
    key, company_key, company_name = "baidu", "baidu", "百度"
    BASE = "https://talent.baidu.com"

    def page(self, keyword, number):
        data = self.http.request("POST", f"{self.BASE}/httservice/getPostListNew", data={
            "recruitType": "GRADUATE", "pageSize": PAGE_SIZE, "curPage": number, "keyWord": keyword, "projectType": ""},
            headers={"Referer": f"{self.BASE}/jobs/list"})
        if data.get("status") != "ok":
            self.fail(data)
        payload = data.get("data") or {}
        return payload.get("list") or [], payload.get("total")

    def to_job(self, row):
        places = (row.get("workPlace") or "").replace("，", ",").split(",")
        job = ListedJob(source=self.key, external_id=str(row["postId"]), company_key=self.company_key,
                        title=row.get("name", ""), cities=norm_cities(places),
                        url=f"{self.BASE}/jobs/list?recruitType=GRADUATE",
                        posted_at=str(row.get("publishDate") or "")[:10],
                        category="·".join(x for x in (row.get("projectType"), row.get("postType")) if x))
        return self.jd(job, [("工作职责", row.get("workContent")), ("职责要求", row.get("serviceCondition"))])


class PddCollector(ListApiCollector):
    key, company_key, company_name = "pdd", "pdd", "拼多多"
    BASE = "https://careers.pddglobalhr.com"

    def page(self, keyword, number):
        data = self.http.request("POST", f"{self.BASE}/api/careers/api/recruit/position/list", json={
            "page": number, "pageSize": PAGE_SIZE, "type": "grad", "keyword": keyword})
        if not data.get("success"):
            self.fail(data)
        result = data.get("result") or {}
        return result.get("list") or [], result.get("total")

    def to_job(self, row):
        job = ListedJob(source=self.key, external_id=str(row["id"]), company_key=self.company_key,
                        title=row.get("name", ""), cities=norm_cities([row.get("workLocationName") or ""]),
                        url=f"{self.BASE}/campus/grad", posted_at=millis_to_date(row.get("releaseTime")),
                        category="·".join(x for x in (row.get("recruitTypeName"), row.get("jobName")) if x))
        extra = [f"届别：{row['graduationYear']}届"] if row.get("graduationYear") else []
        return self.jd(job, [("岗位职责", row.get("jobDuty")), ("任职要求", row.get("serviceCondition"))], extra)


class OppoCollector(ListApiCollector):
    key, company_key, company_name = "oppo", "oppo", "OPPO"
    BASE = "https://careers.oppo.com"

    def page(self, keyword, number):
        data = self.http.request("POST", f"{self.BASE}/openapi/position/pageNew", json={
            "pageNum": number, "pageSize": PAGE_SIZE, "recruitType": 1, "keyword": keyword})
        if data.get("code") != 0:
            self.fail(data)
        payload = data.get("data") or {}
        return payload.get("records") or [], payload.get("total")

    MAX_LISTED = 600

    def __init__(self, http):
        super().__init__(http)
        self._all = None

    def search(self, keyword, limit=40):
        # The endpoint ignores the keyword and returns every campus position (about 240), so the full list
        # is read once per collector and titles are matched here.
        if self._all is None:
            self._all = super().search("", limit=self.MAX_LISTED)
        words = [w for w in keyword.lower().split() if w]
        return [j for j in self._all if all(w in j.title.lower() for w in words)][:limit]

    def to_job(self, row):
        job = ListedJob(source=self.key, external_id=str(row["idRecruitPosition"]), company_key=self.company_key,
                        title=row.get("positionName", ""), cities=norm_cities([row.get("workCityName") or ""]),
                        url=f"{self.BASE}/university/oppo/campus/post/{row['idRecruitPosition']}",
                        posted_at=str(row.get("releaseTime") or "")[:10],
                        category="·".join(x for x in (row.get("projectName"), row.get("positionTypeName")) if x))
        return self.jd(job, [("岗位职责", row.get("positionDesc")), ("任职要求", row.get("knowledgeSkill"))])


class AmazonCollector(ListApiCollector):
    """amazon.jobs search.json, limited to China. Student programmes are campus; everything else social."""

    key, company_key, company_name = "amazon", "amazon", "亚马逊"
    BASE = "https://www.amazon.jobs"
    first_page = 0

    def page(self, keyword, number):
        data = self.http.request("GET", f"{self.BASE}/en/search.json", params={
            "country": "CHN", "base_query": keyword, "result_limit": PAGE_SIZE, "offset": number * PAGE_SIZE},
            headers={"Accept-Encoding": "gzip"})   # its zstd responses fail to decode in httpx
        if data.get("error"):
            self.fail(data)
        return data.get("jobs") or [], data.get("hits")

    def to_job(self, row):
        campus = row.get("business_category") == "studentprograms"
        job = ListedJob(source=self.key, external_id=str(row.get("id_icims") or row["id"]), company_key=self.company_key,
                        title=row.get("title", ""), cities=norm_cities([row.get("city") or ""]),
                        url=f"{self.BASE}{row.get('job_path', '')}", posted_at=row.get("posted_date") or "",
                        channel="campus" if campus else "social", category=row.get("job_category") or "")
        return self.jd(job, [("Description", row.get("description")),
                             ("Basic qualifications", row.get("basic_qualifications")),
                             ("Preferred qualifications", row.get("preferred_qualifications"))])


class WorkdayCollector(ListApiCollector):
    """A Workday career site (`/wday/cxs/<tenant>/<site>`); the list has titles only, the detail has the JD."""

    first_page = 0

    def __init__(self, http, host, tenant, site, key, company_key, company_name, query_suffix="China"):
        super().__init__(http)
        self.base = f"https://{host}"
        self.api = f"{self.base}/wday/cxs/{tenant}/{site}"
        self.site = site
        self.key, self.company_key, self.company_name = key, company_key, company_name
        self.query_suffix = query_suffix

    def page(self, keyword, number):
        text = " ".join(x for x in (keyword, self.query_suffix) if x)
        data = self.http.request("POST", f"{self.api}/jobs", json={
            "appliedFacets": {}, "limit": PAGE_SIZE, "offset": number * PAGE_SIZE, "searchText": text})
        return data.get("jobPostings") or [], data.get("total")

    def to_job(self, row):
        path = row["externalPath"]
        title = row.get("title", "")
        graduate = any(w in title.lower() for w in ("graduate", "intern", "campus"))
        return ListedJob(source=self.key, external_id=(row.get("bulletFields") or [path])[0], company_key=self.company_key,
                         title=title, cities=[], url=f"{self.base}/{self.site}{path}",
                         channel="campus" if graduate else "social", category=row.get("locationsText") or "",
                         posted_at="")

    def detail(self, job):
        path = job.url.split(f"/{self.site}", 1)[1]
        info = (self.http.request("GET", f"{self.api}{path}") or {}).get("jobPostingInfo") or {}
        if not info.get("jobDescription"):
            raise SiteError(f"{self.company_name}岗位 {job.external_id} 详情没有职位描述")
        places = [info.get("location") or ""] + list(info.get("additionalLocations") or [])
        job.cities = norm_cities(p.split(",")[-1].strip() for p in places if p)
        job.posted_at = info.get("startDate") or job.posted_at
        return self.jd(job, [("Job description", info["jobDescription"])])
