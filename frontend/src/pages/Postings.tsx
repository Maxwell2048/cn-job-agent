import { type CSSProperties, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, type PostingBrief } from "../api";
import { useData } from "../hooks";
import { Empty, ErrorBox, Loading, Modal } from "../components";
import { CHANNEL, label } from "../labels";
import BatchRun from "./BatchRun";

type Status = "" | "review" | "running" | "matched" | "new" | "screened_out" | "failed";
const FILTERS: { key: Status; label: string; empty: string }[] = [
  { key: "", label: "全部", empty: "还没有岗位：开始一次采集，或者添加一条 JD" },
  { key: "review", label: "等你确认", empty: "没有停下来等你的岗位" },
  { key: "running", label: "正在运行", empty: "现在没有在运行的岗位" },
  { key: "matched", label: "已匹配", empty: "还没有匹配完的岗位" },
  { key: "new", label: "还没运行", empty: "所有岗位都已经运行过" },
  { key: "screened_out", label: "已筛掉", empty: "没有被筛掉的岗位" },
  { key: "failed", label: "失败", empty: "没有失败的运行" },
];

// Status colours follow the rest of the site: green done, amber waiting for you, red stopped.
const STATE: Record<string, { tone: string; text: string }> = {
  matched: { tone: "good", text: "已匹配" }, review: { tone: "warn", text: "等你确认" },
  screened_out: { tone: "bad", text: "已筛掉" }, failed: { tone: "bad", text: "失败" }, new: { tone: "none", text: "还没运行" },
  running: { tone: "none", text: "正在运行" },
};

export default function Postings() {
  const [params, setParams] = useSearchParams();
  const status = (params.get("status") ?? "") as Status;
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<"score" | "newest">("score");
  const postings = useData(() => api.postings({}));
  const adding = params.get("add") === "1";
  const all = postings.data ?? [];
  const count = (key: Status) => (key ? all.filter((p) => p.status === key).length : all.length);

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = all.filter((p) => (!status || p.status === status)
      && (!q || [p.title, p.company, p.city].some((v) => v?.toLowerCase().includes(q))));
    return sort === "score"
      ? [...list].sort((a, b) => (b.latest_run?.score ?? -1) - (a.latest_run?.score ?? -1) || b.id - a.id)
      : [...list].sort((a, b) => b.id - a.id);
  }, [all, status, query, sort]);

  const setParam = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value); else next.delete(key);
    setParams(next);
  };
  const filter = FILTERS.find((f) => f.key === status) ?? FILTERS[0];

  return (
    <div className="plist">
      <header className="plist-head">
        <div>
          <h1>岗位</h1>
          <p>{all.length ? `${all.length} 个岗位，${count("matched")} 个已匹配，${count("review")} 个停下来等你确认。` : "采集或添加的岗位都在这里。"}
            分数是证据覆盖分，只说明经历库里找到了多少证据，不是录用概率。</p>
        </div>
        <button className="primary" onClick={() => setParam("add", "1")}>添加 JD</button>
      </header>
      <BatchRun onProgress={() => void postings.reload()} />
      {adding && <AddPosting onClose={() => setParam("add", "")} onAdded={() => void postings.reload()} />}

      <div className="plist-tools">
        <div className="plist-filters" role="tablist" aria-label="按状态筛选">
          {FILTERS.filter((f) => f.key !== "running" || count("running") > 0 || status === "running").map((f) => (
            <button key={f.key} role="tab" aria-selected={status === f.key} className={status === f.key ? "on" : ""}
                    onClick={() => setParam("status", f.key)}>
              {f.key && <i className={`dot ${STATE[f.key]?.tone ?? "none"}`} aria-hidden="true" />}
              {f.label}<span className="n">{count(f.key)}</span>
            </button>
          ))}
        </div>
        <div className="plist-search">
          <input placeholder="搜索岗位、公司、城市" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="搜索岗位" />
          <select value={sort} onChange={(e) => setSort(e.target.value as "score" | "newest")} aria-label="排序">
            <option value="score">按证据分数</option>
            <option value="newest">最新添加</option>
          </select>
        </div>
      </div>

      <ErrorBox error={postings.error} />
      {postings.loading && !postings.data ? <Loading />
        : rows.length ? <ol className="plist-rows">{rows.map((p, i) => <PostingRow key={p.id} p={p} index={i} />)}</ol>
        : <Empty>{query ? `没有符合"${query}"的岗位` : filter.empty}</Empty>}
    </div>
  );
}

function PostingRow({ p, index }: { p: PostingBrief; index: number }) {
  const run = p.latest_run;
  const state = STATE[p.status] ?? STATE.new;
  const c = run?.counts;
  const total = c ? c.direct + c.related + c.insufficient + c.error : 0;
  const note = run?.note && (p.status === "review" || p.status === "screened_out") ? run.note : "";
  return (
    <li style={{ "--i": Math.min(index, 20) } as CSSProperties}>
      <Link className="prow" to={`/postings/${p.id}`}>
        <span className="prow-score">
          {run?.score != null ? <><b>{run.score}</b><small>{run.label}</small></> : <b className="none">—</b>}
        </span>
        <span className="prow-main">
          <span className="prow-title">{p.title}</span>
          <span className="prow-meta">{[p.company || "未填公司", shortCities(p.city), label(CHANNEL, p.channel)].filter(Boolean).join(" · ")}</span>
          {note && <span className={`prow-note ${state.tone}`}>{note.replace(/（\d\/\d 次一致）/, "")}</span>}
        </span>
        <span className="prow-cover" aria-label={c ? `满足 ${c.direct}，部分 ${c.related}，缺 ${c.insufficient}` : undefined}>
          {c && total > 0 ? <>
            <span className="prow-bar" aria-hidden="true">
              <span className="good" style={{ width: `${(100 * c.direct) / total}%` }} />
              <span className="warn" style={{ width: `${(100 * c.related) / total}%` }} />
              <span className="bad" style={{ width: `${(100 * c.insufficient) / total}%` }} />
            </span>
            <small>{run?.required_total ? `必需 ${run.required_covered}/${run.required_total} 有证据` : `${total} 条要求`}</small>
          </> : <small className="faint">{{ new: "还没运行", review: "你确认后才匹配", screened_out: "筛掉了，不匹配",
                                          failed: "运行失败", running: "正在筛选和匹配…" }[p.status as string] ?? "没有匹配"}</small>}
        </span>
        <span className={`prow-state ${state.tone}`}><i className={`dot ${state.tone}`} aria-hidden="true" />{state.text}</span>
      </Link>
    </li>
  );
}

function AddPosting({ onClose, onAdded }: { onClose: () => void; onAdded: () => void }) {
  const [form, setForm] = useState({ text: "", title: "", company: "", city: "", url: "", channel: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [key]: e.target.value });

  async function submit(run: boolean) {
    setBusy(true);
    setError(null);
    try {
      const { posting, created } = await api.addPosting(form);
      onAdded();
      if (run) {
        const { run_id } = await api.startRun(posting.id);
        navigate(`/runs/${run_id}`);
      } else {
        navigate(`/postings/${posting.id}`);
      }
      if (!created) setError("这个 JD 已经存在，已打开原来的岗位");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }

  return (
    <Modal title="添加 JD" onClose={onClose}>
      <ErrorBox error={error} />
      <div className="stack" style={{ gap: 12 }}>
        <label className="field">JD 全文（必填）
          <textarea value={form.text} onChange={set("text")} placeholder="把岗位描述和任职要求整段粘贴进来" autoFocus />
        </label>
        <div className="form-grid">
          <label className="field">岗位名称<input value={form.title} onChange={set("title")} placeholder="不填则用第一行" /></label>
          <label className="field">公司<input value={form.company} onChange={set("company")} /></label>
          <label className="field">城市<input value={form.city} onChange={set("city")} placeholder="如 深圳" /></label>
          <label className="field">渠道
            <select value={form.channel} onChange={set("channel")}>
              <option value="">自动识别</option><option value="campus">校招</option><option value="social">社招</option>
            </select>
          </label>
        </div>
        <label className="field">原文链接<input value={form.url} onChange={set("url")} placeholder="https://" /></label>
      </div>
      <div className="row" style={{ justifyContent: "flex-end", marginTop: 16 }}>
        <button onClick={onClose}>取消</button>
        <button onClick={() => submit(false)} disabled={busy || form.text.trim().length < 20}>只保存</button>
        <button className="primary" onClick={() => submit(true)} disabled={busy || form.text.trim().length < 20}>
          保存并运行 Agent
        </button>
      </div>
    </Modal>
  );
}

/** "深圳、北京、上海、广州、成都" -> "深圳、北京、上海 等 5 地" */
function shortCities(city: string) {
  if (!city) return "";
  const parts = city.split("、");
  return parts.length > 3 ? `${parts.slice(0, 3).join("、")} 等 ${parts.length} 地` : city;
}
