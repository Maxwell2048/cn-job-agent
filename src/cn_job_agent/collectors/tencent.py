"""Tencent campus recruiting (join.qq.com) and social hiring (careers.tencent.com).

The site's job list calls POST /api/v1/position/searchPosition and the
detail page calls GET /api/v1/jobDetails/getJobDetailsByPostId. Project
mapping 1 is 应届毕业生 (graduate hiring). join.qq.com has no robots.txt.
"""
import re
import time

from .base import ListedJob, SiteError, compose_jd, norm_cities

BASE = "https://join.qq.com"
GRADUATE_PROJECT = 1
PAGE_SIZE = 20


class TencentCollector:
    key = "tencent"
    company_key = "tencent"
    company_name = "腾讯"

    def __init__(self, http):
        self.http = http

    def _stamp(self):
        return int(time.time() * 1000)

    def search(self, keyword, limit=40):
        jobs, page = [], 1
        while len(jobs) < limit:
            body = {"projectIdList": [], "projectMappingIdList": [GRADUATE_PROJECT], "keyword": keyword,
                    "bgList": [], "workCountryType": 0, "workCityList": [], "recruitCityList": [],
                    "positionFidList": [], "pageIndex": page, "pageSize": PAGE_SIZE}
            data = self.http.request("POST", f"{BASE}/api/v1/position/searchPosition?timestamp={self._stamp()}",
                                     json=body)
            if data.get("status") != 0:
                raise SiteError(f"腾讯搜索返回 status={data.get('status')}：{data.get('message')}")
            rows = (data.get("data") or {}).get("positionList") or []
            for row in rows:
                jobs.append(ListedJob(
                    source=self.key, external_id=str(row["postId"]), company_key=self.company_key,
                    title=row.get("positionTitle", ""),
                    cities=[c.replace("总部", "") for c in (row.get("workCities") or "").split()],
                    url=f"{BASE}/post_detail.html?postid={row['postId']}",
                    category=row.get("projectName") or row.get("recruitLabelName") or ""))
            if len(rows) < PAGE_SIZE:
                break
            page += 1
        return jobs[:limit]

    def detail(self, job):
        data = self.http.request("GET", f"{BASE}/api/v1/jobDetails/getJobDetailsByPostId",
                                 params={"timestamp": self._stamp(), "postId": job.external_id})
        if data.get("status") != 0 or not data.get("data"):
            raise SiteError(f"腾讯岗位 {job.external_id} 详情读取失败：{data.get('message')}")
        d = data["data"]
        cities = [c.replace("总部", "") for c in d.get("workCityList") or []] or job.cities
        job.title = " ".join((d.get("title") or job.title).split())
        job.cities = cities
        job.category = d.get("projectName") or job.category
        # Only facts the posting itself states. The recruiting project is kept on the posting
        # (channel, category) rather than written into the JD, where the extraction model
        # would read it as a candidate requirement.
        job.jd_text = compose_jd(job.title, self.company_name, [
            f"公司：{self.company_name}",
            f"工作地点：{'、'.join(cities)}" if cities else "",
        ], [("岗位描述", d.get("desc")), ("岗位要求", d.get("request")),
            ("加分项", d.get("graduateBonus"))])
        return job


CAREERS = "https://careers.tencent.com"


def tencent_date(text):
    """"2026年12月02日" -> "2026-12-02"; anything else is kept as given."""
    m = re.fullmatch(r"\s*(\d{4})年(\d{1,2})月(\d{1,2})日\s*", text or "")
    return f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}" if m else (text or "")


class TencentSocialCollector:
    """Tencent social hiring (careers.tencent.com), checked on 2026-12-02.

    The site's search calls GET /tencentcareer/api/post/Query and the job
    page calls GET /tencentcareer/api/post/ByPostId, both without login.
    List rows carry the duties and the stated experience
    (RequireWorkYearsName, often empty); the requirements are only on the
    detail. Postings marked IsValid=false are skipped.
    """

    key = "tencent:social"
    company_key = "tencent"
    company_name = "腾讯"
    label = "腾讯社招"
    channel = "social"

    def __init__(self, http):
        self.http = http

    def _stamp(self):
        return int(time.time() * 1000)

    def search(self, keyword, limit=40):
        jobs, page, read = [], 1, 0
        while len(jobs) < limit:
            data = self.http.request("GET", f"{CAREERS}/tencentcareer/api/post/Query", params={
                "timestamp": self._stamp(), "keyword": keyword, "pageIndex": page, "pageSize": PAGE_SIZE,
                "language": "zh-cn", "area": "cn"})
            if data.get("Code") != 200:
                raise SiteError(f"腾讯社招搜索返回 Code={data.get('Code')}：{str(data)[:200]}")
            payload = data.get("Data") or {}
            rows = payload.get("Posts") or []
            read += len(rows)
            jobs += [self.to_job(row) for row in rows if row.get("IsValid", True) and row.get("PostId")]
            if len(rows) < PAGE_SIZE or read >= int(payload.get("Count") or 0):
                break
            page += 1
        return jobs[:limit]

    def to_job(self, row):
        post_id = str(row["PostId"])
        return ListedJob(
            source=self.key, external_id=post_id, company_key=self.company_key,
            title=row.get("RecruitPostName", ""), cities=norm_cities([row.get("LocationName") or ""]),
            url=f"{CAREERS}/jobdesc.html?postId={post_id}", posted_at=tencent_date(row.get("LastUpdateTime")),
            category="·".join(x for x in (row.get("BGName"), row.get("CategoryName")) if x),
            channel="social", experience=row.get("RequireWorkYearsName") or "")

    def detail(self, job):
        data = self.http.request("GET", f"{CAREERS}/tencentcareer/api/post/ByPostId",
                                 params={"timestamp": self._stamp(), "postId": job.external_id, "language": "zh-cn"})
        d = data.get("Data") if data.get("Code") == 200 else None
        if not d:
            raise SiteError(f"腾讯社招岗位 {job.external_id} 详情读取失败：{str(data)[:200]}")
        job.title = " ".join((d.get("RecruitPostName") or job.title).split())
        job.cities = norm_cities([d.get("LocationName") or ""]) or job.cities
        job.experience = d.get("RequireWorkYearsName") or job.experience
        job.jd_text = compose_jd(job.title, self.company_name, [
            f"公司：{self.company_name}",
            f"工作地点：{'、'.join(job.cities)}" if job.cities else "",
            f"经验要求：{job.experience}" if job.experience else "",
        ], [("岗位职责", d.get("Responsibility")), ("岗位要求", d.get("Requirement")),
            ("加分项", d.get("ImportantItem"))])
        return job
