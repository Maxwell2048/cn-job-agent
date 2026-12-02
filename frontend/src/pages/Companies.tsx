import { type CSSProperties, useMemo, useState } from "react";
import { api, type CompanyRow } from "../api";
import { useData } from "../hooks";
import { Empty, ErrorBox, Loading } from "../components";
import { COHORT, SECTOR, label } from "../labels";

const ORDER = ["eligible", "likely", "boundary", "conditional", "unknown", "ineligible"];
const SECTOR_ORDER = ["internet", "hardware", "bank", "soe", "foreign"];   // as in the campus handbook
// Green: you can apply; amber: check before applying; red: the window excludes you.
const TONE: Record<string, string> = {
  eligible: "good", likely: "good", boundary: "warn", conditional: "warn", unknown: "warn", ineligible: "bad",
};

export default function Companies() {
  const overview = useData(() => api.overview());
  const profileCities = overview.data?.profile?.cities ?? [];
  const [cities, setCities] = useState<string[] | null>(null);
  const [showAll, setShowAll] = useState(false);
  const selected = cities ?? profileCities;
  const companies = useData(() => api.companies(selected, showAll), [selected.join(","), showAll]);

  const grouped = useMemo(() => {
    const out: Record<string, CompanyRow[]> = {};
    for (const sector of SECTOR_ORDER) out[sector] = [];
    for (const company of companies.data ?? []) (out[company.sector] ??= []).push(company);
    return Object.entries(out).filter(([, rows]) => rows.length);
  }, [companies.data]);
  const programs = (companies.data ?? []).flatMap((c) => c.programs);
  const open = programs.filter((p) => TONE[p.verdict ?? "unknown"] === "good").length;

  const toggle = (city: string) =>
    setCities(selected.includes(city) ? selected.filter((c) => c !== city) : [...selected, city]);

  return (
    <div className="plist">
      <header className="plist-head">
        <div>
          <h1>企业校招</h1>
          <p>每个 2027 届校招项目都有毕业时间窗口，这里按你的学位证月份逐个判断能不能投。
            {programs.length ? `当前筛选下 ${companies.data?.length ?? 0} 家企业、${programs.length} 个项目，其中 ${open} 个可以投。` : ""}
            资料核对于 2026-11-21，投递前以官网公告为准。</p>
        </div>
      </header>
      <div className="plist-tools">
        <div className="plist-filters" role="group" aria-label="按城市筛选">
          {profileCities.map((city) => (
            <button key={city} aria-pressed={selected.includes(city)} className={selected.includes(city) ? "on" : ""}
                    onClick={() => toggle(city)}>{city}</button>
          ))}
        </div>
        <div className="plist-filters">
          <button aria-pressed={showAll} className={showAll ? "on" : ""} onClick={() => setShowAll(!showAll)}>
            也看不符合和其他城市的项目
          </button>
        </div>
      </div>
      <div className="fit-legend" style={{ marginTop: -10 }}>
        <span><i style={{ background: "var(--good)" }} />可以投</span>
        <span><i style={{ background: "var(--warn)" }} />投之前要核实</span>
        <span><i style={{ background: "var(--bad)" }} />窗口不包括你</span>
      </div>
      <ErrorBox error={companies.error} />
      {companies.loading && !companies.data ? <Loading /> : grouped.length === 0
        ? <Empty>没有符合条件的校招项目：试试多选几个城市，或者打开「也看不符合和其他城市的项目」</Empty> : (
          grouped.map(([sector, rows]) => {
            const items = rows.flatMap((company) => [...company.programs]
              .sort((a, b) => ORDER.indexOf(a.verdict ?? "unknown") - ORDER.indexOf(b.verdict ?? "unknown"))
              .map((program) => ({ company, program })));
            return (
              <section key={sector} className="req-group" style={{ marginTop: 6 }}>
                <h3>{label(SECTOR, sector)}<span className="count">{items.length}</span></h3>
                <ol className="plist-rows" style={{ margin: 0 }}>
                  {items.map(({ company, program }, i) => {
                    const tone = TONE[program.verdict ?? "unknown"] ?? "warn";
                    const where = program.matched_cities?.length ? program.matched_cities.join("、")
                      : program.cities.slice(0, 4).join("、");
                    return (
                      <li key={company.key + program.title} style={{ "--i": Math.min(i, 20) } as CSSProperties}>
                        <div className="prow prow-program">
                          <span className={`prow-state ${tone}`}><i className={`dot ${tone}`} aria-hidden="true" />{label(COHORT, program.verdict)}</span>
                          <span className="prow-main">
                            <span className="prow-title">{company.name}</span>
                            <span className="prow-meta">{program.title}</span>
                            {program.roles.length > 0 && <span className="prow-meta">{program.roles.slice(0, 6).join("、")}</span>}
                          </span>
                          <span className="prow-main">
                            <span>{program.window_text || "毕业窗口未写明"}</span>
                            {program.verdict_reason && <span className={`prow-note ${tone === "good" ? "plain" : tone}`} title={program.verdict_reason}>
                              {program.verdict_reason}</span>}
                          </span>
                          <span className="prow-main prow-side">
                            <span>{where || "城市未写明"}</span>
                            <span className="prow-meta">{program.status_text || "状态未知"}{program.deadline_text ? ` · 截止 ${program.deadline_text}` : ""}</span>
                            {program.sources[0] && <a href={program.sources[0].url} target="_blank" rel="noreferrer" className="prow-meta">
                              {program.sources[0].label || "官网来源"}</a>}
                          </span>
                        </div>
                      </li>
                    );
                  })}
                </ol>
              </section>
            );
          })
        )}
    </div>
  );
}
