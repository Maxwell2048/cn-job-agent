import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, type Direction } from "../api";
import { useData, useEventStream } from "../hooks";
import { ErrorBox, Loading } from "../components";
import { formatTime } from "../labels";

/** 按我的经历找: the model reads the experiences library and proposes directions; the seeker picks
 *  some and edits their keywords; the run then finds new companies and searches every site. */
export default function ExploreTab({ onClose }: { onClose: () => void }) {
  const last = useData(() => api.directions());
  const [directions, setDirections] = useState<Direction[]>([]);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [job, setJob] = useState<string | null>(null);
  const [addToProfile, setAddToProfile] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();
  const suggestion = last.data?.suggestion ?? null;

  useEffect(() => {
    if (!suggestion) return;
    setDirections(suggestion.directions);
    setPicked(new Set(suggestion.directions.map((_, i) => i)));
  }, [suggestion]);

  const events = useEventStream(job ? `/api/jobs/${job}/events` : null, !!job, () => {
    setJob(null);
    void last.reload();
  });
  const failed = events.find((e) => e.node === "__error__")?.error;

  async function analyse() {
    setError(null);
    try {
      setJob((await api.proposeDirections()).job);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function start() {
    setBusy(true);
    setError(null);
    try {
      const chosen = directions.filter((_, i) => picked.has(i))
        .map(({ label, keywords, why }) => ({ label, keywords, why }));
      const { collection_id } = await api.explore(chosen, addToProfile);
      navigate(`/collections/${collection_id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }

  function toggle(i: number) {
    const next = new Set(picked);
    if (next.has(i)) next.delete(i); else next.add(i);
    setPicked(next);
  }

  function removeKeyword(i: number, word: string) {
    setDirections(directions.map((d, j) => (j === i ? { ...d, keywords: d.keywords.filter((k) => k !== word) } : d)));
  }

  function addKeyword(i: number, word: string) {
    const text = word.trim();
    if (!text) return;
    setDirections(directions.map((d, j) => (j === i && !d.keywords.includes(text)
      ? { ...d, keywords: [...d.keywords, text] } : d)));
  }

  const usable = directions.filter((d, i) => picked.has(i) && d.keywords.length).length;
  const analysing = job !== null;

  return (
    <>
      <p className="muted" style={{ marginTop: 0 }}>
        模型先读你的经历库，推荐适合你的岗位方向和关键词，每个方向都写明依据哪段经历。你勾选之后，它再去找招这些方向的新企业，
        核对登记它们的招聘网站，然后在所有来源里搜索。城市和不要的岗位类型按画像。
        方向选得多时大约要 15 到 20 分钟，可以关掉页面，它在后台继续。
      </p>
      <ErrorBox error={error ?? failed ?? last.error} />
      {last.loading && !last.data ? <Loading /> : analysing ? (
        <div className="collect-progress" role="status" aria-live="polite">
          <div className="collect-progress-head"><span>正在读经历库，推荐岗位方向…（有其他任务在运行时会排队）</span></div>
          <div className="collect-progress-bar indeterminate"><span /></div>
        </div>
      ) : directions.length === 0 ? null : (
        <>
          {suggestion?.stale && (
            <div className="notice warn" style={{ marginTop: 0 }}>经历库在上次分析之后改过，建议重新分析。</div>
          )}
          {directions.some((d) => d.new_keywords.length) && (
            <p className="muted small" style={{ margin: "0 0 10px" }}>绿框的词是你的画像里还没有的。点一下词可以删掉。</p>
          )}
          <ol className="direction-list">
            {directions.map((d, i) => (
              <li key={d.label} className={picked.has(i) ? "" : "off"}>
                <label className="direction-head">
                  <input type="checkbox" checked={picked.has(i)} onChange={() => toggle(i)} />
                  <strong>{d.label}</strong>
                  <span className={`tag ${d.fit === "strong" ? "auto" : "none"}`}>{d.fit === "strong" ? "很匹配" : "可以试投"}</span>
                </label>
                <p>{d.why}</p>
                <div className="direction-words">
                  {d.keywords.map((k) => (
                    <button key={k} type="button" className={d.new_keywords.includes(k) ? "new" : ""}
                            onClick={() => removeKeyword(i, k)} aria-label={`删除关键词 ${k}`}
                            title={d.new_keywords.includes(k) ? "画像里没有这个词；点一下删除" : "点一下删除"}>
                      {k}<span aria-hidden="true"> ×</span></button>
                  ))}
                  <input placeholder="加关键词，回车" aria-label={`给${d.label}加关键词`}
                         onKeyDown={(e) => {
                           if (e.key !== "Enter" || e.nativeEvent.isComposing) return;
                           addKeyword(i, e.currentTarget.value);
                           e.currentTarget.value = "";
                         }} />
                </div>
                <details>
                  <summary>依据的经历</summary>
                  <ul>{d.evidence.map((e) => <li key={e.id}>{e.project} › {e.section}</li>)}</ul>
                </details>
              </li>
            ))}
          </ol>
          <label className="row small" style={{ gap: 8, cursor: "pointer", marginTop: 12 }}>
            <input type="checkbox" checked={addToProfile} onChange={(e) => setAddToProfile(e.target.checked)}
                   style={{ width: "auto" }} />
            <span>把选中的方向加进<Link to="/profile" onClick={onClose}>求职画像</Link>，以后每次采集都搜</span>
          </label>
        </>
      )}
      <div className="row" style={{ justifyContent: "flex-end", alignItems: "center", marginTop: 16 }}>
        {suggestion && !analysing && (
          <span className="muted small" style={{ marginRight: "auto" }}>分析于 {formatTime(suggestion.created_at)}</span>
        )}
        <button onClick={onClose}>取消</button>
        {directions.length > 0 && <button onClick={analyse} disabled={analysing || busy}>重新分析</button>}
        {directions.length > 0
          ? <button className="primary" onClick={start} disabled={analysing || busy || !usable}>
              {busy ? "正在开始…" : `找这 ${usable} 个方向`}</button>
          : <button className="primary" onClick={analyse} disabled={analysing || last.loading}>
              {analysing ? "正在分析…" : "分析我的经历"}</button>}
      </div>
    </>
  );
}
