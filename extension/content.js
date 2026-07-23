(() => {
  if (window.__outpostHrBambooMounted) return;
  window.__outpostHrBambooMounted = true;

  const extensionApi = globalThis.browser || globalThis.chrome;
  const usesPromiseExtensionApi = Boolean(globalThis.browser?.runtime?.sendMessage);

  const state = {
    apiBase: "http://localhost:4000",
    panelOpen: !isBambooJobDetailPage(),
    loading: true,
    jobLoading: false,
    scoring: false,
    integrationConnecting: false,
    integrationApiKey: "",
    integrationNeeded: false,
    error: "",
    notice: "",
    toast: "",
    dataMode: "backend",
    workspace: null,
    jobs: [],
    candidatesByJob: new Map(),
    weightsByJob: new Map(),
    selectedJobId: "",
    rankedPanelJobId: "",
    expandedCandidateId: "",
    rankingSettingsOpen: false,
    query: "",
    minimumScore: 0,
    resumePreview: null,
    resumeLoadingId: "",
    fixedPlacements: new Map(),
  };

  const BAMBOO_LAST_EMAIL_COLUMN_WIDTH = 180;
  const BAMBOO_SCORE_COLUMN_WIDTH = 72;
  const BAMBOO_NATIVE_ACTION_COLUMN_WIDTH = 104;
  const BAMBOO_STARTUP_STABLE_MS = 280;
  const BAMBOO_STARTUP_MAX_WAIT_MS = 3000;
  const BAMBOO_MUTATION_DEBOUNCE_MS = 90;

  const root = document.createElement("section");
  root.id = "outposthr-bamboo-extension";
  root.setAttribute("aria-label", "OutpostHR BambooHR extension");
  let annotateTimer = 0;
  let startupAnnotationTimer = 0;
  let startupAnnotationGateOpen = !isBambooHiringPage();
  let startupAnnotationStartedAt = performance.now();
  let observedPathname = location.pathname;

  mountRoot();
  wireEvents();
  loadApiBase().then(loadWorkspace);

  extensionApi?.runtime?.onMessage?.addListener((message) => {
    if (message?.type === "outposthr:toggle") {
      showToast("OutpostHR is active on this BambooHR page.");
      annotateBambooTables();
    }
  });

  const observer = new MutationObserver((mutations) => {
    syncBambooRouteState();
    if (mutations.every((mutation) => isOutpostMutation(mutation.target))) return;
    if (shouldDelayStartupAnnotations()) {
      scheduleStartupAnnotation();
    } else {
      scheduleAnnotateBambooTables();
    }
  });
  observer.observe(document.body, { childList: true, subtree: true });

  function mountRoot() {
    document.body.appendChild(root);
    render();
  }

  function wireEvents() {
    document.addEventListener("click", async (event) => {
      if (event.target.classList.contains("oph-modal-backdrop")) {
        closeResume();
        closeCandidate();
        return;
      }
      if (state.rankingSettingsOpen && !event.target.closest(".oph-native-panel")) {
        state.rankingSettingsOpen = false;
        annotateBambooTables();
      }
      const button = event.target.closest("[data-oph-action]");
      if (
        !button ||
        (!root.contains(button) &&
          !button.closest(".oph-native-panel") &&
          !button.closest(".oph-rank-panel") &&
          !button.closest(".oph-bamboo-row-actions") &&
          !button.closest(".oph-bamboo-candidate-detail"))
      ) return;
      const action = button.dataset.ophAction;
      const id = button.dataset.ophId || "";
      event.preventDefault();
      if (action === "toggle") togglePanel();
      if (action === "refresh") await loadWorkspace({ force: true });
      if (action === "save-api") await saveApiBase();
      if (action === "connect-bamboohr") await connectBambooHR();
      if (action === "toggle-ranking-settings") toggleRankingSettings(id || currentSelectedJobId());
      if (action === "save-weights") saveWeights(id || currentSelectedJobId());
      if (action === "view-candidates") await viewCandidates(id || currentSelectedJobId());
      if (action === "select-job") await selectJob(id);
      if (action === "all-jobs") clearSelectedJob();
      if (action === "rank-job") await rankJob(id || state.selectedJobId);
      if (action === "score-job") await scoreJob(id || state.selectedJobId);
      if (action === "toggle-candidate") toggleCandidate(id);
      if (action === "close-candidate") closeCandidate();
      if (action === "view-resume") await viewResume(id);
      if (action === "download-resume") await downloadResume(id);
      if (action === "draft-comment") await draftComment(id);
      if (action === "close-resume") closeResume();
    });

    document.addEventListener("input", (event) => {
      const input = event.target;
      if (input.matches("[data-oph-input='query']")) {
        state.query = input.value;
        render();
      }
      if (input.matches("[data-oph-input='minimum-score']")) {
        state.minimumScore = Number(input.value || 0);
        render();
      }
      if (input.matches("[data-oph-input='integration-api-key']")) {
        state.integrationApiKey = input.value;
      }
      if (input.matches("[data-oph-weight]")) {
        updateWeightInput(input);
      }
    });

    document.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      if (state.resumePreview) closeResume();
      if (state.expandedCandidateId) closeCandidate();
    });
  }

  function togglePanel() {
    state.panelOpen = !state.panelOpen;
    render();
  }

  function toggleRankingSettings(jobId) {
    if (jobId) state.selectedJobId = jobId;
    state.rankingSettingsOpen = !state.rankingSettingsOpen;
    annotateBambooTables();
  }

  async function loadApiBase() {
    const response = await sendMessage({ type: "outposthr:get-api-base" });
    state.apiBase = response.apiBase || state.apiBase;
  }

  async function saveApiBase() {
    const input = root.querySelector("[data-oph-input='api-base']");
    const apiBase = input?.value || state.apiBase;
    const response = await sendMessage({ type: "outposthr:set-api-base", apiBase });
    state.apiBase = response.apiBase;
    showToast("OutpostHR API URL saved.");
    await loadWorkspace({ force: true });
  }

  async function loadWorkspace() {
    state.loading = true;
    state.error = "";
    state.integrationNeeded = false;
    render();
    try {
      const payload = await apiJson("/api/v1/outposthr/workspace");
      const workspace = payload.data || {};
      state.dataMode = "backend";
      state.integrationNeeded = false;
      state.notice = "";
      state.workspace = workspace;
      state.jobs = workspace.jobs || [];
      seedCandidates(workspace.candidates || []);
      if (!state.selectedJobId) {
        state.selectedJobId = inferJobFromBambooUrl() || "";
      }
      if (state.selectedJobId && !state.candidatesByJob.has(state.selectedJobId)) {
        await loadCandidates(state.selectedJobId, { deferAnnotate: true });
      }
    } catch (error) {
      const visibleJobs = scrapeBambooJobsFromPage();
      const visibleCandidateData = scrapeBambooCandidatesFromPage();
      if (visibleJobs.length || visibleCandidateData.candidates.length) {
        state.dataMode = "page";
        const jobs = visibleJobs.length ? visibleJobs : [visibleCandidateData.job];
        state.workspace = {
          integrationMode: "page",
          jobs,
          candidates: visibleCandidateData.candidates,
        };
        state.jobs = jobs;
        if (visibleCandidateData.candidates.length) {
          state.candidatesByJob.set(visibleCandidateData.job.id, visibleCandidateData.candidates);
          state.selectedJobId = visibleCandidateData.job.id;
          state.panelOpen = false;
        }
        state.error = "";
        state.integrationNeeded = true;
        state.notice = `${errorMessage(error)} Showing the job openings visible on this BambooHR page until backend credentials are connected.`;
        if (!state.selectedJobId) {
          state.selectedJobId = inferJobFromBambooUrl() || "";
        }
      } else {
        state.dataMode = "backend";
        state.notice = "";
        state.error = errorMessage(error);
        state.integrationNeeded = isIntegrationSetupError(error);
      }
    } finally {
      state.loading = false;
      render();
      annotateBambooTables();
    }
  }

  async function connectBambooHR() {
    const apiKey = state.integrationApiKey.trim();
    if (!apiKey) {
      state.error = "Paste a BambooHR API key to connect this workspace.";
      state.integrationNeeded = true;
      render();
      annotateBambooTables();
      return;
    }
    state.integrationConnecting = true;
    state.error = "";
    state.notice = "";
    render();
    annotateBambooTables();
    try {
      await apiJson("/api/v1/outposthr/integrations/bamboohr", {
        method: "POST",
        body: JSON.stringify({
          companyDomain: currentBambooHRHost(),
          apiKey,
        }),
      });
      state.integrationApiKey = "";
      state.integrationNeeded = false;
      showToast("BambooHR workspace connected.");
      await loadWorkspace({ force: true });
    } catch (error) {
      state.integrationNeeded = true;
      state.error = errorMessage(error);
      render();
      annotateBambooTables();
    } finally {
      state.integrationConnecting = false;
      render();
      annotateBambooTables();
    }
  }

  async function selectJob(jobId) {
    state.selectedJobId = jobId;
    state.expandedCandidateId = "";
    if (state.dataMode === "page") {
      state.notice =
        "This job was read from the BambooHR page. Connect backend BambooHR credentials to load applicants, scores, and resumes.";
      render();
      return;
    }
    await loadCandidates(jobId);
  }

  function clearSelectedJob() {
    state.selectedJobId = "";
    state.expandedCandidateId = "";
    render();
  }

  async function loadCandidates(jobId, options = {}) {
    if (!jobId) return;
    state.jobLoading = true;
    state.error = "";
    if (!options.deferAnnotate) render();
    try {
      const payload = await apiJson(`/api/v1/outposthr/jobs/${encodeURIComponent(jobId)}/candidates`);
      const data = payload.data || {};
      state.dataMode = "backend";
      state.notice = "";
      updateJob(data.job);
      state.candidatesByJob.set(jobId, data.candidates || []);
    } catch (error) {
      if (state.dataMode === "page") {
        state.notice = `${errorMessage(error)} Connect backend BambooHR credentials to load applicants for this job.`;
        state.error = "";
      } else {
        state.error = errorMessage(error);
      }
    } finally {
      state.jobLoading = false;
      if (!options.deferAnnotate) {
        render();
        annotateBambooTables();
      }
    }
  }

  async function scoreJob(jobId) {
    if (!jobId) return;
    state.rankingSettingsOpen = false;
    saveWeights(jobId, { silent: true });
    state.scoring = true;
    state.error = "";
    render();
    annotateBambooTables();
    try {
      const payload = await apiJson(`/api/v1/outposthr/jobs/${encodeURIComponent(jobId)}/score`, {
        method: "POST",
        body: JSON.stringify(weightsForJob(jobId)),
      });
      const data = payload.data || {};
      state.dataMode = "backend";
      state.notice = "";
      updateJob(data.job);
      state.candidatesByJob.set(jobId, data.candidates || []);
      state.rankedPanelJobId = jobId;
      showToast(`Ranked ${(data.candidates || []).length} BambooHR applications.`);
      annotateBambooTables();
    } catch (error) {
      if (state.dataMode === "page") {
        state.notice = `${errorMessage(error)} Connect backend BambooHR credentials to rank applicants.`;
        state.error = "";
      } else {
        state.error = errorMessage(error);
      }
    } finally {
      state.scoring = false;
      render();
      annotateBambooTables();
    }
  }

  async function rankJob(jobId) {
    if (!jobId) return;
    state.selectedJobId = jobId;
    await scoreJob(jobId);
  }

  function toggleCandidate(candidateId) {
    state.expandedCandidateId =
      state.expandedCandidateId === candidateId ? "" : candidateId;
    render();
    annotateBambooTables();
  }

  function closeCandidate() {
    if (!state.expandedCandidateId) return;
    state.expandedCandidateId = "";
    render();
    annotateBambooTables();
  }

  async function viewResume(candidateId) {
    const candidate = findCandidate(candidateId);
    if (!candidate) return;
    state.expandedCandidateId = "";
    state.resumeLoadingId = candidateId;
    state.error = "";
    render();
    try {
      const metadata = await apiJson(
        `/api/v1/outposthr/applications/${encodeURIComponent(candidateId)}/resume/pages`,
      );
      const pageCount = metadata.data?.pageCount || 0;
      if (!pageCount) throw new Error("No rendered resume pages were returned.");
      const pages = [];
      for (let pageNumber = 1; pageNumber <= pageCount; pageNumber += 1) {
        const file = await apiBinary(
          `/api/v1/outposthr/applications/${encodeURIComponent(candidateId)}/resume/pages/${pageNumber}`,
          { headers: { Accept: "image/png,*/*" } },
        );
        pages.push(file.dataUrl);
      }
      state.resumePreview = {
        candidate,
        pages,
        filename: metadata.data?.filename || `${slug(candidate.candidateName)}-resume.pdf`,
      };
    } catch (error) {
      state.error = errorMessage(error);
    } finally {
      state.resumeLoadingId = "";
      render();
    }
  }

  async function downloadResume(candidateId) {
    const candidate = findCandidate(candidateId);
    if (!candidate) return;
    try {
      const response = await sendMessage({
        type: "outposthr:download",
        path: `/api/v1/outposthr/applications/${encodeURIComponent(candidateId)}/resume/download`,
        options: withBambooContext(),
        filename: `${slug(candidate.candidateName)}-resume.pdf`,
      });
      if (response.dataUrl) {
        downloadDataUrl(response.dataUrl, response.filename || `${slug(candidate.candidateName)}-resume.pdf`);
      }
      showToast("Resume download started.");
    } catch (error) {
      state.error = errorMessage(error);
      render();
    }
  }

  async function draftComment(candidateId) {
    const candidate = findCandidate(candidateId);
    if (!candidate) return;
    const body = candidateCommentBody(candidate);
    try {
      await apiJson("/api/v1/outposthr/writebacks/drafts", {
        method: "POST",
        body: JSON.stringify({
          applicationId: candidate.id,
          writebackType: "comment",
          body,
        }),
      });
      showToast("Draft comment created in OutpostHR.");
    } catch (error) {
      state.error = errorMessage(error);
      render();
    }
  }

  function closeResume() {
    state.resumePreview = null;
    render();
  }

  function seedCandidates(candidates) {
    const grouped = new Map();
    for (const candidate of candidates) {
      const current = grouped.get(candidate.jobId) || [];
      current.push(candidate);
      grouped.set(candidate.jobId, current);
    }
    for (const [jobId, items] of grouped) {
      state.candidatesByJob.set(jobId, sortCandidates(items));
    }
  }

  function updateJob(job) {
    if (!job?.id) return;
    const existing = state.jobs.findIndex((item) => item.id === job.id);
    if (existing >= 0) {
      state.jobs = state.jobs.map((item) => (item.id === job.id ? job : item));
    } else {
      state.jobs = [...state.jobs, job];
    }
  }

  function render() {
    root.innerHTML = `
      ${state.toast ? `<div class="oph-native-toast" role="status">${escapeHtml(state.toast)}</div>` : ""}
      ${state.resumePreview ? renderResumeModal() : state.expandedCandidateId ? renderCandidateInsightModal() : ""}
    `;
  }

  function renderOpenPanel() {
    const stats = workspaceStats();
    return `
      <div class="oph-settings-row">
        <label>
          <span>API</span>
          <input data-oph-input="api-base" value="${escapeAttr(state.apiBase)}" />
        </label>
        <button data-oph-action="save-api" type="button">Save</button>
        <span class="oph-status ${state.error ? "is-error" : ""} ${state.notice ? "is-warning" : ""}">
          ${state.error ? "Backend needs attention" : state.dataMode === "page" ? "Page data mode" : "Ready on BambooHR"}
        </span>
      </div>
      ${state.toast ? `<button class="oph-toast" type="button">${escapeHtml(state.toast)}</button>` : ""}
      ${state.notice ? `<div class="oph-warning">${escapeHtml(state.notice)}</div>` : ""}
      ${state.error ? `<div class="oph-error">${escapeHtml(state.error)}</div>` : ""}
      ${renderIntegrationSetup()}
      <div class="oph-metrics">
        <article><strong>${stats.jobs}</strong><span>Open jobs</span></article>
        <article><strong>${stats.candidates}</strong><span>Scored candidates</span></article>
        <article><strong>${stats.strong}</strong><span>Strong matches</span></article>
      </div>
      ${state.loading ? renderLoading() : state.selectedJobId ? renderJobDetail() : renderJobsTable()}
    `;
  }

  function renderIntegrationSetup() {
    if (!state.integrationNeeded || !currentBambooHRHost()) return "";
    return `
      <form class="oph-connect-card" data-oph-connect-form>
        <strong>Connect this BambooHR workspace</strong>
        <span>${escapeHtml(currentBambooHRHost())}</span>
        <input data-oph-input="integration-api-key" type="password" autocomplete="off" placeholder="BambooHR API key" value="${escapeAttr(state.integrationApiKey)}" />
        <button class="oph-primary" data-oph-action="connect-bamboohr" type="button" ${state.integrationConnecting ? "disabled" : ""}>
          ${state.integrationConnecting ? "Connecting..." : "Connect BambooHR"}
        </button>
      </form>
    `;
  }

  function renderJobsTable() {
    if (!state.jobs.length) {
      return `
        <div class="oph-empty">
          <strong>No BambooHR jobs loaded.</strong>
          <span>Check backend credentials or open a BambooHR job openings page with visible rows, then sync again.</span>
        </div>
      `;
    }
    return `
      <div class="oph-table-toolbar">
        <h3>Job Openings</h3>
        <span>${state.dataMode === "page" ? `${state.jobs.length} visible on this BambooHR page` : `${state.jobs.length} synced from OutpostHR`}</span>
      </div>
      <div class="oph-table" role="table">
        <div class="oph-row oph-row-head" role="row">
          <span>Candidates</span>
          <span>Job Opening</span>
          <span>Hiring Lead</span>
          <span>Created On</span>
          <span>Status</span>
          <span></span>
        </div>
        ${state.jobs.map(renderJobRow).join("")}
      </div>
    `;
  }

  function renderJobRow(job) {
    const candidates = state.candidatesByJob.get(job.id) || [];
    const average = averageScore(candidates);
    return `
      <button class="oph-row oph-job-row" role="row" data-oph-action="select-job" data-oph-id="${escapeAttr(job.id)}" type="button">
        <span>
          <b class="oph-candidate-count">${escapeHtml(job.candidateCount ?? 0)}</b>
          ${job.newCandidateCount ? `<small>${escapeHtml(job.newCandidateCount)} new</small>` : ""}
        </span>
        <span>
          <b class="oph-linkish">${escapeHtml(job.title)}</b>
          <small>${escapeHtml([job.department, job.location].filter(Boolean).join(" - "))}</small>
        </span>
        <span>${escapeHtml(job.hiringLead || "Hiring team")}</span>
        <span>${formatDate(job.postedAt)}</span>
        <span>${escapeHtml(job.status || "Open")}</span>
        <span>${average ? `<b class="oph-score">${average}</b>` : "<small>Open</small>"}</span>
      </button>
    `;
  }

  function renderJobDetail() {
    const job = state.jobs.find((item) => item.id === state.selectedJobId);
    if (!job) return renderJobsTable();
    const candidates = filteredCandidates(state.selectedJobId);
    return `
      <div class="oph-job-detail-head">
        <button class="oph-back" data-oph-action="all-jobs" type="button">Back to jobs</button>
        <div>
          <span class="oph-eyebrow">RANKED APPLICATIONS</span>
          <h3>${escapeHtml(job.title)}</h3>
          <p>${escapeHtml([job.department, job.location, job.hiringLead].filter(Boolean).join(" - "))}</p>
        </div>
        <button class="oph-primary" data-oph-action="score-job" data-oph-id="${escapeAttr(job.id)}" type="button">
          ${state.scoring ? "Ranking..." : state.dataMode === "page" ? "Connect to rank" : "Rank"}
        </button>
      </div>
      <div class="oph-filter-row">
        <label>
          <span>Search</span>
          <input data-oph-input="query" value="${escapeAttr(state.query)}" placeholder="Name, status, source" />
        </label>
        <label>
          <span>Minimum score: ${state.minimumScore}</span>
          <input data-oph-input="minimum-score" type="range" min="0" max="95" step="5" value="${state.minimumScore}" />
        </label>
      </div>
      ${state.jobLoading ? renderLoading("Loading BambooHR applications...") : ""}
      ${!state.jobLoading && candidates.length ? `<div class="oph-candidate-list">${candidates.map(renderCandidate).join("")}</div>` : ""}
      ${!state.jobLoading && !candidates.length ? `
        <div class="oph-empty">
          <strong>No ranked candidates yet.</strong>
          <span>${state.dataMode === "page" ? "This job came from the BambooHR page. Backend credentials are needed to load applicants, resumes, and scores." : "Click Rank in BambooHR to score applicants against this job."}</span>
        </div>
      ` : ""}
    `;
  }

  function renderCandidate(candidate) {
    const expanded = state.expandedCandidateId === candidate.id;
    const score = candidate.analysis?.overallScore || 0;
    const tone = score >= 85 ? "strong" : score >= 72 ? "qualified" : score > 0 ? "review" : "empty";
    return `
      <article class="oph-candidate ${expanded ? "is-expanded" : ""}">
        <button class="oph-candidate-main" data-oph-action="toggle-candidate" data-oph-id="${escapeAttr(candidate.id)}" type="button">
          <span class="oph-avatar">${escapeHtml(initials(candidate.candidateName))}</span>
          <span>
            <b>${escapeHtml(candidate.candidateName)}</b>
            <small>${escapeHtml(candidate.status)} - ${escapeHtml(candidate.source)} - Applied ${formatDate(candidate.appliedAt)}</small>
          </span>
          <span class="oph-score tone-${tone}">${score || "--"}</span>
        </button>
        ${expanded ? renderCandidateDetail(candidate) : ""}
      </article>
    `;
  }

  function renderCandidateDetail(candidate) {
    const analysis = candidate.analysis || {};
    const assessments = analysis.requirementAssessments || [];
    return `
      <div class="oph-candidate-detail">
        <div>
          <span class="oph-eyebrow">FIT EVIDENCE</span>
          <p>${escapeHtml(analysis.signalSummary || "No scoring summary is available yet.")}</p>
          <div class="oph-chip-line">
            ${(analysis.dimensionScores || [])
              .map((item) => `<span><b>${escapeHtml(item.score)}</b>${escapeHtml(item.name)}</span>`)
              .join("")}
          </div>
        </div>
        <div class="oph-requirements">
          <strong>Requirements</strong>
          <ul>
            ${assessments
              .slice(0, 6)
              .map(
                (item) => `
                  <li class="is-${escapeAttr(item.status)}">
                    <span>${escapeHtml(item.name)}</span>
                    <small>${escapeHtml(item.status.replace("_", " "))}</small>
                  </li>
                `,
              )
              .join("")}
          </ul>
        </div>
        <div class="oph-candidate-actions">
          <button data-oph-action="download-resume" data-oph-id="${escapeAttr(candidate.id)}" type="button">Download resume</button>
        </div>
      </div>
    `;
  }

  function renderResumeModal() {
    const preview = state.resumePreview;
    return `
      <div class="oph-modal-backdrop">
        <section class="oph-resume-modal" role="dialog" aria-modal="true" aria-label="${escapeAttr(preview.candidate.candidateName)} resume">
          <header>
            <div>
              <span class="oph-eyebrow">BAMBOOHR RESUME</span>
              <h3>${escapeHtml(preview.candidate.candidateName)}</h3>
            </div>
            <button data-oph-action="close-resume" type="button" aria-label="Close resume">Close</button>
          </header>
          <div class="oph-resume-pages">
            ${preview.pages
              .map(
                (url, index) => `
                  <figure>
                    <img src="${escapeAttr(url)}" alt="${escapeAttr(preview.candidate.candidateName)} resume page ${index + 1}" />
                    ${preview.pages.length > 1 ? `<figcaption>${index + 1}</figcaption>` : ""}
                  </figure>
                `,
              )
              .join("")}
          </div>
          <footer>
            <button data-oph-action="download-resume" data-oph-id="${escapeAttr(preview.candidate.id)}" type="button">Download resume</button>
            <button class="oph-primary" data-oph-action="close-resume" type="button">Done</button>
          </footer>
        </section>
      </div>
    `;
  }

  function renderCandidateInsightModal() {
    const candidate = findCandidate(state.expandedCandidateId);
    if (!candidate) return "";
    const analysis = candidate.analysis || {};
    const score = analysis.overallScore || 0;
    const tone = scoreTone(score);
    const dimensions = (analysis.dimensionScores || []).slice(0, 4);
    const questions = (analysis.interviewQuestions || []).slice(0, 4);
    const matchedRequirements = (analysis.requirementAssessments || [])
      .filter((item) => item.status === "matched")
      .slice(0, 8);
    const missingRequirements = (analysis.requirementAssessments || [])
      .filter((item) => item.status === "missing" || item.status === "partial")
      .slice(0, 5);
    const resumeLength = candidate.resumeText ? `${candidate.resumeText.length} chars` : "not available";
    return `
      <div class="oph-modal-backdrop">
        <section class="oph-candidate-modal" role="dialog" aria-modal="true" aria-label="${escapeAttr(candidate.candidateName)} score details">
          <header class="oph-candidate-modal-head">
            <div>
              <span class="oph-eyebrow">OUTPOSTHR SCORECARD</span>
              <h3>${escapeHtml(candidate.candidateName)}</h3>
              <p>${escapeHtml(candidate.status || "Applicant")} - ${formatDate(candidate.appliedAt)} - ${escapeHtml(candidate.location || "Location not listed")}</p>
            </div>
            <b class="oph-score-pill score-${tone}">${score || "--"}</b>
            <button class="oph-candidate-modal-close" data-oph-action="close-candidate" type="button" aria-label="Close candidate details">X</button>
          </header>

          <div class="oph-candidate-modal-body">
            <section class="oph-candidate-modal-card">
              <h4>Candidate Profile</h4>
              <dl>
                <div><dt>Email</dt><dd>${escapeHtml(candidate.email || "Not listed")}</dd></div>
                <div><dt>Phone</dt><dd>${escapeHtml(candidate.phone || "Not listed")}</dd></div>
                <div><dt>BambooHR application</dt><dd>${escapeHtml(candidate.bambooApplicationId || candidate.id)}</dd></div>
                <div><dt>Resume parse</dt><dd>${escapeHtml(candidate.resumeParseStatus || "unknown")} (${escapeHtml(resumeLength)})</dd></div>
                ${candidate.resumeParseNote ? `<div><dt>Parse note</dt><dd>${escapeHtml(candidate.resumeParseNote)}</dd></div>` : ""}
              </dl>
            </section>

            <section class="oph-candidate-modal-card">
              <h4>Fit Evidence</h4>
              <div class="oph-modal-dimensions">
                ${dimensions.length ? dimensions.map((dimension) => `
                  <span>
                    <b>${escapeHtml(dimension.score ?? "--")}</b>
                    ${escapeHtml(dimension.name || "Signal")}
                  </span>
                `).join("") : "<p>No dimension scores generated yet.</p>"}
              </div>
              <p class="oph-modal-fit-summary">${escapeHtml(analysis.signalSummary || "No scoring summary is available yet.")}</p>
            </section>

            <section class="oph-candidate-modal-card">
              <h4>Recommended Next Action</h4>
              <p>${escapeHtml(analysis.suggestedNextAction || "Review the candidate evidence before changing anything in BambooHR.")}</p>
            </section>

            <section class="oph-candidate-modal-card">
              <h4>Relevant Interview Questions</h4>
              <ul>
                ${questions.length ? questions.map((question) => `<li>${escapeHtml(question)}</li>`).join("") : "<li>Click Rank to generate interview questions.</li>"}
              </ul>
            </section>

            <section class="oph-candidate-modal-card">
              <h4>Matched Requirements</h4>
              <ul class="oph-modal-requirements">
                ${matchedRequirements.length ? matchedRequirements.map(renderModalRequirement).join("") : "<li>No direct requirement matches found yet.</li>"}
              </ul>
            </section>

            ${missingRequirements.length ? `
              <section class="oph-candidate-modal-card">
                <h4>Needs Confirmation</h4>
                <ul class="oph-modal-requirements is-missing">
                  ${missingRequirements.map(renderModalRequirement).join("")}
                </ul>
              </section>
            ` : ""}
          </div>

        </section>
      </div>
    `;
  }

  function renderModalRequirement(requirement) {
    const evidence = Array.isArray(requirement.evidence) ? requirement.evidence[0] : "";
    const detail = evidence || requirement.rationale || requirement.recommendedAction || "";
    return `
      <li>
        <b>${escapeHtml(requirement.name || "Requirement")}</b>
        ${detail ? `<span>${escapeHtml(detail)}</span>` : ""}
      </li>
    `;
  }

  function renderLoading(label = "Syncing OutpostHR workspace...") {
    return `<div class="oph-loading"><span></span>${escapeHtml(label)}</div>`;
  }

  function scheduleAnnotateBambooTables() {
    window.clearTimeout(annotateTimer);
    annotateTimer = window.setTimeout(() => {
      annotateBambooTables();
    }, BAMBOO_MUTATION_DEBOUNCE_MS);
  }

  function shouldDelayStartupAnnotations() {
    return isBambooHiringPage() && !startupAnnotationGateOpen;
  }

  function syncBambooRouteState() {
    if (observedPathname === location.pathname) return;
    observedPathname = location.pathname;
    state.rankingSettingsOpen = false;
    state.fixedPlacements.clear();
    document.querySelectorAll(".oph-native-panel, .oph-rank-panel, .oph-ranked-panel").forEach((panel) => panel.remove());
    clearBambooCandidateColumnLayout();
    clearBambooCandidateAnnotations();
    resetStartupAnnotationGate();
  }

  function resetStartupAnnotationGate() {
    startupAnnotationGateOpen = !isBambooHiringPage();
    startupAnnotationStartedAt = performance.now();
    window.clearTimeout(startupAnnotationTimer);
  }

  function scheduleStartupAnnotation() {
    window.clearTimeout(startupAnnotationTimer);
    const remaining = BAMBOO_STARTUP_MAX_WAIT_MS - startupAnnotationElapsed();
    const delay = remaining > 0
      ? Math.min(BAMBOO_STARTUP_STABLE_MS, remaining)
      : BAMBOO_STARTUP_STABLE_MS;
    startupAnnotationTimer = window.setTimeout(() => {
      annotateBambooTables();
    }, delay);
  }

  function isOutpostMutation(target) {
    if (!(target instanceof Element)) return false;
    return Boolean(
      root.contains(target) ||
        target.closest(".oph-native-panel") ||
        target.closest(".oph-rank-panel") ||
        target.closest(".oph-bamboo-row-actions") ||
        target.closest(".oph-bamboo-candidate-detail") ||
        target.closest(".oph-bamboo-candidate-detail-row"),
    );
  }

  function annotateBambooTables() {
    if (shouldDelayStartupAnnotations() && !isBambooStartupReadyForOutpost()) {
      scheduleStartupAnnotation();
      return;
    }
    clearStartupAnnotationGate();
    ensureJobScoringPanel();
    ensureRankButton();
    removeRankedCandidatesPanels();
    if (isBambooCandidateTableVisible()) {
      annotateBambooCandidateColumns();
      annotateBambooCandidateRows();
    } else {
      clearBambooCandidateColumnLayout();
      clearBambooCandidateAnnotations();
    }
  }

  function clearStartupAnnotationGate() {
    if (startupAnnotationGateOpen) return;
    startupAnnotationGateOpen = true;
    window.clearTimeout(startupAnnotationTimer);
  }

  function isBambooStartupReadyForOutpost() {
    if (!isBambooJobDetailPage()) return true;
    if (!findTopJobActionToolbar()) return false;
    if (isBambooCandidateTableVisible()) return true;
    if (isBambooCandidatesTabActive() || isBambooCandidateSurfaceLoading()) return false;
    if (isBambooJobDescriptionTabActive()) return true;
    return startupWaitExceeded();
  }

  function startupWaitExceeded() {
    return startupAnnotationElapsed() >= BAMBOO_STARTUP_MAX_WAIT_MS;
  }

  function startupAnnotationElapsed() {
    return performance.now() - startupAnnotationStartedAt;
  }

  function isBambooCandidatesTabActive() {
    return isBambooTabActive(/^Candidates(?:\s|\(|$)/i);
  }

  function isBambooJobDescriptionTabActive() {
    return isBambooTabActive(/^Job Description(?:\s|$)/i);
  }

  function isBambooCandidateSurfaceLoading() {
    const pageText = cleanText(document.body?.innerText || "");
    return (
      /\bNew\s*\(\d+\)/i.test(pageText) &&
      /\bReviewed\s*\(\d+\)/i.test(pageText) &&
      /\bSchedule Interview\s*\(\d+\)/i.test(pageText)
    );
  }

  function isBambooTabActive(pattern) {
    return visibleElements("a,button,[role='tab']")
      .filter((element) => !root.contains(element))
      .some((element) => pattern.test(cleanText(element.textContent)) && isActiveBambooTab(element));
  }

  function isActiveBambooTab(element) {
    const selected = `${element.getAttribute("aria-selected") || ""} ${element.getAttribute("aria-current") || ""}`;
    if (/\b(true|page|step|location)\b/i.test(selected)) return true;
    const classes = `${element.className || ""} ${element.parentElement?.className || ""}`;
    if (/\b(active|selected|current)\b/i.test(classes)) return true;
    const style = getComputedStyle(element);
    return isBambooGreenColor(style.color) || isBambooGreenColor(style.borderBottomColor);
  }

  function isBambooGreenColor(value) {
    const match = String(value || "").match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/i);
    if (!match) return false;
    const [, red, green, blue] = match.map(Number);
    return red <= 90 && green >= 90 && green > red * 1.25 && green > blue * 1.25;
  }

  function ensureJobScoringPanel() {
    if (!isBambooJobDetailPage()) {
      document.querySelectorAll(".oph-native-panel").forEach((panel) => panel.remove());
      document.querySelectorAll(".oph-rank-panel").forEach((panel) => panel.remove());
      return;
    }

    const job = currentPageJob();
    updateJob(job);
    state.selectedJobId = job.id;

    let panel = document.querySelector(".oph-native-panel");
    if (!panel) {
      panel = document.createElement("section");
      panel.className = "oph-native-panel";
      panel.setAttribute("aria-label", "OutpostHR scoring weights");
    }

    const placement = findOutpostSettingsPlacement();
    if (!placement) {
      panel.remove();
      return;
    }
    placeOutpostControl(panel, placement);

    panel.dataset.ophJobId = job.id;
    panel.classList.toggle("is-candidate-view", isBambooCandidateTableVisible());
    panel.classList.toggle("is-open", state.rankingSettingsOpen);
    panel.classList.toggle("is-fallback", placement?.mode === "fallback");
    panel.classList.toggle("is-fixed", placement?.mode === "settings-fixed");
    const candidates = state.candidatesByJob.get(job.id) || [];
    const weights = weightsForJob(job.id);
    const signature = JSON.stringify({
      jobId: job.id,
      scoring: state.scoring,
      loading: state.jobLoading,
      dataMode: state.dataMode,
      error: state.error,
      notice: state.notice,
      candidateCount: candidates.length,
      open: state.rankingSettingsOpen,
      weights,
    });
    if (panel.dataset.ophSignature === signature) return;

    panel.dataset.ophSignature = signature;
    panel.innerHTML = renderNativeJobPanel(job, candidates, weights);
  }

  function ensureRankButton() {
    if (!isBambooJobDetailPage() || !isBambooCandidateTableVisible()) {
      document.querySelectorAll(".oph-rank-panel").forEach((panel) => panel.remove());
      return;
    }

    const job = currentPageJob();
    updateJob(job);
    state.selectedJobId = job.id;

    let panel = document.querySelector(".oph-rank-panel");
    if (!panel) {
      panel = document.createElement("section");
      panel.className = "oph-rank-panel";
      panel.setAttribute("aria-label", "OutpostHR rank candidates");
    }

    const placement = findRankButtonPlacement();
    if (!placement) {
      panel.remove();
      return;
    }
    placeOutpostControl(panel, placement);
    panel.classList.toggle("is-fixed", placement?.mode === "rank-fixed");

    const signature = JSON.stringify({
      jobId: job.id,
      scoring: state.scoring,
      dataMode: state.dataMode,
    });
    if (panel.dataset.ophSignature === signature) return;
    panel.dataset.ophSignature = signature;
    panel.innerHTML = renderRankButton(job);
  }

  function renderRankButton(job) {
    const isRanking = state.scoring;
    return `
      <button class="oph-rank-trigger ${isRanking ? "is-loading" : ""}" data-oph-action="rank-job" data-oph-id="${escapeAttr(job.id)}" type="button" ${isRanking ? "aria-busy=\"true\" disabled" : ""}>
        ${isRanking ? `<span class="oph-button-spinner" aria-hidden="true"></span>` : logoMarkup()}
        <span>${isRanking ? "Ranking" : "Rank"}</span>
      </button>
    `;
  }

  function logoMarkup() {
    const url = extensionAssetUrl("logofinal.png");
    if (!url) return `<span class="oph-control-logo" aria-hidden="true"></span>`;
    return `<img class="oph-control-logo" src="${escapeAttr(url)}" alt="" />`;
  }

  function extensionAssetUrl(path) {
    try {
      return extensionApi?.runtime?.getURL(path) || "";
    } catch {
      return "";
    }
  }

  function removeRankedCandidatesPanels() {
    document.querySelectorAll(".oph-ranked-panel").forEach((panel) => panel.remove());
  }

  function renderRankedCandidateDetail(candidate) {
    const analysis = candidate.analysis || {};
    const score = analysis.overallScore || 0;
    const tone = scoreTone(score);
    const dimensions = analysis.dimensionScores || [];
    const questions = (analysis.interviewQuestions || []).slice(0, 4);
    const matchedRequirements = (analysis.requirementAssessments || [])
      .filter((item) => item.status === "matched")
      .slice(0, 8);
    const missingRequirements = (analysis.requirementAssessments || [])
      .filter((item) => item.status === "missing" || item.status === "partial")
      .slice(0, 5);
    return `
      <div class="oph-bamboo-candidate-detail">
        <article class="oph-detail-card">
          <header class="oph-detail-head">
            <span class="oph-detail-avatar">${escapeHtml(initials(candidate.candidateName))}</span>
            <div>
              <h3>${escapeHtml(candidate.candidateName)}</h3>
              <p><b>${escapeHtml(candidate.status || "Applicant")}</b><span>&middot;</span>Applied ${formatDate(candidate.appliedAt)}<span>&middot;</span>${escapeHtml(candidate.location || "Location not listed")}</p>
            </div>
            <div class="oph-detail-score">
              <b class="oph-score-ring score-${tone}">${score || "--"}</b>
            </div>
            <button class="oph-detail-collapse" data-oph-action="toggle-candidate" data-oph-id="${escapeAttr(candidate.id)}" type="button" aria-label="Collapse candidate details">^</button>
          </header>

          <div class="oph-detail-grid">
            <section class="oph-profile-section">
              <span class="oph-eyebrow">CANDIDATE PROFILE</span>
              <h4>${escapeHtml(candidate.candidateName)}</h4>
              <ul>
                <li>Status: ${escapeHtml(candidate.status || "Applicant")}</li>
                <li>Applied: ${formatDate(candidate.appliedAt)}</li>
                <li>Location: ${escapeHtml(candidate.location || "Not listed")}</li>
                <li>Email: ${escapeHtml(candidate.email || "Not listed")}</li>
                <li>Phone: ${escapeHtml(candidate.phone || "Not listed")}</li>
                <li>BambooHR application: ${escapeHtml(candidate.bambooApplicationId || candidate.id)}</li>
              </ul>
              <h4>Relevant Interview Questions</h4>
              <ul>
                ${questions.length ? questions.map((question) => `<li>${escapeHtml(question)}</li>`).join("") : "<li>Click Rank to generate interview questions.</li>"}
              </ul>
            </section>

            <section class="oph-fit-section">
              <span class="oph-eyebrow">FIT EVIDENCE</span>
              <div class="oph-dimension-grid">
                ${dimensions
                  .slice(0, 4)
                  .map((dimension) => `
                    <span>
                      <b>${escapeHtml(dimension.score ?? "--")}</b>
                      ${escapeHtml(dimension.name || "Signal")}
                    </span>
                  `)
                  .join("")}
              </div>
              <p class="oph-fit-summary">${escapeHtml(analysis.signalSummary || "No scoring summary is available yet.")}</p>
              <div class="oph-next-action">
                <strong>Recommended next action</strong>
                <p>${escapeHtml(analysis.suggestedNextAction || "Review the candidate evidence before changing anything in BambooHR.")}</p>
              </div>
              <div class="oph-requirement-block">
                <strong>Matched requirements</strong>
                <ul>
                  ${matchedRequirements.length ? matchedRequirements.map(renderDetailRequirement).join("") : "<li>No direct requirement matches found yet.</li>"}
                </ul>
              </div>
              ${missingRequirements.length ? `
                <div class="oph-requirement-block is-missing">
                  <strong>Needs confirmation</strong>
                  <ul>
                    ${missingRequirements.map(renderDetailRequirement).join("")}
                  </ul>
                </div>
              ` : ""}
            </section>
          </div>

        </article>
      </div>
    `;
  }

  function renderDetailRequirement(requirement) {
    const evidence = Array.isArray(requirement.evidence) ? requirement.evidence[0] : "";
    return `
      <li>
        <span>${escapeHtml(requirement.status === "matched" ? "+" : "!")}</span>
        <div>
          <b>${escapeHtml(requirement.name || "Requirement")}<em>${escapeHtml(requirement.importance || requirement.status || "signal")}</em></b>
          ${evidence ? `<small>${escapeHtml(evidence)}</small>` : requirement.rationale ? `<small>${escapeHtml(requirement.rationale)}</small>` : ""}
        </div>
      </li>
    `;
  }

  function rankedStrengths(analysis) {
    const matched = analysis.matchedResumeEvidence || [];
    const assessments = (analysis.requirementAssessments || [])
      .filter((item) => item.status === "matched")
      .map((item) => item.name);
    return [...matched, ...assessments].filter(Boolean).slice(0, 5);
  }

  function rankedWeaknesses(analysis) {
    return [...(analysis.risksOrConcerns || []), ...(analysis.missingJobRequirements || [])]
      .filter(Boolean)
      .slice(0, 5);
  }

  function candidateRank(candidate, candidates) {
    const ranked = sortCandidates(candidates).filter((item) => item.analysis?.overallScore > 0);
    const index = ranked.findIndex((item) => item.id === candidate.id);
    return index >= 0 ? index + 1 : 0;
  }

  function scoreTone(score = 0) {
    if (score >= 80) return "excellent";
    if (score >= 50) return "good";
    if (score > 0) return "low";
    return "unscored";
  }

  function insertCandidateDetail(row, candidate) {
    removeCandidateDetail(row);
    if (row.tagName === "TR") {
      const detailRow = document.createElement("tr");
      detailRow.className = "oph-bamboo-candidate-detail-row";
      detailRow.dataset.outposthrDetailFor = candidate.id;
      const cell = document.createElement("td");
      cell.colSpan = 99;
      cell.innerHTML = renderRankedCandidateDetail(candidate);
      detailRow.appendChild(cell);
      row.insertAdjacentElement("afterend", detailRow);
      return;
    }

    const detail = document.createElement("div");
    detail.className = "oph-bamboo-candidate-detail-row";
    detail.dataset.outposthrDetailFor = candidate.id;
    detail.innerHTML = renderRankedCandidateDetail(candidate);
    row.insertAdjacentElement("afterend", detail);
  }

  function removeCandidateDetail(row) {
    const candidateId = row.dataset.outposthrCandidateId;
    if (!candidateId) return;
    const next = row.nextElementSibling;
    if (next?.dataset?.outposthrDetailFor === candidateId) {
      next.remove();
    }
  }

  function detailForCandidateRow(row) {
    const candidateId = row.dataset.outposthrCandidateId;
    const next = row.nextElementSibling;
    return next?.dataset?.outposthrDetailFor === candidateId ? next : null;
  }

  function insertRankCell(row, cell) {
    if (row.tagName === "TR") {
      const anchorCell = nativeCandidateActionTableCell(row);
      if (anchorCell && anchorCell.parentElement === row) {
        row.insertBefore(cell, anchorCell);
      } else if (row.children.length >= 6) {
        row.insertBefore(cell, row.lastElementChild);
      } else {
        row.appendChild(cell);
      }
      return;
    }

    row.appendChild(cell);
  }

  function nativeCandidateActionAnchor(row, referenceElement = null) {
    const rowRect = row.getBoundingClientRect();
    const referenceRect = referenceElement?.getBoundingClientRect?.() || null;
    const controls = [...row.querySelectorAll("button,[role='button']")]
      .filter((control) => {
        if (control.closest(".oph-bamboo-row-actions")) return false;
        if (control.closest(".oph-bamboo-candidate-detail")) return false;
        if (root.contains(control)) return false;
        const rect = control.getBoundingClientRect();
        const label = `${control.getAttribute("aria-label") || ""} ${control.getAttribute("title") || ""} ${cleanText(control.textContent)}`;
        return (
          rect.width > 0 &&
          rect.width <= 120 &&
          rect.left >= rowRect.left + rowRect.width * 0.72 &&
          isVerticallyAligned(rect, referenceRect) &&
          (/more|menu|action|options|ellipsis/i.test(label) || cleanText(control.textContent).length <= 4)
        );
      })
      .sort((left, right) => right.getBoundingClientRect().left - left.getBoundingClientRect().left);
    return controls[0] || null;
  }

  function nativeCandidateActionTableCell(row) {
    const rowRect = row.getBoundingClientRect();
    return [...row.children]
      .filter((child) => /^(TD|TH)$/i.test(child.tagName))
      .filter((child) => (
        !child.classList.contains("oph-bamboo-row-actions") &&
        !child.classList.contains("oph-bamboo-candidate-detail")
      ))
      .filter((child) => {
        const rect = child.getBoundingClientRect();
        return (
          rect.width > 0 &&
          rect.width <= 260 &&
          rect.left >= rowRect.left + rowRect.width * 0.72 &&
          isNativeActionShell(child)
        );
      })
      .sort((left, right) => right.getBoundingClientRect().left - left.getBoundingClientRect().left)[0] || null;
  }

  function nativeCandidateActionChild(row) {
    const rowRect = row.getBoundingClientRect();
    return [...row.children]
      .filter((child) => {
        if (child.classList.contains("oph-bamboo-row-actions")) return false;
        if (child.classList.contains("oph-bamboo-candidate-detail")) return false;
        const rect = child.getBoundingClientRect();
        return (
          rect.width > 0 &&
          rect.width <= 150 &&
          rect.height > 0 &&
          rect.left >= rowRect.left + rowRect.width * 0.72 &&
          isNativeActionShell(child)
        );
      })
      .sort((left, right) => right.getBoundingClientRect().left - left.getBoundingClientRect().left)[0] || null;
  }

  function nativeCandidateActionNearLink(link) {
    const linkRect = link.getBoundingClientRect();
    return [...document.querySelectorAll("button,[role='button']")]
      .filter((control) => {
        if (root.contains(control)) return false;
        if (control.closest(".oph-bamboo-row-actions")) return false;
        if (control.closest(".oph-bamboo-candidate-detail")) return false;
        const rect = control.getBoundingClientRect();
        const label = controlLabel(control);
        const text = cleanText(control.textContent);
        return (
          rect.width > 0 &&
          rect.width <= 120 &&
          rect.height > 0 &&
          rect.height <= 72 &&
          rect.left >= Math.max(window.innerWidth * 0.68, linkRect.right + 240) &&
          isVerticallyAligned(rect, linkRect, 64) &&
          (/more|menu|action|options|ellipsis/i.test(label) || text.length <= 4)
        );
      })
      .sort((left, right) => right.getBoundingClientRect().left - left.getBoundingClientRect().left)[0] || null;
  }

  function sharedCandidateRowForAction(link, action) {
    if (!action) return null;
    const linkRect = link.getBoundingClientRect();
    let element = link.parentElement;
    while (element && element !== document.body && !root.contains(element)) {
      if (element.contains(action)) {
        const rect = element.getBoundingClientRect();
        if (
          rect.width >= 640 &&
          rect.height >= 48 &&
          rect.height <= 220 &&
          isVerticallyAligned(rect, linkRect, Math.max(80, rect.height / 2))
        ) {
          return element;
        }
      }
      element = element.parentElement;
    }
    return null;
  }

  function isVerticallyAligned(rect, referenceRect, tolerance = 80) {
    if (!referenceRect) return true;
    const center = rect.top + rect.height / 2;
    const referenceCenter = referenceRect.top + referenceRect.height / 2;
    return Math.abs(center - referenceCenter) <= tolerance;
  }

  function isNativeActionShell(element) {
    const label = controlLabel(element);
    const text = cleanText(element.innerText || element.textContent || "");
    const compactMenuControls = [...element.querySelectorAll("button,[role='button']")]
      .filter((control) => {
        const rect = control.getBoundingClientRect();
        const controlText = cleanText(control.textContent);
        return (
          rect.width > 0 &&
          rect.width <= 120 &&
          (/more|menu|action|options|ellipsis/i.test(controlLabel(control)) || controlText.length <= 4)
        );
      });
    return compactMenuControls.length > 0 || text.length <= 4 || /more|menu|action|options|ellipsis/i.test(label);
  }

  function directChildWithin(parent, node) {
    let current = node;
    while (current && current.parentElement !== parent) {
      current = current.parentElement;
    }
    return current?.parentElement === parent ? current : null;
  }

  function reorderRankedCandidateRows(items) {
    if (!items.length || state.rankedPanelJobId !== currentSelectedJobId()) return;
    if (!items.some((item) => item.candidate.analysis?.overallScore > 0)) return;

    const groups = new Map();
    for (const item of items) {
      const parent = item.row.parentElement;
      if (!parent) continue;
      const current = groups.get(parent) || [];
      current.push(item);
      groups.set(parent, current);
    }

    for (const [parent, group] of groups) {
      const sorted = [...group].sort((left, right) => {
        const leftScore = left.candidate.analysis?.overallScore || 0;
        const rightScore = right.candidate.analysis?.overallScore || 0;
        return rightScore - leftScore || left.rank - right.rank;
      });
      if (group.every((item, index) => item.row === sorted[index].row)) continue;
      for (const item of sorted) {
        const detail = detailForCandidateRow(item.row);
        parent.appendChild(item.row);
        if (detail) parent.appendChild(detail);
      }
    }
  }

  function renderNativeJobPanel(job, candidates, weights) {
    const status = state.error || state.notice;
    const isOpen = state.rankingSettingsOpen;
    return `
      <button class="oph-ranking-trigger oph-settings-trigger" data-oph-action="toggle-ranking-settings" data-oph-id="${escapeAttr(job.id)}" type="button" aria-expanded="${isOpen}">
        ${logoMarkup()}
        <span>OutpostHR Settings</span>
      </button>
      ${isOpen ? `
        <div class="oph-ranking-dropdown" role="region" aria-label="OutpostHR settings">
          <div class="oph-ranking-dropdown-head">
            <span class="oph-eyebrow">OUTPOSTHR SCORING</span>
            <strong>OutpostHR Settings</strong>
            <small>Adjust scoring weights for this BambooHR job.</small>
          </div>
          ${status ? `<div class="oph-native-alert ${state.error ? "is-error" : ""}">${escapeHtml(status)}</div>` : ""}
          ${renderIntegrationSetup()}
          <div class="oph-weight-grid">
            ${weightControls(weights)}
          </div>
          <div class="oph-native-actions">
            <button class="oph-native-secondary" data-oph-action="save-weights" data-oph-id="${escapeAttr(job.id)}" type="button">Save changes</button>
          </div>
        </div>
      ` : ""}
    `;
  }

  function weightControls(weights) {
    return weightConfig()
      .map(
        (item) => `
          <label class="oph-weight-row">
            <span>
              <b>${escapeHtml(item.label)}</b>
              <small>${escapeHtml(item.hint)}</small>
            </span>
            <input data-oph-weight="${escapeAttr(item.key)}" type="range" min="0" max="100" step="5" value="${escapeAttr(weights[item.key])}" />
            <strong data-oph-weight-value>${escapeHtml(weights[item.key])}%</strong>
          </label>
        `,
      )
      .join("");
  }

  function findJobDetailPanelTarget() {
    const tabArea = [...document.querySelectorAll("nav, [role='tablist'], div, section")]
      .filter((element) => !root.contains(element) && !element.closest(".oph-native-panel"))
      .find((element) => {
        const text = cleanText(element.innerText || element.textContent || "");
        const rect = element.getBoundingClientRect();
        return (
          /\bCandidates\b/i.test(text) &&
          /\bJob Description\b/i.test(text) &&
          rect.width >= 520 &&
          rect.height > 20 &&
          rect.height <= 180
        );
      });
    if (tabArea) return tabArea;

    const heading = [...document.querySelectorAll("h1,h2")]
      .filter((element) => !root.contains(element))
      .find((element) => cleanText(element.textContent) && !/^Hiring$/i.test(cleanText(element.textContent)));
    return heading?.parentElement || document.body.firstElementChild || document.body;
  }

  function findOutpostSettingsPlacement() {
    return findTopJobActionToolbar();
  }

  function findRankButtonPlacement() {
    const newCandidate = visibleElements("button,a,[role='button']")
      .find((element) => /new candidate/i.test(cleanText(element.textContent)));
    const candidateToolbar = compactToolbarPlacementForControl(newCandidate, { mode: "rank-toolbar" });
    if (candidateToolbar) return candidateToolbar;

    const actionToolbar = visibleElements("div,section,header")
      .filter((element) => (
        !root.contains(element) &&
        !element.closest(".oph-native-panel") &&
        !element.closest(".oph-rank-panel")
      ))
      .map((element) => {
        const rect = element.getBoundingClientRect();
        const controls = toolbarControls(element);
        return { element, rect, controls };
      })
      .filter(({ rect, controls }) => (
        controls.length >= 3 &&
        rect.width >= 160 &&
        rect.width <= 620 &&
        rect.height >= 32 &&
        rect.height <= 96 &&
        rect.right >= window.innerWidth * 0.55
      ))
      .sort((left, right) => left.rect.top - right.rect.top || right.rect.width - left.rect.width)[0];
    if (actionToolbar) return placementFromToolbar(actionToolbar.element, actionToolbar.controls, { mode: "rank-toolbar" });

    return null;
  }

  function findTopJobActionToolbar() {
    const controls = topJobActionControls();
    if (!controls.length) return null;

    const targetControl = controls[0];
    const toolbar = compactToolbarElementForControl(targetControl);
    if (!toolbar) return fixedPlacementBesideControl(controls[0], "settings-fixed");

    return {
      parent: toolbar,
      anchor: directChildWithin(toolbar, targetControl) || directChildWithin(toolbar, controls[0]),
      mode: "settings-toolbar",
    };
  }

  function topJobActionControls() {
    const newCandidate = visibleElements("button,a,[role='button']")
      .find((element) => /new candidate/i.test(cleanText(element.textContent)));
    const newCandidateTop = newCandidate?.getBoundingClientRect().top;
    const topLimit = Number.isFinite(newCandidateTop) ? newCandidateTop - 54 : window.innerHeight * 0.55;
    const groups = groupControlsByRow(
      visibleElements("button,a,[role='button']")
        .filter((element) => (
          !root.contains(element) &&
          !element.closest(".oph-native-panel") &&
          !element.closest(".oph-rank-panel")
        ))
        .filter((element) => {
          const rect = element.getBoundingClientRect();
          const label = controlLabel(element);
          return (
            rect.top >= 48 &&
            rect.top < topLimit &&
            rect.right >= window.innerWidth * 0.54 &&
            isCompactActionControl(rect) &&
            !/new candidate|statuses|still in the running|more|received|email|candidate info|job description/i.test(label)
          );
        }),
    );

    return groups
      .filter((group) => group.length >= 3)
      .sort((left, right) => (
        left[0].getBoundingClientRect().top - right[0].getBoundingClientRect().top ||
        right.length - left.length ||
        left[0].getBoundingClientRect().left - right[0].getBoundingClientRect().left
      ))[0] || [];
  }

  function settingsAnchorControl(controls) {
    const collaborator = controls.find((element) => /collaborat|collaborating|collaborator|people|team/i.test(controlLabel(element)));
    if (collaborator) return collaborator;
    return controls.length >= 4 ? controls[1] : controls[0];
  }

  function fixedPlacementNearTopActions(mode) {
    const controls = topJobActionControls();
    return fixedPlacementBesideControl(controls[0], mode);
  }

  function fixedPlacementBesideControl(control, mode) {
    const cached = cachedFixedPlacement(mode);
    if (cached) return cached;
    if (!control) return null;
    const rect = control.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    const width = mode === "settings-fixed" ? 205 : 120;
    const placement = {
      parent: document.body,
      anchor: null,
      fixedLeft: Math.max(16, Math.round(rect.left - width - 12)),
      fixedTop: Math.max(16, Math.round(rect.top + (rect.height - 38) / 2)),
      mode,
    };
    state.fixedPlacements.set(mode, {
      key: fixedPlacementKey(mode),
      placement: { ...placement },
    });
    return placement;
  }

  function cachedFixedPlacement(mode) {
    const cached = state.fixedPlacements.get(mode);
    if (cached?.key !== fixedPlacementKey(mode)) return null;
    return { ...cached.placement };
  }

  function fixedPlacementKey(mode) {
    return `${mode}:${location.pathname}:${Math.round(window.innerWidth)}`;
  }

  function fallbackOutpostControlPlacement(mode = "fallback", target = findJobDetailPanelTarget()) {
    if (mode.endsWith("-fixed")) {
      return {
        parent: document.body,
        anchor: null,
        fixedLeft: Math.max(16, Math.round(window.innerWidth - 460)),
        fixedTop: 272,
        mode,
      };
    }
    return target ? { parent: target.parentElement || document.body, anchor: target.nextSibling, mode } : null;
  }

  function compactToolbarPlacementForControl(control, options = {}) {
    const toolbar = compactToolbarElementForControl(control);
    if (!toolbar) return null;
    return placementFromToolbar(toolbar, toolbarControls(toolbar), options);
  }

  function compactToolbarElementForControl(control) {
    if (!control) return null;
    let current = control.parentElement;
    let fallback = null;
    while (current && current !== document.body) {
      if (root.contains(current) || current.closest(".oph-native-panel") || current.closest(".oph-rank-panel")) return null;
      const rect = current.getBoundingClientRect();
      const controls = toolbarControls(current);
      if (controls.length >= 2 && rect.height >= 30 && rect.height <= 104 && rect.width >= 150) {
        if (rect.width <= 620) return current;
        fallback = fallback || current;
      }
      current = current.parentElement;
    }
    return fallback;
  }

  function placementFromToolbar(toolbar, controls, options = {}) {
    const index = Number.isInteger(options.anchorIndex) ? options.anchorIndex : 0;
    const anchorControl = controls[Math.max(0, Math.min(index, controls.length - 1))];
    return {
      parent: toolbar,
      anchor: anchorControl ? directChildWithin(toolbar, anchorControl) : null,
      mode: options.mode || "toolbar",
    };
  }

  function toolbarControls(element) {
    return visibleElements("button,a,[role='button'],input,select,[role='combobox']", element)
      .filter((control) => (
        !root.contains(control) &&
        !control.closest(".oph-native-panel") &&
        !control.closest(".oph-rank-panel")
      ));
  }

  function groupControlsByRow(controls) {
    const groups = [];
    const sorted = [...controls].sort((left, right) => {
      const leftRect = left.getBoundingClientRect();
      const rightRect = right.getBoundingClientRect();
      return leftRect.top - rightRect.top || leftRect.left - rightRect.left;
    });
    for (const control of sorted) {
      const rect = control.getBoundingClientRect();
      const group = groups.find((items) => Math.abs(items[0].getBoundingClientRect().top - rect.top) <= 12);
      if (group) {
        group.push(control);
      } else {
        groups.push([control]);
      }
    }
    return groups.map((items) => items.sort((left, right) => (
      left.getBoundingClientRect().left - right.getBoundingClientRect().left
    )));
  }

  function isCompactActionControl(rect) {
    return rect.width >= 28 && rect.width <= 96 && rect.height >= 28 && rect.height <= 64;
  }

  function controlLabel(element) {
    return cleanText([
      element?.getAttribute?.("aria-label"),
      element?.getAttribute?.("title"),
      element?.textContent,
    ].filter(Boolean).join(" "));
  }

  function visibleElements(selector, parent = document) {
    return [...parent.querySelectorAll(selector)].filter((element) => {
      if (!(element instanceof Element)) return false;
      const rect = element.getBoundingClientRect();
      return rect.width > 0 && rect.height > 0;
    });
  }

  function placeOutpostControl(panel, placement) {
    if (!placement?.parent) return;
    if (placement.parent === panel || panel.contains(placement.parent)) return;
    if (placement.mode?.endsWith("-fixed")) {
      panel.style.setProperty("--oph-fixed-left", `${placement.fixedLeft}px`);
      panel.style.setProperty("--oph-fixed-top", `${placement.fixedTop}px`);
      if (panel.parentElement !== document.body) document.body.appendChild(panel);
      return;
    }
    panel.style.removeProperty("--oph-fixed-left");
    panel.style.removeProperty("--oph-fixed-top");
    if (placement.anchor && placement.anchor !== panel) {
      if (panel.parentElement === placement.parent && panel.nextSibling === placement.anchor) return;
      placement.parent.insertBefore(panel, placement.anchor);
      return;
    }
    if (panel.parentElement === placement.parent && panel.nextSibling === null) return;
    placement.parent.appendChild(panel);
  }

  function weightConfig() {
    return [
      { key: "resume", label: "Resume evidence", hint: "Parsed PDF/DOCX text and attachment evidence" },
      { key: "required", label: "Requirements fulfilled", hint: "Must-have skills, tools, and responsibilities matched" },
      { key: "preferred", label: "Preferred requirements", hint: "Nice-to-have signals from the posting" },
    ];
  }

  function defaultWeights() {
    return {
      resume: 50,
      required: 35,
      preferred: 15,
      rating: 0,
      signals: 0,
    };
  }

  function weightsForJob(jobId) {
    if (!jobId) return defaultWeights();
    const cached = state.weightsByJob.get(jobId);
    if (cached) {
      const weights = sanitizeWeights(cached);
      state.weightsByJob.set(jobId, weights);
      return weights;
    }
    let weights = defaultWeights();
    try {
      const saved = JSON.parse(localStorage.getItem(weightsStorageKey(jobId)) || "null");
      if (saved && typeof saved === "object") {
        weights = sanitizeWeights({ ...weights, ...saved });
      }
    } catch {
      weights = defaultWeights();
    }
    weights = sanitizeWeights(weights);
    state.weightsByJob.set(jobId, weights);
    return weights;
  }

  function saveWeights(jobId, options = {}) {
    if (!jobId) return;
    const panel = [...document.querySelectorAll(".oph-native-panel")].find(
      (item) => item.dataset.ophJobId === jobId,
    );
    const weights = sanitizeWeights(weightsForJob(jobId));
    panel?.querySelectorAll("[data-oph-weight]").forEach((input) => {
      weights[input.dataset.ophWeight] = Number(input.value || 0);
    });
    const nextWeights = sanitizeWeights(weights);
    state.weightsByJob.set(jobId, nextWeights);
    try {
      localStorage.setItem(weightsStorageKey(jobId), JSON.stringify(nextWeights));
    } catch {
      // Local storage can be unavailable in locked-down browser profiles.
    }
    if (!options.silent) {
      state.rankingSettingsOpen = false;
      showToast("Scoring weights saved.");
    }
    annotateBambooTables();
  }

  function sanitizeWeights(weights) {
    const defaults = defaultWeights();
    const next = { ...defaults };
    for (const item of weightConfig()) {
      const value = Number(weights?.[item.key] ?? defaults[item.key]);
      next[item.key] = Number.isFinite(value) ? Math.max(0, Math.min(100, value)) : defaults[item.key];
    }
    next.rating = 0;
    next.signals = 0;
    return next;
  }

  function updateWeightInput(input) {
    const value = input.closest(".oph-weight-row")?.querySelector("[data-oph-weight-value]");
    if (value) value.textContent = `${Number(input.value || 0)}%`;
  }

  async function viewCandidates(jobId) {
    if (!jobId) return;
    state.rankingSettingsOpen = false;
    saveWeights(jobId, { silent: true });
    state.selectedJobId = jobId;
    clickCandidatesTab();
    if (state.dataMode === "page") {
      showToast("Open candidates in BambooHR; click Rank when you are ready to score applicants.");
      return;
    }
    await loadCandidates(jobId);
  }

  function clickCandidatesTab() {
    const tab = [...document.querySelectorAll("a,button,[role='tab']")]
      .filter((element) => !root.contains(element))
      .find((element) => /^Candidates(?:\s|\(|$)/i.test(cleanText(element.textContent)));
    if (!tab) return false;
    tab.click();
    return true;
  }

  function weightsStorageKey(jobId) {
    return `outposthr:bamboo:weights:${jobId}`;
  }

  function annotateBambooCandidateColumns() {
    const placement = lastEmailColumnPlacement();
    if (!placement) return;
    applyLastEmailColumnLayout(placement.headerRow, placement.index, true);
    for (const link of candidateLinksOnPage()) {
      const row = bambooCandidateRowElement(link);
      if (row) applyLastEmailColumnLayout(row, placement.index, false);
    }
  }

  function lastEmailColumnPlacement() {
    const label = visibleElements("div,span,th,td")
      .filter((element) => !root.contains(element))
      .find((element) => /^Last Email\b/i.test(cleanText(element.textContent)));
    if (!label) return null;

    let row = label.parentElement;
    let headerRow = null;
    while (row && row !== document.body && !root.contains(row)) {
      const text = cleanText(row.innerText || row.textContent || "");
      const rect = row.getBoundingClientRect();
      if (
        /\bCandidate Info\b/i.test(text) &&
        /\bStatus\b/i.test(text) &&
        /\bRating\b/i.test(text) &&
        /\bApplied\b/i.test(text) &&
        /\bLast Email\b/i.test(text) &&
        rect.width >= 640 &&
        rect.height > 20 &&
        rect.height <= 120
      ) {
        headerRow = row;
        break;
      }
      row = row.parentElement;
    }
    if (!headerRow) return null;

    const headerCell = directChildWithin(headerRow, label) || label;
    const cells = columnChildren(headerRow);
    const index = cells.indexOf(headerCell);
    if (index < 0) return null;
    return { headerRow, index };
  }

  function applyLastEmailColumnLayout(row, index, isHeader) {
    const cells = columnChildren(row);
    const cell = cells[index];
    if (!cell) return;
    row.classList.add("oph-bamboo-candidate-layout-row");
    cell.classList.add(isHeader ? "oph-bamboo-last-email-header" : "oph-bamboo-last-email-cell");
    setOutpostCellWidth(cell, BAMBOO_LAST_EMAIL_COLUMN_WIDTH);
    if (isHeader) ensureScoreHeaderCell(row, cells[index + 1]);
    tightenGridColumn(row, index);
  }

  function ensureScoreHeaderCell(row, nativeActionCell) {
    if (!/^(TR)$/i.test(row.tagName)) return null;
    const actionCell = nativeCandidateActionTableCell(row) || nativeActionCell;
    if (!actionCell || actionCell.classList.contains("oph-bamboo-score-header")) return null;
    actionCell.classList.add("oph-bamboo-native-actions-cell");
    setOutpostCellWidth(actionCell, BAMBOO_NATIVE_ACTION_COLUMN_WIDTH);

    let scoreHeader = row.querySelector(":scope > .oph-bamboo-score-header");
    if (!scoreHeader) {
      scoreHeader = document.createElement(actionCell.tagName === "TH" ? "th" : "td");
      scoreHeader.className = "oph-bamboo-score-header";
      row.insertBefore(scoreHeader, actionCell);
    }
    if (!scoreHeader.querySelector(".oph-bamboo-score-header-inner")) {
      scoreHeader.innerHTML = `<div class="oph-bamboo-score-header-inner">Score</div>`;
    }
    setOutpostCellWidth(scoreHeader, BAMBOO_SCORE_COLUMN_WIDTH);
    return scoreHeader;
  }

  function columnChildren(row) {
    return [...row.children]
      .filter((child) => {
        if (child.classList.contains("oph-bamboo-score-header")) return false;
        if (child.classList.contains("oph-bamboo-row-actions")) return false;
        if (child.classList.contains("oph-bamboo-candidate-detail")) return false;
        const rect = child.getBoundingClientRect();
        return rect.width > 0 && rect.height > 0;
      })
      .sort((left, right) => left.getBoundingClientRect().left - right.getBoundingClientRect().left);
  }

  function tightenGridColumn(row, index) {
    const style = getComputedStyle(row);
    if (!style.display.includes("grid")) return;
    const template = style.gridTemplateColumns;
    if (!template || template === "none") return;
    const columns = template.split(/\s+/).filter(Boolean);
    if (index < 0 || index >= columns.length) return;
    if (!row.dataset.ophOriginalGridTemplateColumns) {
      row.dataset.ophOriginalGridTemplateColumns = row.style.gridTemplateColumns || "__unset__";
    }
    columns[index] = `${BAMBOO_LAST_EMAIL_COLUMN_WIDTH}px`;
    const nextTemplate = columns.join(" ");
    if (row.style.gridTemplateColumns !== nextTemplate) {
      row.style.gridTemplateColumns = nextTemplate;
    }
  }

  function clearBambooCandidateColumnLayout() {
    document.querySelectorAll(".oph-bamboo-last-email-header, .oph-bamboo-last-email-cell").forEach((element) => {
      restoreOutpostCellWidth(element);
      element.classList.remove("oph-bamboo-last-email-header", "oph-bamboo-last-email-cell");
    });
    document.querySelectorAll(".oph-bamboo-score-header").forEach((element) => element.remove());
    document.querySelectorAll(".oph-bamboo-candidate-layout-row").forEach((row) => {
      row.classList.remove("oph-bamboo-candidate-layout-row");
      if (row.dataset.ophOriginalGridTemplateColumns) {
        if (row.dataset.ophOriginalGridTemplateColumns === "__unset__") {
          row.style.removeProperty("grid-template-columns");
        } else {
          row.style.gridTemplateColumns = row.dataset.ophOriginalGridTemplateColumns;
        }
        delete row.dataset.ophOriginalGridTemplateColumns;
      }
    });
  }

  function annotateBambooCandidateRows() {
    const candidates = currentCandidatePool();
    const links = candidateLinksOnPage();
    const rankedRows = [];
    const showScores = rankedScoresVisibleForCurrentJob();
    for (const link of links) {
      const row = bambooCandidateRowElement(link);
      if (!row) continue;
      const candidate = candidateForLink(link, row, candidates);
      if (!candidate) continue;
      const score = showScores ? candidate.analysis?.overallScore || 0 : 0;
      const rank = showScores ? candidateRank(candidate, candidates) : 0;
      const expanded = state.expandedCandidateId === candidate.id;
      const signature = JSON.stringify({
        candidateId: candidate.id,
        rank,
        score,
        expanded,
        showScores,
        loading: state.resumeLoadingId === candidate.id,
        dataMode: state.dataMode,
      });
      const existingCell = row.querySelector(".oph-bamboo-row-actions");
      ensureNativeActionCellLayout(row);
      if (existingCell?.dataset.ophSignature === signature) {
        rankedRows.push({ row, candidate, rank });
        continue;
      }
      removeCandidateDetail(row);
      existingCell?.remove();
      row.dataset.outposthrCandidateAnnotated = "true";
      row.dataset.outposthrCandidateId = candidate.id;
      row.classList.add("oph-bamboo-candidate-row");
      const cell = document.createElement(row.tagName === "TR" ? "td" : "div");
      cell.className = "oph-bamboo-row-actions";
      if (row.tagName === "TR") cell.setAttribute("width", `${BAMBOO_SCORE_COLUMN_WIDTH}px`);
      cell.classList.toggle("is-pending", !showScores);
      cell.dataset.ophSignature = signature;
      const tone = scoreTone(score);
      cell.innerHTML = `
        <button class="oph-bamboo-rank-button ${showScores ? "" : "is-pending"}" type="button" data-row-action="details" aria-expanded="${expanded}" aria-label="${showScores ? `View score details for ${escapeAttr(candidate.candidateName)}` : "Rank candidates to view score details"}" ${showScores ? "" : "disabled"}>
          <b class="oph-score-ring score-${tone}">${score || "--"}</b>
        </button>
      `;
      if (showScores) {
        cell.querySelector("[data-row-action='details']").addEventListener("click", (event) => {
          event.preventDefault();
          event.stopPropagation();
          toggleCandidate(candidate.id);
        });
      }
      insertRankCell(row, cell);
      rankedRows.push({ row, candidate, rank });
    }
    reorderRankedCandidateRows(rankedRows);
  }

  function rankedScoresVisibleForCurrentJob() {
    return Boolean(state.rankedPanelJobId && state.rankedPanelJobId === currentSelectedJobId());
  }

  function clearNativeActionHelpers(scope = document) {
    scope.querySelectorAll?.(".oph-bamboo-native-actions, .oph-bamboo-native-actions-cell").forEach((element) => {
      restoreOutpostCellWidth(element);
      element.classList.remove("oph-bamboo-native-actions", "oph-bamboo-native-actions-cell");
    });
  }

  function ensureNativeActionCellLayout(row) {
    const cell = nativeCandidateActionTableCell(row);
    if (!cell) return null;
    cell.classList.add("oph-bamboo-native-actions-cell");
    setOutpostCellWidth(cell, BAMBOO_NATIVE_ACTION_COLUMN_WIDTH);
    const action = nativeCandidateActionAnchor(row, cell);
    action?.classList.add("oph-bamboo-native-actions");
    return cell;
  }

  function setOutpostCellWidth(cell, width) {
    if (!cell || !/^(TD|TH)$/i.test(cell.tagName)) return;
    if (!cell.dataset.ophOriginalWidth) {
      cell.dataset.ophOriginalWidth = cell.getAttribute("width") || "__unset__";
    }
    const next = `${width}px`;
    if (cell.getAttribute("width") !== next) {
      cell.setAttribute("width", next);
    }
  }

  function restoreOutpostCellWidth(cell) {
    if (!cell?.dataset?.ophOriginalWidth) return;
    if (cell.dataset.ophOriginalWidth === "__unset__") {
      cell.removeAttribute("width");
    } else {
      cell.setAttribute("width", cell.dataset.ophOriginalWidth);
    }
    delete cell.dataset.ophOriginalWidth;
  }

  function clearBambooCandidateAnnotations() {
    document.querySelectorAll(".oph-bamboo-row-actions").forEach((cell) => cell.remove());
    document.querySelectorAll(".oph-bamboo-candidate-detail-row").forEach((detail) => detail.remove());
    clearNativeActionHelpers();
    document.querySelectorAll(".oph-bamboo-candidate-row").forEach((row) => {
      row.classList.remove("oph-bamboo-candidate-row");
      delete row.dataset.outposthrCandidateAnnotated;
      delete row.dataset.outposthrCandidateId;
    });
  }

  function scrapeBambooJobsFromPage() {
    const seen = new Set();
    const jobs = [];
    const links = [...document.querySelectorAll("a")].filter((link) => {
      if (root.contains(link)) return false;
      const title = normalize(link.textContent);
      if (title.length < 3 || title.length > 120) return false;
      const href = link.getAttribute("href") || "";
      return /\/hiring\/jobs(?:\/|\?|$)/.test(href) || /\/hiring\/jobs(?:\/|\?|$)/.test(link.href);
    });

    for (const link of links) {
      const title = cleanText(link.textContent);
      if (!title || seen.has(normalize(title))) continue;
      const row = bambooJobRowElement(link);
      const lines = cleanLines(row?.innerText || link.parentElement?.innerText || title);
      const titleIndex = lines.findIndex((line) => normalize(line) === normalize(title));
      const beforeTitle = titleIndex >= 0 ? lines.slice(0, titleIndex) : lines;
      const afterTitle = titleIndex >= 0 ? lines.slice(titleIndex + 1) : [];
      const idMatch = `${link.href} ${link.getAttribute("href") || ""}`.match(/\/hiring\/jobs\/(\d+)/);
      const bambooJobId = Number(idMatch?.[1] || 0);
      const detail = afterTitle.find(
        (line) => !isDateLine(line) && !isRelativeDateLine(line) && !isStatusLine(line),
      ) || "";
      const hiringLead = afterTitle.find(
        (line) => line !== detail && !isDateLine(line) && !isRelativeDateLine(line) && !isStatusLine(line),
      ) || "Hiring lead";
      const postedAt = parsePostedDate(afterTitle.find(isDateLine));
      const status = afterTitle.find(isStatusLine) || "Open";
      const candidateCount = firstNumber(beforeTitle.join(" ")) || firstNumber(lines.join(" ")) || 0;
      const newCandidateCount = Number((lines.join(" ").match(/(\d+)\s+NEW/i) || [])[1] || 0);
      const [department = "", location = ""] = detail.split(/\s+-\s+/, 2);
      const id = bambooJobId ? `bamboohr-job-${bambooJobId}` : `bamboohr-page-${slug(title)}`;
      seen.add(normalize(title));
      jobs.push({
        id,
        bambooJobId,
        title,
        department,
        location,
        status,
        hiringLead,
        postedAt,
        candidateCount,
        newCandidateCount,
        description: detail || title,
        postingUrl: link.href,
        requirements: [],
      });
    }

    return jobs;
  }

  function scrapeBambooCandidatesFromPage() {
    const candidates = [];
    const job = currentPageJob();
    const seen = new Set();
    for (const link of candidateLinksOnPage()) {
      const row = bambooCandidateRowElement(link);
      const candidate = candidateFromBambooRow(link, row, job.id);
      if (!candidate || seen.has(candidate.id)) continue;
      seen.add(candidate.id);
      candidates.push(candidate);
    }
    return { job, candidates };
  }

  function candidateLinksOnPage() {
    if (!isBambooCandidateTableVisible()) return [];
    return [...document.querySelectorAll("a")].filter((link) => {
      if (root.contains(link)) return false;
      const text = cleanText(link.textContent);
      if (!looksLikePersonName(text)) return false;
      const row = bambooCandidateRowElement(link);
      const rowText = cleanText(row?.innerText || "");
      if (!rowText || /\b(Job Opening|Hiring Lead|Created On)\b/i.test(rowText)) return false;
      return Boolean(rowText.match(/\b(New|Reviewed|Schedule Interview|Hired|Applied|Updated)\b/i));
    });
  }

  function candidateForLink(link, row, candidates) {
    const name = normalize(link.textContent);
    return (
      candidates.find((candidate) => normalize(candidate.candidateName) === name) ||
      candidateFromBambooRow(link, row, currentSelectedJobId())
    );
  }

  function candidateFromBambooRow(link, row, jobId) {
    const candidateName = cleanText(link.textContent);
    if (!candidateName) return null;
    const lines = cleanLines(row?.innerText || link.parentElement?.innerText || candidateName);
    const nameIndex = lines.findIndex((line) => normalize(line) === normalize(candidateName));
    const afterName = nameIndex >= 0 ? lines.slice(nameIndex + 1) : lines;
    const idMatch = `${link.href} ${link.getAttribute("href") || ""}`.match(/\/(?:applications|applicants|candidates)\/(\d+)/i);
    const id = idMatch?.[1] || `page-candidate-${slug(candidateName)}`;
    const phone = afterName.find((line) => /\+?\d[\d ().-]{7,}\d/.test(line)) || "";
    const location = afterName.find(
      (line) => line !== phone && !isStatusLine(line) && !isDateLine(line) && !isRelativeDateLine(line) && !/^Candidate for\b/i.test(line),
    ) || "";
    const appliedAt = parsePostedDate(afterName.find(isDateLine));
    const statusValue = afterName.find(isStatusLine) || lines.find(isStatusLine) || "New";
    const rating = row ? Math.min(5, row.querySelectorAll("[aria-label*='star' i], svg").length || 0) || null : null;
    return {
      id,
      bambooApplicationId: Number(idMatch?.[1] || 0),
      bambooCandidateId: 0,
      jobId,
      candidateName,
      email: "",
      phone,
      location,
      source: "BambooHR page",
      status: statusValue,
      rating,
      appliedAt,
      resumeText: "",
      resumeTextSource: "fallback",
      resumeParseStatus: "missing",
      resumeParseNote: "Candidate row was read from the BambooHR page.",
      resumeTextLength: 0,
      signals: [],
      analysis: null,
    };
  }

  function currentCandidatePool() {
    return state.selectedJobId
      ? state.candidatesByJob.get(state.selectedJobId) || []
      : [...state.candidatesByJob.values()].flat();
  }

  function currentSelectedJobId() {
    return state.selectedJobId || currentPageJob().id;
  }

  function currentPageJob() {
    const bambooJobId = Number((location.pathname.match(/\/hiring\/jobs\/(\d+)/) || [])[1] || 0);
    const existing = state.jobs.find((job) => job.bambooJobId === bambooJobId);
    if (existing) return existing;
    const title =
      [...document.querySelectorAll("h1,h2")]
        .map((item) => cleanText(item.textContent))
        .find((text) => text && !/^(hiring|candidates|new candidates|job description)$/i.test(text)) ||
      "Current BambooHR job";
    return {
      id: bambooJobId ? `bamboohr-job-${bambooJobId}` : "bamboohr-page-current-job",
      bambooJobId,
      title,
      department: "",
      location: "",
      status: "Open",
      hiringLead: "Hiring lead",
      postedAt: new Date().toISOString(),
      candidateCount: candidateLinksOnPage().length,
      newCandidateCount: 0,
      description: title,
      postingUrl: location.href,
      requirements: [],
    };
  }

  function bambooJobRowElement(link) {
    const tableRow = link.closest("tr");
    if (tableRow) return tableRow;
    let element = link.parentElement;
    let fallback = link.parentElement;
    while (element && element !== document.body && !root.contains(element)) {
      const lines = cleanLines(element.innerText || "");
      if (lines.length >= 4 && lines.length <= 14) return element;
      if (lines.length > 14) return fallback;
      fallback = element;
      element = element.parentElement;
    }
    return fallback;
  }

  function bambooCandidateRowElement(link) {
    const tableRow = link.closest("tr");
    if (tableRow) return tableRow;
    const action = nativeCandidateActionNearLink(link);
    const actionRow = sharedCandidateRowForAction(link, action);
    if (actionRow) return actionRow;

    let element = link.parentElement;
    let fallback = link.parentElement;
    let candidateRow = null;
    while (element && element !== document.body && !root.contains(element)) {
      const text = element.innerText || "";
      const lines = cleanLines(text);
      if (
        lines.length >= 4 &&
        lines.length <= 18 &&
        /\b(New|Reviewed|Schedule Interview|Hired|Applied|Updated)\b/i.test(text)
      ) {
        candidateRow = element;
        if (nativeCandidateActionAnchor(element, link) || nativeCandidateActionChild(element)) {
          return element;
        }
      }
      if (lines.length > 18) return candidateRow || fallback;
      fallback = element;
      element = element.parentElement;
    }
    return candidateRow || fallback;
  }

  function workspaceStats() {
    const candidates = [...state.candidatesByJob.values()].flat();
    const scored = candidates.filter((candidate) => candidate.analysis?.overallScore > 0);
    return {
      jobs: state.jobs.length,
      candidates: scored.length,
      strong: scored.filter((candidate) => candidate.analysis.overallScore >= 85).length,
    };
  }

  function filteredCandidates(jobId) {
    const query = state.query.trim().toLowerCase();
    return sortCandidates(state.candidatesByJob.get(jobId) || [])
      .filter((candidate) => (candidate.analysis?.overallScore || 0) >= state.minimumScore)
      .filter((candidate) => {
        if (!query) return true;
        return [candidate.candidateName, candidate.email, candidate.status, candidate.source]
          .filter(Boolean)
          .join(" ")
          .toLowerCase()
          .includes(query);
      });
  }

  function sortCandidates(candidates) {
    return [...candidates].sort(
      (left, right) =>
        (right.analysis?.overallScore || 0) - (left.analysis?.overallScore || 0) ||
        new Date(right.appliedAt) - new Date(left.appliedAt),
    );
  }

  function findCandidate(candidateId) {
    return [...state.candidatesByJob.values()].flat().find((candidate) => candidate.id === candidateId);
  }

  function averageScore(candidates) {
    const scores = candidates
      .map((candidate) => candidate.analysis?.overallScore || 0)
      .filter(Boolean);
    if (!scores.length) return 0;
    return Math.round(scores.reduce((sum, score) => sum + score, 0) / scores.length);
  }

  function inferJobFromBambooUrl() {
    const match = location.pathname.match(/\/hiring\/jobs\/(\d+)/);
    if (!match) return "";
    const bambooJobId = Number(match[1]);
    return state.jobs.find((job) => job.bambooJobId === bambooJobId)?.id || "";
  }

  async function apiJson(path, options = {}) {
    const response = await sendMessage({
      type: "outposthr:api-json",
      path,
      options: withBambooContext(options),
    });
    return response.data;
  }

  async function apiBinary(path, options = {}) {
    const response = await sendMessage({
      type: "outposthr:api-binary",
      path,
      options: withBambooContext(options),
    });
    return response.data;
  }

  function withBambooContext(options = {}) {
    const host = currentBambooHRHost();
    if (!host) return options;
    return {
      ...options,
      headers: {
        ...(options.headers || {}),
        "X-OutpostHR-BambooHR-Host": host,
      },
    };
  }

  function currentBambooHRHost() {
    const hostname = location.hostname.toLowerCase();
    return hostname.endsWith(".bamboohr.com") ? hostname : "";
  }

  function sendMessage(message) {
    const runtime = extensionApi?.runtime;
    if (!runtime?.sendMessage) {
      return Promise.reject(new Error("OutpostHR extension APIs are not available in this browser."));
    }
    if (usesPromiseExtensionApi) {
      return runtime.sendMessage(message).then(validateExtensionResponse);
    }
    return new Promise((resolve, reject) => {
      runtime.sendMessage(message, (response) => {
        if (runtime.lastError) {
          reject(new Error(runtime.lastError.message));
          return;
        }
        validateExtensionResponse(response).then(resolve, reject);
      });
    });
  }

  async function validateExtensionResponse(response) {
    if (!response?.ok) {
      throw new Error(response?.message || "OutpostHR extension request failed.");
    }
    return response;
  }

  function downloadDataUrl(dataUrl, filename) {
    const link = document.createElement("a");
    link.href = dataUrl;
    link.download = filename || "resume.pdf";
    link.rel = "noopener";
    link.style.display = "none";
    document.body.appendChild(link);
    link.click();
    link.remove();
  }

  function showToast(message) {
    state.toast = message;
    render();
    window.setTimeout(() => {
      state.toast = "";
      render();
    }, 2600);
  }

  function candidateCommentBody(candidate) {
    const analysis = candidate.analysis;
    if (!analysis) return `OutpostHR has not scored ${candidate.candidateName} yet.`;
    const matched = (analysis.requirementAssessments || [])
      .filter((item) => item.status === "matched")
      .slice(0, 3)
      .map((item) => item.name)
      .join(", ");
    const gaps = (analysis.requirementAssessments || [])
      .filter((item) => item.status === "missing")
      .slice(0, 3)
      .map((item) => item.name)
      .join(", ");
    return [
      `OutpostHR candidate score: ${analysis.overallScore}/100 for ${candidate.candidateName}.`,
      analysis.signalSummary,
      matched ? `Matched evidence: ${matched}.` : "",
      gaps ? `Needs confirmation: ${gaps}.` : "",
      `Suggested next action: ${analysis.suggestedNextAction}`,
    ]
      .filter(Boolean)
      .join("\n");
  }

  function initials(name = "HR") {
    return String(name)
      .split(" ")
      .filter(Boolean)
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase())
      .join("");
  }

  function formatDate(value) {
    if (!value) return "Not synced";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "Not synced";
    return new Intl.DateTimeFormat("en", { month: "short", day: "numeric", year: "numeric" }).format(date);
  }

  function parsePostedDate(value) {
    if (!value) return new Date().toISOString();
    const parsed = new Date(value);
    return Number.isNaN(parsed.getTime()) ? new Date().toISOString() : parsed.toISOString();
  }

  function cleanText(value) {
    return String(value || "").replace(/\s+/g, " ").trim();
  }

  function cleanLines(value) {
    return String(value || "")
      .split(/\n+/)
      .map(cleanText)
      .filter(Boolean);
  }

  function isDateLine(value) {
    return /^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},\s+\d{4}$/i.test(
      cleanText(value),
    );
  }

  function isRelativeDateLine(value) {
    return /^\d+\s+(day|days|week|weeks|month|months|year|years)\s+ago$/i.test(cleanText(value));
  }

  function isStatusLine(value) {
    return /^(open|draft|closed|on hold|filled|archived|canceled|cancelled)$/i.test(cleanText(value));
  }

  function looksLikePersonName(value) {
    const text = cleanText(value);
    if (!text || text.length > 80) return false;
    if (/^(candidates|job description|new candidate|new candidates|more|resources)$/i.test(text)) return false;
    const words = text.split(/\s+/);
    return words.length >= 2 && words.length <= 5 && words.every((word) => /^[A-Za-z][A-Za-z.'-]*$/.test(word));
  }

  function isBambooJobDetailPage() {
    return /\/hiring\/jobs\/\d+/.test(location.pathname);
  }

  function isBambooHiringPage() {
    return /\/hiring(?:\/|$)/.test(location.pathname);
  }

  function isBambooCandidateTableVisible() {
    if (!isBambooJobDetailPage()) return false;
    const pageText = cleanText(document.body?.innerText || "");
    return (
      /\bCandidate Info\b/i.test(pageText) &&
      /\bRating\b/i.test(pageText) &&
      /\bApplied\b/i.test(pageText)
    );
  }

  function firstNumber(value) {
    const match = String(value || "").match(/\b(\d{1,4})\b/);
    return match ? Number(match[1]) : 0;
  }

  function normalize(value) {
    return String(value || "").replace(/\s+/g, " ").trim().toLowerCase();
  }

  function slug(value) {
    return String(value || "candidate")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "");
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function escapeAttr(value) {
    return escapeHtml(value);
  }

  function errorMessage(error) {
    return error instanceof Error ? error.message : "OutpostHR could not complete the request.";
  }

  function isIntegrationSetupError(error) {
    return /No active OutpostHR BambooHR integration|workspace can be connected|BambooHR live mode requires/i.test(
      errorMessage(error),
    );
  }
})();
