import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, type PostingDetail as Detail, type RunDetail } from "../api";
import { useData } from "../hooks";
import Materials from "./Materials";
import Interview from "./Interview";
import { Conclusion, FitChart, GroupedRequirements } from "./fit";
import { Badge, Card, Empty, ErrorBox, Loading, Modal, Score, Tabs } from "../components";
import { CHANNEL, COHORT, DECISION, RUN_STATUS, SEVERITY, SOURCE, formatTime, label } from "../labels";

type Tab = "matches" | "materials" | "interview" | "screening" | "company" | "jd" | "runs";

export default function PostingDetail() {
  const { id } = useParams();
  const posting = useData(() => api.posting(id!), [id]);
  const [tab, setTab] = useState<Tab>("matches");
  const p = posting.data;

  if (posting.loading && !p) return <Loading />;
  if (!p) return <ErrorBox error={posting.error ?? "没有这个岗位"} />;
  const run = p.latest;

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <div className="muted small"><Link to="/postings">岗位</Link> / {p.id}</div>
          <h1>{p.title}</h1>
          <p>
            {p.company || "未填公司"} · {p.city || "城市未填"} · {label(CHANNEL, p.channel)} · {label(SOURCE, p.source)}
            {p.url && <> · <a href={p.url} target="_blank" rel="noreferrer">原文链接</a></>}
          </p>
        </div>
        <Actions posting={p} run={run} onChanged={() => void posting.reload()} />
      </div>
      <ErrorBox error={posting.error} />

      {run && <RunLine run={run} />}
      {run && run.matches.length > 0 && <div>
        <Conclusion run={run} />
        <FitChart matches={run.matches} />
      </div>}

      <Card>
        <Tabs<Tab> active={tab} onChange={setTab} tabs={[
          { key: "matches", label: `逐条依据${run?.matches.length ? `（${run.matches.length}）` : ""}` },
          { key: "materials", label: "申请材料" },
          { key: "interview", label: "面试准备" },
          { key: "screening", label: "筛选结果" },
          { key: "company", label: "企业校招窗口" },
          { key: "jd", label: "JD 原文" },
          { key: "runs", label: `运行记录（${p.runs.length}）` },
        ]} />
        {tab === "matches" && (run?.matches.length ? <GroupedRequirements matches={run.matches} runId={run.status === "done" ? run.id : undefined}
                                                               onRejudged={() => void posting.reload()} />
          : <Empty>{run ? "这次运行没有做证据匹配（被筛掉、等确认或失败）" : "还没有运行 Agent"}</Empty>)}
        {tab === "materials" && <Materials run={run} />}
        {tab === "interview" && <Interview run={run} />}
        {tab === "screening" && <Screening run={run} />}
        {tab === "company" && <CompanyPrograms posting={p} />}
        {tab === "jd" && <pre className="jd">{p.jd_text}</pre>}
        {tab === "runs" && <RunList posting={p} />}
      </Card>
    </div>
  );
}

function Actions({ posting, run, onChanged }: { posting: Detail; run: RunDetail | null; onChanged: () => void }) {
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [report, setReport] = useState<string | null>(null);

  async function act(work: () => Promise<{ run_id: string }>) {
    setBusy(true);
    setError(null);
    try {
      const { run_id } = await work();
      navigate(`/runs/${run_id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
      onChanged();
    }
  }

  return (
    <div className="stack" style={{ gap: 8, alignItems: "flex-end" }}>
      <div className="row">
        {run?.status === "running" && <Link className="button" to={`/runs/${run.id}`}><span className="pulse" /> 查看实时轨迹</Link>}
        {run?.status === "interrupted" && <>
          <button className="good" disabled={busy} onClick={() => act(() => api.resume(run.id, true))}>批准，继续匹配</button>
          <button className="danger" disabled={busy} onClick={() => act(() => api.resume(run.id, false))}>放弃</button>
        </>}
        {run?.status === "failed" && <button disabled={busy} onClick={() => act(() => api.resume(run.id, null))}>从断点重试</button>}
        {run?.has_report && <button onClick={async () => setReport(await api.report(run.id))}>查看报告</button>}
        {(!run || ["done", "rejected", "failed"].includes(run.status)) && (
          <button className={run ? "" : "primary"} disabled={busy}
                  onClick={() => act(() => api.startRun(posting.id, { force: run?.status === "rejected" }))}>
            {run ? (run.status === "rejected" ? "强制匹配" : "重新运行") : "运行 Agent"}
          </button>
        )}
      </div>
      <ErrorBox error={error} />
      {report !== null && <Modal title="匹配报告（Markdown）" onClose={() => setReport(null)}><pre className="report">{report}</pre></Modal>}
    </div>
  );
}

/** One line about the latest run; the numbers themselves are in the conclusion below. */
function RunLine({ run }: { run: RunDetail }) {
  const flags = (run.screening.flags ?? []).filter((f) => f.severity !== "info");
  return (
    <div className="row muted small" style={{ gap: 10 }}>
      <Badge value={run.status}>{label(RUN_STATUS, run.status)}</Badge>
      {run.decision && <span>筛选：{label(DECISION, run.decision)}</span>}
      <span>{formatTime(run.started_at)}</span>
      <Link to={`/runs/${run.id}`}>看这次运行的步骤</Link>
      {run.status !== "done" && flags.length > 0 && <span style={{ color: "var(--warn)" }}>{flags[0].message}</span>}
    </div>
  );
}

function Screening({ run }: { run: RunDetail | null }) {
  const flags = run?.screening.flags ?? [];
  if (!run) return <Empty>还没有运行 Agent</Empty>;
  if (!flags.length) return <Empty>没有需要注意的条件</Empty>;
  return (
    <div className="table-wrap">
      <table>
        <thead><tr><th>级别</th><th>说明</th><th>JD 原文</th></tr></thead>
        <tbody>
          {flags.map((f, i) => (
            <tr key={i}>
              <td><Badge value={f.severity}>{label(SEVERITY, f.severity)}</Badge></td>
              <td>{f.message}</td>
              <td className="muted small">{f.quote || "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function CompanyPrograms({ posting }: { posting: Detail }) {
  const company = posting.company_detail;
  if (!company) return <Empty>这个岗位没有关联到已收录的企业</Empty>;
  return (
    <div className="stack" style={{ gap: 10 }}>
      <div className="muted">{company.name} · 渠道 {company.portal || "—"}</div>
      {company.programs.length ? company.programs.map((program) => (
        <article key={program.title} className="requirement">
          <h3><Badge value={program.verdict}>{label(COHORT, program.verdict)}</Badge>{program.title}</h3>
          <p className="reason">{program.verdict_reason}</p>
          <dl className="kv" style={{ marginTop: 8 }}>
            <dt>毕业窗口</dt><dd>{program.window_text || "—"}</dd>
            <dt>状态</dt><dd>{program.status_text || "—"}</dd>
            {program.apply_limit && <><dt>投递限制</dt><dd>{program.apply_limit}</dd></>}
            {program.requirements.length > 0 && <><dt>条件</dt><dd>{program.requirements.join("；")}</dd></>}
          </dl>
        </article>
      )) : <Empty>没有收录校招窗口</Empty>}
    </div>
  );
}

function RunList({ posting }: { posting: Detail }) {
  if (!posting.runs.length) return <Empty>还没有运行</Empty>;
  return (
    <table>
      <thead><tr><th>运行</th><th>状态</th><th>筛选</th><th>证据覆盖</th><th>开始时间</th></tr></thead>
      <tbody>
        {posting.runs.map((r) => (
          <tr key={r.id}>
            <td><Link className="mono small" to={`/runs/${r.id}`}>{r.id}</Link></td>
            <td><Badge value={r.status}>{label(RUN_STATUS, r.status)}</Badge></td>
            <td>{label(DECISION, r.decision)}</td>
            <td><Score score={r.score} /></td>
            <td className="small muted">{formatTime(r.started_at)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

