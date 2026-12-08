// Run the postings nobody has run yet: the next batch of N, or all of them, one after
// another in the background. The progress survives a page reload (the events are replayed).
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { STATIC_DEMO, api } from "../api";
import { useData, useEventStream } from "../hooks";

const SIZES = [10, 20, 50];
const OUTCOME: Record<string, string> = { done: "已匹配", interrupted: "等你确认", rejected: "已筛掉", failed: "失败" };

export default function BatchRun({ onProgress }: { onProgress?: () => void }) {
  const state = useData(() => (STATIC_DEMO ? Promise.resolve(null) : api.batch()));
  const [size, setSize] = useState(20);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const key = state.data?.batch?.key ?? null;
  const events = useEventStream(key ? `/api/jobs/${key}/events` : null, !!key, () => void state.reload());

  const results = events.filter((e) => e.node === "batch_result");
  const finished = events.find((e) => e.node === "batch_done");
  const failure = events.find((e) => e.node === "__error__");
  useEffect(() => {
    if (results.length || finished) onProgress?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [results.length, !!finished]);

  if (STATIC_DEMO || !state.data) return null;
  const { batch, pending } = state.data;

  async function start(limit: number | null) {
    setBusy(true);
    setError(null);
    try {
      await api.startBatch(limit);
      await state.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function stop() {
    try {
      await api.stopBatch();
      await state.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  const counts = (finished?.counts as Record<string, number> | undefined)
    ?? results.reduce<Record<string, number>>((acc, e) => ({ ...acc, [e.status ?? ""]: (acc[e.status ?? ""] ?? 0) + 1 }), {});
  const tally = Object.entries(OUTCOME).filter(([k]) => counts[k]).map(([k, v]) => `${v} ${counts[k]}`).join(" · ");

  if (batch) {
    const current = [...events].reverse().find((e) => e.node === "batch_posting" || e.node === "batch_result");
    const done = current?.node === "batch_result" ? current.done ?? 0 : current?.done ?? 0;
    const pct = Math.min(99, Math.round((done / batch.total) * 100));
    return (
      <div className="collect-progress batch-run" role="status" aria-live="polite">
        <div className="collect-progress-head">
          <span>
            <span className="pulse" />{" "}
            {current?.node === "batch_posting"
              ? <>正在运行第 {done + 1} 个：<Link to={`/postings/${current.posting_id}`}>{current.title}</Link>{current.company ? ` · ${current.company}` : ""}</>
              : "准备运行…"}
          </span>
          <span className="mono">{done} / {batch.total}</span>
        </div>
        <div className="collect-progress-bar"><span style={{ width: `${pct}%` }} /></div>
        <div className="batch-foot">
          <span className="muted small">{tally || "逐个筛选、抽取要求、匹配证据；需要你确认的会停在「等你确认」"}</span>
          <button onClick={stop} disabled={batch.stopping}>{batch.stopping ? "当前岗位跑完就停…" : "停止"}</button>
        </div>
        {error && <p className="error-text small">{error}</p>}
      </div>
    );
  }

  if (!pending && !finished) return null;
  return (
    <div className="batch-run batch-idle">
      {finished && <p className="small" style={{ margin: 0 }}>
        {finished.stopped ? "已停止" : "这一批跑完了"}：运行了 {finished.done} 个{tally ? `，${tally}` : ""}。
        {failure?.error && <span className="error-text"> 出错：{failure.error}</span>}
      </p>}
      {pending > 0 && <div className="row">
        <span>还有 <strong>{pending}</strong> 个岗位没运行</span>
        <select value={size} onChange={(e) => setSize(Number(e.target.value))} aria-label="每批几个">
          {SIZES.filter((n) => n < pending).map((n) => <option key={n} value={n}>每批 {n} 个</option>)}
          {!SIZES.some((n) => n < pending) && <option value={pending}>每批 {pending} 个</option>}
        </select>
        <button onClick={() => start(Math.min(size, pending))} disabled={busy}>运行下一批</button>
        <button className="primary" onClick={() => start(null)} disabled={busy}>全部运行（{pending}）</button>
      </div>}
      {error && <p className="error-text small">{error}</p>}
    </div>
  );
}
