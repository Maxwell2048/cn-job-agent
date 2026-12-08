// The posting's evidence picture in plain words: a conclusion, a coverage chart, then every
// requirement grouped by how well the evidence covers it, each with its reasons in layers.
// Internal ids (R007, E001) never reach the screen; they are replaced by what they point at.
import { type CSSProperties, useMemo, useState } from "react";
import { STATIC_DEMO, api, type Evidence, type Match, type RunDetail } from "../api";
import { useEventStream } from "../hooks";

type Tone = "good" | "warn" | "bad" | "none";

const GROUPS: { tone: Tone; verdict: string; title: string; what: string }[] = [
  { tone: "bad", verdict: "insufficient", title: "缺少证据", what: "经历库里没找到能支持它的内容，面试或简历里要补" },
  { tone: "warn", verdict: "related", title: "部分满足", what: "有相关经历，但没完全覆盖要求的范围或限定" },
  { tone: "good", verdict: "direct", title: "已满足", what: "经历库里有直接支持的原文" },
  { tone: "none", verdict: "error", title: "没判断出来", what: "模型这一条的回答不完整，没能判断；不代表经历库里没有相关经历" },
];
const TONE_OF: Record<string, Tone> = { direct: "good", related: "warn", insufficient: "bad" };
const toneOf = (m: Match): Tone => TONE_OF[m.verdict ?? ""] ?? "none";

const AREAS: { name: string; categories: string[] }[] = [
  { name: "学历专业", categories: ["education", "certification"] },
  { name: "技术技能", categories: ["technical_skill"] },
  { name: "工作经验", categories: ["experience"] },
  { name: "岗位职责", categories: ["responsibility"] },
  { name: "其他条件", categories: ["work_authorization", "location", "other"] },
];
const IMPORTANCE_ORDER: Record<string, number> = { required: 0, unspecified: 1, preferred: 2 };

const short = (text: string, n = 24) => (text.length > n ? text.slice(0, n) + "…" : text);

/** "个人基本信息（自述事实）" + "学历 Education" -> "个人基本信息 · 学历" */
export function sourceName(e: Pick<Evidence, "project" | "section">) {
  const project = e.project.split(/[：:（(]/)[0].trim();
  const section = e.section.replace(/^我的工作\s*/, "").replace(/\s+[A-Za-z][A-Za-z0-9 &/+.,'-]*$/, "").trim();
  return section ? `${project} · ${section}` : project;
}

const fileRef = (e: Evidence) => `${e.source.split(/[\\/]/).pop()}:${e.line_start}-${e.line_end}`;

/** The model's reason with candidate ids replaced by source names and its jargon turned into plain words. */
export function readable(reason: string, evidence: Evidence[]) {
  const names = new Map(evidence.map((e) => [e.candidate_id, sourceName(e)]));
  return reason
    .replace(/E\d{3}/g, (id) => `「${names.get(id) ?? "相关经历"}」`)
    .replace(/候选人|本人/g, "你")
    .replace(/候选章节|候选材料|候选资料|当前检索资料|检索资料/g, "经历资料")
    .replace(/候选/g, "资料");
}

const firstSentence = (text: string) => short(text.split(/[。；;]/)[0] ?? text, 64);

function ordered(matches: Match[]) {
  return [...matches].sort((a, b) =>
    (IMPORTANCE_ORDER[a.importance] ?? 1) - (IMPORTANCE_ORDER[b.importance] ?? 1)
    || a.requirement_id.localeCompare(b.requirement_id));
}

// ------------------------------------------------------------------ conclusion
export function Conclusion({ run }: { run: RunDetail }) {
  const conditions = run.matches.filter((m) => m.category !== "responsibility");
  const count = (tone: Tone) => run.matches.filter((m) => toneOf(m) === tone).length;
  const strengths = ordered(conditions.filter((m) => toneOf(m) === "good")).slice(0, 3);
  const gaps = ordered(conditions.filter((m) => toneOf(m) === "bad" || toneOf(m) === "warn"))
    .sort((a, b) => (toneOf(a) === "bad" ? 0 : 1) - (toneOf(b) === "bad" ? 0 : 1)).slice(0, 3);
  const ask = ordered(conditions.filter((m) => m.questions_for_user.length && toneOf(m) !== "good"))[0];
  const missingRequired = (run.required_total ?? 0) - (run.required_covered ?? 0);

  return (
    <section className="conclusion" aria-label="匹配结论">
      <div className="conclusion-score">
        <span className="number">{run.score ?? "—"}</span>
        <span className="word">{run.label ?? ""}</span>
        <span className="hint">证据覆盖分，不是录用概率</span>
      </div>
      <div className="conclusion-text">
        <p className="lead">
          这个岗位列出 {run.matches.length} 条要求：{count("good")} 条有直接证据，{count("warn")} 条只部分满足，
          {count("bad")} 条找不到证据{count("none") ? `，${count("none")} 条模型没判断出来（不算缺证据）` : ""}。
          {run.required_total ? (missingRequired > 0
            ? ` 必需条件里有 ${missingRequired} 条没有证据。`
            : ` 必需条件 ${run.required_total} 条都找到了证据。`) : ""}
        </p>
        <ul className="conclusion-points">
          {strengths.length > 0 && <li><span className="k">你的优势</span>
            <span>{strengths.map((m) => short(m.text)).join("；")}</span></li>}
          {gaps.length > 0 && <li><span className="k">要补的</span>
            <span>{gaps.map((m) => short(m.text)).join("；")}</span></li>}
        </ul>
        {ask && <div className="conclusion-ask"><strong>需要你确认</strong>{ask.questions_for_user[0]}</div>}
      </div>
    </section>
  );
}

// ------------------------------------------------------------------ coverage chart
export function FitChart({ matches }: { matches: Match[] }) {
  const rows = [{ name: "全部要求", items: matches, total: true },
    ...AREAS.map((a) => ({ name: a.name, items: matches.filter((m) => a.categories.includes(m.category)), total: false }))
      .filter((r) => r.items.length)];
  const widest = Math.max(...rows.map((r) => r.items.length));
  return (
    <figure className="fit-chart" aria-label="各类要求的证据覆盖" style={{ margin: 0 }}>
      {rows.map((row, i) => {
        const n = (tone: Tone) => row.items.filter((m) => toneOf(m) === tone).length;
        const parts: [Tone, number][] = [["good", n("good")], ["warn", n("warn")], ["bad", n("bad")], ["none", n("none")]];
        const scale = row.total ? 100 / row.items.length : 100 / widest;
        return (
          <div key={row.name} className={`fit-row${row.total ? " total" : ""}`}>
            <span className="name">{row.name}</span>
            <div className="fit-bar" aria-hidden="true">
              {parts.filter(([, v]) => v).map(([tone, v]) => (
                <span key={tone} className={tone === "none" ? "" : tone}
                      style={{ width: `${v * scale}%`, "--i": i, background: tone === "none" ? "var(--faint)" : undefined } as CSSProperties} />
              ))}
            </div>
            <span className="counts">满足 {n("good")} · 部分 {n("warn")} · 缺 {n("bad")}</span>
          </div>
        );
      })}
      <figcaption className="fit-legend">
        <span><i style={{ background: "var(--good)" }} />已满足</span>
        <span><i style={{ background: "var(--warn)" }} />部分满足</span>
        <span><i style={{ background: "var(--bad)" }} />缺少证据</span>
        <span>每类的条长按条数比例</span>
      </figcaption>
    </figure>
  );
}

// ------------------------------------------------------------------ grouped requirements
export function GroupedRequirements({ matches, runId, onRejudged }:
  { matches: Match[]; runId?: string; onRejudged?: () => void }) {
  const duties = matches.filter((m) => m.category === "responsibility").length;
  const [showDuties, setShowDuties] = useState(false);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const shown = useMemo(() => matches.filter((m) => showDuties || m.category !== "responsibility"), [matches, showDuties]);
  const toggle = (id: string) => setOpen((s) => {
    const next = new Set(s);
    next.has(id) ? next.delete(id) : next.add(id);
    return next;
  });

  return (
    <div>
      <div className="req-toolbar">
        <span>先列要补的，再列部分满足和已满足；同一组里必需条件在前。点一条看依据。</span>
        {duties > 0 && <label className="row">
          <input type="checkbox" style={{ width: "auto" }} checked={showDuties} onChange={(e) => setShowDuties(e.target.checked)} />
          也看岗位职责（{duties} 条）
        </label>}
      </div>
      {GROUPS.map((group) => {
        const items = ordered(shown.filter((m) => (m.verdict ?? "error") === group.verdict
          || (group.verdict === "error" && !TONE_OF[m.verdict ?? ""])));
        if (!items.length) return null;
        return (
          <section key={group.verdict} className="req-group">
            <h3><span className={`dot ${group.tone}`} />{group.title}<span className="count">{items.length}</span>
              <span className="what">{group.what}</span></h3>
            {group.verdict === "error" && runId && <Rejudge runId={runId} count={items.length} onDone={onRejudged} />}
            {items.map((m, i) => (
              <RequirementRow key={m.requirement_id} m={m} index={i} open={open.has(m.requirement_id)}
                              onToggle={() => toggle(m.requirement_id)} />
            ))}
          </section>
        );
      })}
    </div>
  );
}

function RequirementRow({ m, index, open, onToggle }: { m: Match; index: number; open: boolean; onToggle: () => void }) {
  const reason = readable(m.reason || "", m.evidence);
  const sources = new Map<string, Evidence[]>();
  for (const e of m.evidence) sources.set(sourceName(e), [...(sources.get(sourceName(e)) ?? []), e]);
  const detailId = `req-${m.requirement_id}`;
  const failed = toneOf(m) === "none";

  return (
    <article className={`req-row${open ? " open" : ""}`} style={{ "--i": index } as CSSProperties} data-requirement={m.requirement_id}>
      <button className="req-head" aria-expanded={open} aria-controls={detailId} onClick={onToggle}>
        <span className={`dot ${toneOf(m)}`} aria-hidden="true" />
        <span>
          <span className="req-title">{m.text}</span>
          {failed ? <span className="req-line">没判断出来，不代表你没有这方面经历</span>
            : (m.missing_aspects[0] || reason) && <span className="req-line">
            {toneOf(m) !== "good" && m.missing_aspects[0] ? `还缺：${short(m.missing_aspects[0], 60)}` : firstSentence(reason)}
          </span>}
        </span>
        <span className="req-meta">
          {m.importance === "required" ? <span className="must">必需</span> : m.importance === "preferred" ? <span>优先</span> : null}
          <span className="chev" aria-hidden="true">›</span>
        </span>
      </button>
      {open && (
        <div className="req-detail" id={detailId}>
          {reason && <div className="layer"><span className="k">判断</span><p>{reason}</p></div>}
          {failed ? <div className="layer"><span className="k">依据</span>
            <p>这一条没有判断成功：{plainError(m.errors)}所以这里没有列出依据。这不代表经历库里没有相关经历，
              点上方的「重新判断」再试一次。</p></div>
          : <div className="layer">
            <span className="k">依据</span>
            <div>
              {sources.size ? [...sources].map(([name, quotes]) => (
                <div key={name} className={`source-block${toneOf(m) === "good" ? "" : " partial"}`}>
                  <div className="source-name">{name}<span className="file">{fileRef(quotes[0])}</span></div>
                  <ul className="source-quotes">
                    {quotes.map((q) => <li key={q.quote}>{q.quote.replace(/^\s*[-•]\s*/, "")}</li>)}
                  </ul>
                </div>
              )) : <p className="muted">经历库里没有可以引用的原文。</p>}
            </div>
          </div>}
          {m.missing_aspects.length > 0 && <div className="layer gap"><span className="k">还缺</span>
            <div>{m.missing_aspects.length === 1 ? m.missing_aspects[0]
              : <ul>{m.missing_aspects.map((x) => <li key={x}>{x}</li>)}</ul>}</div></div>}
          {m.questions_for_user.length > 0 && <div className="layer ask"><span className="k">想问你</span>
            <div>{m.questions_for_user.length === 1 ? m.questions_for_user[0]
              : <ul>{m.questions_for_user.map((x) => <li key={x}>{x}</li>)}</ul>}</div></div>}
          {m.source_quote && <div className="layer"><span className="k">JD 原句</span><p className="from-jd">{m.source_quote}</p></div>}
          {m.errors.length > 0 && <div className="layer"><span className="k">技术细节</span>
            <details><summary className="muted small">模型返回的错误</summary>
              <p className="from-jd">{m.errors.join("；")}</p></details></div>}
        </div>
      )}
    </article>
  );
}

/** Why a requirement has no verdict, in plain words; the raw message stays under 技术细节. */
function plainError(errors: string[]) {
  const text = errors.join("；");
  if (/缺少必需字段|未声明字段|JSON/.test(text)) return "模型返回的结果格式不完整（缺了依据等字段），程序没法采用，";
  if (/连续子串|引用/.test(text)) return "模型摘录的原文和经历库对不上，程序为防止编造没有采用，";
  if (/检索失败|候选章节/.test(text)) return "检索经历库时出错，";
  if (/超时|timeout|连接|connect/i.test(text)) return "调用模型超时或连接失败，";
  return "模型这一条处理失败，";
}

// ------------------------------------------------------------------ re-judge failed requirements
function Rejudge({ runId, count, onDone }: { runId: string; count: number; onDone?: () => void }) {
  const [job, setJob] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const events = useEventStream(job ? `/api/jobs/${job}/events` : null, !!job, () => {
    setJob(null);
    onDone?.();
  });
  const progress = [...events].reverse().find((e) => e.node === "rejudge");
  const failure = events.find((e) => e.node === "__error__");
  if (STATIC_DEMO) return null;

  async function start() {
    setError(null);
    try {
      setJob((await api.rejudge(runId)).job);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <div className="rejudge">
      <button className="primary" onClick={start} disabled={!!job}>
        {job ? <><span className="pulse" /> 重新判断中{progress ? ` ${progress.done}/${progress.total}` : "…"}</>
          : `重新判断这 ${count} 条`}
      </button>
      <span className="muted small">只重跑这几条，其他要求的结论不变</span>
      {(error || failure?.error) && <span className="error-text small">{error ?? failure?.error}</span>}
    </div>
  );
}
