"""University career-centre sites (高校就业网): recruitment announcements posted for graduates.

An announcement is one employer's notice, often listing several roles, cohort
rules and deadlines in free text, so each one is stored as one posting and the
extraction model turns it into requirements. The title rarely names a role,
so these collectors set `announcements = True` and the rules-mode planner
matches the role keywords against the announcement text as well as the title.

Huazhong University of Science and Technology (job.hust.edu.cn), checked on
2026-11-28: the list (/searchJob.do?type=2, 招聘信息) and the announcement
pages (/zpinfo1/<id>.htm) are server-rendered and public. Links to pages on
other sites (WeChat articles, government notices) are left out, because their
text cannot be read reliably.
"""
import re

from .base import ListedJob, SiteError, compose_jd, strip_html

COMPANY_CUT = re.compile(r"20\d{2}\s*(?:届|年|年度)?|校园招聘|秋季|春季|校招|招聘|简章|公告|[|｜]")


def company_from_title(title):
    """"杭州地铁运营有限公司2027届校园招聘公告" -> "杭州地铁运营有限公司"; the title itself when nothing is left."""
    head = COMPANY_CUT.split(title, maxsplit=1)[0].strip(" -—·:：")
    return head if len(head) >= 2 else title


class HustCollector:
    key, company_key, company_name = "uni:hust", "", "华中科技大学就业信息网"
    BASE = "https://job.hust.edu.cn"
    announcements = True
    ITEM = re.compile(r'<a href="(/zpinfo1/(\d+)\.htm)" title="([^"]+)"[^>]*>.*?</a>.*?<span class="n2">\[([\d-]+)\]</span>',
                      re.S)

    def __init__(self, http):
        self.http = http

    def search(self, keyword, limit=40):
        page = self.http.text(f"{self.BASE}/searchJob.do", params={"type": 2, "fbsj": "", "q": keyword})
        jobs, seen = [], set()
        for path, external_id, title, posted in self.ITEM.findall(page):
            if external_id in seen:
                continue
            seen.add(external_id)
            title = strip_html(title)
            jobs.append(ListedJob(source=self.key, external_id=external_id, company_key="", title=title,
                                  url=f"{self.BASE}{path}", posted_at=posted, category="招聘信息", channel="campus"))
        return jobs[:limit]

    def detail(self, job):
        if job.jd_text:            # already read while the planner matched keywords against the text
            return job
        page = self.http.text(job.url)
        start = page.find('class="arc-con')
        if start < 0:
            raise SiteError(f"华科就业网公告 {job.external_id} 的页面里找不到正文")
        end = page.find('class="footer', start)
        body = strip_html(page[page.find(">", start) + 1:end if end > 0 else None])
        if len(body) < 40:
            raise SiteError(f"华科就业网公告 {job.external_id} 的正文太短，可能需要登录或已删除")
        company = company_from_title(job.title)
        job.jd_text = compose_jd(job.title, company, [f"单位：{company}", f"来源：华中科技大学就业信息网 {job.posted_at}"],
                                 [("公告正文", body)])
        job.company_name = company
        return job
