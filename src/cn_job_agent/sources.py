"""Recruiting sources beyond the built-in collectors: find a company's campus site, check it, remember it.

The campus-source discovery skill (skills/campus_sources) asks this module three things:

    probe(http, company, slugs, urls)   where does this company post campus jobs? Every answer is checked
                                        against the platform's live, anonymous API before it counts.
    iguopin_employers(http, keyword)    which employers post matching campus jobs on 国聘
    register(session, found, ...)       keep a checked site, so later collections search it too

How a site is found (the same rules as docs/source_survey_2026-11-28.md: no login, no captcha, no
signature or encrypted payload):

  * zhiye (北森) tenants live at <slug>.zhiye.com; the list API answers Code 200 for a real tenant.
  * Feishu (飞书招聘) tenants live at <slug>.jobs.feishu.cn; only the "campus" portal path is tried.
  * A company's own careers page (and up to three "加入我们 / 招聘" links on it) is read for links to
    these platforms. Links to Moka, hotjob and the like are kept as manual sources: their APIs are
    encrypted or need a session, so the app does not read them.

A probe only reports what the site says about itself (its <title>, its open postings, a few titles), so
the caller can confirm that the tenant belongs to the company it asked about. Slugs are guesses; a guess
that does not answer is simply not found.
"""
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit

from sqlalchemy import select

from .collectors.base import SiteError
from .db.models import Company, JobSource

ZHIYE_HEADERS = {"langType": "zh_CN", "X-Requested-With": "xmlhttprequest"}
ZHIYE_CATEGORY = {"campus": "2", "social": "1"}
FEISHU_HEADERS = {"website-path": "campus", "portal-channel": "saas-career", "portal-platform": "pc",
                  "accept-language": "zh-CN", "Content-Type": "application/json"}
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")

# Recruiting platforms recognised in a careers page's links: name, pattern, whether this app reads it.
PLATFORM_LINKS = [
    ("zhiye", re.compile(r"https?://([a-z0-9-]+)\.zhiye\.com", re.I), True),
    ("feishu", re.compile(r"https?://([a-z0-9-]+)\.jobs\.feishu\.cn", re.I), True),
    ("moka", re.compile(r"https?://app\.mokahr\.com/(?:campus|social)[-_]recruitment/([a-z0-9_-]+)", re.I), False),
    ("hotjob", re.compile(r"https?://([a-z0-9-]+)\.hotjob\.cn", re.I), False),
    ("workday", re.compile(r"https?://([a-z0-9-]+)\.wd\d+\.myworkdayjobs\.com", re.I), False),
    ("iguopin", re.compile(r"https?://(?:www\.)?iguopin\.com/company[^\s\"'<>]*", re.I), False),
]
CAREER_LINK = re.compile(r"""href=["']([^"'#]+)["'][^>]*>\s*(?:<[^>]+>\s*)*([^<]{0,20})""", re.I)
CAREER_WORDS = re.compile(r"加入我们|人才招聘|招贤纳士|校园招聘|招聘|join\s*us|joinus|careers?|recruit|zhaopin|/hr\b", re.I)


@dataclass
class Found:
    """One place a company posts jobs. `automatable` sites answered the live API; others are links only."""
    platform: str
    base_url: str
    tenant: str = ""
    automatable: bool = True
    counts: dict = field(default_factory=dict)     # open postings per channel at probe time
    site_title: str = ""
    samples: list = field(default_factory=list)    # a few posting titles, so the caller can tell whose site it is
    how: str = ""                                  # "slug" | "page"

    @property
    def key(self):
        return f"{self.platform}:{self.tenant}" if self.tenant else f"{self.platform}:{urlsplit(self.base_url).netloc}"

    @property
    def channels(self):
        return [c for c in ("campus", "social") if self.counts.get(c)]

    def brief(self):
        return {**asdict(self), "key": self.key, "channels": self.channels}


def _title(http, url):
    try:
        match = re.search(r"<title[^>]*>(.*?)</title>", http.text(url), re.S | re.I)
    except SiteError:
        return ""
    return " ".join(match.group(1).split())[:120] if match else ""


# ---------------------------------------------------------------- platforms
def probe_zhiye(http, slug):
    """A zhiye tenant's open campus and social postings, or None when <slug>.zhiye.com is not a tenant."""
    if not SLUG.match(slug or ""):
        return None
    base = f"https://{slug}.zhiye.com"
    counts, samples = {}, []
    for channel, code in ZHIYE_CATEGORY.items():
        body = {"PageIndex": 0, "PageSize": 3, "Category": [code], "KeyWords": "", "SpecialType": 0, "PortalId": "",
                "DisplayFields": ["Category"]}
        try:
            data = http.request("POST", f"{base}/api/Jobad/GetJobAdPageList", json=body, headers=ZHIYE_HEADERS)
        except SiteError:
            return None                      # not a tenant: the host answers with an HTML error page
        if not isinstance(data, dict) or data.get("Code") != 200:
            return None
        counts[channel] = int(data.get("Count") or 0)
        samples += [row.get("JobAdName", "") for row in data.get("Data") or []][:3 - len(samples)]
    return Found("zhiye", base, slug, True, counts, _title(http, base), samples, "slug")


def probe_feishu(http, slug):
    """A Feishu recruiting tenant's campus portal, or None."""
    if not SLUG.match(slug or ""):
        return None
    base = f"https://{slug}.jobs.feishu.cn"
    try:
        token = ((http.request("POST", f"{base}/api/v1/csrf/token", json={"portal_entrance": 1},
                               headers=FEISHU_HEADERS) or {}).get("data") or {}).get("token")
        if not token:
            return None
        data = http.request("POST", f"{base}/api/v1/search/job/posts", headers={**FEISHU_HEADERS, "x-csrf-token": token},
                            json={"keyword": "", "limit": 3, "offset": 0, "portal_type": 6, "portal_entrance": 1,
                                  "job_category_id_list": [], "location_code_list": [], "subject_id_list": [],
                                  "recruitment_id_list": [], "tag_id_list": []})
    except SiteError:
        return None
    if not isinstance(data, dict) or data.get("code") != 0:
        return None                          # the tenant exists but has no portal at the "campus" path
    payload = data.get("data") or {}
    samples = [row.get("title", "") for row in payload.get("job_post_list") or []]
    return Found("feishu", base, slug, True, {"campus": int(payload.get("count") or 0)}, _title(http, base),
                 samples, "slug")


PROBES = {"zhiye": probe_zhiye, "feishu": probe_feishu}


def platform_links(html, base_url=""):
    """Recruiting-platform links in a page: [(platform, url, tenant, automatable)], each once."""
    out, seen = [], set()
    for name, pattern, automatable in PLATFORM_LINKS:
        # A company may link its campus and social portals; the campus one is kept.
        matches = sorted(pattern.finditer(html or ""), key=lambda m: "campus" not in m.group(0).lower())
        for match in matches:
            tenant = (match.group(1) if pattern.groups else "").lower()
            if (name, tenant or match.group(0)) in seen:
                continue
            seen.add((name, tenant or match.group(0)))
            out.append((name, match.group(0), tenant, automatable))
    return out


def career_links(html, base_url, limit=3):
    """Up to `limit` links on the same site whose text or address looks like its careers page."""
    host = urlsplit(base_url).netloc
    out = []
    for href, text in CAREER_LINK.findall(html or ""):
        url = urljoin(base_url, href.strip())
        if urlsplit(url).scheme not in ("http", "https") or url in out:
            continue
        same_site = urlsplit(url).netloc.split(".")[-2:] == host.split(".")[-2:]
        if same_site and (CAREER_WORDS.search(text or "") or CAREER_WORDS.search(urlsplit(url).path)):
            out.append(url)
        if len(out) >= limit:
            break
    return out


def inspect_page(http, url):
    """A careers or home page, and up to three careers links on it, read for recruiting-platform links.
    Readable platforms are probed live; the rest come back as links only."""
    if urlsplit(url or "").scheme not in ("http", "https"):
        return []
    try:
        html = http.text(url)
    except SiteError:
        return []
    links = platform_links(html, url)
    if not any(automatable for *_, automatable in links):
        for page in career_links(html, url):
            try:
                links += platform_links(http.text(page), page)
            except SiteError:
                continue
    found, seen = [], set()
    for platform, link, tenant, automatable in links:
        if (platform, tenant) in seen:
            continue
        seen.add((platform, tenant))
        if automatable and platform in PROBES:
            result = PROBES[platform](http, tenant)
            if result:
                result.how = "page"
                found.append(result)
            continue
        found.append(Found(platform, link, tenant, False, how="page"))
    return found


def probe(http, company, slugs=(), urls=()):
    """Every place `company` posts jobs that the given slug guesses and pages lead to."""
    found, keys = [], set()

    def add(item):
        if item and item.key not in keys:
            keys.add(item.key)
            found.append(item)

    for slug in dict.fromkeys(s.strip().lower() for s in slugs or () if s and s.strip()):
        for platform_probe in PROBES.values():
            add(platform_probe(http, slug))
    for url in dict.fromkeys(u.strip() for u in urls or () if u and u.strip()):
        for item in inspect_page(http, url):
            add(item)
    return found


def iguopin_employers(http, keyword, limit=60):
    """Employers posting campus jobs that match `keyword` on 国聘, most postings first: [(name, count, titles)].
    Their postings are searchable through the 国聘 collector already; the names point the discovery skill at
    companies worth probing for a site of their own."""
    from .collectors.iguopin import API, HEADERS, NATURE
    counts, titles = {}, {}
    for page in (1, 2, 3):
        try:
            data = http.request("POST", f"{API}/jobs/v1/recom-job", headers=HEADERS, json={
                "search": {"page": page, "page_size": 20, "keyword": keyword, "nature": [NATURE["campus"]]},
                "recom": {}})
        except SiteError:
            break
        rows = ((data or {}).get("data") or {}).get("list") or []
        for row in rows:
            name = ((row.get("company_info") or {}).get("show_name") or row.get("company_name") or "").strip()
            if name:
                counts[name] = counts.get(name, 0) + 1
                titles.setdefault(name, []).append(row.get("job_name", ""))
        if len(rows) < 20 or sum(counts.values()) >= limit:
            break
    ranked = sorted(counts.items(), key=lambda kv: -kv[1])
    return [(name, n, titles[name][:3]) for name, n in ranked]


# ---------------------------------------------------------------- store
def company_key_for(found, company_name):
    return f"{found.platform}-{found.tenant}" if found.tenant else re.sub(r"\W+", "-", company_name).strip("-")[:60]


def register(session, found, company_name, field_name="", found_by="", sector="other"):
    """Keep a probed site. Its company is added to `companies` when the app does not know it yet, so postings
    from it link to a company. Returns the JobSource row (updated in place when it was already kept)."""
    now = datetime.now(timezone.utc)
    row = session.scalar(select(JobSource).where(JobSource.key == found.key))
    company = session.scalar(select(Company).where(Company.name == company_name))
    if company is None:
        key = company_key_for(found, company_name)
        company = session.scalar(select(Company).where(Company.key == key))
        if company is None:
            company = Company(key=key, name=company_name, sector=sector, portal=found.base_url,
                              note="由「校招来源发现」技能找到并核对过招聘接口")
            session.add(company)
            session.flush()
    if row is None:
        row = JobSource(key=found.key, platform=found.platform, base_url=found.base_url, tenant=found.tenant,
                        company_key=company.key, company_name=company_name, fields=[], found_by=found_by,
                        created_at=now)
        session.add(row)
    row.status = "active" if found.automatable else "manual"
    row.channels = found.channels if found.automatable else []
    row.counts, row.site_title, row.verified_at = found.counts, found.site_title, now
    if field_name and field_name not in (row.fields or []):
        row.fields = [*(row.fields or []), field_name]
    session.flush()
    return row


def active_sources(session):
    return session.scalars(select(JobSource).where(JobSource.status == "active").order_by(JobSource.id)).all()


def collector_for(http, row, channels=None):
    """The collector that searches a kept site, or None for a platform this app does not search.
    `channels` narrows the search (the discovery skill looks for campus postings only)."""
    from .collectors import FeishuCollector, ZhiyeCollector
    channels = tuple(channels or ()) or tuple(c for c in row.channels or () if c in ("campus", "social")) or ("campus",)
    if row.platform == "zhiye":
        return ZhiyeCollector(http, row.tenant, row.company_key, row.company_name, channels)
    if row.platform == "feishu":
        return FeishuCollector(http, row.base_url, row.key, row.company_key, row.company_name)
    return None


def source_brief(row):
    return {"key": row.key, "platform": row.platform, "base_url": row.base_url, "company_key": row.company_key,
            "company_name": row.company_name, "channels": row.channels, "status": row.status, "fields": row.fields,
            "counts": row.counts, "site_title": row.site_title, "found_by": row.found_by,
            "verified_at": row.verified_at.isoformat() if row.verified_at else None}
