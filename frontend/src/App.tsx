import { Link, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { ThemeSwitch } from "./theme";
import { useEffect } from "react";
import { STATIC_DEMO, api } from "./api";
import { useData } from "./hooks";
import Overview from "./pages/Overview";
import Postings from "./pages/Postings";
import PostingDetail from "./pages/PostingDetail";
import Runs from "./pages/Runs";
import RunTrace from "./pages/RunTrace";
import Collections from "./pages/Collections";
import CollectionDetail from "./pages/CollectionDetail";
import Companies from "./pages/Companies";
import Profile from "./pages/Profile";
import Setup from "./pages/Setup";
import { Empty } from "./components";

const NAV = [
  { to: "/", label: "概览", end: true },
  { to: "/postings", label: "岗位" },
  { to: "/runs", label: "Agent 运行" },
  { to: "/collections", label: "采集" },
  { to: "/companies", label: "企业校招" },
  { to: "/profile", label: "画像" },
  { to: "/setup", label: "设置" },
];

export default function App() {
  const location = useLocation();
  const overview = useData(() => api.overview(), []);
  // Refresh the waiting count in the top bar whenever the page changes.
  useEffect(() => { void overview.reload(); }, [location.pathname]); // eslint-disable-line react-hooks/exhaustive-deps
  // ...and every 15 seconds, so runs finishing in the background show up without a click.
  useEffect(() => {
    const timer = window.setInterval(() => { if (!document.hidden) void overview.reload(); }, 15000);
    return () => window.clearInterval(timer);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const waiting = overview.data?.postings.review ?? 0;

  return (
    <div className="layout">
      <header className="topbar">
        <div className="topbar-inner">
          <Link to="/" className="brand">
            <img src={`${import.meta.env.BASE_URL}favicon.svg`} alt="" />国内求职 Agent
          </Link>
          <nav className="topnav" aria-label="主导航">
            {NAV.map((item) => (
              <NavLink key={item.to} to={item.to} end={item.end}
                       className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}>
                {item.label}
              </NavLink>
            ))}
          </nav>
          <div className="topbar-right">
            {waiting > 0 && (
              <Link className="waiting-pill" to="/postings?status=review">
                <span className="dot" aria-hidden="true" />{waiting}<span className="long"> 个等你确认</span>
              </Link>
            )}
            <ThemeSwitch />
          </div>
        </div>
      </header>
      <main className="main">
        {STATIC_DEMO && (
          <div className="notice warn" style={{ marginBottom: 16 }}>
            公开演示版：候选人资料是虚构的，岗位来自企业官网的公开招聘信息；所有结果由真实流水线（LangGraph + DeepSeek）预先生成，
            页面只读。完整功能请克隆 <a href="https://github.com/Maxwell2048/cn-job-agent">cn-job-agent</a> 在本机运行。
          </div>
        )}
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/postings" element={<Postings />} />
          <Route path="/postings/:id" element={<PostingDetail />} />
          <Route path="/runs" element={<Runs />} />
          <Route path="/runs/:id" element={<RunTrace />} />
          <Route path="/collections" element={<Collections />} />
          <Route path="/collections/:id" element={<CollectionDetail />} />
          <Route path="/companies" element={<Companies />} />
          <Route path="/profile" element={<Profile />} />
          <Route path="/setup" element={<Setup />} />
          <Route path="*" element={<Empty>没有这个页面</Empty>} />
        </Routes>
      </main>
    </div>
  );
}
