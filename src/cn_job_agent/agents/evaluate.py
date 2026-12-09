"""Evaluation set: how accurate the recommendations are, measured against the user's own labels.

    cn-agent eval export      write postings to a label file (labels already given are kept)
    cn-agent eval score       compare the labels with what the system currently says about each posting
    cn-agent eval rescreen    re-run screening and the cross-check on the labelled postings with the
                              configured models, without touching the postings or their runs, and score that

Labels (the user's judgement, never the system's):
    fit      this posting should be recommended: the hard conditions are met and the role is relevant
    no_fit   it should not: a hard condition fails, or the role is not one the user wants
    unsure   left out of the numbers

Predictions are recommend (matched, or screening passed), review (paused for the user),
reject (screened out) and error. Precision is the share of recommended postings the user
labelled fit; recall is the share of fit postings that were recommended. Review is neither:
it costs the user a decision, so the review rate is reported next to them.
"""
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import yaml
from sqlalchemy import select

from ..db.models import AgentRun, JobPosting
from ..db.session import session_scope
from . import crosscheck, screening
from .graph import load_context

LABELS = ("fit", "no_fit", "unsure")
STATUS_TO_PREDICTION = {"matched": "recommend", "review": "review", "screened_out": "reject", "failed": "error",
                        "running": "error"}
HEADER = """# 评测集：你对每个岗位的判断。label 填 fit（应该推荐）、no_fit（不该推荐）或 unsure（不计入）。
# fit = 硬性条件满足、岗位方向是你想要的；no_fit = 有硬性条件不满足，或方向不对。note 可写原因。
# 按岗位编号合并：重新导出不会覆盖已经填好的 label 和 note。这个文件含个人判断，不进 git。
"""


def default_path(settings):
    return Path(settings.state_dir) / "eval" / "labels.yaml"


def load_labels(path):
    path = Path(path)
    if not path.is_file():
        return []
    items = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    for item in items:
        label = (item.get("label") or "").strip()
        if label and label not in LABELS:
            raise ValueError(f"岗位 {item.get('posting_id')} 的 label={label!r} 无效；只能是 {'、'.join(LABELS)}")
    return items


def _latest_runs(s, posting_ids):
    rows = s.scalars(select(AgentRun).where(AgentRun.posting_id.in_(posting_ids))
                     .order_by(AgentRun.started_at.desc())).all()
    latest = {}
    for run in rows:
        latest.setdefault(run.posting_id, run)
    return latest


def export_labels(database_url, path, limit=100, statuses=None):
    """Add up to `limit` postings to the label file, newest first. Returns (added, total)."""
    path = Path(path)
    existing = load_labels(path)
    known = {item["posting_id"] for item in existing}
    with session_scope(database_url) as s:
        query = select(JobPosting).order_by(JobPosting.id.desc())
        if statuses:
            query = query.where(JobPosting.status.in_(statuses))
        postings = [p for p in s.scalars(query).all() if p.id not in known][:limit]
        latest = _latest_runs(s, [p.id for p in postings]) if postings else {}
        added = []
        for p in postings:
            run = latest.get(p.id)
            added.append({"posting_id": p.id, "company": p.company_name, "title": p.title, "city": p.city,
                          "channel": p.channel, "url": p.url,
                          "system": {"status": p.status, "score": (run.summary or {}).get("score") if run else None},
                          "label": "", "note": ""})
    items = existing + added
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(HEADER + yaml.safe_dump(items, allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")
    return len(added), len(items)


@dataclass
class Metrics:
    labelled: int = 0
    counts: dict = field(default_factory=dict)          # (label, prediction) -> n
    errors: list = field(default_factory=list)          # wrong recommendations and missed fits

    def add(self, item, prediction, detail=""):
        label = item["label"]
        self.labelled += 1
        self.counts[(label, prediction)] = self.counts.get((label, prediction), 0) + 1
        if prediction == "recommend" and label == "no_fit":
            self.errors.append({"kind": "错误推荐", "posting_id": item["posting_id"], "title": item.get("title"),
                                "note": item.get("note", ""), "detail": detail})
        if prediction in ("reject", "error") and label == "fit":
            self.errors.append({"kind": "漏掉的合适岗位", "posting_id": item["posting_id"], "title": item.get("title"),
                                "note": item.get("note", ""), "detail": detail})

    def n(self, label=None, prediction=None):
        return sum(v for (l, p), v in self.counts.items()
                   if (label is None or l == label) and (prediction is None or p == prediction))

    def report(self):
        recommended, fits = self.n(prediction="recommend"), self.n(label="fit")
        true_pos = self.n("fit", "recommend")
        return {
            "labelled": self.labelled,
            "recommended": recommended,
            "precision": round(true_pos / recommended, 3) if recommended else None,
            "recall": round(true_pos / fits, 3) if fits else None,
            "review_rate": round(self.n(prediction="review") / self.labelled, 3) if self.labelled else None,
            "errors_in_processing": self.n(prediction="error"),
            "confusion": {f"{l}→{p}": v for (l, p), v in sorted(self.counts.items())},
            "mistakes": self.errors,
        }


def judged(items):
    return [i for i in items if i.get("label") in ("fit", "no_fit")]


def score_current(database_url, items):
    """Labels against the postings' current status. Postings not processed yet are skipped and counted."""
    metrics, pending = Metrics(), 0
    items = judged(items)
    with session_scope(database_url) as s:
        for item in items:
            posting = s.get(JobPosting, item["posting_id"])
            prediction = STATUS_TO_PREDICTION.get(posting.status) if posting else None
            if prediction is None:
                pending += 1
                continue
            metrics.add(item, prediction, f"当前状态 {posting.status}")
    return {**metrics.report(), "not_processed": pending}


def screen_only(toolkit, posting_id):
    """Rules, extraction and the cross-check for one posting, exactly as the job graph runs them,
    without writing anything. Returns (prediction, screening result, cross-check summary)."""
    context = load_context(toolkit.database_url, posting_id, toolkit.profile_name)
    posting, profile = context["posting"], context["profile"]
    programs = (context.get("company") or {}).get("programs", [])
    rule_flags = screening.rule_flags(posting, profile, programs, toolkit.today())
    extraction = toolkit.get_jd_parser().extract_requirements(posting["jd_text"], toolkit.get_llm())
    result = screening.combine(rule_flags, extraction, profile)
    checked = None
    if result["decision"] == screening.PASS and toolkit.cross_check_enabled():
        review = crosscheck.review(toolkit.get_review_llm(), posting, profile, toolkit.today(),
                                   votes=toolkit.review_votes())
        result, checked = crosscheck.apply(result, review), crosscheck.summary(review)
    prediction = {screening.PASS: "recommend", screening.REVIEW: "review", screening.REJECT: "reject"}.get(
        result["decision"], "error")
    return prediction, result, checked


def rescreen(toolkit, items, out_dir, on_item=None):
    """Re-screen every labelled posting with the configured models and score the predictions.
    The per-posting results go to <out_dir>/eval-<time>.json for comparing models or prompt versions."""
    metrics, rows = Metrics(), []
    for item in judged(items):
        try:
            prediction, result, checked = screen_only(toolkit, item["posting_id"])
        except Exception as exc:
            prediction, result, checked = "error", {"error": f"{type(exc).__name__}: {exc}"}, None
        reasons = "；".join(f["message"] for f in result.get("flags", []) if f["severity"] in ("hard", "soft"))
        metrics.add(item, prediction, reasons or result.get("error", ""))
        rows.append({"posting_id": item["posting_id"], "title": item.get("title"), "label": item["label"],
                     "prediction": prediction, "screening": result, "cross_check": checked})
        if on_item:
            on_item(item, prediction)
    report = {**metrics.report(), "versions": toolkit.versions(), "votes": toolkit.review_votes(),
              "cross_check": toolkit.cross_check_enabled()}
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"eval-{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps({"report": report, "items": rows}, ensure_ascii=False, indent=2, default=str),
                    encoding="utf-8")
    return report, path
