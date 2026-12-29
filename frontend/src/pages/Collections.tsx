import { type CSSProperties, useState } from "react";
import { Link } from "react-router-dom";
import { api, type CollectionBrief } from "../api";
import { useData } from "../hooks";
import { Empty, ErrorBox, Loading } from "../components";
import { duration, formatTime } from "../labels";
import StartCollection from "./StartCollection";

const STATE: Record<string, { tone: string; text: string }> = {
  done: { tone: "good", text: "完成" }, running: { tone: "live", text: "运行中" }, failed: { tone: "bad", text: "失败" },
};

export default function Collections() {
  const collections = useData(() => api.collections());
  const [starting, setStarting] = useState(false);
  const all = collections.data ?? [];
  const saved = all.reduce((n, c) => n + (c.stats.saved ?? 0), 0);

  return (
    <div className="plist">
      <header className="plist-head">
        <div>
          <h1>采集</h1>
          <p>搜索规划 Agent 用 list_sources、search_jobs、save_jobs 三个工具，在企业官网和校招平台上按你的岗位方向和城市找岗位，
            重复的不再保存。想覆盖更多企业，在「开始采集」里选「按我的经历找」，模型读经历库推荐方向，再去找新企业；或选「按专业方向找新企业」，自己写方向。{all.length ? `一共采集 ${all.length} 次，保存了 ${saved} 个新岗位。` : ""}</p>
        </div>
        <button className="primary" onClick={() => setStarting(true)}>开始采集</button>
      </header>
      {starting && <StartCollection onClose={() => setStarting(false)} />}
      <div className="plist-tools plist-tools-plain">
        <span className="muted small">Agent 模式由模型决定去哪些来源、搜什么词；规则模式按固定关键词逐个来源搜索，模型不可用时自动改用它。</span>
      </div>
      <ErrorBox error={collections.error} />
      {collections.loading && !collections.data ? <Loading /> : all.length
        ? <ol className="plist-rows">{all.map((c, i) => <CollectionRow key={c.id} c={c} index={i} />)}</ol>
        : <Empty>还没有采集过：点「开始采集」，或在命令行跑 cn-agent collect</Empty>}
    </div>
  );
}

function CollectionRow({ c, index }: { c: CollectionBrief; index: number }) {
  const state = STATE[c.status] ?? { tone: "none", text: c.status };
  const s = c.stats;
  return (
    <li style={{ "--i": Math.min(index, 20) } as CSSProperties}>
      <Link className="prow prow-run" to={`/collections/${c.id}`}>
        <span className="prow-when"><b>{formatTime(c.started_at)}</b><small>{duration(c.started_at, c.finished_at) || "—"}</small></span>
        <span className="prow-main">
          <span className="prow-title">{c.mode.startsWith("discover") ? `校招来源发现${c.query ? `：${c.query}` : ""}`
            : c.mode.startsWith("explore") ? `按经历找岗位${c.query ? `：${c.query}` : ""}`
            : c.mode === "agent" ? "Agent 模式" : c.mode === "rules" ? "规则模式" : c.mode}</span>
          <span className="prow-meta">搜索 {s.searches ?? 0} 次 · 看到 {s.seen ?? 0} 个岗位{s.duplicates ? ` · 重复 ${s.duplicates} 个` : ""}
            {s.errors ? ` · ${s.errors} 次出错` : ""}</span>
          {c.error && <span className="prow-note bad">{c.error}</span>}
          <span className="prow-id">{c.id}</span>
        </span>
        <span className="prow-score">
          <b className={s.saved ? "" : "none"}>{s.saved ?? 0}</b><small>新岗位</small>
        </span>
        <span className={`prow-state ${state.tone}`}><i className={`dot ${state.tone}`} aria-hidden="true" />{state.text}</span>
      </Link>
    </li>
  );
}
