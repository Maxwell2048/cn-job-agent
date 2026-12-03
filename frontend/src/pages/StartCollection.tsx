import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api";
import { useData } from "../hooks";
import { ErrorBox, Modal } from "../components";

const MODES = [
  { key: "auto", title: "自动", text: "模型可用且支持工具调用就用 Agent 模式，否则改用规则模式" },
  { key: "agent", title: "Agent 模式", text: "模型自己决定在哪个网站搜什么、读标题后挑选并说明理由" },
  { key: "rules", title: "规则模式", text: "按画像关键词和城市固定执行，不调用模型" },
];

export default function StartCollection({ onClose }: { onClose: () => void }) {
  const [mode, setMode] = useState("auto");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();
  const overview = useData(() => api.overview());
  const profile = overview.data?.profile;
  const social = profile?.channels.includes("social_entry");

  async function start() {
    setBusy(true);
    try {
      const { collection_id } = await api.startCollection(mode);
      navigate(`/collections/${collection_id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }

  return (
    <Modal title="采集岗位" onClose={onClose}>
      {overview.data && !profile ? (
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
        {MODES.map((m) => (
          <label key={m.key} className="requirement row" style={{ cursor: "pointer", alignItems: "flex-start" }}>
            <input type="radio" name="mode" checked={mode === m.key} onChange={() => setMode(m.key)}
                   style={{ width: "auto", marginTop: 4 }} />
            <span><strong>{m.title}</strong><div className="muted small">{m.text}</div></span>
          </label>
        ))}
      </div>
      <div className="row" style={{ justifyContent: "flex-end", marginTop: 16 }}>
        <button onClick={onClose}>取消</button>
        <button className="primary" onClick={start} disabled={busy || !profile}>{busy ? "正在开始…" : "开始采集"}</button>
      </div>
    </Modal>
  );
}
