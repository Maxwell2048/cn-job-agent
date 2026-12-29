import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api";
import { useData } from "../hooks";
import { ErrorBox, Modal } from "../components";
import ExploreTab from "./ExploreTab";

const MODES = [
  { key: "auto", title: "自动", text: "模型可用且支持工具调用就用 Agent 模式，否则改用规则模式" },
  { key: "agent", title: "Agent 模式", text: "模型自己决定在哪个网站搜什么、读标题后挑选并说明理由" },
  { key: "rules", title: "规则模式", text: "按画像关键词和城市固定执行，不调用模型" },
];

const DISCOVER_MODES = [
  { key: "auto", title: "自动", text: "模型可用就让它补充企业和岗位叫法，否则只用内置的行业知识" },
  { key: "agent", title: "Agent 模式", text: "模型按技能说明列出候选企业、猜招聘系统，每个猜测都去真实接口核对" },
  { key: "rules", title: "规则模式", text: "只用内置的行业知识和国聘，不调用模型" },
];

const EXAMPLES = ["食品科学校招", "计算机校招", "生物医药校招", "武汉机械校招", "全国化学材料校招"];

export default function StartCollection({ onClose }: { onClose: () => void }) {
  const [tab, setTab] = useState<"profile" | "explore" | "discover">("profile");
  const [mode, setMode] = useState("auto");
  const [request, setRequest] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();
  const overview = useData(() => api.overview());
  const profile = overview.data?.profile;
  const social = profile?.channels.includes("social_entry");
  const discover = tab === "discover";

  async function start() {
    setBusy(true);
    setError(null);
    try {
      const { collection_id } = discover ? await api.discover(request.trim(), mode) : await api.startCollection(mode);
      navigate(`/collections/${collection_id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }

  return (
    <Modal title="采集岗位" onClose={onClose}>
      <div className="setup-tabs" role="tablist" aria-label="采集方式" style={{ marginBottom: 14 }}>
        <button role="tab" aria-selected={tab === "profile"} className={tab === "profile" ? "active" : ""}
                onClick={() => setTab("profile")}>按画像采集</button>
        <button role="tab" aria-selected={tab === "explore"} className={tab === "explore" ? "active" : ""}
                onClick={() => setTab("explore")}>按我的经历找</button>
        <button role="tab" aria-selected={discover} className={discover ? "active" : ""} onClick={() => setTab("discover")}>
          按专业方向找新企业</button>
      </div>

      {tab === "explore" && profile ? <ExploreTab onClose={onClose} /> : <>
      {discover ? (
        <>
          <p className="muted" style={{ marginTop: 0 }}>
            「校招来源发现」技能会先弄清这个方向的毕业生去哪些企业、做什么岗位，再去找这些企业在哪里发校招：
            试探北森、飞书招聘上的企业站点，读官网的「加入我们」页，查国聘上正在招的单位。
            每个站点都要真实接口答复、确认属于这家企业才登记；登记后的站点以后的采集也会搜。
            城市默认用画像里的{profile?.cities.length ? `（${profile.cities.join("、")}）` : ""}，
            请求里写了城市就按请求，写「全国」不限城市。
          </p>
          <label className="stack" style={{ gap: 6 }}>
            <span className="small">想找什么方向的校招？</span>
            <input value={request} onChange={(e) => setRequest(e.target.value)} placeholder="例如：食品科学校招"
                   onKeyDown={(e) => { if (e.key === "Enter" && request.trim() && !busy) void start(); }} autoFocus />
          </label>
          <div className="row" style={{ gap: 6, flexWrap: "wrap", margin: "8px 0 14px" }}>
            {EXAMPLES.map((x) => (
              <button key={x} className="example-chip" onClick={() => setRequest(x)}>{x}</button>
            ))}
          </div>
        </>
      ) : overview.data && !profile ? (
        <div className="notice warn" style={{ marginTop: 0 }}>
          还没有求职画像，Agent 不知道该搜什么。先<Link to="/profile" onClick={onClose}>设置想找的岗位和城市</Link>。
        </div>
      ) : (
        <p className="muted" style={{ marginTop: 0 }}>
          用画像里的关键词{profile ? `（${profile.roles.map((r) => r.label).join("、")}）` : ""}
          搜索企业招聘官网、国聘和高校就业网的公开岗位接口，只保存在目标城市{profile ? `（${profile.cities.join("、")}）` : ""}
          的岗位。{social ? "画像接受社招，所以也搜社招来源。" : "画像只看校招，社招来源不搜。"}
          每个网站每秒最多请求 1 次。
        </p>
      )}
      <ErrorBox error={error} />
      <div className="stack" style={{ gap: 8 }}>
        {(discover ? DISCOVER_MODES : MODES).map((m) => (
          <label key={m.key} className="requirement row" style={{ cursor: "pointer", alignItems: "flex-start" }}>
            <input type="radio" name="mode" checked={mode === m.key} onChange={() => setMode(m.key)}
                   style={{ width: "auto", marginTop: 4 }} />
            <span><strong>{m.title}</strong><div className="muted small">{m.text}</div></span>
          </label>
        ))}
      </div>
      <div className="row" style={{ justifyContent: "flex-end", marginTop: 16 }}>
        <button onClick={onClose}>取消</button>
        <button className="primary" onClick={start} disabled={busy || !profile || (discover && !request.trim())}>
          {busy ? "正在开始…" : discover ? "开始发现" : "开始采集"}</button>
      </div>
      </>}
    </Modal>
  );
}
