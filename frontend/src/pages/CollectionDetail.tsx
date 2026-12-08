import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, type CollectionDetail as Detail, type LiveEvent } from "../api";
import { useData, useEventStream } from "../hooks";
import { Empty, ErrorBox, Loading } from "../components";
import { SOURCE, duration, formatTime, label } from "../labels";

const TONE: Record<string, string> = { done: "good", running: "live", failed: "bad" };
type PlanRow = { source?: string; keyword?: string; hits?: number; in_target_city?: number };

export default function CollectionDetail() {
  const { id } = useParams();
  const collection = useData(() => api.collection(id!), [id]);
  const [streaming, setStreaming] = useState(true);
  const live = collection.data?.status === "running" && streaming;
  const events = useEventStream(`/api/collections/${id}/events`, live, () => {
    setStreaming(false);
    void collection.reload();
  });
  const c = collection.data;
  const searches = live ? events.filter((e) => e.node === "search") : [];
  const saves = live ? events.filter((e) => e.node === "save") : [];
  const plan: PlanRow[] = live ? searches : c?.plan ?? [];
  const bySource = useMemo(() => groupPlan(plan), [plan]);

  if (collection.loading && !c) return <Loading />;
  if (!c) return <ErrorBox error={collection.error ?? "没有这次采集"} />;

  const saved = live ? saves.map((e) => ({ posting_id: e.posting_id!, id: "", title: e.title ?? "", reason: "", source: e.source ?? "" }))
    : c.saved;
  const s = c.stats;
  const sourceName = (key: string) => c.source_names?.[key] ?? label(SOURCE, key);
  const mode = c.mode === "agent" ? "Agent 模式采集" : c.mode === "rules" ? "规则模式采集" : "采集";
  const tone = live ? "live" : TONE[c.status] ?? "none";

  return (
    <div className="plist">
      <header className="plist-head">
        <div>
          <div className="crumb"><Link to="/collections">采集</Link> / <span className="mono">{c.id}</span></div>
          <h1>{mode}</h1>
          <p>{formatTime(c.started_at)} 开始{c.finished_at ? `，用时 ${duration(c.started_at, c.finished_at)}` : ""}。
            {c.mode === "agent" ? "模型自己决定去哪些来源、搜什么关键词，再挑出符合方向和城市的岗位保存。"
              : "按你的岗位方向生成固定关键词，逐个来源搜索，把符合城市的岗位保存下来。"}
            重复的岗位按内容去重，不会再存一次。</p>
        </div>
        <span className={`prow-state ${tone}`}><i className={`dot ${tone}`} aria-hidden="true" />
          {live ? "采集中" : c.status === "done" ? "完成" : c.status === "failed" ? "失败" : c.status}</span>
      </header>
      <ErrorBox error={c.error || null} />
      {live && <Progress events={events} sourceName={sourceName} />}

      <div className="status-line">
        <span><span className="n">{live ? searches.length : s.searches ?? 0}</span><span className="k">次搜索</span></span>
        <span><span className="n">{s.seen ?? "—"}</span><span className="k">个岗位看过</span></span>
        <span><span className="n good">{live ? saves.length : s.saved ?? 0}</span><span className="k">个新岗位保存</span></span>
        <span><span className="n">{s.duplicates ?? 0}</span><span className="k">个已经存在</span></span>
        {s.errors ? <span><span className="n warn">{s.errors}</span><span className="k">次搜索出错</span></span> : null}
      </div>

      <div className="trace-grid">
        <section>
          <h3 className="side-h">保存的岗位<span className="count">{saved.length}</span></h3>
          {saved.length ? (
            <ol className="plist-rows" style={{ margin: 0 }}>
              {saved.map((p) => (
                <li key={p.posting_id}>
                  <Link className="prow prow-saved" to={`/postings/${p.posting_id}`}>
                    <span className="prow-main">
                      <span className="prow-title">{p.title}</span>
                      <span className="prow-meta">{sourceName(p.source)}</span>
                      {p.reason && <span className="prow-note plain">{p.reason}</span>}
                    </span>
                  </Link>
                </li>
              ))}
            </ol>
          ) : live ? <Empty>还在搜索，找到合适的岗位会马上出现在这里</Empty>
            : <Empty>这次没有新保存的岗位：看过的都已经在库里，或者不在目标城市</Empty>}
        </section>
        <section>
          <h3 className="side-h">{c.mode === "agent" ? "Agent 的工具调用" : "执行过程"}</h3>
          {live ? <Empty>采集结束后显示完整过程</Empty> : <AgentTrace detail={c} />}
        </section>
      </div>

      <section>
        <h3 className="side-h">各个来源搜到了什么<span className="count">{bySource.length} 个来源 · {plan.length} 次搜索</span></h3>
        {bySource.length ? (
          <ol className="plist-rows" style={{ margin: 0 }}>
            {bySource.map((row) => (
              <li key={row.source}>
                <div className="prow prow-source">
                  <span className="prow-main">
                    <span className="prow-title">{sourceName(row.source)}</span>
                    <span className="prow-meta">搜索 {row.searches} 次{row.errors ? ` · ${row.errors} 次出错` : ""}</span>
                  </span>
                  <span className="prow-main">
                    <span>{row.hits} 个结果{row.inCity != null ? `，${row.inCity} 个在目标城市` : ""}</span>
                    <span className="prow-meta">{row.top.length ? row.top.map(([k, n]) => `${k} ${n}`).join(" · ") : "没有搜到结果"}</span>
                  </span>
                </div>
              </li>
            ))}
          </ol>
        ) : <Empty>{live ? "正在准备第一次搜索…" : "这次没有搜索"}</Empty>}
      </section>
    </div>
  );
}

/** Where a running collection is: waiting for a worker, preparing, or searching (with how far along).
 *  Rules mode knows its searches in advance; the agent picks its own keywords, so it counts sources. */
function Progress({ events, sourceName }: { events: LiveEvent[]; sourceName: (key: string) => string }) {
  const begins = events.filter((e) => e.node === "begin");
  const begin = begins[begins.length - 1];
  const searches = events.filter((e) => e.node === "search");
  const since = begin ? events.indexOf(begin) : 0;
  const current = searches[searches.length - 1];
  const saved = events.filter((e) => e.node === "save").length;

  let done = 0;
  let total = 0;
  let unit = "";
  if (begin?.planned_searches) {
    done = searches.filter((e) => events.indexOf(e) > since).length;
    total = begin.planned_searches;
    unit = "次搜索";
  } else if (begin?.sources) {
    done = new Set(searches.filter((e) => events.indexOf(e) > since).map((e) => e.source)).size;
    total = begin.sources;
    unit = "个来源";
  }
  const pct = total ? Math.min(99, Math.round((done / total) * 100)) : null;
  const step = !events.length ? "正在连接…"
    : !begin ? "准备中：正在加载画像和招聘来源（如果有其他任务在运行，会排队等它结束）"
    : current ? `正在搜索 ${sourceName(current.source ?? "")}「${current.keyword || "全部公告"}」`
    : begin.mode === "agent" ? "模型正在规划要搜的来源和关键词…" : "开始搜索…";

  return (
    <div className="collect-progress" role="status" aria-live="polite">
      <div className="collect-progress-head">
        <span>{step}</span>
        <span className="mono">{total ? `${done} / ${total} ${unit}` : ""}{saved ? ` · 已保存 ${saved} 个` : ""}</span>
      </div>
      <div className={`collect-progress-bar${pct == null ? " indeterminate" : ""}`}
           role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct ?? undefined}>
        <span style={pct == null ? undefined : { width: `${Math.max(pct, 2)}%` }} />
      </div>
    </div>
  );
}

/** The search plan (often hundreds of rows) folded into one row per source, with its best keywords. */
function groupPlan(plan: PlanRow[]) {
  const groups = new Map<string, { source: string; searches: number; hits: number; inCity: number | null; errors: number;
                                   keywords: Map<string, number> }>();
  for (const row of plan) {
    const source = row.source ?? "";
    const g = groups.get(source) ?? { source, searches: 0, hits: 0, inCity: null, errors: 0, keywords: new Map() };
    g.searches += 1;
    g.hits += row.hits ?? 0;
    if (row.in_target_city != null) g.inCity = (g.inCity ?? 0) + row.in_target_city;
    if ("error" in row && (row as { error?: string }).error) g.errors += 1;
    if (row.keyword && row.hits) g.keywords.set(row.keyword, (g.keywords.get(row.keyword) ?? 0) + row.hits);
    groups.set(source, g);
  }
  return [...groups.values()]
    .map((g) => ({ ...g, top: [...g.keywords].sort((a, b) => b[1] - a[1]).slice(0, 5) }))
    .sort((a, b) => b.hits - a.hits);
}

function AgentTrace({ detail }: { detail: Detail }) {
  if (!detail.trace.length) return <Empty>采集完成后显示</Empty>;
  return (
    <ol className="steps">
      {detail.trace.map((step, i) => (
        <li key={i}>
          <span className="t num">{i + 1}</span>
          <span><b>{step.type === "tool_call" ? `调用 ${step.tool}` : step.type === "tool_result" ? `${step.tool} 返回`
            : step.type === "answer" ? "Agent 总结" : step.type === "fallback" ? "改用规则模式" : "规则计划"}</b>
            <span className="args">{step.args ? JSON.stringify(step.args) : step.text ?? (step.keywords ?? []).join("、")}</span></span>
        </li>
      ))}
    </ol>
  );
}
