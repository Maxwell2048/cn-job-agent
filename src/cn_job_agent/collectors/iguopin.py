"""国聘 (iguopin.com): campus postings from state-owned and other employers, many without a careers site of their own.

Checked on 2026-11-30 (docs/source_survey_2026-11-28.md). The site's search
page calls `POST https://gp-api.iguopin.com/api/jobs/v1/recom-job` with no
login, token or signature; robots.txt disallows nothing. Each list row
already carries the full JD (`contents`), district-level cities, the employer
and the application deadline, so `detail` makes no request.

One search covers all target cities at once: `district` takes several
"000000.<province>.<city>" codes, looked up by name in the site's own
district tree. Without target cities the search is nationwide. Postings whose
application deadline has passed are skipped.

The social-hiring search is the same request with the 社招 nature code; it is
registered as its own source (`iguopin:social`, checked 2026-12-02 in
docs/social_sources_2026-12-02.md).
"""
import datetime

from .base import CHINA_TZ, ListedJob, SiteError, compose_jd, norm_city, strip_html

API = "https://gp-api.iguopin.com/api"
SITE = "https://www.iguopin.com"
HEADERS = {"Device": "pc", "Subsite": "iguopin"}
PAGE_SIZE = 20                       # the API never returns more per page
NATURE = {"campus": "115xW5oQ", "social": "113Fc6wc"}
CHANNEL = {"校招": "campus", "社招": "social"}


def area_city(area):
    """"武汉-洪山区" / "中国-北京-北京市-东城区" / "雄安新区" -> "武汉" / "北京" / "雄安新区"."""
    parts = [p for p in (area or "").split("-") if p]
    if parts and parts[0] == "中国":
        parts = parts[1:]
    if len(parts) >= 3:                      # province, city, district
        return norm_city(parts[1])
    return norm_city(parts[0]) if parts else ""


def wage(row):
    low, high = row.get("min_wage") or 0, row.get("max_wage") or 0
    if row.get("is_negotiable") or not (low or high):
        return "面议"
    unit = row.get("wage_unit_cn") or "元/月"
    text = f"{low}-{high}{unit}" if low and high and low != high else f"{low or high}{unit}"
    months = row.get("months")
    return f"{text}，{months}薪" if months and months > 12 else text


class IguopinCollector:
    key, company_key, company_name = "iguopin", "", "国聘"
    aggregator = True                # lists many employers; each posting names its own

    def __init__(self, http, cities=(), channels=("campus",), today=None, key="iguopin"):
        self.http = http
        self.key = key
        self.cities = [c for c in cities or [] if c]
        self.channels = channels
        self.channel = "social" if tuple(channels) == ("social",) else "campus"
        self.label = "国聘社招" if self.channel == "social" else "国聘"
        self.today = today           # tests pin the date; otherwise China's current date
        self._codes = None

    # ------------------------------------------------------------ districts
    def district_codes(self):
        if self._codes is None:
            if not self.cities:
                self._codes = []
                return self._codes
            data = self.http.request("GET", f"{API}/base/districts/v1/tree", headers=HEADERS)
            if data.get("code") != 200:
                raise SiteError(f"国聘城市列表返回异常：{str(data)[:200]}")
            found = {}
            for country in data.get("data") or []:
                for province in country.get("children") or []:
                    # Municipalities: the province itself is the city (北京 110000 -> 北京市 110100).
                    for city in province.get("children") or []:
                        name = norm_city(city.get("label") or city.get("name"))
                        found.setdefault(name, f"{country['value']}.{province['value']}.{city['value']}")
            missing = [c for c in self.cities if c not in found]
            if missing:
                raise SiteError(f"国聘城市列表里没有：{'、'.join(missing)}")
            self._codes = [found[c] for c in self.cities]
        return self._codes

    # ------------------------------------------------------------ search
    def page(self, keyword, number):
        search = {"page": number, "page_size": PAGE_SIZE, "keyword": keyword,
                  "nature": [NATURE[c] for c in self.channels]}
        codes = self.district_codes()
        if codes:
            search["district"] = codes
        data = self.http.request("POST", f"{API}/jobs/v1/recom-job", headers=HEADERS, json={
            "search": search, "recom": {"update_time": True, "company_nature": True, "hot_job": True}})
        if data.get("code") != 200:
            raise SiteError(f"国聘搜索返回异常：{str(data)[:200]}")
        payload = data.get("data") or {}
        return payload.get("list") or [], payload.get("total")

    def search(self, keyword, limit=40):
        jobs, seen, number, read = [], set(), 1, 0
        while len(jobs) < limit:
            rows, total = self.page(keyword, number)
            read += len(rows)
            for row in rows:
                job_id = str(row.get("job_id") or "")
                if not job_id or job_id in seen or row.get("status", 1) != 1 or self.expired(row):
                    continue
                seen.add(job_id)
                jobs.append(self.to_job(row))
            if len(rows) < PAGE_SIZE or (total is not None and read >= int(total)):
                break
            number += 1
        return jobs[:limit]

    def expired(self, row):
        end = str(row.get("end_time") or "")[:10]
        today = self.today or datetime.datetime.now(CHINA_TZ).date().isoformat()
        return bool(end) and end < today

    def to_job(self, row):
        info = row.get("company_info") or {}
        company = (info.get("show_name") or row.get("company_name") or "").strip()
        cities = []
        for area in row.get("district_list") or []:
            city = area_city(area.get("area_cn"))
            if city and city not in cities:
                cities.append(city)
        nature = row.get("nature_cn") or ""
        job = ListedJob(source=self.key, external_id=str(row["job_id"]), company_key="",
                        title=row.get("job_name", ""), cities=cities,
                        url=f"{SITE}/job/detail?id={row['job_id']}",
                        posted_at=str(row.get("refresh_time") or row.get("update_time") or "")[:10],
                        category=nature or row.get("recruitment_type_cn", ""),
                        channel=CHANNEL.get(nature, "campus"), company_name=company,
                        experience=row.get("experience_cn") or "")
        department = (row.get("department_cn") or "").strip()
        majors = "、".join(dict.fromkeys(m for m in row.get("major_cn") or [] if m))   # the site repeats some
        lines = [
            f"单位：{company}" + (f"（{info['nature_cn']}）" if info.get("nature_cn") else ""),
            f"用人部门：{department}" if department and department != company else "",
            f"工作地点：{'、'.join(a.get('area_cn', '') for a in row.get('district_list') or [])}",
            f"职位性质：{nature}" if nature else "",
            f"学历要求：{row['education_cn']}" if row.get("education_cn") else "",
            f"经验要求：{row['experience_cn']}" if row.get("experience_cn") else "",
            f"专业要求：{majors}" if majors else "",
            f"薪资：{wage(row)}",
            f"招聘人数：{row['amount']}" if row.get("amount") else "",
            f"报名截止：{row['end_time']}" if row.get("end_time") else "",
            f"来源：国聘 {job.posted_at}",
        ]
        job.jd_text = compose_jd(job.title, company, lines, [("职位介绍", strip_html(row.get("contents") or ""))])
        if not (row.get("contents") or "").strip():
            job.jd_text = ""
        return job

    def detail(self, job):
        if not job.jd_text:
            raise SiteError(f"国聘岗位 {job.external_id} 没有职位介绍")
        return job
