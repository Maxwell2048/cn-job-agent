import { Link, useNavigate } from "react-router-dom";
import { useState } from "react";
import { STATIC_DEMO, api } from "../api";
import { useData } from "../hooks";
import { Badge, Card, Empty, ErrorBox, Loading, Score } from "../components";
import { CATEGORY, RUN_STATUS, VERDICT, formatTime, label } from "../labels";
import StartCollection from "./StartCollection";
import Intro from "./Intro";
import BatchRun from "./BatchRun";

export default function Overview() {
  const overview = useData(() => api.overview());
  const model = useData(() => api.model());
  const insights = useData(() => api.insights());
  const setup = useData(() => (STATIC_DEMO ? Promise.resolve(null) : api.setup().catch(() => null)));
  const todo = setup.data && !setup.data.ready
    ? Object.values(setup.data.checks).filter((c) => !c.ok && c.action !== "profile") : [];
  const navigate = useNavigate();
  const [starting, setStarting] = useState(false);

  if (overview.loading && !overview.data) return <Loading />;
  const o = overview.data;
  return (
    <div className="stack" style={{ gap: 56 }}>
      {todo.length > 0 && (
        <div className="first-run">
          <div>
            <strong>还有 {todo.length} 项设置没完成</strong>
            <p>{todo.map((c) => c.title).join("、")}。在「设置」页可以逐项处理，不需要打开命令行。</p>
          </div>
          <Link className="button primary" to="/setup">去设置</Link>
        </div>
      )}
      {o && !o.profile && todo.length === 0 && (
        <div className="first-run">
          <div>
            <strong>第一次使用：先设置求职画像</strong>
            <p>告诉 Agent 你想找什么岗位、在哪些城市、学历和工作年限。采集、筛选和简历材料都按画像来，不预设任何行业。</p>
          </div>
          <Link className="button primary" to="/profile">设置画像</Link>
        </div>
      )}
      <Intro waitingCount={o?.postings.review ?? 0} onCollect={() => setStarting(true)} />
      {starting && <StartCollection onClose={() => setStarting(false)} />}

      <section>
      <div className="work-head">
        <div>
          <h2>你的进度</h2>
          <p className="muted" style={{ margin: "4px 0 0" }}>采集到的岗位走到了哪一步，点数字直接去处理</p>
        </div>
        <div className="row">
          <button onClick={() => navigate("/postings?add=1")}>添加 JD</button>
          <button className="primary" onClick={() => setStarting(true)}>开始采集</button>
        </div>
      </div>
      <ErrorBox error={overview.error} />

      {o && (
        <div className="status-line">
          <Link to="/postings?status=review"><span className={`n${(o.postings.review ?? 0) > 0 ? " warn" : ""}`}>{o.postings.review ?? 0}</span><span className="k">等你确认</span></Link>
          {(o.postings.running ?? 0) > 0 && <Link to="/postings?status=running"><span className="n"><span className="pulse" /> {o.postings.running}</span><span className="k">正在运行</span></Link>}
          <Link to="/postings?status=matched"><span className="n good">{o.postings.matched ?? 0}</span><span className="k">已匹配</span></Link>
          <Link to="/postings?status=new"><span className="n">{o.postings.new ?? 0}</span><span className="k">还没运行</span></Link>
          <Link to="/postings?status=screened_out"><span className="n">{o.postings.screened_out ?? 0}</span><span className="k">已筛掉</span></Link>
          <Link to="/companies"><span className="n">{o.companies} / {o.programs}</span><span className="k">企业 / 校招项目</span></Link>
        </div>
      )}
      {o && <BatchRun onProgress={() => void overview.reload()} />}
      <div className="stack">
      <div className="grid grid-2">
        <Card title="语言模型">
          {model.data?.ok ? (
            <div className="stack" style={{ gap: 8 }}>
              <div className="row">
                <strong>{model.data.label}</strong>
                <span className="mono">{model.data.model}</span>
                <Badge tone={model.data.cloud ? "warn" : "good"}>{model.data.cloud ? "云端 API" : "本机"}</Badge>
              </div>
              <div className={model.data.cloud ? "notice warn" : "notice"}>{model.data.privacy}</div>
            </div>
          ) : model.data ? (
            <div className="error-box">模型不可用（{model.data.provider}）：{model.data.error}</div>
          ) : <Loading />}
        </Card>
        <Card title="求职画像" actions={<Link to="/profile">{o?.profile ? "修改" : "设置"}</Link>}>
          {o?.profile ? (
            <dl className="kv">
              <dt>岗位</dt><dd>{o.profile.roles.map((r) => r.label).join("、")}</dd>
              <dt>城市</dt><dd>{o.profile.cities.join("、")}</dd>
              <dt>渠道</dt><dd>{o.profile.channels.join("、")}</dd>
            </dl>
          ) : <Empty>还没有求职画像：先<Link to="/profile">设置想找的岗位和城市</Link></Empty>}
        </Card>
      </div>

      <div className="grid grid-2">
        <Card title="最近的 Agent 运行" actions={<Link to="/runs">全部</Link>}>
          {o?.recent_runs.length ? (
            <div className="table-wrap"><table>
              <tbody>
                {o.recent_runs.map((run) => (
                  <tr key={run.id}>
                    <td className="title-cell"><Link to={`/runs/${run.id}`}>{run.posting_title}</Link>
                      <div className="muted small">{formatTime(run.started_at)}</div></td>
                    <td><Badge value={run.status}>{label(RUN_STATUS, run.status)}</Badge></td>
                    <td className="nowrap"><Score score={run.score} compact /></td>
                  </tr>
                ))}
              </tbody>
            </table></div>
          ) : <Empty>还没有运行</Empty>}
        </Card>

        <Card title="最常缺证据的要求" actions={<span className="muted small">所有已匹配岗位合计</span>}>
          {insights.data?.top_gaps.length ? (
            <ol className="stack" style={{ gap: 6, margin: 0, paddingLeft: 20 }}>
              {insights.data.top_gaps.slice(0, 8).map((gap) => (
                <li key={gap.text}>{gap.text} <span className="muted small">× {gap.count}</span></li>
              ))}
            </ol>
          ) : <Empty>匹配过的岗位多了，这里会列出最常出现的证据缺口</Empty>}
          {insights.data && Object.keys(insights.data.by_category).length > 0 && (
            <CategoryBars data={insights.data.by_category} />
          )}
        </Card>
      </div>

      <Card title="最近的采集" actions={<Link to="/collections">全部</Link>}>
        {o?.recent_collections.length ? (
          <div className="table-wrap"><table>
            <tbody>
              {o.recent_collections.map((c) => (
                <tr key={c.id}>
                  <td><Link to={`/collections/${c.id}`} className="mono">{c.id}</Link></td>
                  <td><Badge value={c.status === "done" ? "done" : c.status}>{c.mode === "agent" ? "Agent 模式" : "规则模式"}</Badge></td>
                  <td className="muted">搜索 {c.stats.searches ?? 0} 次 · 新保存 {c.stats.saved ?? 0} 个</td>
                  <td className="muted small nowrap">{formatTime(c.started_at)}</td>
                </tr>
              ))}
            </tbody>
          </table></div>
        ) : <Empty>还没有采集过</Empty>}
      </Card>
      </div>
      </section>

      <section>
        <h2 className="intro-h2">也可以在命令行里跑</h2>
        <pre className="cli">{[
          ["cn-agent collect --mode agent", "搜索规划 Agent 选来源、搜岗位、保存新岗位"],
          ["cn-agent run --pending --limit 20", "对还没运行的岗位逐个筛选、复核、匹配"],
          ["cn-agent run --resume <运行 ID> --approve", "批准一个停在检查点的岗位，从断点继续"],
          ["cn-agent materials <运行 ID>", "按这个岗位的证据写中文简历和打招呼语"],
          ["cn-agent serve", "打开这个网页"],
        ].map(([cmd, note]) => <div key={cmd}>{cmd}  <span className="c"># {note}</span></div>)}</pre>
      </section>
    </div>
  );
}

const COLORS: Record<string, string> = { direct: "var(--good)", related: "var(--warn)", insufficient: "var(--bad)", error: "var(--muted)" };

function CategoryBars({ data }: { data: Record<string, Record<string, number | undefined>> }) {
  const rows = Object.entries(data).filter(([category]) => category !== "responsibility");
  return (
    <div className="stack" style={{ gap: 8, marginTop: 16 }}>
      {rows.map(([category, verdicts]) => {
        const total = Object.values(verdicts).reduce<number>((a, b) => a + (b ?? 0), 0);
        return (
          <div key={category}>
            <div className="row spread small"><span>{label(CATEGORY, category)}</span><span className="muted">{total}</span></div>
            <div className="verdict-bar" aria-label={`${label(CATEGORY, category)}的判断分布`}>
              {["direct", "related", "insufficient", "error"].map((v) =>
                verdicts[v] ? <span key={v} style={{ width: `${(100 * (verdicts[v] ?? 0)) / total}%`, background: COLORS[v] }}
                                    title={`${label(VERDICT, v)} ${verdicts[v]}`} /> : null)}
            </div>
          </div>
        );
      })}
      <div className="legend">
        {["direct", "related", "insufficient"].map((v) => <span key={v}><i style={{ background: COLORS[v] }} />{label(VERDICT, v)}</span>)}
      </div>
    </div>
  );
}
