"""Shared pieces of the job-site collectors.

Collectors read the public JSON endpoints that the companies' own campus
sites call from the browser: no login, no captcha, nothing behind an account.
Requests are throttled per host and identify as a generic client.
"""
import datetime
import html
import re
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

USER_AGENT = "Mozilla/5.0 (compatible; job-search-client/0.1)"
MIN_INTERVAL = 1.0      # seconds between requests to the same host
CHINA_TZ = datetime.timezone(datetime.timedelta(hours=8))


@dataclass
class ListedJob:
    source: str                 # collector key, e.g. "tencent" or "zhiye:iflytek"
    external_id: str            # the site's own id
    company_key: str            # key in the companies table
    title: str
    cities: list[str] = field(default_factory=list)
    url: str = ""
    posted_at: str = ""
    category: str = ""          # the site's recruiting project, e.g. 应届毕业生 / 校园招聘
    jd_text: str = ""           # empty until the detail has been fetched
    channel: str = "campus"     # campus | social
    company_name: str = ""      # the employer, when the site lists several (university career sites)
    experience: str = ""        # the site's own experience field, e.g. "1-3年" or "三年以上工作经验", when the list has one

    def __post_init__(self):
        self.title = " ".join((self.title or "").split())    # some sites put line breaks in titles

    def brief(self):
        """What the planner agent sees: enough to judge relevance, no full JD."""
        brief = {"source": self.source, "id": self.external_id, "title": self.title, "cities": self.cities,
                 "channel": self.channel, "category": self.category, "posted_at": self.posted_at}
        if self.experience:
            brief["experience"] = self.experience
        return brief


class SiteError(RuntimeError):
    pass


class Http:
    """httpx client with per-host throttling. `transport` lets tests replace the network."""

    def __init__(self, transport=None, min_interval=MIN_INTERVAL, timeout=20.0, retry_wait=3.0):
        self.retry_wait = retry_wait
        self.client = httpx.Client(headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                                   timeout=timeout, transport=transport, follow_redirects=True)
        self.min_interval = min_interval
        self._last = {}
        self._lock = threading.Lock()

    def _wait(self, url):
        host = urlsplit(url).netloc
        with self._lock:
            delay = self._last.get(host, 0) + self.min_interval - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self._last[host] = time.monotonic()

    def request(self, method, url, **kwargs):
        """JSON from one request. A connection failure or 5xx is retried once after `retry_wait` seconds;
        4xx answers (refusals) are never retried."""
        for attempt in (1, 2):
            self._wait(url)
            try:
                response = self.client.request(method, url, **kwargs)
                response.raise_for_status()
                return response.json()
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                transient = isinstance(exc, httpx.TransportError) or exc.response.status_code >= 500
                if attempt == 1 and transient:
                    time.sleep(self.retry_wait)
                    continue
                raise SiteError(f"{method} {url} 失败：{exc.__class__.__name__}: {exc}") from exc
            except (httpx.HTTPError, ValueError) as exc:
                raise SiteError(f"{method} {url} 失败：{exc.__class__.__name__}: {exc}") from exc

    def visit(self, url, **kwargs):
        """GET a page for the cookies it sets (CSRF tokens, sessions); the body is not used."""
        self._wait(url)
        try:
            self.client.get(url, headers={"Accept": "text/html"}, **kwargs).raise_for_status()
        except httpx.HTTPError as exc:
            raise SiteError(f"GET {url} 失败：{exc.__class__.__name__}: {exc}") from exc

    def text(self, url, **kwargs):
        """An HTML page as text, with the same throttle; for server-rendered sites."""
        self._wait(url)
        try:
            response = self.client.get(url, headers={"Accept": "text/html"}, **kwargs)
            response.raise_for_status()
            return response.text
        except httpx.HTTPError as exc:
            raise SiteError(f"GET {url} 失败：{exc.__class__.__name__}: {exc}") from exc

    def cookie(self, name):
        return self.client.cookies.get(name)

    def close(self):
        self.client.close()


def clean(text):
    return (text or "").replace("\r\n", "\n").strip()


def compose_jd(title, company, lines, sections):
    """A plain-text JD: title, metadata lines, then titled sections. Empty parts are skipped."""
    parts = [title, ""]
    parts += [line for line in lines if line]
    for heading, body in sections:
        body = clean(body)
        if body:
            parts += ["", f"{heading}：", body]
    return "\n".join(parts).strip() + "\n"


LATIN_CITY = {"beijing": "北京", "shanghai": "上海", "shenzhen": "深圳", "hangzhou": "杭州", "suzhou": "苏州",
              "wuhan": "武汉", "guangzhou": "广州", "chengdu": "成都", "nanjing": "南京", "xi'an": "西安", "xian": "西安",
              "dalian": "大连", "hefei": "合肥", "changsha": "长沙", "tianjin": "天津", "chongqing": "重庆",
              "hong kong": "香港", "taipei": "台北"}


def norm_city(name):
    """"湖北省·武汉市" / "北京市" / "Beijing" -> "武汉" / "北京" / "北京"."""
    name = (name or "").split("·")[-1].strip()
    if name.lower() in LATIN_CITY:
        return LATIN_CITY[name.lower()]
    return name[:-1] if name.endswith("市") and len(name) > 2 else name


def norm_cities(names):
    """Normalised, de-duplicated cities; an entry may itself list several ("深圳市,上海", "北京、杭州")."""
    out = []
    for name in names:
        for part in re.split(r"[,，、/;；]", name or ""):
            city = norm_city(part)
            if city and city not in out:
                out.append(city)
    return out


def millis_to_date(value):
    """Epoch milliseconds (int or str) -> "YYYY-MM-DD"; anything else -> "" or its first 10 characters."""
    try:
        return datetime.datetime.fromtimestamp(int(value) / 1000, CHINA_TZ).date().isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return str(value or "")[:10]


def strip_html(text):
    """HTML fragments in some APIs' JD fields -> plain text with line breaks kept."""
    if not text or ("<" not in text and "&" not in text):
        return text or ""
    text = re.sub(r"(?s)<!--.*?-->", "", text)
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    text = text.replace("<!--", "").replace("-->", "")      # halves of comments cut by the page boundary
    text = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</div>|</h\d>", "\n", text)
    text = re.sub(r"(?i)<li[^>]*>", "\n- ", text)
    text = re.sub(r"(?s)<[^>]+>", "", text)
    text = html.unescape(text).replace("\xa0", " ")
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())
