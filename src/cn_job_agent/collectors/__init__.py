"""Job-site collectors, keyed by source name.

Each collector has `key`, `company_key`, `company_name`, `search(keyword, limit)`
returning ListedJob rows, and `detail(job)` filling in the JD text.

Every site here answers anonymously through the public JSON endpoint its own
careers page calls (no login, no captcha, no signature or encrypted payload):
see docs/source_survey_2026-11-28.md. The zhiye tenants were found reachable on
2026-11-27 and 2026-11-28; channels say which of 校园招聘 / 社会招聘 each one
is searched in.

Social-hiring sources (docs/social_sources_2026-12-02.md) are separate entries
with their own keys (`…:social`) and `channel = "social"`, so the planner can
skip them for a profile that only wants campus hiring and does not judge them
by campus-cohort windows.
"""
from .base import Http, ListedJob, SiteError
from .feishu import FeishuCollector
from .iguopin import IguopinCollector
from .sites import (AlibabaCollector, AmazonCollector, BaiduCollector, JDCollector, KuaishouCollector,
                    MeituanCollector, OppoCollector, PddCollector, WorkdayCollector, XiaohongshuCollector,
                    XiaohongshuSocialCollector)
from .tencent import TencentCollector, TencentSocialCollector
from .universities import HustCollector
from .zhiye import ZhiyeCollector

ZHIYE_SITES = [
    # host, company key, company name, channels
    ("iflytek", "iflytek", "科大讯飞", ("campus", "social")),
    ("transsion", "transsion", "传音控股", ("campus", "social")),
    # vivo.zhiye.com is reachable but lists only 26 "员工校招" (category 5) technician roles: not searched.
    ("cicc", "cicc", "中金公司", ("campus", "social")),
    ("guosen", "guosen", "国信证券", ("campus", "social")),
    ("unitree", "unitree", "宇树科技", ("campus", "social")),
    ("roborock", "roborock", "石头科技", ("campus", "social")),
    ("sugon", "sugon", "中科曙光", ("campus", "social")),
    ("dahua", "dahua", "大华股份", ("campus", "social")),
    ("sunwoda", "sunwoda", "欣旺达", ("campus", "social")),
    ("ninestar", "ninestar", "纳思达", ("social",)),
    # Added 2026-11-28. BOE and China Life list no campus postings this season, only social ones.
    ("boe", "boe", "京东方", ("campus", "social")),
    ("h3c", "h3c", "新华三", ("campus", "social")),
    ("mindray", "mindray", "迈瑞医疗", ("campus", "social")),
    ("chinalife", "chinalife", "中国人寿", ("campus", "social")),
]

# The same platform on a company's own domain: host key, company key, name, channels, base URL, portal id.
ZHIYE_OWN_DOMAIN = [
    ("vivo", "vivo", "vivo", ("campus",), "https://hr-campus.vivo.com", "903cbcbf-4898-46e1-817c-da522a9752b1"),
]

# Feishu recruiting tenants: base URL, collector key, company key, name (campus portal).
FEISHU_SITES = [
    ("https://jobs.bytedance.com", "feishu:bytedance", "bytedance", "字节跳动"),
    ("https://xiaomi.jobs.f.mioffice.cn", "feishu:xiaomi", "xiaomi", "小米"),
    ("https://nio.jobs.feishu.cn", "feishu:nio", "nio", "蔚来"),
    ("https://xiaopeng.jobs.feishu.cn", "feishu:xpeng", "xpeng", "小鹏"),
    ("https://bambulab.jobs.feishu.cn", "feishu:bambu", "bambu", "拓竹"),
]

# Feishu social portals: base URL, collector key, company key, name, website-path, path of the job pages.
# NIO, XPeng, Xiaomi and Bambu Lab answer "site not exist" for every social path tried on 2026-12-02.
FEISHU_SOCIAL_SITES = [
    ("https://jobs.bytedance.com", "feishu:bytedance:social", "bytedance", "字节跳动", "society", "experienced"),
]

SITE_COLLECTORS = [AlibabaCollector, MeituanCollector, JDCollector, KuaishouCollector, XiaohongshuCollector,
                   BaiduCollector, PddCollector, OppoCollector, AmazonCollector]


def build_collectors(http, cities=(), database_url=None):
    """`cities` are the profile's target cities; sites that list many employers nationwide (国聘) search only there.
    With `database_url`, the sites the source-discovery skill found and checked (job_sources, status active) are
    searched too; a built-in collector with the same key wins."""
    collectors = [TencentCollector(http)]
    collectors += [ZhiyeCollector(http, host, key, name, channels) for host, key, name, channels in ZHIYE_SITES]
    collectors += [ZhiyeCollector(http, host, key, name, channels, base_url=base, portal_id=portal)
                   for host, key, name, channels, base, portal in ZHIYE_OWN_DOMAIN]
    collectors += [FeishuCollector(http, base, key, company, name) for base, key, company, name in FEISHU_SITES]
    collectors += [cls(http) for cls in SITE_COLLECTORS]
    collectors.append(HustCollector(http))
    collectors.append(IguopinCollector(http, cities))
    # Social hiring: kept only for profiles that accept it (planner.channel_allowed).
    collectors.append(IguopinCollector(http, cities, channels=("social",), key="iguopin:social"))
    collectors += [FeishuCollector(http, base, key, company, name, portal=portal, page_path=path)
                   for base, key, company, name, portal, path in FEISHU_SOCIAL_SITES]
    collectors += [TencentSocialCollector(http), XiaohongshuSocialCollector(http)]
    collectors.append(WorkdayCollector(http, "nvidia.wd5.myworkdayjobs.com", "nvidia", "NVIDIAExternalCareerSite",
                                       "workday:nvidia", "nvidia", "英伟达"))
    found = {c.key: c for c in collectors}
    if database_url:
        for collector in discovered_collectors(http, database_url):
            found.setdefault(collector.key, collector)
    return found


def discovered_collectors(http, database_url):
    """Collectors for the active sites in job_sources (none when the table is not there yet)."""
    from sqlalchemy.exc import SQLAlchemyError

    from .. import sources
    from ..db.session import session_scope
    try:
        with session_scope(database_url) as s:
            rows = sources.active_sources(s)
            return [c for c in (sources.collector_for(http, row) for row in rows) if c is not None]
    except SQLAlchemyError:
        return []


__all__ = ["Http", "ListedJob", "SiteError", "build_collectors", "discovered_collectors", "TencentCollector", "ZhiyeCollector", "FeishuCollector",
           "WorkdayCollector", "HustCollector", "IguopinCollector", "TencentSocialCollector", "XiaohongshuSocialCollector",
           "ZHIYE_SITES", "ZHIYE_OWN_DOMAIN", "FEISHU_SITES", "FEISHU_SOCIAL_SITES", "SITE_COLLECTORS"]
