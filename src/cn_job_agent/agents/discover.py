"""The campus-source discovery skill (skills/campus_sources): for a request such as "食品科学校招", find
which companies hire that field, where they post campus jobs, check and keep those sites, then search them.

agent mode   the model follows the skill's SKILL.md with the skill's tools: it reads the built-in hints,
             proposes companies and tenant guesses, probes them, registers the sites that answer and belong
             to the company, and searches the new sites and 国聘 with the field's own job titles.
rules mode   no model: the companies and keywords of the matching field in fields.yaml, probed again,
             registered, then every keyword on every new site and on 国聘.

The run is a collection_runs row (mode "discover-agent" / "discover-rules"); stats["discovery"] keeps the
request, the field, what was probed and what was registered, for the collection page.
"""
import json
import re
from datetime import datetime, timezone

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import tool
from langgraph.errors import GraphRecursionError
from sqlalchemy import select

from .. import geo, skills, sources
from ..collectors import Http, build_collectors
from ..collectors.base import LATIN_CITY
from ..collectors.iguopin import IguopinCollector
from ..db.models import CollectionRun, JobSource
from ..db.session import session_scope
from . import planner
from .collect import CollectionOutcome, load_profile, new_collection_id, open_run

SKILL = "campus_sources"
REQUEST_NOISE = re.compile(r"20\d\d届?|校园招聘|校招|秋招|春招|应届生?|毕业生|岗位|工作|招聘|管培生|全国|不限城市|不限|的|找|有哪些|在|和")
NATIONWIDE = re.compile(r"全国|不限城市|不限地点|城市不限")
KNOWN_CITIES = sorted(set(geo.PROVINCE) | set(LATIN_CITY.values()) | {"上海", "北京", "济南", "青岛", "郑州", "昆明"},
                      key=len, reverse=True)


def field_for(request):
    """The built-in fields whose aliases occur in the request (best first), e.g. "食品科学校招" -> 食品科学与工程."""
    scored = []
    for item in skills.campus_fields():
        hits = [a for a in item.get("aliases") or [] if a in (request or "")]
        if hits:
            scored.append((max(len(a) for a in hits), item))
    return [item for _, item in sorted(scored, key=lambda x: -x[0])]


def fields_for_directions(directions):
    """The built-in fields that share search words with the directions, most shared words first: a label such
    as "Agent / 大模型应用开发" names no field, but its job titles are those of 计算机与软件."""
    wanted = {k.lower() for d in directions for k in d.get("keywords") or []}
    labels = "、".join(d["label"] for d in directions)
    scored = [(len(wanted & {k.lower() for k in f.get("keywords") or []})
               + sum(a in labels for a in f.get("aliases") or []), f) for f in skills.campus_fields()]
    return [f for n, f in sorted(scored, key=lambda x: -x[0]) if n]


def request_cities(request):
    return [c for c in KNOWN_CITIES if c in (request or "")]


def bare_field(request):
    """"武汉食品科学2027届校招" -> "食品科学": the request without cities and recruiting words."""
    text = request or ""
    for city in request_cities(text):
        text = text.replace(city, "")
    return REQUEST_NOISE.sub("", text).strip(" ，,、") or (request or "").strip()


COMPANY_SUFFIX = re.compile(r"(股份)?(有限)?(责任)?公司$|集团$|控股$|科技$")


def names_company(title, company):
    """Whether a site's own title names the company ("蒙牛招聘官网" names 蒙牛). A generic title ("招聘门户")
    proves nothing either way: the model then reads the sample postings."""
    core = COMPANY_SUFFIX.sub("", (company or "").strip()) or (company or "").strip()
    return bool(core) and core in (title or "")


class FieldFilter:
    """国聘 lists every employer, and a generic job title ("质量管理", "工艺工程师") finds them all. Narrowed to
    one field, only postings whose title, employer, JD or required majors name the field come back."""

    def __init__(self, inner, anchors):
        self.inner, self.anchors = inner, [a for a in anchors if a]

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def relevant(self, job):
        text = " ".join((job.title, job.company_name, job.jd_text))
        return any(a in text for a in self.anchors)

    def search(self, keyword, limit=40):
        return [job for job in self.inner.search(keyword, limit=limit) if self.relevant(job)]

    def detail(self, job):
        return self.inner.detail(job)


MAX_MISSES = 2          # guesses for one company before it is given up (the skill's "最多试两轮")


class Discovery:
    """State shared by the skill's tools for one request."""

    def __init__(self, database_url, http, request, profile, run_id, on_event=None, max_probes=40, max_saves=80,
                 max_searches=200, builtin=None, directions=None):
        self.database_url = database_url
        self.http = http
        self.request = request
        self.run_id = run_id
        self.on_event = on_event or (lambda kind, data: None)
        self.max_probes = max_probes
        self.fields = fields_for_directions(directions) if directions else field_for(request)
        self.field_name = self.fields[0]["name"] if self.fields else bare_field(request)
        # Cities named in the request win; "全国" means anywhere; otherwise the profile's target cities.
        cities = [] if NATIONWIDE.search(request or "") else request_cities(request) or list(profile.get("cities") or [])
        keywords = list(dict.fromkeys(k for f in self.fields[:1] for k in f.get("keywords") or [])) or [bare_field(request)]
        roles, excluded = [{"key": "discover", "label": self.field_name, "keywords": keywords}], []
        if directions:            # agents/explore.py: directions proposed from the seeker's own experiences
            self.field_name = "、".join(x["label"] for x in directions)
            roles, excluded = list(directions), profile.get("exclude_titles") or []
        # The search looks for this field's jobs, not the profile's own roles; cohort dates stay the profile's.
        self.profile = {**profile, "roles": roles, "cities": cities, "channels": ["campus"], "exclude_titles": excluded}
        self.builtin = builtin if builtin is not None else build_collectors(None, ())
        iguopin = IguopinCollector(http, cities)
        anchors = [a for f in self.fields[:1] for a in f.get("anchors") or []]
        if anchors:
            iguopin = FieldFilter(iguopin, anchors)
        self.ws = planner.Workspace(database_url, {iguopin.key: iguopin}, self.profile, run_id, max_saves=max_saves,
                                    max_searches=max_searches, on_event=self.on_event)
        self.probes = {}          # probe id -> (company, Found)
        self.probed = []          # [{company, found: [...]}] for the record
        self.registered = []      # [{key, company, platform, automatable, counts}]

    # ---------------------------------------------------------------- tools
    def field_hints(self):
        if not self.fields:
            return {"matched": False, "request": self.request, "field": self.field_name,
                    "cities": self.profile["cities"],
                    "note": "内置知识里没有这个方向：请你自己归纳行业、岗位叫法和代表企业"}
        known = self.known_keys()
        return {"matched": True, "field": self.field_name, "cities": self.profile["cities"],
                "fields": [{"name": f["name"], "keywords": f.get("keywords") or [],
                            "companies": [{**c, "checked": str(c.get("checked") or ""),
                                           "already_searched": self.company_source_key(c) in known}
                                          for c in f.get("companies") or []]} for f in self.fields]}

    @staticmethod
    def company_source_key(company):
        if company.get("zhiye"):
            return f"zhiye:{company['zhiye']}"
        if company.get("feishu"):
            return f"feishu:{company['feishu']}"
        return ""

    def known_keys(self):
        with session_scope(self.database_url) as s:
            kept = {row.key for row in sources.active_sources(s)}
        return set(self.builtin) | kept

    def known_sources(self):
        with session_scope(self.database_url) as s:
            kept = [{"source": r.key, "company": r.company_name, "status": r.status, "fields": r.fields}
                    for r in s.scalars(select(JobSource).order_by(JobSource.id))]
        builtin = [{"source": k, "company": getattr(c, "label", c.company_name)} for k, c in self.builtin.items()]
        return {"builtin": builtin, "discovered": kept}

    def probe_company(self, company, slugs=(), urls=()):
        if len(self.probed) >= self.max_probes:
            return {"error": f"本次最多核对 {self.max_probes} 家企业，已用完；请进行下一步"}
        misses = sum(1 for p in self.probed if p["company"] == company and not p["found"])
        if misses >= MAX_MISSES:
            return {"error": f"「{company}」已经试过 {misses} 次都没有找到，不要再试，换别的企业"}
        found = sources.probe(self.http, company, slugs, urls)
        rows = []
        for item in found:
            probe_id = f"p{len(self.probes) + 1}"
            self.probes[probe_id] = (company, item)
            rows.append({"probe_id": probe_id, **{k: v for k, v in item.brief().items() if k != "how"},
                         "title_names_company": names_company(item.site_title, company),
                         "already_searched": item.key in self.builtin})
        self.probed.append({"company": company, "slugs": list(slugs or ()), "urls": list(urls or ()),
                            "found": [{"key": r["key"], "platform": r["platform"], "automatable": r["automatable"],
                                       "counts": r["counts"], "site_title": r["site_title"]} for r in rows]})
        self.on_event("probe", {"company": company, "found": len(rows),
                                "keys": [r["key"] for r in rows]})
        return {"company": company, "found": rows} if rows else \
            {"company": company, "found": [], "note": "这些猜测都没有答复；可以换一个租户名或官网地址再试"}

    def find_employers(self, keyword):
        return {"keyword": keyword, "employers": [{"name": n, "postings": c, "titles": t}
                                                  for n, c, t in sources.iguopin_employers(self.http, keyword)[:20]]}

    def register_source(self, probe_id, company=""):
        if probe_id not in self.probes:
            return {"error": f"{probe_id} 不是本次 probe_company 的结果"}
        probed_company, found = self.probes[probe_id]
        name = (company or probed_company).strip()
        with session_scope(self.database_url) as s:
            # One site belongs to one company: a guess for 苏州燃气 that answers at szgas is 深圳燃气's site.
            owner = s.scalar(select(JobSource.company_name).where(JobSource.key == found.key))
            if owner and owner != name:
                return {"error": f"{found.key} 已经登记为「{owner}」的招聘站点，不能再登记给「{name}」；"
                                 f"请看 site_title 和 samples 确认它属于哪家公司"}
            row = sources.register(s, found, name, self.field_name, found_by=self.run_id)
            collector = sources.collector_for(self.http, row, ("campus",)) if row.status == "active" else None
            entry = {"key": row.key, "company": name, "platform": row.platform, "automatable": found.automatable,
                     "counts": row.counts, "url": row.base_url}
        if collector is not None:
            self.ws.collectors[collector.key] = collector
        if entry not in self.registered:
            self.registered.append(entry)
        self.on_event("register", entry)
        return {"registered": entry, "searchable": collector is not None}

    def register_named(self):
        """Register what was found and not yet registered, when the site's own title names the company: the model
        may run out of steps between finding a site and keeping it."""
        kept = {r["key"] for r in self.registered}
        for probe_id, (company, found) in list(self.probes.items()):
            if found.key not in kept and found.key not in self.builtin and names_company(found.site_title, company):
                kept.add(found.key)
                self.register_source(probe_id, company)

    # ---------------------------------------------------------------- record
    def summary(self):
        return {"query": self.request, "field": self.field_name,
                "keywords": list(dict.fromkeys(k for r in self.profile["roles"] for k in r["keywords"])),
                "cities": self.profile["cities"], "probed": self.probed, "registered": self.registered}


# ---------------------------------------------------------------- rules mode
def register_known(d):
    """The matching field's companies from fields.yaml, probed again and registered."""
    hints = d.field_hints()
    d.on_event("phase", {"text": f"方向：{d.field_name}" + ("（内置知识）" if hints["matched"] else "（内置知识里没有，只搜国聘）")})
    for item in (hints.get("fields") or [])[:1]:
        for company in item["companies"]:
            slugs = [company[p] for p in ("zhiye", "feishu") if company.get(p)]
            urls = [company["site"]] if company.get("site") else []
            result = d.probe_company(company["name"], slugs, urls)
            for row in result.get("found") or []:
                d.register_source(row["probe_id"], company["name"])


def run_rules(d):
    """The built-in companies of the matching field, then a rules search of their sites and 国聘."""
    register_known(d)
    d.on_event("begin", {"mode": "rules", "sources": len(d.ws.collectors),
                         "planned_searches": len(d.ws.collectors) * len(planner.role_keywords(d.profile))})
    return planner.run_rules(d.ws)            # its trace entry already lists the keywords


# ---------------------------------------------------------------- agent mode
SEARCH_TOOLS = ("search_jobs", "save_jobs")


def build_tools(d, search=True):
    @tool
    def field_hints() -> str:
        """The built-in knowledge for this request: matching fields, their search keywords and companies whose
        recruiting site was checked before; also the target cities."""
        return json.dumps(d.field_hints(), ensure_ascii=False)

    @tool
    def known_sources() -> str:
        """Recruiting sites the app already searches (built in, and found earlier by this skill)."""
        return json.dumps(d.known_sources(), ensure_ascii=False)

    @tool
    def probe_company(company: str, slugs: list[str], urls: list[str]) -> str:
        """Check where a company posts jobs. `slugs` are guessed tenant names on the zhiye and Feishu recruiting
        platforms (lower-case company English name or pinyin, e.g. mengniu); `urls` are the company's official
        site or careers page. Only sites whose live API answers are returned, each with a probe_id, the site's own
        title, whether that title names the company (title_names_company) and a few posting titles."""
        return json.dumps(d.probe_company(company, slugs, urls), ensure_ascii=False)

    @tool
    def find_employers(keyword: str) -> str:
        """Employers posting campus jobs matching a keyword on 国聘 (iguopin.com), most postings first."""
        return json.dumps(d.find_employers(keyword), ensure_ascii=False)

    @tool
    def register_source(probe_id: str, company: str) -> str:
        """Keep a probed site that belongs to `company`, so this and later collections search it."""
        return json.dumps(d.register_source(probe_id, company), ensure_ascii=False)

    @tool
    def search_jobs(source: str, keyword: str) -> str:
        """Search a registered site or 国聘 (source "iguopin") for campus postings matching a keyword."""
        return json.dumps(d.ws.search_jobs(source, keyword), ensure_ascii=False)

    @tool
    def save_jobs(source: str, ids: list[str], reason: str) -> str:
        """Save postings from earlier search results (by id); `reason` says in one sentence why they fit."""
        return json.dumps(d.ws.save_jobs(source, ids, reason), ensure_ascii=False)

    tools = {t.name: t for t in (field_hints, known_sources, probe_company, find_employers, register_source,
                                 search_jobs, save_jobs)}
    return [tools[name] for name in skills.get(SKILL).tools
            if name in tools and (search or name not in SEARCH_TOOLS)]


def run_agent(d, chat_model, max_steps=120):
    skill = skills.get(SKILL)
    agent = planner.build_agent(chat_model, build_tools(d))
    cities = "、".join(d.profile["cities"]) or "不限"
    d.on_event("begin", {"mode": "agent", "sources": None, "planned_searches": None})
    messages = [SystemMessage(skill.instructions),
                HumanMessage(f"用户的请求：{d.request}\n目标城市：{cities}\n只找校招和应届岗位。开始。")]
    result = agent.invoke({"messages": messages}, {"recursion_limit": max_steps})
    return planner.summarize_messages(result["messages"])


def find_sites(d, chat_model, max_steps=80):
    """Steps 1 to 5 of the skill for several directions at once: find and register companies' sites, no search."""
    agent = planner.build_agent(chat_model, build_tools(d, search=False))
    roles = "\n".join(f"- {r['label']}（岗位叫法：{'、'.join(r['keywords'])}）" for r in d.profile["roles"])
    task = (f"用户的请求：为下面几个岗位方向找招这类校招岗位的企业：\n{roles}\n"
            f"目标城市：{'、'.join(d.profile['cities']) or '不限'}\n"
            "只做第 1 到第 5 步：找企业、核对、登记。优先找目标城市有岗位、系统还没有在搜的企业。"
            "不用做第 6 步，登记之后由搜索 Agent 统一搜索。开始。")
    try:
        result = agent.invoke({"messages": [SystemMessage(skills.get(SKILL).instructions), HumanMessage(task)]},
                              {"recursion_limit": max_steps})
        return planner.summarize_messages(result["messages"])
    except GraphRecursionError:         # still guessing: what it checked and registered so far is kept
        return [{"type": "answer", "text": f"步数用完，停止找企业：核对了 {len(d.probed)} 家。"}]
    finally:
        d.register_named()


# ---------------------------------------------------------------- run
def discover(settings, request, mode="auto", database_url=None, http=None, chat_model=None, run_id=None,
             on_event=None, builtin=None, max_saves=80):
    """Run the skill for one request. Returns a CollectionOutcome; the run is kept in collection_runs."""
    if mode not in ("auto", "agent", "rules"):
        raise ValueError("mode 必须是 auto、agent 或 rules")
    request = (request or "").strip()
    if not request:
        raise ValueError("请说明要找哪个方向的校招，例如「食品科学校招」")
    url = database_url or settings.database_url
    run_id = run_id or new_collection_id()
    open_run(url, run_id, f"discover-{mode}"[:16], {"discovery": {"query": request}})
    emit = (lambda kind, data: on_event(run_id, kind, data)) if on_event else (lambda kind, data: None)
    own_http = http is None
    http = http or Http()
    trace, used, status, error, d = [], mode, "done", "", None
    try:
        d = Discovery(url, http, request, load_profile(url), run_id, on_event=emit, max_saves=max_saves,
                      builtin=builtin)
        if mode in ("auto", "agent"):
            try:
                model = chat_model or planner.build_chat_model(settings)
                trace += run_agent(d, model)
                used = "agent"
            except Exception as exc:  # noqa: BLE001 - model offline, no tool support, or a failed step
                if mode == "agent":
                    raise
                trace.append({"type": "fallback", "text": f"Agent 模式不可用，改用规则模式：{exc.__class__.__name__}: "
                                                          f"{str(exc)[:300]}"})
                used = "rules"
        if used == "rules":
            trace += run_rules(d)
    except Exception as exc:  # noqa: BLE001 - recorded on the run
        status, error = "failed", f"{exc.__class__.__name__}: {exc}"
    finally:
        if own_http:
            http.close()
        ws = d.ws if d else None
        with session_scope(url) as s:
            run = s.get(CollectionRun, run_id)
            run.mode, run.status, run.error = f"discover-{used}"[:16], status, error
            run.plan = ws.plan if ws else []
            run.stats = {**(ws.stats() if ws else {}), "saved_ids": ws.saved if ws else [],
                         "changed_ids": ws.changed if ws else [],
                         "discovery": d.summary() if d else {"query": request}}
            run.trace = trace
            run.finished_at = datetime.now(timezone.utc)
    return CollectionOutcome(run_id, f"discover-{used}", status, ws.stats() if ws else {},
                             ws.saved if ws else [], ws.plan if ws else [], error)
