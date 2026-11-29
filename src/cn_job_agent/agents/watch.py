"""Continuous search: collect, process new postings, write a digest, wait, repeat.

    cn-agent watch                  every 6 hours until Ctrl+C
    cn-agent watch --once           one cycle
    cn-agent digest                 the digest for the last 24 hours, without collecting

Started by hand in a terminal; nothing is installed as a system task. Each cycle:

1. collect: the search planner over every configured site (rules mode by default, so the
   same keywords run every time and the results are comparable between cycles);
   postings listed again get last_seen_at, and a changed JD sets the posting back to new
2. process: the job graph on new postings (rules, extraction, cross-check, matching).
   Skipped, not failed, while the model is offline; the postings wait for the next cycle.
   Postings that need the user's judgement pause; nothing is auto-approved.
3. digest: two lists the user acts on, written to outputs/digest/ and printed:
   new confident matches since the last cycle, and postings waiting for a decision,
   plus postings whose JD changed and recommended ones the sites stopped listing.
"""
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select

from ..db.models import AgentRun, JobPosting
from ..db.session import session_scope

STALE_DAYS = 14


@dataclass
class Digest:
    since: datetime
    matches: list = field(default_factory=list)      # new confident matches
    decisions: list = field(default_factory=list)    # waiting for the user
    changed: list = field(default_factory=list)      # JD changed since `since`
    stale: list = field(default_factory=list)        # recommended or waiting, not listed for STALE_DAYS
    notes: list = field(default_factory=list)        # what happened in the cycle


def _latest_runs(s, ids):
    latest = {}
    if not ids:
        return latest
    for run in s.scalars(select(AgentRun).where(AgentRun.posting_id.in_(ids)).order_by(AgentRun.started_at.desc())):
        latest.setdefault(run.posting_id, run)
    return latest


def _brief(p, run=None):
    return {"posting_id": p.id, "company": p.company_name, "title": p.title, "city": p.city, "url": p.url,
            "channel": p.channel, "score": ((run.summary or {}).get("score") if run else None),
            "run_id": run.id if run else None}


def build_digest(database_url, since, min_score=60, now=None):
    now = now or datetime.now(timezone.utc)
    digest = Digest(since=since)
    with session_scope(database_url) as s:
        matched = s.scalars(select(JobPosting).where(JobPosting.status == "matched")).all()
        waiting = s.scalars(select(JobPosting).where(JobPosting.status == "review")).all()
        latest = _latest_runs(s, [p.id for p in matched + waiting])
        for p in matched:
            run = latest.get(p.id)
            score = (run.summary or {}).get("score") if run else None
            if run and run.finished_at and run.finished_at >= since and score is not None and score >= min_score:
                digest.matches.append(_brief(p, run))
        digest.matches.sort(key=lambda m: -(m["score"] or 0))
        for p in waiting:
            run = latest.get(p.id)
            flags = [f for f in ((run.screening or {}).get("flags") or []) if f.get("severity") in ("hard", "soft")] \
                if run else []
            digest.decisions.append({**_brief(p, run), "why": [f["message"] for f in flags][:3],
                                     "quotes": [f["quote"] for f in flags if f.get("quote")][:3]})
        for p in s.scalars(select(JobPosting).where(JobPosting.jd_changed_at >= since)):
            digest.changed.append(_brief(p))
        cutoff = now - timedelta(days=STALE_DAYS)
        for p in matched + waiting:
            if p.last_seen_at is not None and p.last_seen_at < cutoff:
                digest.stale.append({**_brief(p, latest.get(p.id)), "last_seen": p.last_seen_at.date().isoformat()})
    return digest


def render(digest, now=None):
    now = now or datetime.now(timezone.utc)
    lines = [f"# 求职简报 {now.astimezone():%Y-%m-%d %H:%M}", "",
             f"统计区间：{digest.since.astimezone():%Y-%m-%d %H:%M} 以来", ""]
    if digest.notes:
        lines += ["## 本轮", ""] + [f"- {n}" for n in digest.notes] + [""]
    lines += [f"## 一、新的高置信匹配（{len(digest.matches)}）", ""]
    if digest.matches:
        lines += ["| 证据分 | 公司 | 岗位 | 城市 | 链接 |", "|---|---|---|---|---|"]
        lines += [f"| {m['score']} | {m['company']} | {m['title']} | {m['city']} | {m['url']} |" for m in digest.matches]
    else:
        lines.append("没有。")
    lines += ["", f"## 二、需要你判断（{len(digest.decisions)}）", "",
              "在网页的岗位详情里批准或放弃，或用 `cn-agent run --resume <运行编号> --approve|--decline`。", ""]
    if digest.decisions:
        for d in digest.decisions:
            lines.append(f"- **{d['company']} · {d['title']}**（岗位 {d['posting_id']}，运行 {d['run_id']}）")
            for why, quote in zip(d["why"], d["quotes"] + [""] * len(d["why"])):
                lines.append(f"  - {why}" + (f"：「{quote}」" if quote else ""))
    else:
        lines.append("没有。")
    if digest.changed:
        lines += ["", f"## JD 有更新，已重新排队（{len(digest.changed)}）", ""]
        lines += [f"- {c['company']} · {c['title']}（岗位 {c['posting_id']}）" for c in digest.changed]
    if digest.stale:
        lines += ["", f"## 可能已下线：{STALE_DAYS} 天以上没在网站上出现（{len(digest.stale)}）", ""]
        lines += [f"- {c['company']} · {c['title']}（最后出现 {c['last_seen']}）" for c in digest.stale]
    return "\n".join(lines) + "\n"


def write_digest(settings, digest):
    out = Path(settings.outputs_dir) / "digest"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"digest-{datetime.now():%Y%m%d-%H%M}.md"
    path.write_text(render(digest), encoding="utf-8")
    return path


def cycle(settings, mode="rules", limit=30, min_score=60, max_saves=150, since=None, collect_fn=None, toolkit=None,
          checkpointer_factory=None, on_line=print):
    """One collect → process → digest cycle. Returns (digest, path)."""
    from . import runner
    from .collect import collect as default_collect
    started = datetime.now(timezone.utc)
    since = since or started
    notes = []
    try:
        outcome = (collect_fn or default_collect)(settings, mode=mode, max_saves=max_saves)
        st = outcome.stats
        notes.append(f"采集 {outcome.run_id}（{outcome.mode}）：搜索 {st.get('searches', 0)} 次，新岗位 "
                     f"{st.get('saved', 0)} 个，JD 有更新 {st.get('jd_changed', 0)} 个，出错 {st.get('errors', 0)} 次")
    except Exception as exc:     # a collection failure must not stop the processing of what is already stored
        notes.append(f"采集失败：{type(exc).__name__}: {exc}")
    on_line(notes[-1])

    toolkit = toolkit or runner.Toolkit(settings)
    pending = runner.pending_postings(toolkit.database_url, limit)
    if pending:
        try:
            toolkit.get_llm()
            ready = True
        except Exception as exc:
            ready = False
            notes.append(f"模型不可用，{len(pending)} 个新岗位留到下一轮：{exc}")
            on_line(notes[-1])
        if ready:
            factory = checkpointer_factory or (lambda: runner.postgres_checkpointer(settings))
            counts = {}
            with factory() as saver:
                for _, result in runner.process_pending(toolkit, saver, limit=limit, auto_approve=False,
                                                        on_start=lambda pid: on_line(f"处理岗位 {pid}")):
                    counts[result.status] = counts.get(result.status, 0) + 1
            labels = {"done": "完成匹配", "interrupted": "等你确认", "rejected": "筛掉", "failed": "失败"}
            notes.append("处理新岗位：" + "，".join(f"{labels.get(k, k)} {v}" for k, v in counts.items()))
            on_line(notes[-1])
    else:
        notes.append("没有待处理的新岗位")
        on_line(notes[-1])

    digest = build_digest(toolkit.database_url, since, min_score=min_score)
    digest.notes = notes
    path = write_digest(settings, digest)
    on_line(f"简报：{path}（新匹配 {len(digest.matches)}，等你判断 {len(digest.decisions)}）")
    return digest, path


def watch(settings, interval_hours=6.0, cycles=None, sleep=time.sleep, on_line=print, **kwargs):
    """Run cycles until interrupted (or `cycles` times). Each digest covers the time since the previous cycle."""
    since = datetime.now(timezone.utc) - timedelta(hours=interval_hours)
    done = 0
    try:
        while cycles is None or done < cycles:
            started = datetime.now(timezone.utc)
            on_line(f"—— 第 {done + 1} 轮 {started.astimezone():%Y-%m-%d %H:%M}")
            cycle(settings, since=since, on_line=on_line, **kwargs)
            since, done = started, done + 1
            if cycles is None or done < cycles:
                on_line(f"下一轮在 {interval_hours:g} 小时后；Ctrl+C 停止")
                sleep(interval_hours * 3600)
    except KeyboardInterrupt:
        on_line("已停止")
    return done
