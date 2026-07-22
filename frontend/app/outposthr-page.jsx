"use client";

import {
  Activity,
  AlertCircle,
  ArrowLeft,
  ArrowRight,
  BriefcaseBusiness,
  CalendarDays,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock3,
  Download,
  FileText,
  Filter,
  Gauge,
  LayoutDashboard,
  LogOut,
  MapPin,
  Menu,
  MessageSquareText,
  RefreshCw,
  Search,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  UserRound,
  UserRoundCheck,
  X,
  Zap,
} from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { outpostHrApi } from "../lib/api";

const navItems = [
  { id: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { id: "jobs", label: "Jobs & Applicants", icon: BriefcaseBusiness },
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

const RESUME_PREVIEW_CACHE = "outposthr-resume-preview-v3";
let workspaceCache = null;
let workspaceRequest = null;

function loadWorkspace() {
  if (!workspaceRequest) {
    workspaceRequest = outpostHrApi
      .workspace()
      .then((payload) => {
        workspaceCache = payload.data || fallbackWorkspace;
        return workspaceCache;
      })
      .catch((error) => {
        workspaceRequest = null;
        throw error;
      });
  }
  return workspaceRequest;
}

function jobsPath(jobId = "", candidateId = "") {
  const params = new URLSearchParams();
  if (jobId) params.set("job", jobId);
  if (candidateId) params.set("candidate", candidateId);
  const query = params.toString();
  return `/jobs${query ? `?${query}` : ""}`;
}

function resumeDownloadName(candidate, filename) {
  if (filename) return filename;
  const slug = (candidate.candidateName || "candidate")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
  return `${slug || "candidate"}-resume`;
}

function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function readCachedResume(cacheKey) {
  if (!("caches" in window)) return null;
  try {
    const cache = await window.caches.open(RESUME_PREVIEW_CACHE);
    const cached = await cache.match(cacheKey);
    return cached ? cached.blob() : null;
  } catch {
    return null;
  }
}

async function writeCachedResume(cacheKey, blob, contentType) {
  if (!("caches" in window)) return;
  try {
    const cache = await window.caches.open(RESUME_PREVIEW_CACHE);
    await cache.put(cacheKey, new Response(blob, { headers: { "Content-Type": contentType } }));
  } catch {
    // CacheStorage is unavailable in some browsers and privacy modes.
  }
}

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

function isWithinTimeFilter(value, filter) {
  if (!value || filter === "all") return true;
  const appliedAt = new Date(value).getTime();
  if (Number.isNaN(appliedAt)) return false;
  const now = Date.now();
  const days = {
    today: 1,
    week: 7,
    month: 30,
  }[filter];
  return days ? now - appliedAt <= days * 24 * 60 * 60 * 1000 : true;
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

function resumeStatus(candidate) {
  if (candidate.resumeParseStatus === "parsed") {
    return { label: "Parsed resume", tone: "parsed" };
  }
  if (candidate.resumeParseStatus === "partial") {
    return { label: "Application text only", tone: "partial" };
  }
  if (candidate.resumeParseStatus === "failed") {
    return { label: "Resume parse failed", tone: "failed" };
  }
  return { label: "Resume missing", tone: "missing" };
}

function resumeSourceLabel(source) {
  if (source === "demo_resume") return "Demo resume";
  if (source === "bamboohr_attachment") return "BambooHR attachment";
  if (source === "bamboohr_application") return "BambooHR application";
  return "No comparison text";
}

function confidenceLabel(confidence) {
  if (confidence === "high") return "High";
  if (confidence === "medium") return "Medium";
  return "Low";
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

export default function OutpostHRPage({
  initialView = "dashboard",
  initialJobId = "",
  initialCandidateId = "",
} = {}) {
  const router = useRouter();
  const routeState = useMemo(
    () => ({
      view: initialView === "jobs" ? "jobs" : "dashboard",
      jobId: initialView === "jobs" ? initialJobId : "",
      candidateId: initialView === "jobs" ? initialCandidateId : "",
    }),
    [initialView, initialJobId, initialCandidateId],
  );
  const [view, setView] = useState(routeState.view);
  const [workspace, setWorkspace] = useState(() => workspaceCache || fallbackWorkspace);
  const [selectedJobId, setSelectedJobId] = useState(routeState.jobId);
  const [expandedCandidateId, setExpandedCandidateId] = useState(routeState.candidateId);
  const [routeCandidateId, setRouteCandidateId] = useState(routeState.candidateId);
  const [minimumScore, setMinimumScore] = useState(0);
  const [query, setQuery] = useState("");
  const [timeFilter, setTimeFilter] = useState("all");
  const [sortMode, setSortMode] = useState("score-desc");
  const [loading, setLoading] = useState(() => !workspaceCache);
  const [candidateLoading, setCandidateLoading] = useState(false);
  const [candidateError, setCandidateError] = useState("");
  const [scoring, setScoring] = useState(false);
  const [resumePreview, setResumePreview] = useState(null);
  const [resumeLoadingId, setResumeLoadingId] = useState("");
  const [resumeDownloadId, setResumeDownloadId] = useState("");
  const [toast, setToast] = useState("");

  function updateWorkspace(updater) {
    setWorkspace((current) => {
      const next = typeof updater === "function" ? updater(current) : updater;
      workspaceCache = next;
      return next;
    });
  }

  function openDashboard() {
    setView("dashboard");
    setSelectedJobId("");
    setExpandedCandidateId("");
    setRouteCandidateId("");
    router.push("/dashboard", { scroll: false });
  }

  function openJobs(jobId = "", candidateId = "") {
    setView("jobs");
    setSelectedJobId(jobId);
    setExpandedCandidateId(candidateId);
    setRouteCandidateId(candidateId);
    router.push(jobsPath(jobId, candidateId), { scroll: false });
  }

  useEffect(() => {
    setView(routeState.view);
    setSelectedJobId(routeState.jobId);
    setExpandedCandidateId(routeState.candidateId);
    setRouteCandidateId(routeState.candidateId);
  }, [routeState.view, routeState.jobId, routeState.candidateId]);

  useEffect(() => {
    let active = true;
    if (!workspaceCache) setLoading(true);
    loadWorkspace()
      .then((data) => {
        if (!active) return;
        updateWorkspace(data);
      })
      .catch(() => setToast("Backend unavailable. Start the OutpostHR API to load BambooHR jobs."))
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, []);

  const selectedJob = useMemo(
    () => workspace.jobs.find((job) => job.id === selectedJobId),
    [workspace.jobs, selectedJobId],
  );

  useEffect(() => {
    if (!selectedJobId || loading) return undefined;

    let active = true;
    setCandidateLoading(true);
    setCandidateError("");
    setExpandedCandidateId(routeCandidateId || "");

    outpostHrApi
      .candidates(selectedJobId)
      .then((payload) => {
        if (!active) return;
        const data = payload.data || {};
        const job = data.job;
        const candidates = data.candidates || [];
        updateWorkspace((current) => ({
          ...current,
          jobs: job
            ? current.jobs.map((item) => (item.id === job.id ? job : item))
            : current.jobs,
          candidates: [
            ...current.candidates.filter((candidate) => candidate.jobId !== selectedJobId),
            ...candidates,
          ],
        }));
        setExpandedCandidateId(routeCandidateId || "");
      })
      .catch((error) => {
        if (!active) return;
        setCandidateError(error.message || "Could not load applications for this BambooHR job.");
      })
      .finally(() => active && setCandidateLoading(false));

    return () => {
      active = false;
    };
  }, [selectedJobId, routeCandidateId, loading]);

  const selectedCandidates = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    return workspace.candidates
      .filter((candidate) => candidate.jobId === selectedJob?.id)
      .filter((candidate) => (candidate.analysis?.overallScore || 0) >= minimumScore)
      .filter((candidate) => isWithinTimeFilter(candidate.appliedAt, timeFilter))
      .filter((candidate) => {
        if (!normalizedQuery) return true;
        return [
          candidate.candidateName,
          candidate.email,
          candidate.status,
          candidate.source,
          candidate.resumeParseStatus,
          candidate.resumeTextSource,
          ...(candidate.analysis?.missingJobRequirements || []),
        ]
          .join(" ")
          .toLowerCase()
          .includes(normalizedQuery);
      })
      .sort((a, b) => {
        if (sortMode === "score-asc") return (a.analysis?.overallScore || 0) - (b.analysis?.overallScore || 0);
        if (sortMode === "applied") return new Date(b.appliedAt) - new Date(a.appliedAt);
        return (b.analysis?.overallScore || 0) - (a.analysis?.overallScore || 0);
      });
  }, [workspace.candidates, selectedJob, minimumScore, query, timeFilter, sortMode]);

  const stats = useMemo(() => {
    const scored = workspace.candidates.filter((candidate) => candidate.analysis?.overallScore > 0);
    const scores = scored.map((candidate) => candidate.analysis?.overallScore || 0);
    return {
      jobs: workspace.jobs.length,
      candidates: scored.length,
      strong: scores.filter((score) => score >= 85).length,
      average: scores.length ? Math.round(scores.reduce((sum, score) => sum + score, 0) / scores.length) : 0,
    };
  }, [workspace]);

  async function scoreCandidates(jobId = selectedJob?.id) {
    if (!jobId) return;
    setScoring(true);
    setCandidateError("");
    try {
      const payload = await outpostHrApi.scoreJob(jobId);
      const scored = payload.data?.candidates || [];
      const scoredJob = payload.data?.job;
      updateWorkspace((current) => ({
        ...current,
        jobs: scoredJob
          ? current.jobs.map((job) => (job.id === scoredJob.id ? scoredJob : job))
          : current.jobs,
        candidates: [
          ...current.candidates.filter((candidate) => candidate.jobId !== jobId),
          ...scored,
        ],
      }));
      setExpandedCandidateId("");
      setToast(`Ranked ${scored.length} BambooHR applications.`);
    } catch {
      setCandidateError("Could not rank applications. Check the backend and try again.");
      setToast("Could not rank applications. Check the backend and try again.");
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
      updateWorkspace((current) => ({
        ...current,
        writebacks: [payload.data, ...(current.writebacks || [])],
        candidates: current.candidates.map((item) =>
          item.id === candidate.id ? { ...item, draftComment: payload.data } : item
        ),
      }));
      setToast("Draft created. BambooHR writeback still requires HR confirmation.");
    } catch {
      setToast("Could not create the BambooHR draft.");
    }
  }

  async function viewResume(candidate) {
    setResumeLoadingId(candidate.id);
    try {
      const metadata = await outpostHrApi.resumePages(candidate.id);
      const pageCount = metadata.data?.pageCount || 0;
      if (!pageCount) {
        throw new Error("This resume preview has no rendered pages.");
      }
      const pageUrls = [];
      for (let pageNumber = 1; pageNumber <= pageCount; pageNumber += 1) {
        const cacheKey = `${window.location.origin}/__outposthr_resume_page/${candidate.id}/${pageNumber}`;
        let blob = await readCachedResume(cacheKey);
        if (!blob) {
          const response = await outpostHrApi.resumePage(candidate.id, pageNumber);
          blob = response.blob;
          await writeCachedResume(cacheKey, blob, response.contentType);
        }
        pageUrls.push(URL.createObjectURL(blob));
      }
      setResumePreview({
        candidate,
        filename: metadata.data?.filename || "resume.pdf",
        pageUrls,
      });
    } catch (error) {
      setToast(error instanceof Error ? error.message : "Could not open this candidate resume.");
    } finally {
      setResumeLoadingId("");
    }
  }

  async function downloadResume(candidate) {
    setResumeDownloadId(candidate.id);
    try {
      const response = await outpostHrApi.resumeDownload(candidate.id);
      const cacheKey = `${window.location.origin}/__outposthr_resume_download/${candidate.id}`;
      await writeCachedResume(cacheKey, response.blob, response.contentType);
      saveBlob(response.blob, resumeDownloadName(candidate, response.filename));
      setToast("Resume downloaded and stored in the local browser cache.");
    } catch (error) {
      setToast(error instanceof Error ? error.message : "Could not download this candidate resume.");
    } finally {
      setResumeDownloadId("");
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
              <button
                className={view === item.id ? "active" : ""}
                key={item.id}
                onClick={() => {
                  if (item.id === "jobs") {
                    openJobs(selectedJobId);
                  } else {
                    openDashboard();
                  }
                }}
                type="button"
              >
                <Icon size={17} />
                <span>{item.label}</span>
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
              candidateError={candidateError}
              candidateLoading={candidateLoading}
              candidates={selectedCandidates}
              draftWriteback={draftWriteback}
              expandedCandidateId={expandedCandidateId}
              minimumScore={minimumScore}
              query={query}
              resumeLoadingId={resumeLoadingId}
              scoreCandidates={scoreCandidates}
              scoring={scoring}
              selectedJob={selectedJob}
              setExpandedCandidateId={setExpandedCandidateId}
              setMinimumScore={setMinimumScore}
              setQuery={setQuery}
              openJobs={openJobs}
              setSortMode={setSortMode}
              setTimeFilter={setTimeFilter}
              sortMode={sortMode}
              timeFilter={timeFilter}
              viewResume={viewResume}
              workspace={workspace}
            />
          ) : (
            <DashboardView
              candidates={workspace.candidates}
              openJobs={openJobs}
              stats={stats}
              workspace={workspace}
            />
          )}
        </main>
      </div>
      {resumePreview ? (
        <ResumePreviewModal
          preview={resumePreview}
          downloadResume={downloadResume}
          onClose={() => {
            resumePreview.pageUrls.forEach((url) => URL.revokeObjectURL(url));
            setResumePreview(null);
          }}
          resumeDownloadId={resumeDownloadId}
        />
      ) : null}
    </div>
  );
}

function DashboardView({ candidates, openJobs, stats, workspace }) {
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
            <button onClick={() => openJobs()} type="button">
              View all <ArrowRight size={14} />
            </button>
          </div>
          {priority.length ? priority.map((candidate) => (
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
                  onClick={() => openJobs(candidate.jobId, candidate.id)}
                  type="button"
                >
                  Open <ArrowRight size={12} />
                </button>
              </div>
            </article>
          )) : (
            <div className="empty-state compact dashboard-empty">
              <Sparkles size={22} />
              <h3>No ranked candidates yet</h3>
              <p>Open Jobs & Applicants, choose a BambooHR job, and refresh ranking to surface the strongest candidates here.</p>
              <Button onClick={() => openJobs()} variant="secondary">
                Open jobs <ArrowRight size={14} />
              </Button>
            </div>
          )}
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
  candidateError,
  candidateLoading,
  candidates,
  draftWriteback,
  expandedCandidateId,
  minimumScore,
  query,
  resumeLoadingId,
  scoreCandidates,
  scoring,
  selectedJob,
  setExpandedCandidateId,
  setMinimumScore,
  setQuery,
  openJobs,
  setSortMode,
  setTimeFilter,
  sortMode,
  timeFilter,
  viewResume,
  workspace,
}) {
  const selectedRequirements = selectedJob?.requirements || [];
  const [jobDescriptionOpen, setJobDescriptionOpen] = useState(false);
  if (!selectedJob) {
    return (
      <div className="content-wrap jobs-flow">
        <PageHeading
          eyebrow="BAMBOOHR JOB OPENINGS"
          title="Select a job opening."
          description="These are the jobs returned by BambooHR. Open one to load and rank the applications for that job."
          action={<span className="job-count-pill">{workspace.jobs.length} jobs</span>}
        />

        {workspace.jobs.length ? (
          <div className="job-opening-list">
            {workspace.jobs.map((job) => (
              <button
                className="job-opening-card"
                key={job.id}
                onClick={() => {
                  openJobs(job.id);
                  setExpandedCandidateId("");
                  setMinimumScore(0);
                  setQuery("");
                  setTimeFilter("all");
                }}
                type="button"
              >
                <span className="job-opening-icon"><BriefcaseBusiness size={18} /></span>
                <div className="job-opening-copy">
                  <h2>{job.title}</h2>
                  <p>{job.department} · {job.location} · Hiring lead {job.hiringLead}</p>
                  <div>
                    <span>{job.status}</span>
                    <span>BambooHR job {job.bambooJobId}</span>
                    <span>Posted {formatDate(job.postedAt)}</span>
                  </div>
                </div>
                <div className="job-opening-count">
                  <strong>{job.candidateCount}</strong>
                  <span>applications</span>
                  <small>{job.newCandidateCount} new</small>
                </div>
                <ChevronRight size={19} />
              </button>
            ))}
          </div>
        ) : (
          <div className="empty-state compact">
            <BriefcaseBusiness size={22} />
            <h3>No BambooHR jobs returned</h3>
            <p>Check BambooHR credentials and ATS permissions, then reload this page.</p>
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="jobs-layout">
      <aside className="filter-panel">
        <div className="filter-head">
          <h2><Filter size={16} /> Filters</h2>
          <button
            onClick={() => {
              setMinimumScore(0);
              setQuery("");
              setTimeFilter("all");
            }}
            type="button"
          >
            Reset
          </button>
        </div>

        <label className="field-label">BAMBOOHR JOB</label>
        <div className="select-shell">
          <BriefcaseBusiness size={15} />
          <select value={selectedJob.id} onChange={(event) => openJobs(event.target.value)}>
            {workspace.jobs.map((job) => (
              <option key={job.id} value={job.id}>{job.title}</option>
            ))}
          </select>
          <ChevronDown size={14} />
        </div>

        <label className="field-label">KEYWORDS</label>
        <div className="input-shell">
          <Search size={15} />
          <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Name, status, source" />
        </div>

        <div className="range-label">
          <label>MIN MATCH SCORE</label>
          <b>{minimumScore}%</b>
        </div>
        <input className="range" type="range" min="0" max="95" step="5" value={minimumScore} onChange={(event) => setMinimumScore(Number(event.target.value))} />

        <label className="field-label">SORT</label>
        <div className="select-shell">
          <SlidersHorizontal size={15} />
          <select value={sortMode} onChange={(event) => setSortMode(event.target.value)}>
            <option value="score-desc">Score high to low</option>
            <option value="score-asc">Score low to high</option>
            <option value="applied">Newest application</option>
          </select>
          <ChevronDown size={14} />
        </div>

        <label className="field-label">APPLIED</label>
        <div className="select-shell">
          <CalendarDays size={15} />
          <select value={timeFilter} onChange={(event) => setTimeFilter(event.target.value)}>
            <option value="all">Any time</option>
            <option value="today">Last 24 hours</option>
            <option value="week">Last 7 days</option>
            <option value="month">Last 30 days</option>
          </select>
          <ChevronDown size={14} />
        </div>

        <label className="field-label">WORKFLOW</label>
        <div className="check-list">
          <label><input type="checkbox" checked readOnly /> BambooHR data <span>ON</span></label>
          <label><input type="checkbox" checked readOnly /> Resume cache <span>ON</span></label>
          <label><input type="checkbox" checked readOnly /> HR confirmation <span>ON</span></label>
        </div>
      </aside>

      <section className="jobs-content">
        <PageHeading
          eyebrow="RANKED APPLICATIONS"
          title={selectedJob.title}
          description={`${selectedJob.department} · ${selectedJob.location} · Hiring lead ${selectedJob.hiringLead}`}
          action={
            <div className="heading-actions">
              <Button
                onClick={() => {
                  openJobs();
                  setExpandedCandidateId("");
                  setTimeFilter("all");
                }}
                variant="secondary"
              >
                <ArrowLeft size={15} /> All jobs
              </Button>
              <Button onClick={() => scoreCandidates()} disabled={candidateLoading || scoring}>
                <RefreshCw className={candidateLoading || scoring ? "spin" : ""} size={15} />
                {candidateLoading || scoring ? "Ranking..." : "Refresh ranking"}
              </Button>
            </div>
          }
        />

        <div className="card job-description-dropdown">
          <button
            aria-expanded={jobDescriptionOpen}
            className="job-description-toggle"
            onClick={() => setJobDescriptionOpen((open) => !open)}
            type="button"
          >
            <span><FileText size={15} /> Job description</span>
            <small>BambooHR job {selectedJob.bambooJobId} · Posted {formatDate(selectedJob.postedAt)}</small>
            <ChevronDown className={jobDescriptionOpen ? "job-chevron expanded" : "job-chevron"} size={18} />
          </button>
          {jobDescriptionOpen ? (
            <div className="job-description-content">
              <p>{selectedJob.description}</p>
              <div>
                <span className="eyebrow">REQUIREMENTS</span>
                <ul>
                  {selectedRequirements.map((requirement) => (
                    <li key={requirement.label}>
                      <CheckCircle2 size={13} />
                      <span>{requirement.label}</span>
                      <b>{requirement.importance}</b>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          ) : null}
        </div>

        <div className="results-bar">
          <div>
            <b>{candidates.length}</b>
            <span>{candidateLoading ? "loading applications" : "ranked applications"}</span>
            <span>· BambooHR job {selectedJob.bambooJobId}</span>
          </div>
          <div>
            <span>Posted {formatDate(selectedJob.postedAt)}</span>
          </div>
        </div>

        {candidateError ? (
          <div className="empty-state compact">
            <AlertCircle size={22} />
            <h3>Applications could not load</h3>
            <p>{candidateError}</p>
            <Button onClick={() => scoreCandidates()} variant="secondary">
              <RefreshCw size={14} /> Try again
            </Button>
          </div>
        ) : candidateLoading ? (
          <div className="empty-state compact">
            <RefreshCw className="spin" size={22} />
            <h3>Loading applications</h3>
            <p>{selectedJob.title}</p>
          </div>
        ) : candidates.length ? (
          <div className="job-list">
            {candidates.map((candidate) => (
              <CandidateCard
                candidate={candidate}
                draftWriteback={draftWriteback}
                expanded={candidate.id === expandedCandidateId}
                key={candidate.id}
                onToggle={() => setExpandedCandidateId(candidate.id === expandedCandidateId ? "" : candidate.id)}
                resumeLoadingId={resumeLoadingId}
                viewResume={viewResume}
              />
            ))}
          </div>
        ) : (
          <div className="empty-state compact">
            <UserRound size={22} />
            <h3>No applications returned</h3>
            <p>{selectedJob.title}</p>
          </div>
        )}
      </section>
    </div>
  );
}

function CandidateCard({
  candidate,
  draftWriteback,
  expanded,
  onToggle,
  resumeLoadingId,
  viewResume,
}) {
  const analysis = candidate.analysis;
  const score = analysis?.overallScore || 0;
  const tone = scoreTone(score);
  const resume = resumeStatus(candidate);
  const comparisonLength = candidate.resumeTextLength || 0;
  const draft = candidate.draftComment;

  return (
    <article className={`card job-card job-${tone === "excellent" ? "cyan" : tone === "good" ? "violet" : "amber"} ${expanded ? "expanded" : ""}`}>
      <div
        className="job-main"
        onClick={onToggle}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            onToggle();
          }
        }}
        role="button"
        tabIndex={0}
      >
        <span className="company-mark">{initials(candidate.candidateName)}</span>
        <div className="job-title">
          <div>
            <h2>{candidate.candidateName}</h2>
            {candidate.status === "New" ? <span className="new-badge">NEW</span> : null}
          </div>
          <p><MapPin size={12} /> <b>{candidate.status}</b> · {candidate.source} · Applied {formatDate(candidate.appliedAt)}</p>
        </div>
        <div className="job-meta candidate-row-meta" />
        <div className="job-score-cell">
          <b className={`score-ring score-md score-${tone}`}>{score || "--"}</b>
        </div>
        <button
          aria-expanded={expanded}
          aria-label={`${expanded ? "Collapse" : "Expand"} ${candidate.candidateName} details`}
          className="dropdown-button"
          onClick={(event) => {
            event.stopPropagation();
            onToggle();
          }}
          type="button"
        >
          <ChevronDown className="job-chevron" size={18} />
        </button>
      </div>
      {expanded && analysis ? (
        <div className="job-details">
          <div className="detail-grid">
            <div>
              <span className="eyebrow">CANDIDATE SNAPSHOT</span>
              <div className="job-description">
                <h3>{candidate.candidateName}</h3>
                <p>
                  {candidate.status} candidate from {candidate.source}. Applied {formatDate(candidate.appliedAt)}.
                  BambooHR application {candidate.bambooApplicationId}.
                </p>
                <h3>Interview Questions</h3>
                <ul>
                  {analysis.interviewQuestions.map((question) => (
                    <li key={question}>{question}</li>
                  ))}
                </ul>
              </div>
              <div className={`comparison-note comparison-${resume.tone}`}>
                <strong>{resume.label}</strong>
                <span>{resumeSourceLabel(candidate.resumeTextSource)} · {comparisonLength} chars · {confidenceLabel(analysis.confidence)} confidence</span>
                <p>{candidate.resumeParseNote}</p>
              </div>
            </div>
            <div className="fit-evidence">
              <div className="fit-evidence-head">
                <span className="eyebrow">FIT EVIDENCE</span>
              </div>
              <div className="fit-components">
                {analysis.dimensionScores.map((dimension) => (
                  <span key={dimension.name}>
                    <b>{dimension.score}</b>
                    {dimension.name.replace("Requirement match", "Skills").replace("Assessment and interview signals", "Signals").replace("BambooHR rating", "Rating")}
                  </span>
                ))}
              </div>
              <p className="fit-rationale">{analysis.signalSummary}</p>
              <div className="fit-skill-group">
                <strong>Matched requirements</strong>
                <ul>
                  {analysis.matchedResumeEvidence.length ? analysis.matchedResumeEvidence.map((item) => (
                    <li key={item}><CheckCircle2 size={13} /> <span>{item}</span></li>
                  )) : (
                    <li className="missing"><AlertCircle size={13} /> <span>No direct resume evidence found in the available comparison text.</span></li>
                  )}
                </ul>
              </div>
              <div className="fit-skill-group missing-skills">
                <strong>Missing requirements</strong>
                <ul>
                  {(analysis.missingJobRequirements.length ? analysis.missingJobRequirements : analysis.risksOrConcerns).map((item) => (
                    <li key={item}><AlertCircle size={13} /> <span>{item}</span></li>
                  ))}
                  {(analysis.limitations || []).map((item) => (
                    <li key={item}><AlertCircle size={13} /> <span>{item}</span></li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
          {draft ? (
            <div className="draft-comment-card">
              <span className="eyebrow">DRAFT COMMENT</span>
              <p>{draft.body}</p>
              <small>Not written back to BambooHR until HR confirms.</small>
            </div>
          ) : null}
          <div className="job-footer">
            <span className={score >= 72 ? "passed" : "sub-threshold"}>
              <i /> {scoreRoute(score)} · {resume.label}
            </span>
            <div>
              <Button
                onClick={() => viewResume(candidate)}
                variant="secondary"
                disabled={resumeLoadingId === candidate.id}
              >
                <FileText size={15} /> {resumeLoadingId === candidate.id ? "Loading resume..." : "View resume"}
              </Button>
              <Button onClick={() => draftWriteback(candidate)}>
                <MessageSquareText size={15} /> Draft comment
              </Button>
            </div>
          </div>
        </div>
      ) : null}
    </article>
  );
}

function ResumePreviewModal({ downloadResume, preview, onClose, resumeDownloadId }) {
  return (
    <div
      className="profile-modal-backdrop"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
      role="dialog"
      aria-modal="true"
      aria-label={`${preview.candidate.candidateName} resume preview`}
    >
      <section className="profile-modal resume-preview-modal card">
        <header>
          <div>
            <span className="eyebrow">BAMBOOHR RESUME</span>
            <h2>{preview.candidate.candidateName}</h2>
          </div>
          <button className="icon-button" onClick={onClose} type="button" aria-label="Close resume preview">
            <X size={18} />
          </button>
        </header>
        <div className="resume-preview-frame">
          {preview.pageUrls.length ? (
            <div className="resume-page-stack" aria-label={`${preview.candidate.candidateName} resume preview pages`}>
              {preview.pageUrls.map((url, index) => (
                <figure className="resume-page-image" key={url}>
                  <img alt={`${preview.candidate.candidateName} resume page ${index + 1}`} src={url} />
                  {preview.pageUrls.length > 1 ? <figcaption>{index + 1}</figcaption> : null}
                </figure>
              ))}
            </div>
          ) : (
            <div className="pdf-empty-state">
              <FileText size={24} />
              <strong>Resume preview unavailable</strong>
              <span>Download the PDF resume to inspect it locally.</span>
            </div>
          )}
        </div>
        <footer>
          <Button
            disabled={resumeDownloadId === preview.candidate.id}
            onClick={() => downloadResume(preview.candidate)}
            variant="secondary"
          >
            <Download size={15} />
            {resumeDownloadId === preview.candidate.id ? "Downloading..." : "Download resume"}
          </Button>
          <Button onClick={onClose}>Done</Button>
        </footer>
      </section>
    </div>
  );
}
