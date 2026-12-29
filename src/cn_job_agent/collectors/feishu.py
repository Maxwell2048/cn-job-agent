"""Company job sites on the Feishu recruiting platform (飞书招聘, one collector per tenant host).

The site first issues a CSRF token (POST /api/v1/csrf/token) and then calls
POST /api/v1/search/job/posts with it in the x-csrf-token header; the
website-path header selects the portal (campus or social). The page also
sends a `_signature` query parameter, but the API answers without it, so it
is not computed or sent. List rows carry the description and requirement,
so no detail request is needed. Checked on 2026-11-28 for ByteDance, Xiaomi,
NIO, XPeng and Bambu Lab.

Social portals have their own website-path per tenant: ByteDance's is
`society` (checked 2026-12-02; `social` answers "site not exist"), and its
job pages live under /experienced/, so `page_path` is separate from `portal`.
"""
import threading

from .base import ListedJob, SiteError, compose_jd, millis_to_date, norm_cities, strip_html

PAGE_SIZE = 20


class FeishuCollector:
    def __init__(self, http, base_url, key, company_key, company_name, portal="campus", page_path=None):
        self.http = http
        self.base = base_url.rstrip("/")
        self.key = key
        self.company_key = company_key
        self.company_name = company_name
        self.portal = portal
        self.page_path = page_path or portal
        self.channel = "campus" if portal == "campus" else "social"
        self.label = company_name if self.channel == "campus" else f"{company_name}社招"
        self._token = None
        self._token_lock = threading.Lock()

    def _headers(self):
        return {"website-path": self.portal, "portal-channel": "saas-career", "portal-platform": "pc",
                "accept-language": "zh-CN", "Content-Type": "application/json"}

    def _csrf(self):
        # The token belongs to the session cookie that came with it. The agent searches several keywords at once:
        # without the lock each thread fetched its own token, and all but the last were refused (HTTP 405).
        with self._token_lock:
            if self._token is None:
                data = self.http.request("POST", f"{self.base}/api/v1/csrf/token", json={"portal_entrance": 1},
                                         headers=self._headers())
                self._token = ((data or {}).get("data") or {}).get("token")
                if not self._token:
                    raise SiteError(f"{self.company_name}没有返回 CSRF 令牌：{data}")
            return self._token

    def search(self, keyword, limit=40):
        jobs, offset = [], 0
        while len(jobs) < limit:
            body = {"keyword": keyword, "limit": PAGE_SIZE, "offset": offset, "portal_type": 6, "portal_entrance": 1,
                    "job_category_id_list": [], "location_code_list": [], "subject_id_list": [],
                    "recruitment_id_list": [], "tag_id_list": []}
            data = self.http.request("POST", f"{self.base}/api/v1/search/job/posts", json=body,
                                     headers={**self._headers(), "x-csrf-token": self._csrf()})
            if data.get("code") != 0:
                raise SiteError(f"{self.company_name}搜索返回 code={data.get('code')}：{data.get('message')}")
            payload = data.get("data") or {}
            rows = payload.get("job_post_list") or []
            for row in rows:
                jobs.append(self.to_job(row))
            offset += len(rows)
            if len(rows) < PAGE_SIZE or offset >= (payload.get("count") or 0):
                break
        return jobs[:limit]

    def to_job(self, row):
        cities = norm_cities(c.get("name", "") for c in row.get("city_list") or [])
        recruit = (row.get("recruit_type") or {})
        kind = recruit.get("name") or ""
        parent = (recruit.get("parent") or {}).get("name") or ""
        job = ListedJob(source=self.key, external_id=str(row["id"]), company_key=self.company_key,
                        title=row.get("title", ""), cities=cities,
                        channel=self.channel,
                        url=f"{self.base}/{self.page_path}/position/{row['id']}/detail",
                        posted_at=millis_to_date(row.get("publish_time")),
                        category="·".join(x for x in (parent, kind) if x))
        job.jd_text = compose_jd(job.title, self.company_name, [
            f"公司：{self.company_name}",
            f"工作地点：{'、'.join(cities)}" if cities else "",
        ], [("职位描述", strip_html(row.get("description"))), ("职位要求", strip_html(row.get("requirement")))])
        return job

    def detail(self, job):
        if not job.jd_text:
            raise SiteError(f"{self.company_name}岗位 {job.external_id} 没有职位描述")
        return job
