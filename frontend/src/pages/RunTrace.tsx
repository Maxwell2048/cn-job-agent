import { type CSSProperties, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, type LiveEvent, type RunDetail } from "../api";
import { useData, useEventStream } from "../hooks";
import GraphView, { type NodeState } from "../GraphView";
import { Empty, ErrorBox, Loading, Modal } from "../components";
import { DECISION, NODE, RUN_STATUS, SEVERITY, VERDICT, duration, formatTime, label } from "../labels";

const TONE: Record<string, string> = { done: "good", interrupted: "warn", rejected: "bad", failed: "bad", running: "live" };
const VERDICT_TONE: Record<string, string> = { direct: "good", related: "warn", insufficient: "bad" };

export default function RunTrace() {
  const { id } = useParams();
  const run = useData(() => api.run(id!), [id]);
  const graph = useData(() => api.graph());
  const [streaming, setStreaming] = useState(true);
  const live = run.data?.status === "running" && streaming;
  const events = useEventStream(`/api/runs/${id}/events`, live, () => {
    setStreaming(false);
    void run.reload();
  });

  const state = useMemo(() => nodeState(run.data, events, live), [run.data, events, live]);
  const r = run.data;
  if (run.loading && !r) return <Loading />;
  if (!r) return <ErrorBox error={run.error ?? "没有这个运行"} />;

  const tone = TONE[r.status] ?? "none";
  return (
    <div className="plist">
      <header className="plist-head">
        <div>
          <div className="crumb"><Link to="/runs">Agent 运行</Link> / <span className="mono">{r.id}</span></div>
          <h1><Link to={`/postings/${r.posting_id}`} className="plain-link">{r.posting_title}</Link></h1>
          <p>{story(r)}</p>
        </div>
        <span className={`prow-state ${live ? "live" : tone}`}><i className={`dot ${live ? "live" : tone}`} aria-hidden="true" />
          {live ? "实时更新中" : label(RUN_STATUS, r.status)}</span>
      </header>
      <ErrorBox error={r.error || null} />
      {r.status === "interrupted" && <Review run={r} onResumed={() => { setStreaming(true); void run.reload(); }} />}

      <div className="trace-grid">
        <section className="frame">
          <div className="frame-head"><h3>LangGraph 执行路径</h3>
            <span className="muted small">虚线是条件分支，深色是这次走过的路径</span></div>
          {graph.data ? <GraphView graph={graph.data} state={state} /> : <Loading />}
        </section>
        <div className="trace-side">
          <Outcome run={r} />
          <section>
            <h3 className="side-h">{live || events.length ? "实时事件" : "每一步"}</h3>
            <Timeline run={r} events={events} />
          </section>
        </div>
      </div>
    </div>
  );
}

/** One sentence about what this run did, from its own record. */
function story(r: RunDetail) {
  const when = `${formatTime(r.started_at)} 开始` + (r.finished_at ? `，用时 ${duration(r.started_at, r.finished_at)}` : "");
  const total = r.counts ? r.counts.direct + r.counts.related + r.counts.insufficient + r.counts.error : 0;
  const parts = [when];
  if (r.decision) parts.push(`筛选${label(DECISION, r.decision)}`);
  if (r.status === "interrupted") parts.push("停在检查点等你决定");
  if (r.status === "rejected") parts.push("没有继续匹配");
  if (total) parts.push(`${total} 条要求逐条匹配，${r.score} 分（${r.label}）`);
  return parts.join("，") + "。";
}

function nodeState(run: RunDetail | null, events: LiveEvent[], live: boolean): NodeState {
  const visited = new Set<string>();
  const counts: Record<string, number> = {};
  const seconds: Record<string, number> = {};
  for (const step of run?.trace ?? []) {
    visited.add(step.node);
    counts[step.node] = (counts[step.node] ?? 0) + 1;
    if (step.seconds != null && step.node !== "match_one") seconds[step.node] = (seconds[step.node] ?? 0) + step.seconds;
  }
  const liveNodes = events.map((e) => e.node).filter((n) => !n.startsWith("__"));
  if (live) {
    for (const node of liveNodes) visited.add(node);
    const matched = liveNodes.filter((n) => n === "match_one").length;
    if (matched) counts.match_one = Math.max(counts.match_one ?? 0, matched);
  }
  if (visited.size || live) visited.add("__start__");
  if (run && ["done", "rejected"].includes(run.status)) visited.add("__end__");
  const order = [...(run?.trace ?? []).map((s) => s.node), ...(live ? liveNodes : [])];
  return {
    visited, counts, seconds, order,
    active: live ? liveNodes[liveNodes.length - 1] ?? "__start__" : null,
    waiting: run?.status === "interrupted" ? "human_review" : null,
  };
}

function Review({ run, onResumed }: { run: RunDetail; onResumed: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const flags = (run.screening.flags ?? []).filter((f) => f.severity !== "info");

  async function answer(approve: boolean) {
    setBusy(true);
    try {
      await api.resume(run.id, approve);
      onResumed();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="review-block" aria-label="等你确认">
      <h3>停在检查点，等你决定</h3>
      <p className="muted">下面的条件需要你判断。批准后从断点继续逐条证据匹配；不投就结束这次运行。</p>
      <ul>
        {flags.map((f, i) => (
          <li key={i}><span className={`sev ${f.severity}`}>{label(SEVERITY, f.severity)}</span>{f.message.replace(/（\d\/\d 次一致）/, "")}
            {f.quote && <span className="from-jd">JD 原句：{f.quote}</span>}</li>
        ))}
      </ul>
      <ErrorBox error={error} />
      <div className="row">
        <button className="primary" disabled={busy} onClick={() => answer(true)}>批准，继续匹配</button>
        <button disabled={busy} onClick={() => answer(false)}>不投</button>
      </div>
    </section>
  );
}

function Outcome({ run }: { run: RunDetail }) {
  const [report, setReport] = useState<string | null>(null);
  const c = run.counts;
  const total = c ? c.direct + c.related + c.insufficient + c.error : 0;
  return (
    <section className="outcome">
      <div className="outcome-score">
        <b className={run.score == null ? "none" : ""}>{run.score ?? "—"}</b>
        <span>{run.score != null ? run.label : { interrupted: "批准后才匹配", rejected: "筛掉了，没有匹配", running: "匹配完才有分数", failed: "运行失败，没有分数" }[run.status as string] ?? "没有证据分"}</span>
      </div>
      {c && total > 0 && <>
        <span className="prow-bar" aria-hidden="true">
          <span className="good" style={{ width: `${(100 * c.direct) / total}%` }} />
          <span className="warn" style={{ width: `${(100 * c.related) / total}%` }} />
          <span className="bad" style={{ width: `${(100 * c.insufficient) / total}%` }} />
        </span>
        <span className="muted small">满足 {c.direct} · 部分 {c.related} · 缺 {c.insufficient}
          {run.required_total ? ` · 必需 ${run.required_covered}/${run.required_total} 有证据` : ""}</span>
      </>}
      <dl className="kv">
        <dt>筛选</dt><dd>{label(DECISION, run.decision)}</dd>
        {run.versions.model ? <><dt>模型</dt><dd className="mono small">{String(run.versions.model)}{run.versions.provider ? ` · ${run.versions.provider}` : ""}</dd></> : null}
      </dl>
      <div className="row">
        <Link className="button" to={`/postings/${run.posting_id}`}>看岗位和逐条依据</Link>
        {run.has_report && <button onClick={async () => setReport(await api.report(run.id))}>查看报告</button>}
      </div>
      {report !== null && <Modal title="匹配报告（Markdown）" onClose={() => setReport(null)}><pre className="report">{report}</pre></Modal>}
    </section>
  );
}

function Timeline({ run, events }: { run: RunDetail; events: LiveEvent[] }) {
  if (events.length) {
    return (
      <ol className="steps" aria-live="polite">
        {events.map((e, i) => (
          <li key={i}>
            <i className={`dot ${e.node === "match_one" ? VERDICT_TONE[e.verdict ?? ""] ?? "none" : "good"}`} aria-hidden="true" />
            <span><b>{label(NODE, e.node)}</b>{describe(e) && <span className="muted"> · {describe(e)}</span>}</span>
            <span className="t">{e.at ? new Date(e.at).toLocaleTimeString("zh-CN") : ""}</span>
          </li>
        ))}
      </ol>
    );
  }
  if (!run.trace.length) return <Empty>还没有节点完成</Empty>;
  const byId = new Map(run.matches.map((m) => [m.requirement_id, m]));
  return (
    <ol className="steps">
      {run.trace.map((step, i) => {
        const m = step.requirement ? byId.get(step.requirement) : undefined;
        const tone = m ? VERDICT_TONE[m.verdict ?? ""] ?? "none" : "good";
        return (
          <li key={i} style={{ "--i": Math.min(i, 30) } as CSSProperties}>
            <i className={`dot ${tone}`} aria-hidden="true" />
            <span><b>{label(NODE, step.node)}</b>
              {m && <span className="muted"> · {m.text}</span>}
              {m && <span className={`v ${tone}`}> {label(VERDICT, m.verdict ?? "error")}</span>}</span>
            <span className="t">{step.seconds != null ? (step.seconds < 0.1 ? "<0.1 秒" : `${step.seconds.toFixed(1)} 秒`) : ""}</span>
          </li>
        );
      })}
    </ol>
  );
}

function describe(e: LiveEvent) {
  switch (e.node) {
    case "extract": return `提取出 ${e.requirements ?? 0} 条要求`;
    case "decide": return `筛选：${label(DECISION, e.decision)}`;
    case "match_one": return `${e.text ?? ""} · ${label(VERDICT, e.verdict ?? "error")}`;
    case "summarize": return e.score != null ? `${e.score} 分（${e.label}）` : "";
    case "__interrupt__": return e.question ?? "";
    case "__resume__": return e.approved ? "你批准了继续" : e.approved === false ? "你选择放弃" : "从断点重试";
    case "human_review": return e.approved ? "已批准" : "未批准";
    default: return "";
  }
}
