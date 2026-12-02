import { type CSSProperties, useMemo } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, type RunBrief } from "../api";
import { useData } from "../hooks";
import { Empty, ErrorBox, Loading } from "../components";
import { duration, formatTime } from "../labels";

// Same colours as everywhere: green finished, amber waiting for you, red stopped; only a run that is
// really running pulses.
const STATE: Record<string, { tone: string; text: string }> = {
  done: { tone: "good", text: "已完成" }, interrupted: { tone: "warn", text: "等你确认" },
  rejected: { tone: "bad", text: "已筛掉" }, failed: { tone: "bad", text: "失败" }, running: { tone: "live", text: "运行中" },
};
const FILTERS = [
  { key: "", label: "全部" }, { key: "interrupted", label: "等你确认" }, { key: "done", label: "已完成" },
  { key: "rejected", label: "已筛掉" }, { key: "running", label: "运行中" }, { key: "failed", label: "失败" },
];

export default function Runs() {
  const runs = useData(() => api.runs());
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "";
  const all = runs.data ?? [];
  const count = (key: string) => (key ? all.filter((r) => r.status === key).length : all.length);
  const rows = useMemo(() => all.filter((r) => !status || r.status === status), [all, status]);

  return (
    <div className="plist">
      <header className="plist-head">
        <div>
          <h1>Agent 运行</h1>
          <p>{all.length ? `最近 ${all.length} 次运行：${count("done")} 次完成，${count("interrupted")} 次停在检查点等你，${count("rejected")} 次被筛掉。` : ""}
            每次运行是一个 LangGraph 线程，检查点存在 PostgreSQL，暂停或失败的运行可以从断点继续。</p>
        </div>
      </header>
      <div className="plist-tools">
        <div className="plist-filters" role="tablist" aria-label="按状态筛选">
          {FILTERS.map((f) => (
            <button key={f.key} role="tab" aria-selected={status === f.key} className={status === f.key ? "on" : ""}
                    onClick={() => setParams(f.key ? { status: f.key } : {})}>
              {f.key && <i className={`dot ${STATE[f.key].tone}`} aria-hidden="true" />}
              {f.label}<span className="n">{count(f.key)}</span>
            </button>
          ))}
        </div>
      </div>
      <ErrorBox error={runs.error} />
      {runs.loading && !runs.data ? <Loading /> : rows.length
        ? <ol className="plist-rows">{rows.map((r, i) => <RunRow key={r.id} r={r} index={i} />)}</ol>
        : <Empty>{status ? "没有这个状态的运行" : "还没有运行：在岗位页点「运行 Agent」，或在命令行跑 cn-agent run --pending"}</Empty>}
    </div>
  );
}

function RunRow({ r, index }: { r: RunBrief; index: number }) {
  const state = STATE[r.status] ?? { tone: "none", text: r.status };
  const c = r.counts;
  const total = c ? c.direct + c.related + c.insufficient + c.error : 0;
  const line = r.note ? r.note.replace(/（\d\/\d 次一致）/, "")
    : r.status === "done" && total ? `${total} 条要求逐条匹配` + (r.required_total ? `，必需 ${r.required_covered}/${r.required_total} 有证据` : "")
    : r.status === "running" ? "正在运行，点开看实时步骤" : "";
  return (
    <li style={{ "--i": Math.min(index, 20) } as CSSProperties}>
      <Link className="prow prow-run" to={`/runs/${r.id}`}>
        <span className="prow-when"><b>{formatTime(r.started_at)}</b><small>{duration(r.started_at, r.finished_at) || "—"}</small></span>
        <span className="prow-main">
          <span className="prow-title">{r.posting_title}</span>
          {line && <span className={`prow-note ${r.note ? state.tone : "plain"}`}>{line}</span>}
          <span className="prow-id">{r.id}</span>
        </span>
        <span className={`prow-score${r.score == null ? " empty" : ""}`}>
          {r.score != null ? <><b>{r.score}</b><small>{r.label}</small></> : <b className="none">—</b>}
        </span>
        <span className={`prow-state ${state.tone}`}><i className={`dot ${state.tone}`} aria-hidden="true" />{state.text}</span>
      </Link>
    </li>
  );
}
