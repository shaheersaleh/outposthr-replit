"use client";

import {
  Activity,
  AlertCircle,
  ArrowRight,
  BarChart3,
  BriefcaseBusiness,
  CalendarDays,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock3,
  FileText,
  Filter,
  Gauge,
  LayoutDashboard,
  ListChecks,
  LogOut,
  MapPin,
  Menu,
  MessageSquareText,
  MoreHorizontal,
  RefreshCw,
  Search,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Target,
  UserRound,
  UserRoundCheck,
  Zap,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { outpostHrApi } from "../lib/api";

const navItems = [
  { id: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { id: "jobs", label: "BambooHR Jobs", icon: BriefcaseBusiness },
  { id: "writebacks", label: "Writeback Drafts", icon: ListChecks },
];

const fallbackWorkspace = {
  integrationMode: "demo",
  designPrinciple:
    "Enhance BambooHR Hiring in place; do not ask HR to manage a separate daily dashboard.",
  bamboohrEndpoints: [],
  jobs: [],
  candidates: [],
  writebacks: [],
};

function initials(name = "HR") {
  return name
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase())
    .join("");
}

function formatDate(value) {
  if (!value) return "Not synced";
  return new Intl.DateTimeFormat("en", { month: "short", day: "numeric" }).format(new Date(value));
}

function scoreTone(score = 0) {
  if (score >= 85) return "excellent";
  if (score >= 72) return "good";
  if (score > 0) return "low";
  return "unscored";
}

function scoreRoute(score = 0) {
  if (score >= 85) return "Strong match";
  if (score >= 72) return "Qualified";
  if (score >= 58) return "Review";
  if (score > 0) return "Low evidence";
  return "Unscored";
}

function Button({ children, variant = "primary", className = "", ...props }) {
  return (
    <button className={`button button-${variant} ${className}`} type="button" {...props}>
      {children}
    </button>
  );
}

function Brand() {
  return (
    <div className="brand-lockup">
      <span className="brand-logo" aria-hidden="true" />
      <div>
        <div className="brand-name">OutpostHR</div>
        <div className="brand-kicker">BAMBOOHR LAYER</div>
      </div>
    </div>
  );
}

function PageHeading({ eyebrow, title, description, action }) {
  return (
    <div className="page-heading">
      <div>
        <span className="eyebrow">{eyebrow}</span>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
      {action}
    </div>
  );
}

export default function OutpostHRPage() {
  const [view, setView] = useState("dashboard");
  const [workspace, setWorkspace] = useState(fallbackWorkspace);
  const [selectedJobId, setSelectedJobId] = useState("");
  const [expandedCandidateId, setExpandedCandidateId] = useState("");
  const [minimumScore, setMinimumScore] = useState(0);
  const [query, setQuery] = useState("");
  const [sortMode, setSortMode] = useState("score-desc");
  const [loading, setLoading] = useState(true);
  const [scoring, setScoring] = useState(false);
  const [toast, setToast] = useState("");

  useEffect(() => {
    let active = true;
    outpostHrApi
      .workspace()
      .then((payload) => {
        if (!active) return;
        const data = payload.data || fallbackWorkspace;
        setWorkspace(data);
        setSelectedJobId(data.jobs?.[0]?.id || "");
        setExpandedCandidateId(data.candidates?.[0]?.id || "");
      })
      .catch(() => setToast("Backend unavailable. Start the OutpostHR API to load BambooHR data."))
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, []);

  const selectedJob = useMemo(
    () => workspace.jobs.find((job) => job.id === selectedJobId) || workspace.jobs[0],
    [workspace.jobs, selectedJobId],
  );

  const selectedCandidates = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    return workspace.candidates
      .filter((candidate) => candidate.jobId === selectedJob?.id)
      .filter((candidate) => (candidate.analysis?.overallScore || 0) >= minimumScore)
      .filter((candidate) => {
        if (!normalizedQuery) return true;
        return `${candidate.candidateName} ${candidate.email} ${candidate.status} ${candidate.source}`
          .toLowerCase()
          .includes(normalizedQuery);
      })
      .sort((a, b) => {
        if (sortMode === "score-asc") return (a.analysis?.overallScore || 0) - (b.analysis?.overallScore || 0);
        if (sortMode === "applied") return new Date(b.appliedAt) - new Date(a.appliedAt);
        return (b.analysis?.overallScore || 0) - (a.analysis?.overallScore || 0);
      });
  }, [workspace.candidates, selectedJob, minimumScore, query, sortMode]);

  const stats = useMemo(() => {
    const scores = workspace.candidates.map((candidate) => candidate.analysis?.overallScore || 0);
    return {
      jobs: workspace.jobs.length,
      candidates: workspace.candidates.length,
      strong: scores.filter((score) => score >= 85).length,
      average: scores.length ? Math.round(scores.reduce((sum, score) => sum + score, 0) / scores.length) : 0,
    };
  }, [workspace]);

  async function scoreCandidates(jobId = selectedJob?.id) {
    if (!jobId) return;
    setScoring(true);
    try {
      const payload = await outpostHrApi.scoreJob(jobId);
      const scored = payload.data?.candidates || [];
      setWorkspace((current) => ({
        ...current,
        candidates: current.candidates.map((candidate) => scored.find((item) => item.id === candidate.id) || candidate),
      }));
      setToast(`Scored ${scored.length} BambooHR candidates.`);
    } catch {
      setToast("Could not score candidates. Check the backend and try again.");
    } finally {
      setScoring(false);
    }
  }

  async function draftWriteback(candidate) {
    const body =
      candidate.analysis?.suggestedNextAction ||
      "OutpostHR recommends keeping this action drafted until HR confirms.";
    try {
      const payload = await outpostHrApi.draftWriteback({
        applicationId: candidate.id,
        writebackType: "comment",
        body,
      });
      setWorkspace((current) => ({
        ...current,
        writebacks: [payload.data, ...(current.writebacks || [])],
      }));
      setToast("Draft created. BambooHR writeback still requires HR confirmation.");
    } catch {
      setToast("Could not create the BambooHR draft.");
    }
  }

  return (
    <div className="app-shell">
      {toast ? (
        <button className="toast" onClick={() => setToast("")} type="button">
          <span><CheckCircle2 size={15} /></span>
          {toast}
        </button>
      ) : null}

      <aside className="sidebar">
        <div className="sidebar-top">
          <Brand />
          <button className="icon-button mobile-close" type="button" aria-label="Close menu">
            <ChevronDown size={18} />
          </button>
        </div>
        <nav className="nav-list" aria-label="OutpostHR navigation">
          <div className="nav-label">WORKSPACE</div>
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <button className={view === item.id ? "active" : ""} key={item.id} onClick={() => setView(item.id)} type="button">
                <Icon size={17} />
                <span>{item.label}</span>
                {item.id === "writebacks" && workspace.writebacks?.length ? <b>{workspace.writebacks.length}</b> : null}
              </button>
            );
          })}
        </nav>
        <button className="logout-button" type="button">
          <LogOut size={17} />
          Extension setup later
        </button>
      </aside>

      <div className="app-frame">
        <header className="topbar">
          <button className="icon-button menu-button" type="button" aria-label="Open menu">
            <Menu size={19} />
          </button>
          <div className="top-actions">
            <button className="icon-button" type="button" aria-label="Integration status">
              <Activity size={18} />
            </button>
            <button className="top-avatar" type="button" aria-label="HR user">
              HR
            </button>
          </div>
        </header>

        <main className="main-content">
          {loading ? (
            <div className="card page-loading">
              <RefreshCw className="spin" size={20} />
              <span>Loading OutpostHR workspace...</span>
            </div>
          ) : view === "jobs" ? (
            <JobsView
              candidates={selectedCandidates}
              draftWriteback={draftWriteback}
              expandedCandidateId={expandedCandidateId}
              minimumScore={minimumScore}
              query={query}
              scoreCandidates={scoreCandidates}
              scoring={scoring}
              selectedJob={selectedJob}
              setExpandedCandidateId={setExpandedCandidateId}
              setMinimumScore={setMinimumScore}
              setQuery={setQuery}
              setSelectedJobId={setSelectedJobId}
              setSortMode={setSortMode}
              sortMode={sortMode}
              workspace={workspace}
            />
          ) : view === "writebacks" ? (
            <WritebacksView writebacks={workspace.writebacks || []} />
          ) : (
            <DashboardView
              candidates={workspace.candidates}
              selectedJob={selectedJob}
              setSelectedJobId={setSelectedJobId}
              setView={setView}
              stats={stats}
              workspace={workspace}
            />
          )}
        </main>
      </div>
    </div>
  );
}

function DashboardView({ candidates, selectedJob, setSelectedJobId, setView, stats, workspace }) {
  const priority = [...candidates]
    .filter((candidate) => candidate.analysis)
    .sort((a, b) => (b.analysis?.overallScore || 0) - (a.analysis?.overallScore || 0))
    .slice(0, 3);

  return (
    <div className="content-wrap">
      <PageHeading
        eyebrow="BAMBOOHR HIRING LAYER"
        title="Candidate scoring, inside the existing flow."
        description={workspace.designPrinciple}
        action={<Button onClick={() => setView("jobs")}><Sparkles size={15} /> Score candidates</Button>}
      />

      <div className="status-banner">
        <span className="status-icon"><ShieldCheck size={20} /></span>
        <div>
          <strong><i className="live-dot" /> DEMO SYNC READY</strong>
          <p>BambooHR credentials remain backend-only. Writebacks stay drafted until HR confirms.</p>
        </div>
        <span className="mono">MODE · {workspace.integrationMode?.toUpperCase()}</span>
      </div>

      <div className="metrics-grid">
        <Metric tone="purple" icon={BriefcaseBusiness} label="Open BambooHR jobs" value={stats.jobs} helper="ATS openings" />
        <Metric tone="cyan" icon={UserRoundCheck} label="Candidates scored" value={stats.candidates} helper="Across selected jobs" />
        <Metric tone="red" icon={Gauge} label="Average score" value={stats.average} helper={`${stats.strong} strong matches`} />
      </div>

      <div className="dashboard-grid">
        <section className="card queue-card">
          <div className="section-title">
            <div>
              <span className="eyebrow">PRIORITY CANDIDATES</span>
              <h2>Best evidence surfaced from BambooHR.</h2>
              <p>Same Outpost queue styling, inverted for one job to many candidates.</p>
            </div>
            <button onClick={() => setView("jobs")} type="button">
              View all <ArrowRight size={14} />
            </button>
          </div>
          {priority.map((candidate) => (
            <article className="priority-job" key={candidate.id}>
              <span className="company-mark">{initials(candidate.candidateName)}</span>
              <div className="priority-copy">
                <h3>{candidate.candidateName}</h3>
                <p>{candidate.status} · {candidate.source}</p>
                <div>
                  <span>{scoreRoute(candidate.analysis?.overallScore)}</span>
                  <span>{candidate.email}</span>
                </div>
              </div>
              <div className="priority-right">
                <b><Zap size={12} /> {candidate.analysis?.overallScore}</b>
                <button
                  onClick={() => {
                    setSelectedJobId(candidate.jobId);
                    setView("jobs");
                  }}
                  type="button"
                >
                  Open <ArrowRight size={12} />
                </button>
              </div>
            </article>
          ))}
        </section>

        <section className="card activity-card">
          <div className="section-title">
            <div>
              <span className="eyebrow">BAMBOOHR API MAP</span>
              <h2>Backend-owned calls.</h2>
              <p>The extension will talk only to OutpostHR.</p>
            </div>
          </div>
          <div className="timeline">
            {workspace.bamboohrEndpoints.map((endpoint, index) => (
              <div className={`timeline-item ${index % 2 ? "timeline-purple" : "timeline-cyan"}`} key={endpoint.path}>
                <i />
                <div>
                  <strong>{endpoint.method} {endpoint.path}</strong>
                  <p>{endpoint.purpose}</p>
                  <span>{endpoint.scope}</span>
                </div>
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}

function Metric({ icon: Icon, label, value, helper, tone }) {
  return (
    <article className={`card metric-card tone-${tone}`}>
      <div>
        <span>{label}</span>
        <i><Icon size={19} /></i>
      </div>
      <strong>{value}</strong>
      <small>{helper}</small>
    </article>
  );
}

function JobsView({
  candidates,
  draftWriteback,
  expandedCandidateId,
  minimumScore,
  query,
  scoreCandidates,
  scoring,
  selectedJob,
  setExpandedCandidateId,
  setMinimumScore,
  setQuery,
  setSelectedJobId,
  setSortMode,
  sortMode,
  workspace,
}) {
  return (
    <div className="jobs-layout">
      <aside className="filter-panel">
        <div className="filter-head">
          <h2><Filter size={16} /> Filters</h2>
          <button onClick={() => setMinimumScore(0)} type="button">Reset</button>
        </div>
        <label className="field-label">BAMBOOHR JOB</label>
        <div className="select-shell">
          <BriefcaseBusiness size={15} />
          <select value={selectedJob?.id || ""} onChange={(event) => setSelectedJobId(event.target.value)}>
            {workspace.jobs.map((job) => (
              <option key={job.id} value={job.id}>{job.title}</option>
            ))}
          </select>
          <ChevronDown size={14} />
        </div>
        <label className="field-label">CANDIDATE SEARCH</label>
        <div className="input-shell">
          <Search size={15} />
          <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Name, status, source" />
        </div>
        <div className="range-label">
          <label>MINIMUM SCORE</label>
          <b>{minimumScore}%</b>
        </div>
        <input className="range" type="range" min="0" max="95" step="5" value={minimumScore} onChange={(event) => setMinimumScore(Number(event.target.value))} />
        <label className="field-label">INCLUDED SIGNALS</label>
        <div className="check-list">
          <label><input type="checkbox" checked readOnly /> Resume evidence <span>ON</span></label>
          <label><input type="checkbox" checked readOnly /> Interviews and notes <span>ON</span></label>
          <label><input type="checkbox" checked readOnly /> Ratings/statuses <span>ON</span></label>
        </div>
      </aside>

      <section className="jobs-content">
        <PageHeading
          eyebrow="LIVE BAMBOOHR CANDIDATE FEED"
          title={selectedJob?.title || "Candidates worth attention."}
          description="Candidate list, score chips, filtering, and expanded match evidence using the original Outpost job-card surface."
          action={<Button onClick={() => scoreCandidates()} disabled={scoring}><RefreshCw className={scoring ? "spin" : ""} size={15} /> {scoring ? "Scoring..." : "Score Candidates"}</Button>}
        />
        <div className="results-bar">
          <div>
            <b>{candidates.length}</b>
            <span>candidates visible</span>
            <span>· BambooHR job {selectedJob?.bambooJobId}</span>
          </div>
          <div className="sort-select">
            <SlidersHorizontal size={14} />
            <select value={sortMode} onChange={(event) => setSortMode(event.target.value)}>
              <option value="score-desc">Score high to low</option>
              <option value="score-asc">Score low to high</option>
              <option value="applied">Newest application</option>
            </select>
          </div>
        </div>
        <div className="job-list">
          {candidates.map((candidate) => (
            <CandidateCard
              candidate={candidate}
              draftWriteback={draftWriteback}
              expanded={candidate.id === expandedCandidateId}
              key={candidate.id}
              onToggle={() => setExpandedCandidateId(candidate.id === expandedCandidateId ? "" : candidate.id)}
            />
          ))}
        </div>
      </section>
    </div>
  );
}

function CandidateCard({ candidate, draftWriteback, expanded, onToggle }) {
  const analysis = candidate.analysis;
  const score = analysis?.overallScore || 0;
  const tone = scoreTone(score);

  return (
    <article className={`card job-card job-${tone === "excellent" ? "cyan" : tone === "good" ? "violet" : "amber"} ${expanded ? "expanded" : ""}`}>
      <button className="job-main" onClick={onToggle} type="button">
        <span className="company-mark">{initials(candidate.candidateName)}</span>
        <div className="job-title">
          <div>
            <h2>{candidate.candidateName}</h2>
            {candidate.status === "New" ? <span className="new-badge">NEW</span> : null}
          </div>
          <p><MapPin size={12} /> <b>{candidate.status}</b> · {candidate.source} · Applied {formatDate(candidate.appliedAt)}</p>
        </div>
        <div className="job-meta">
          <span><FileText size={13} /> Resume parsed</span>
          <span><MessageSquareText size={13} /> {candidate.signals.length} signals</span>
          <span><Clock3 size={13} /> BambooHR app {candidate.bambooApplicationId}</span>
        </div>
        <div className="job-score-cell">
          <span><Sparkles size={10} /> OutpostHR</span>
          <b className={`score-ring score-md score-${tone}`}>{score || "--"}</b>
        </div>
        <MoreHorizontal size={18} />
      </button>
      {expanded && analysis ? (
        <div className="job-details">
          <div className="detail-grid">
            <div>
              <span className="eyebrow">MATCH BREAKDOWN</span>
              <p>{analysis.signalSummary}</p>
              <ul>
                {analysis.dimensionScores.map((dimension) => (
                  <li key={dimension.name}>
                    <CheckCircle2 size={13} />
                    {dimension.name}: {dimension.score} · {dimension.rationale}
                  </li>
                ))}
              </ul>
            </div>
            <div>
              <span className="eyebrow">RESUME EVIDENCE</span>
              <ul>
                {analysis.matchedResumeEvidence.map((item) => (
                  <li key={item}><CheckCircle2 size={13} /> {item}</li>
                ))}
              </ul>
              <span className="eyebrow">MISSING OR RISK SIGNALS</span>
              <ul>
                {(analysis.missingJobRequirements.length ? analysis.missingJobRequirements : analysis.risksOrConcerns).map((item) => (
                  <li className="missing" key={item}><AlertCircle size={13} /> {item}</li>
                ))}
              </ul>
            </div>
          </div>
          <div className="detail-grid">
            <div>
              <span className="eyebrow">SUGGESTED NEXT ACTION</span>
              <p>{analysis.suggestedNextAction}</p>
              <Button variant="secondary" onClick={() => draftWriteback(candidate)}>
                <MessageSquareText size={15} /> Draft BambooHR comment
              </Button>
            </div>
            <div>
              <span className="eyebrow">INTERVIEW QUESTIONS</span>
              <ul>
                {analysis.interviewQuestions.map((question) => (
                  <li key={question}><UserRoundCheck size={13} /> {question}</li>
                ))}
              </ul>
            </div>
          </div>
        </div>
      ) : null}
    </article>
  );
}

function WritebacksView({ writebacks }) {
  return (
    <div className="content-wrap">
      <PageHeading
        eyebrow="CONFIRMATION REQUIRED"
        title="Drafts stay outside BambooHR until HR approves."
        description="This keeps OutpostHR as a recommendation layer, not an autonomous hiring actor."
      />
      <section className="card queue-card">
        <div className="section-title">
          <div>
            <span className="eyebrow">BAMBOOHR WRITEBACK QUEUE</span>
            <h2>{writebacks.length ? `${writebacks.length} draft recommendations` : "No drafts yet."}</h2>
            <p>Create drafts from a candidate row. Official BambooHR writeback is intentionally gated.</p>
          </div>
        </div>
        {writebacks.length ? writebacks.map((draft) => (
          <article className="priority-job" key={draft.id}>
            <span className="company-mark"><MessageSquareText size={17} /></span>
            <div className="priority-copy">
              <h3>{draft.writebackType} · {draft.applicationId}</h3>
              <p>{draft.body}</p>
              <div>
                <span>{draft.status}</span>
                <span>Confirmation required</span>
              </div>
            </div>
            <div className="priority-right">
              <b><ShieldCheck size={12} /> Draft</b>
            </div>
          </article>
        )) : (
          <div className="empty-state compact">
            <Target size={22} />
            <h3>No BambooHR drafts yet</h3>
            <p>Open a candidate, review the explanation, and draft a comment only when HR wants one.</p>
          </div>
        )}
      </section>
    </div>
  );
}
