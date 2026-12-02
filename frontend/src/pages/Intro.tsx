// The overview's introduction: what the system does, told with the user's own data. The product
// window replays the latest strong match exactly as it ran (real steps and timings, real
// requirements, real quotes); the panels below show one real example of each mechanism.
import { type CSSProperties, type ReactNode, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, type Flag, type Match, type PostingDetail, type RunDetail } from "../api";
import { useData } from "../hooks";
import { NODE } from "../labels";
import { readable, sourceName } from "./fit";

const CYCLE_MS = 15000;
const reducedMotion = () => typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

type Tone = "good" | "warn" | "bad";
const TONE: Record<string, Tone> = { direct: "good", related: "warn", insufficient: "bad" };
const VERDICT_WORD: Record<Tone, string> = { good: "已满足", warn: "部分满足", bad: "缺少证据" };

/** Restart a replay every cycle while it is on screen and the tab is visible; never with reduced motion. */
function useReplay(ref: React.RefObject<HTMLElement>) {
  const [cycle, setCycle] = useState(0);
  const [playing, setPlaying] = useState(false);
  useEffect(() => {
    if (reducedMotion() || !ref.current) return;
    let visible = true;
    const observer = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; setPlaying(visible && !document.hidden); },
                                              { threshold: 0.25 });
    observer.observe(ref.current);
    const onVisibility = () => setPlaying(visible && !document.hidden);
    document.addEventListener("visibilitychange", onVisibility);
    return () => { observer.disconnect(); document.removeEventListener("visibilitychange", onVisibility); };
  }, [ref]);
  useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => setCycle((c) => c + 1), CYCLE_MS);
    return () => window.clearInterval(timer);
  }, [playing]);
  return { cycle, animate: playing };
}

const at = (ms: number) => ({ "--t": `${ms}ms` }) as CSSProperties;

// ------------------------------------------------------------------ data
function useStory() {
  return useData(async () => {
    const matched = await api.postings({ status: "matched" });
    const best = [...matched].sort((a, b) => (b.latest_run?.score ?? 0) - (a.latest_run?.score ?? 0))[0];
    const posting = best ? await api.posting(best.id) : null;
    const runs = await api.runs();
    // Company postings make better examples than job-fair announcements; look at the latest runs of
    // postings in that state and take the best-ranked flag (lower rank first).
    const bestFlag = async (status: "screened_out" | "review", rank: (f: Flag, title: string) => number) => {
      let found = null as { run: RunDetail; flag: Flag; score: number } | null;
      const postings = (await api.postings({ status })).filter((p) => p.latest_run).slice(0, 30);
      for (const p of postings) {
        const detail = await api.run(p.latest_run!.id);
        for (const flag of detail.screening.flags ?? []) {
          const score = rank(flag, detail.posting_title);
          if (score >= 0 && (!found || score < found.score)) found = { run: detail, flag, score };
        }
        if (found?.score === 0) break;
      }
      return found;
    };
    const announcement = (title: string) => /公告|招聘会|洽谈会|简章|人才引进|校园招聘$/.test(title) ? 2 : 0;
    const rejected = await bestFlag("screened_out", (f, title) => f.severity !== "hard" || !f.quote ? -1
      : announcement(title) + (f.code === "experience" ? 0 : 1));
    const reviewed = await bestFlag("review", (f, title) => !f.code.startsWith("crosscheck_") || f.severity !== "soft" ? -1
      : announcement(title) + (/graduation_window|student_only/.test(f.code) ? 1 : 0));
    return { posting, rejected, reviewed, waiting: runs.filter((r) => r.status === "interrupted").length };
  });
}

function stepsOf(run: RunDetail) {
  const order = ["load_posting", "rule_screen", "extract", "cross_check", "match_one", "summarize", "finalize"];
  const seconds: Record<string, number> = {};
  let matched = 0;
  for (const step of run.trace) {
    seconds[step.node] = (seconds[step.node] ?? 0) + (step.seconds ?? 0);
    if (step.node === "match_one") matched += 1;
  }
  return order.filter((node) => node in seconds).map((node) => ({
    node, name: node === "match_one" ? `${NODE[node]} × ${matched}` : NODE[node] ?? node,
    seconds: seconds[node],
  }));
}

function pickRows(matches: Match[]) {
  const conditions = matches.filter((m) => m.category !== "responsibility" && TONE[m.verdict ?? ""]);
  const take = (tone: Tone, n: number) => conditions.filter((m) => TONE[m.verdict ?? ""] === tone).slice(0, n);
  const rows = [...take("good", 4), ...take("warn", 2), ...take("bad", 1)];
  return rows.sort((a, b) => a.requirement_id.localeCompare(b.requirement_id)).slice(0, 6);
}

const fmt = (s: number) => (s >= 60 ? `${Math.floor(s / 60)}分${Math.round(s % 60)}秒` : s < 0.1 ? "<0.1秒" : `${s < 10 ? s.toFixed(1) : Math.round(s)}秒`);

// ------------------------------------------------------------------ hero
export default function Intro({ waitingCount, onCollect }: { waitingCount: number; onCollect: () => void }) {
  const story = useStory();
  const data = story.data;
  return (
    <div className="intro" data-motion={reducedMotion() ? undefined : ""}>
      <section className="intro-hero">
        <h1 className="intro-title">读懂一条 JD，<br />再到你的经历里逐条找证据</h1>
        <p className="intro-lead">
          从企业官网采集 2027 校招和社招岗位。规则先挡掉年限、学历这类硬性不符，第二个模型再复核一遍，
          然后把每条要求对到你经历里的原文。拿不准的停下来，等你决定。
        </p>
        <div className="intro-actions">
          {waitingCount > 0 && <Link className="button primary" to="/postings?status=review">看等你确认的 {waitingCount} 个</Link>}
          <button onClick={onCollect}>开始采集</button>
          <Link className="button ghost" to="/postings?status=matched">看已匹配的岗位</Link>
        </div>
        {data?.posting?.latest?.matches.length ? <Replay posting={data.posting} run={data.posting.latest} />
          : <div className="replay-frame replay-empty">{story.loading ? "正在读取最近一次匹配……" : "匹配过一个岗位后，这里会回放它的完整过程"}</div>}
      </section>

      <section className="intro-section">
        <h2 className="intro-h2">每一步都能查到依据</h2>
        <div className="intro-grid">
          <Panel title="先用规则挡掉硬性不符"
                 text="工作年限、学历、院校层次、届别这类条件由程序判定，不交给模型猜。每条结论都附 JD 原句。">
            {data?.rejected ? <FlagCard flag={data.rejected.flag} title={data.rejected.run.posting_title} tone="bad" verdict="已筛掉" />
              : <Placeholder />}
          </Panel>
          <Panel title="第二个模型再核一遍"
                 text="规则放行的岗位交给复核模型列出不满足的条件。它的引用必须在 JD 里逐字找到，找不到就作废；它只能让岗位停下等你，不能直接筛掉。">
            {data?.reviewed ? <FlagCard flag={data.reviewed.flag} title={data.reviewed.run.posting_title} tone="warn" verdict="等你确认" />
              : <Placeholder />}
          </Panel>
          <Panel title="每条要求都对到原文"
                 text="匹配模型给出的每条证据都要是经历库里某一节的连续原文，程序逐字校验，所以结论可以点开核对。">
            {data?.posting?.latest ? <EvidenceCard run={data.posting.latest} /> : <Placeholder />}
          </Panel>
          <Panel title="拿不准的，停下来等你"
                 text="需要人判断的岗位会暂停在检查点，存在数据库里。你批准后从断点继续匹配，不批准就结束，不用重跑。">
            <WaitingCard count={waitingCount || data?.waiting || 0} />
          </Panel>
        </div>
      </section>
    </div>
  );
}

// ------------------------------------------------------------------ product window replay
function Replay({ posting, run }: { posting: PostingDetail; run: RunDetail }) {
  const ref = useRef<HTMLDivElement>(null);
  const { cycle, animate } = useReplay(ref);
  const steps = stepsOf(run);
  const rows = pickRows(run.matches);
  const c = run.counts ?? { direct: 0, related: 0, insufficient: 0, error: 0 };
  const total = c.direct + c.related + c.insufficient + c.error || 1;
  const stepAt = (i: number) => 500 + i * 650;
  const rowsStart = stepAt(Math.max(0, steps.findIndex((s) => s.node === "match_one")));
  const rowAt = (i: number) => rowsStart + 250 + i * 520;
  const scoreAt = rowAt(rows.length) + 300;
  const quoted = rows.findIndex((m) => m.evidence.length > 0);

  return (
    <div ref={ref} className={`replay-frame${animate ? " playing" : ""}`} aria-label={`回放：${posting.title} 的一次真实匹配`}>
      <div className="replay-bar" aria-hidden="true">
        <span /><span /><span />
        <em>{posting.company} · {posting.title}</em>
      </div>
      <div className="replay-body" key={cycle}>
        <ol className="replay-steps">
          {steps.map((s, i) => (
            <li key={s.node} className="rp-step" style={at(stepAt(i))}>
              <i className="rp-dot" /><span>{s.name}</span><span className="rp-sec">{fmt(s.seconds)}</span>
            </li>
          ))}
        </ol>
        <div className="replay-main">
          <div className="rp-in replay-title" style={at(200)}>
            <strong>{posting.title}</strong>
            <span>{posting.company} · {posting.city} · {run.matches.length} 条要求</span>
          </div>
          <ul className="replay-rows">
            {rows.map((m, i) => {
              const tone = TONE[m.verdict ?? ""] ?? "warn";
              const e = m.evidence[0];
              return (
                <li key={m.requirement_id} className="rp-in" style={at(rowAt(i))}>
                  <div className="rp-row"><i className={`dot ${tone}`} /><span className="rp-req">{m.text}</span>
                    <span className={`rp-verdict ${tone}`}>{VERDICT_WORD[tone]}</span></div>
                  {i === quoted && e && (
                    <blockquote className="rp-quote rp-clip" style={at(rowAt(i) + 350)}>
                      {e.quote.replace(/^\s*[-•]\s*/, "")}<cite>{sourceName(e)}</cite>
                    </blockquote>
                  )}
                </li>
              );
            })}
          </ul>
          <div className="replay-score rp-in" style={at(scoreAt)}>
            <span className="rp-number">{run.score}</span>
            <span className="rp-label">{run.label}</span>
            <span className="rp-bar" aria-hidden="true">
              <span className="good rp-grow" style={{ ...at(scoreAt + 150), width: `${(100 * c.direct) / total}%` }} />
              <span className="warn rp-grow" style={{ ...at(scoreAt + 250), width: `${(100 * c.related) / total}%` }} />
              <span className="bad rp-grow" style={{ ...at(scoreAt + 350), width: `${(100 * c.insufficient) / total}%` }} />
            </span>
            <span className="rp-counts">满足 {c.direct} · 部分 {c.related} · 缺 {c.insufficient}</span>
          </div>
        </div>
      </div>
      <div className="replay-foot">
        <span>这是最近一次强匹配的真实运行，步骤耗时取自运行记录</span>
        <Link to={`/postings/${posting.id}`}>打开这个岗位</Link>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ mechanism panels
function Panel({ title, text, children }: { title: string; text: string; children: ReactNode }) {
  const ref = useRef<HTMLElement>(null);
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    if (!ref.current || reducedMotion()) { setSeen(true); return; }
    const observer = new IntersectionObserver(([e]) => { if (e.isIntersecting) { setSeen(true); observer.disconnect(); } },
                                              { threshold: 0.3 });
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  return (
    <article ref={ref} className={`intro-panel${seen ? " seen" : ""}`}>
      <h3>{title}</h3>
      <p>{text}</p>
      <div className="panel-stage">{children}</div>
    </article>
  );
}

function FlagCard({ flag, title, tone, verdict }: { flag: Flag; title: string; tone: Tone; verdict: string }) {
  return (
    <div className="mini">
      <div className="mini-head"><span className="mini-title">{title}</span><span className={`rp-verdict ${tone}`}>{verdict}</span></div>
      <p className="mini-text">{flag.message.replace(/（\d\/\d 次一致）/, "")}</p>
      {flag.quote && <blockquote className="rp-quote panel-clip"><span className="mini-k">JD 原句</span>{flag.quote}</blockquote>}
    </div>
  );
}

function EvidenceCard({ run }: { run: RunDetail }) {
  const m = run.matches.find((x) => x.verdict === "direct" && x.evidence.length && x.category !== "responsibility")
    ?? run.matches.find((x) => x.evidence.length);
  if (!m) return <Placeholder />;
  const e = m.evidence[0];
  return (
    <div className="mini">
      <div className="mini-head"><span className="mini-title">{m.text}</span><span className="rp-verdict good">已满足</span></div>
      <p className="mini-text">{readable(m.reason, m.evidence).split(/[。；]/)[0]}</p>
      <blockquote className="rp-quote panel-clip"><span className="mini-k">经历原文</span>{e.quote.replace(/^\s*[-•]\s*/, "")}
        <cite>{sourceName(e)}</cite></blockquote>
    </div>
  );
}

function WaitingCard({ count }: { count: number }) {
  return (
    <div className="mini">
      <div className="mini-head"><span className="mini-title">现在有 {count} 个岗位停在检查点</span><span className="rp-verdict warn">等你确认</span></div>
      <div className="mini-steps" aria-hidden="true">
        <span className="done">规则筛选</span><span className="done">复核</span><span className="wait">等你确认</span><span>逐条匹配</span><span>出报告</span>
      </div>
      <div className="mini-actions"><Link className="button" to="/postings?status=review">去处理</Link></div>
    </div>
  );
}

const Placeholder = () => <div className="mini mini-empty">还没有这类例子</div>;
