import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { STATIC_DEMO, api, type ProfileForm } from "../api";
import { useData } from "../hooks";
import { ErrorBox, Loading } from "../components";

// The search profile, edited in the browser. Nothing is filled in for a new user: the example profile
// in the repository is one person's IT search and only appears here as placeholder text.

const CHANNELS = [
  { key: "campus", title: "校招", text: "应届生校园招聘，按你的学位证书月份判断每家企业的届别窗口" },
  { key: "social_entry", title: "社招（经验不限或初级）", text: "也搜企业的社会招聘；年限要求由筛选按 JD 判断，差 2 年以内照常匹配" },
  { key: "foreign_global", title: "外企 / 出海", text: "只记录意向，目前不改变采集和筛选" },
];
const DEGREES = [["bachelor", "本科"], ["master", "硕士"], ["phd", "博士"]];
const TIERS = [["985", "985"], ["211", "211"], ["double_first_class", "双一流"], ["other", "其他"]];

/** "数据分析、BI, 商业分析" -> ["数据分析", "BI", "商业分析"] */
const split = (text: string) => text.split(/[,，、;；\n]+/).map((x) => x.trim()).filter(Boolean);
const join = (items: string[] | undefined) => (items ?? []).join("、");

interface Draft {
  roles: { key?: string; label: string; keywords: string }[];
  cities: string;
  channels: string[];
  testamur_month: string;
  cscse_cert_date: string;
  birth_date: string;
  experience_years: string;
  degree: string;
  undergrad_tier: string;
  qs_rank: string;
  exclude: { word: string; unless: string }[];
  omit: { words: string; reason: string }[];
}

const EMPTY: Draft = {
  roles: [{ label: "", keywords: "" }], cities: "", channels: ["campus"], testamur_month: "", cscse_cert_date: "",
  birth_date: "", experience_years: "0", degree: "bachelor", undergrad_tier: "other", qs_rank: "",
  exclude: [], omit: [],
};

function toDraft(p: ProfileForm | null): Draft {
  if (!p) return EMPTY;
  return {
    roles: p.roles.length ? p.roles.map((r) => ({ key: r.key, label: r.label, keywords: join(r.keywords) }))
      : EMPTY.roles,
    cities: join(p.cities), channels: p.channels, testamur_month: p.testamur_month ?? "",
    cscse_cert_date: p.cscse_cert_date ?? "", birth_date: p.birth_date ?? "",
    experience_years: String(p.experience_years ?? 0), degree: p.education?.degree ?? "bachelor",
    undergrad_tier: p.education?.undergrad_tier ?? "other",
    qs_rank: p.education?.qs_rank == null ? "" : String(p.education.qs_rank),
    exclude: p.exclude_titles.map((x) => ({ word: x.word, unless: join(x.unless) })),
    omit: p.materials_omit.map((x) => ({ words: join(x.words), reason: x.reason })),
  };
}

function toForm(d: Draft): ProfileForm {
  return {
    roles: d.roles.map((r) => ({ key: r.key, label: r.label.trim(), keywords: split(r.keywords) })),
    cities: split(d.cities), channels: d.channels, testamur_month: d.testamur_month,
    cscse_cert_date: d.cscse_cert_date, birth_date: d.birth_date,
    experience_years: Number(d.experience_years) || 0,
    education: { degree: d.degree, undergrad_tier: d.undergrad_tier, qs_rank: d.qs_rank ? Number(d.qs_rank) : null },
    exclude_titles: d.exclude.map((x) => ({ word: x.word.trim(), unless: split(x.unless) })),
    materials_omit: d.omit.map((x) => ({ words: split(x.words), reason: x.reason.trim() })),
  };
}

export default function Profile() {
  const loaded = useData(() => api.profile());
  const [draft, setDraft] = useState<Draft | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const isNew = loaded.data ? loaded.data.profile === null : false;

  useEffect(() => { if (loaded.data) setDraft(toDraft(loaded.data.profile)); }, [loaded.data]);

  if (loaded.loading && !draft) return <Loading />;
  if (!draft) return <ErrorBox error={loaded.error} />;

  const set = (patch: Partial<Draft>) => { setDraft({ ...draft, ...patch }); setSaved(false); };
  const setRow = <K extends "roles" | "exclude" | "omit">(key: K, i: number, patch: Partial<Draft[K][number]>) =>
    set({ [key]: draft[key].map((row, j) => (j === i ? { ...row, ...patch } : row)) } as Partial<Draft>);
  const removeRow = (key: "roles" | "exclude" | "omit", i: number) =>
    set({ [key]: draft[key].filter((_, j) => j !== i) } as Partial<Draft>);
  const toggleChannel = (key: string) =>
    set({ channels: draft.channels.includes(key) ? draft.channels.filter((c) => c !== key) : [...draft.channels, key] });

  async function save() {
    setSaving(true);
    setError(null);
    try {
      const result = await api.saveProfile(toForm(draft!));
      setDraft(toDraft(result.profile));
      setSaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="plist profile-page">
      <header className="plist-head">
        <div>
          <h1>求职画像</h1>
          <p>{isNew
            ? "第一次使用：先告诉 Agent 你想找什么岗位、在哪些城市。采集、筛选和简历材料都按这里的内容来，不预设任何行业。"
            : "采集按这里的岗位方向和关键词搜索，筛选按学历和经历判断，简历材料按最后两项避开你不想写的内容。"}</p>
        </div>
      </header>
      {STATIC_DEMO && <div className="notice warn">公开演示版只读：这里显示的是虚构候选人的画像，不能保存。</div>}

      <section className="pf-section">
        <div className="pf-label">
          <h3>想找的岗位</h3>
          <p>每个方向一行。关键词就是去招聘网站搜的词，也用来判断标题是否相关；多写几种常见说法。</p>
        </div>
        <div className="pf-body">
          {draft.roles.map((role, i) => (
            <div className="pf-row" key={i}>
              <label className="field">方向
                <input value={role.label} placeholder={["例如：数据分析", "例如：产品经理", "例如：财务分析"][i % 3]}
                       onChange={(e) => setRow("roles", i, { label: e.target.value })} />
              </label>
              <label className="field pf-wide">搜索关键词（用顿号或逗号隔开）
                <input value={role.keywords}
                       placeholder={["数据分析、BI、商业分析、SQL", "产品经理、产品助理、AI 产品", "财务分析、FP&A、经营分析"][i % 3]}
                       onChange={(e) => setRow("roles", i, { keywords: e.target.value })} />
              </label>
              <button className="pf-remove" aria-label={`删除方向 ${role.label || i + 1}`} disabled={draft.roles.length === 1}
                      onClick={() => removeRow("roles", i)}>删除</button>
            </div>
          ))}
          <button className="pf-add" onClick={() => set({ roles: [...draft.roles, { label: "", keywords: "" }] })}>
            + 添加一个方向</button>
        </div>
      </section>

      <section className="pf-section">
        <div className="pf-label">
          <h3>城市和渠道</h3>
          <p>只保存在这些城市的岗位；不写城市的岗位也会保留，交给筛选判断。</p>
        </div>
        <div className="pf-body">
          <label className="field">目标城市（用顿号或逗号隔开）
            <input value={draft.cities} placeholder="例如：上海、杭州、苏州" onChange={(e) => set({ cities: e.target.value })} />
          </label>
          <div className="pf-checks" role="group" aria-label="渠道">
            {CHANNELS.map((c) => (
              <label key={c.key} className="pf-check">
                <input type="checkbox" checked={draft.channels.includes(c.key)} onChange={() => toggleChannel(c.key)} />
                <span><strong>{c.title}</strong><span className="muted small">{c.text}</span></span>
              </label>
            ))}
          </div>
        </div>
      </section>

      <section className="pf-section">
        <div className="pf-label">
          <h3>学历和经历</h3>
          <p>筛选用这些判断硬性条件：届别窗口、学历门槛、院校要求和工作年限。日期只存在本机数据库里。</p>
        </div>
        <div className="pf-body form-grid">
          <label className="field">最高学位
            <select value={draft.degree} onChange={(e) => set({ degree: e.target.value })}>
              {DEGREES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </label>
          <label className="field">本科院校层次
            <select value={draft.undergrad_tier} onChange={(e) => set({ undergrad_tier: e.target.value })}>
              {TIERS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </label>
          <label className="field">学位证书月份（判断校招届别）
            <input type="month" value={draft.testamur_month} onChange={(e) => set({ testamur_month: e.target.value })} />
          </label>
          <label className="field">最高学位院校的 QS 排名（海外学历，可不填）
            <input type="number" min={1} value={draft.qs_rank} onChange={(e) => set({ qs_rank: e.target.value })} />
          </label>
          <label className="field">可计入的全职工作经验（年）
            <input type="number" min={0} max={50} value={draft.experience_years}
                   onChange={(e) => set({ experience_years: e.target.value })} />
          </label>
          <label className="field">留服认证日期（可不填）
            <input type="date" value={draft.cscse_cert_date} onChange={(e) => set({ cscse_cert_date: e.target.value })} />
          </label>
          <label className="field">出生日期（判断年龄限制，可不填）
            <input type="date" value={draft.birth_date} onChange={(e) => set({ birth_date: e.target.value })} />
          </label>
        </div>
      </section>

      <section className="pf-section">
        <div className="pf-label">
          <h3>不要的岗位类型</h3>
          <p>关键词碰巧出现在别的岗位标题里时用。比如搜"Agent"会搜到"Agent 产品经理"，不想要就写"产品经理"。
            可以加例外：写"运营"、例外"开发、工程师"，就只跳过非技术的运营岗。默认什么都不跳过。</p>
        </div>
        <div className="pf-body">
          {draft.exclude.map((x, i) => (
            <div className="pf-row" key={i}>
              <label className="field">标题含
                <input value={x.word} placeholder="例如：销售" onChange={(e) => setRow("exclude", i, { word: e.target.value })} />
              </label>
              <label className="field pf-wide">除非标题也含（可不填）
                <input value={x.unless} placeholder="例如：开发、工程师"
                       onChange={(e) => setRow("exclude", i, { unless: e.target.value })} />
              </label>
              <button className="pf-remove" onClick={() => removeRow("exclude", i)}>删除</button>
            </div>
          ))}
          <button className="pf-add" onClick={() => set({ exclude: [...draft.exclude, { word: "", unless: "" }] })}>
            + 添加一条</button>
        </div>
      </section>

      <section className="pf-section">
        <div className="pf-label">
          <h3>简历材料里不写的内容</h3>
          <p>生成简历和面试准备时，模型写了这些词就会被退回重写。适合你不想再做的工作内容，或经历里没有的东西。默认为空。</p>
        </div>
        <div className="pf-body">
          {draft.omit.map((x, i) => (
            <div className="pf-row" key={i}>
              <label className="field pf-wide">这些词不写
                <input value={x.words} placeholder="例如：实习"
                       onChange={(e) => setRow("omit", i, { words: e.target.value })} />
              </label>
              <label className="field">原因（退回时显示）
                <input value={x.reason} placeholder="例如：没有实习经历"
                       onChange={(e) => setRow("omit", i, { reason: e.target.value })} />
              </label>
              <button className="pf-remove" onClick={() => removeRow("omit", i)}>删除</button>
            </div>
          ))}
          <button className="pf-add" onClick={() => set({ omit: [...draft.omit, { words: "", reason: "" }] })}>
            + 添加一条</button>
        </div>
      </section>

      <div className="pf-actions">
        <ErrorBox error={error} />
        {saved && (
          <div className="notice pf-saved">
            已保存。{isNew ? <>下一步：回到<Link to="/">概览</Link>点「开始采集」。</> : "下次采集和运行按新画像来。"}
          </div>
        )}
        <div className="row">
          <button className="primary" disabled={saving || STATIC_DEMO} onClick={save}>{saving ? "保存中…" : "保存画像"}</button>
          <span className="muted small">命令行的 <span className="mono">cn-agent profile</span> 会用 profile.local.yaml 覆盖这里保存的内容。</span>
        </div>
      </div>
    </div>
  );
}
