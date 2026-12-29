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
  // Sites the discovery skill registers during this run are not in source_names yet: name them from the events.
  const registeredNames = Object.fromEntries(events.filter((e) => e.node === "register" && e.key)
    .map((e) => [e.key!, e.company ?? e.key!]));
  const sourceName = (key: string) => c.source_names?.[key] ?? registeredNames[key] ?? label(SOURCE, key);
  const exploring = c.mode.startsWith("explore");
  const discovering = c.mode.startsWith("discover") || exploring;
  const mode = exploring ? `按经历找岗位${c.query ? `：${c.query}` : ""}`
    : discovering ? `校招来源发现${c.discovery?.query ? `：${c.discovery.query}` : ""}`
    : c.mode === "agent" ? "Agent 模式采集" : c.mode === "rules" ? "规则模式采集" : "采集";
  const tone = live ? "live" : TONE[c.status] ?? "none";

  return (
    <div className="plist">
      <header className="plist-head">
        <div>
          <div className="crumb"><Link to="/collections">采集</Link> / <span className="mono">{c.id}</span></div>
          <h1>{mode}</h1>
          <p>{formatTime(c.started_at)} 开始{c.finished_at ? `，用时 ${duration(c.started_at, c.finished_at)}` : ""}。
            {exploring ? "先为这些方向找新企业，核对并登记它们的招聘网站，再在所有来源里搜索，按你做过的事挑岗位。"
              : discovering ? "先找这个方向的企业在哪里发校招，逐个核对招聘接口后登记，再在新来源和国聘里搜这个方向的岗位。"
              : c.mode === "agent" ? "模型自己决定去哪些来源、搜什么关键词，再挑出符合方向和城市的岗位保存。"
              : "按你的岗位方向生成固定关键词，逐个来源搜索，把符合城市的岗位保存下来。"}
            重复的岗位按内容去重，不会再存一次。</p>
        </div>
        <span className={`prow-state ${tone}`}><i className={`dot ${tone}`} aria-hidden="true" />
          {live ? "采集中" : c.status === "done" ? "完成" : c.status === "failed" ? "失败" : c.status}</span>
      </header>
      <ErrorBox error={c.error || null} />
      {live && <Progress events={events} sourceName={sourceName} />}
      {(discovering || live) && <DiscoveryPanel detail={c} events={live ? events : []} />}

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
          <h3 className="side-h">{c.mode.endsWith("agent") ? "Agent 的工具调用" : "执行过程"}</h3>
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
  const last = [...events].reverse().find((e) => ["probe", "register", "phase", "search", "begin"].includes(e.node));
  const step = !events.length ? "正在连接…"
    : last?.node === "probe" ? `正在核对 ${last.company} 的招聘系统`
    : last?.node === "register" ? `已登记 ${last.company} 的招聘来源`
    : last?.node === "phase" ? last.text ?? ""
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

/** What the discovery skill understood, which companies it checked and which sites it kept. While it runs the
 *  probes come from the live events; afterwards from the run's record. */
function DiscoveryPanel({ detail, events }: { detail: Detail; events: LiveEvent[] }) {
  const d = detail.discovery;
  const liveProbes = events.filter((e) => e.node === "probe");
  if (!d && !liveProbes.length) return null;
  const registered = new Map((d?.registered ?? []).map((r) => [r.key, r]));
  const rows = d?.probed?.length ? d.probed.map((p) => ({ company: p.company, found: p.found }))
    : liveProbes.map((e) => ({ company: e.company ?? "", found: (e.keys ?? []).map((key) => ({ key, platform: key.split(":")[0],
      automatable: ["zhiye", "feishu"].includes(key.split(":")[0]), counts: {} as Record<string, number> })) }));
  const kept = d?.registered?.length ?? events.filter((e) => e.node === "register").length;
  return (
    <section style={{ marginBottom: 26 }}>
      {d?.field && (
        <p className="muted small" style={{ marginTop: 0 }}>
          理解的方向：<b>{d.field}</b>{d.keywords?.length ? ` · 搜索词 ${d.keywords.join("、")}` : ""}
          {` · 城市 ${d.cities?.length ? d.cities.join("、") : "不限"}`}
        </p>
      )}
      <h3 className="side-h">核对的企业<span className="count">{rows.length} 家 · 登记 {kept} 个来源</span></h3>
      <ol className="found-rows">
        {rows.map((row, i) => (
          <li key={`${row.company}-${i}`}>
            <span>{row.company}</span>
            <span className="mono">{row.found.length ? row.found.map((f, j) => {
              const r = registered.get(f.key);
              const counts = f.counts?.campus != null ? `（校招在招 ${f.counts.campus}）` : "";
              return <span key={f.key}>{j ? " · " : ""}{r && !r.automatable
                ? <>{f.key} → <a href={r.url} target="_blank" rel="noreferrer">{r.url}</a></> : `${f.key}${counts}`}</span>;
            }) : "猜测的租户名和官网都没有答复"}</span>
            {row.found.length === 0 ? <span className="tag none">没找到</span>
              : row.found.some((f) => f.automatable) ? <span className="tag auto">自动搜索</span>
              : <span className="tag manual">人工入口</span>}
          </li>
        ))}
      </ol>
      {d?.registered?.some((r) => !r.automatable) && (
        <p className="muted small">标为「人工入口」的企业用的是 Moka、hotjob 等加密或需要登录的系统，应用不去读它们，
          网址已经记下，可以自己打开看。</p>
      )}
    </section>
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
            : step.type === "answer" ? "Agent 总结" : step.type === "fallback" ? "改用规则模式" : step.type === "directions" ? "推荐方向" : "规则计划"}</b>
            <span className="args">{step.args ? JSON.stringify(step.args) : step.text ?? (step.keywords ?? []).join("、")}</span></span>
        </li>
      ))}
    </ol>
  );
}
