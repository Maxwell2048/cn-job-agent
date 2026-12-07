import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { STATIC_DEMO, api, type ModelOptions, type ModelTest, type SetupStatus } from "../api";
import { useData } from "../hooks";
import { ErrorBox, Loading } from "../components";

// First-run setup and settings in one page: what is ready, the language model, the experiences
// library and the profile. Every step that the installer can do is also a button here, so a user
// who skipped or broke one never has to open a terminal.

const ORDER = ["database", "rag_core", "embedder", "experiences", "model", "seed", "profile"] as const;
const STEP_LABEL: Record<string, string> = {
  migrate: "升级数据库", seed: "导入校招资料", index: "下载模型并入库",
};

function CheckList({ status, busy, run }: { status: SetupStatus; busy: string | null; run: (step: string) => void }) {
  return (
    <ul className="setup-checks">
      {ORDER.map((key) => {
        const c = status.checks[key];
        return (
          <li key={key} className={c.ok ? "ok" : "todo"}>
            <span className="setup-mark" aria-label={c.ok ? "已就绪" : "待处理"}>{c.ok ? "✓" : "!"}</span>
            <div className="setup-check-text">
              <strong>{c.title}</strong>
              <span className="muted small">{c.detail}</span>
            </div>
            {!c.ok && c.action && (c.action in STEP_LABEL
              ? <button disabled={busy !== null} onClick={() => run(c.action!)}>
                  {busy === c.action ? "进行中…" : STEP_LABEL[c.action]}</button>
              : c.action === "profile" ? <Link className="button" to="/profile">去设置</Link>
              : <a className="button" href={`#setup-${c.action}`}>去设置</a>)}
          </li>
        );
      })}
    </ul>
  );
}

function ModelSection({ onSaved }: { onSaved: () => void }) {
  const options = useData(() => api.modelOptions());
  const [kind, setKind] = useState<"local" | "cloud">("local");
  const [local, setLocal] = useState("");            // "base_url|model"
  const [provider, setProvider] = useState("deepseek");
  const [model, setModel] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [busy, setBusy] = useState<"save" | "test" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [test, setTest] = useState<ModelTest | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    const o: ModelOptions | null = options.data;
    if (!o) return;
    const cur = o.current;
    if (cur.ok && cur.provider === "local") {
      setKind("local");
      const hit = o.local.find((e) => e.models.some((m) => m.id === cur.model));
      if (hit) setLocal(`${hit.base_url}|${cur.model}`);
    } else if (cur.provider && cur.provider !== "local") {
      setKind("cloud");
      setProvider(cur.provider);
      setModel(cur.ok ? cur.model ?? "" : o.saved.llm_model ?? "");
      setBaseUrl(o.saved.llm_base_url ?? "");
    }
    if (!local) {
      const first = o.local.flatMap((e) => e.models.filter((m) => m.loaded).map((m) => `${e.base_url}|${m.id}`))[0];
      if (first && !(cur.ok && cur.provider === "local")) setLocal(first);
    }
  }, [options.data]); // eslint-disable-line react-hooks/exhaustive-deps

  if (options.loading && !options.data) return <Loading />;
  const o = options.data;
  if (!o) return <ErrorBox error={options.error} />;
  const chosen = o.providers.find((p) => p.key === provider);

  async function save() {
    setBusy("save"); setError(null); setTest(null); setSaved(false);
    try {
      if (kind === "local") {
        const [base_url, id] = local.split("|");
        await api.setModel({ provider: "local", model: id ?? "", base_url: base_url ?? "" });
      } else {
        await api.setModel({ provider, model, base_url: baseUrl, api_key: apiKey });
      }
      setApiKey("");
      setSaved(true);
      await options.reload();
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  async function runTest() {
    setBusy("test"); setError(null); setTest(null);
    try {
      setTest(await api.testModel());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="pf-body">
      <div className={`notice ${o.current.ok ? "" : "warn"}`}>
        {o.current.ok ? <>正在使用 <strong>{o.current.label} · {o.current.model}</strong>。{o.current.privacy}</>
          : <>还没有可用的模型：{o.current.error}</>}
      </div>
      {o.env_locked && <div className="notice warn">这次启动用环境变量 CN_LLM_PROVIDER 指定了模型，网页上不能修改。</div>}

      <div className="setup-tabs" role="tablist" aria-label="模型来源">
        <button role="tab" aria-selected={kind === "local"} className={kind === "local" ? "active" : ""}
                onClick={() => setKind("local")}>本机模型</button>
        <button role="tab" aria-selected={kind === "cloud"} className={kind === "cloud" ? "active" : ""}
                onClick={() => setKind("cloud")}>云端 API</button>
      </div>

      {kind === "local" ? (
        <div className="setup-local">
          {o.local.length === 0 ? (
            <p className="muted small">没有在本机常用端口发现模型服务（llama.cpp、Ollama、LM Studio、vLLM 等）。
              先启动模型服务，再点「重新检测」。</p>
          ) : o.local.map((e) => (
            <fieldset key={e.base_url} className="setup-endpoint">
              <legend className="mono small">{e.base_url}</legend>
              {e.models.map((m) => (
                <label key={m.id} className="pf-check">
                  <input type="radio" name="local-model" disabled={!m.loaded}
                         checked={local === `${e.base_url}|${m.id}`} onChange={() => setLocal(`${e.base_url}|${m.id}`)} />
                  <span><strong className="mono">{m.id}</strong>
                    <span className="muted small">{m.loaded ? "已加载，可以使用" : "服务里有这个模型，但还没加载"}</span></span>
                </label>
              ))}
            </fieldset>
          ))}
          <p className="muted small">本机模型：JD、画像和经历片段都不出本机。</p>
        </div>
      ) : (
        <div className="form-grid">
          <label className="field">服务商
            <select value={provider} onChange={(e) => { setProvider(e.target.value); setModel(""); setBaseUrl(""); }}>
              {o.providers.map((p) => <option key={p.key} value={p.key}>{p.label}</option>)}
            </select>
          </label>
          <label className="field">模型名（以服务商文档为准）
            <input value={model} placeholder="例如：deepseek-chat" onChange={(e) => setModel(e.target.value)} />
          </label>
          <label className="field">API key
            <input type="password" value={apiKey} autoComplete="off"
                   placeholder={chosen?.has_key ? "已保存；留空不修改" : "只保存在本机 state/settings.json"}
                   onChange={(e) => setApiKey(e.target.value)} />
          </label>
          <label className="field">接口地址（可不填）
            <input value={baseUrl} placeholder={chosen?.base_url || "https://…/v1"} onChange={(e) => setBaseUrl(e.target.value)} />
          </label>
          <p className="muted small setup-wide">云端 API：JD、求职画像和经历库片段会发送到该服务商。API key 不会出现在网页或日志里。</p>
        </div>
      )}

      <ErrorBox error={error} />
      {saved && !error && <div className="notice">已保存，下一次运行开始使用新模型；正在进行的运行不受影响。</div>}
      {test && (
        <div className="notice">
          <div>JSON 输出：{test.json.detail}</div>
          <div>工具调用：{test.tools.detail}</div>
        </div>
      )}
      <div className="row">
        <button className="primary" disabled={busy !== null || o.env_locked || (kind === "local" && !local)}
                onClick={save}>{busy === "save" ? "保存中…" : "使用这个模型"}</button>
        <button disabled={busy !== null || !o.current.ok} onClick={runTest}>
          {busy === "test" ? "测试中…（最多一分钟）" : "测试连接"}</button>
        <button disabled={busy !== null || options.loading} onClick={() => void options.reload()}>重新检测</button>
      </div>
    </div>
  );
}

function ExperiencesSection({ status, busy, run, onChange }:
  { status: SetupStatus; busy: string | null; run: (step: string) => void; onChange: (s: SetupStatus) => void }) {
  const [path, setPath] = useState(status.experiences_dir);
  const [create, setCreate] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function save() {
    setSaving(true); setError(null);
    try {
      onChange(await api.setExperiences(path, create));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="pf-body">
      <label className="field">经历库文件夹（完整路径）
        <input value={path} onChange={(e) => setPath(e.target.value)} className="mono" />
      </label>
      <label className="pf-check">
        <input type="checkbox" checked={create} onChange={(e) => setCreate(e.target.checked)} />
        <span>文件夹不存在时新建</span>
      </label>
      <p className="muted small">每个项目或经历写一个 Markdown 文件（.md），用「## 我的工作 …」这样的二级标题分节，
        写清楚你做了什么、用了什么、结果如何。匹配时每条证据都会引用这些原文，所以只写真实、能核对的内容。
        改完文件后点「重新入库」。</p>
      <ErrorBox error={error} />
      <div className="row">
        <button disabled={saving || busy !== null} onClick={save}>{saving ? "保存中…" : "保存路径"}</button>
        <button className="primary" disabled={busy !== null} onClick={() => run("index")}>
          {busy === "index" ? "入库中…（第一次要下载向量模型）" : "重新入库"}</button>
      </div>
    </div>
  );
}

export default function Setup() {
  const status = useData(() => api.setup());
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  if (STATIC_DEMO) {
    return (
      <div className="plist profile-page">
        <header className="plist-head"><div><h1>设置</h1></div></header>
        <div className="notice warn">公开演示版不能修改设置。下载 Release 在本机安装后，这里可以选择模型、设置经历库并检查环境。</div>
      </div>
    );
  }
  if (status.loading && !status.data) return <Loading />;
  const s = status.data;
  if (!s) return <ErrorBox error={status.error} />;

  async function run(step: string) {
    setBusy(step); setError(null);
    try {
      status.setData(await api.setupStep(step));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="plist profile-page">
      <header className="plist-head">
        <div>
          <h1>设置</h1>
          <p>{s.ready ? "一切就绪。在这里可以随时换模型、换经历库。"
            : "按顺序把下面几项处理好就能开始用：每一项都可以在这一页完成，不需要打开命令行。"}</p>
        </div>
        <span className="muted small mono">v{s.version}</span>
      </header>

      <section className="pf-section">
        <div className="pf-label">
          <h3>环境检查</h3>
          <p>数据库、检索核心和向量模型由安装程序准备；缺什么，旁边会有对应的按钮。</p>
        </div>
        <div className="pf-body">
          <ErrorBox error={error} />
          <CheckList status={s} busy={busy} run={run} />
          {s.ready && <div className="notice">都准备好了：回到<Link to="/">概览</Link>点「开始采集」。</div>}
        </div>
      </section>

      <section className="pf-section" id="setup-model">
        <div className="pf-label">
          <h3>语言模型</h3>
          <p>筛选、证据匹配和材料生成用这个模型。本机模型会自动检测；也可以用 DeepSeek、通义千问等云端 API。</p>
        </div>
        <ModelSection onSaved={() => void status.reload()} />
      </section>

      <section className="pf-section" id="setup-experiences">
        <div className="pf-label">
          <h3>经历库</h3>
          <p>你的项目和工作经历。匹配和简历材料只引用这里的原文，不会编造。</p>
        </div>
        <ExperiencesSection status={s} busy={busy} run={run} onChange={(x) => status.setData(x)} />
      </section>

      <section className="pf-section">
        <div className="pf-label">
          <h3>求职画像</h3>
          <p>想找的岗位方向、城市、渠道、学历和年限。</p>
        </div>
        <div className="pf-body">
          <div className="row">
            <Link className="button" to="/profile">{s.checks.profile.ok ? "修改求职画像" : "设置求职画像"}</Link>
            <span className="muted small">{s.checks.profile.detail}</span>
          </div>
        </div>
      </section>
    </div>
  );
}
