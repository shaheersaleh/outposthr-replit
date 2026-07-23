const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers":
    "authorization, x-client-info, apikey, content-type, x-outposthr-bamboohr-host",
  "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
};

type Integration = {
  companyDomain: string;
  apiKey: string;
};

type BambooJob = {
  id: string;
  bambooJobId: number;
  title: string;
  department: string;
  location: string;
  status: string;
  hiringLead: string;
  postedAt: string;
  candidateCount: number;
  newCandidateCount: number;
  description: string;
  postingUrl: string;
  requirements: Array<{ label: string; importance: string; keywords: string[] }>;
};

type Candidate = {
  id: string;
  bambooApplicationId: number;
  bambooCandidateId: number;
  jobId: string;
  candidateName: string;
  email: string;
  phone: string;
  location: string;
  source: string;
  status: string;
  rating: number | null;
  appliedAt: string;
  resumeText: string;
  resumeTextSource: string;
  resumeParseStatus: string;
  resumeParseNote: string;
  resumeTextLength: number;
  signals: Array<{ source: string; label: string; value: string; sentiment: string }>;
  analysis?: Record<string, unknown>;
};

type ScoreWeights = {
  resume: number;
  required: number;
  preferred: number;
  rating: number;
  signals: number;
};

Deno.serve(async (request) => {
  if (request.method === "OPTIONS") {
    return new Response(null, { status: 204, headers: CORS_HEADERS });
  }

  try {
    const path = routePath(request);
    if (request.method === "GET" && path === "/api/v1/health/ready") {
      return json({
        data: {
          status: "ready",
          integrationMode: "bamboohr-edge",
          databaseConnected: true,
        },
      });
    }

    if (request.method === "GET" && path === "/api/v1/outposthr/integrations/bamboohr/current") {
      const domain = requestDomain(request);
      const integration = domain ? await findIntegration(domain) : null;
      return json({ data: { connected: Boolean(integration), companyDomain: domain } });
    }

    if (request.method === "POST" && path === "/api/v1/outposthr/integrations/bamboohr") {
      const payload = await request.json().catch(() => ({}));
      const companyDomain = normalizeDomain(payload.companyDomain || requestDomain(request));
      const apiKey = String(payload.apiKey || "").trim();
      if (!companyDomain || !apiKey) {
        return error(400, "bamboohr_setup_invalid", "BambooHR domain and API key are required.");
      }
      const integration = { companyDomain, apiKey };
      await bambooGet(integration, "/api/v1/applicant_tracking/jobs", {
        statusGroups: "DRAFT_AND_OPEN",
      });
      await upsertIntegration(integration);
      return json({ data: { connected: true, companyDomain } }, 201);
    }

    if (path === "/api/v1/outposthr/workspace" && request.method === "GET") {
      const integration = await requireIntegration(request);
      const jobs = await bambooJobs(integration);
      return json({
        data: {
          integrationMode: "bamboohr",
          designPrinciple:
            "Enhance BambooHR Hiring in place; do not ask HR to manage a separate daily dashboard.",
          bamboohrEndpoints: [],
          jobs,
          candidates: [],
          writebacks: [],
        },
      });
    }

    if (path === "/api/v1/outposthr/jobs" && request.method === "GET") {
      const integration = await requireIntegration(request);
      return json({ data: await bambooJobs(integration) });
    }

    const candidatesMatch = path.match(/^\/api\/v1\/outposthr\/jobs\/([^/]+)\/candidates$/);
    if (candidatesMatch && request.method === "GET") {
      const integration = await requireIntegration(request);
      const job = await findJob(integration, decodeURIComponent(candidatesMatch[1]));
      const candidates = await bambooCandidates(integration, job);
      return json({ data: { job, candidates } });
    }

    const scoreMatch = path.match(/^\/api\/v1\/outposthr\/jobs\/([^/]+)\/score$/);
    if (scoreMatch && request.method === "POST") {
      const integration = await requireIntegration(request);
      const job = await findJob(integration, decodeURIComponent(scoreMatch[1]));
      const weights = normalizeWeights(await request.json().catch(() => ({})));
      const candidates = await bambooCandidates(integration, job, weights);
      return json({
        data: {
          scoreRun: {
            id: `edge-${crypto.randomUUID().slice(0, 12)}`,
            jobId: job.id,
            status: "completed",
            scoredCandidateCount: candidates.length,
            createdAt: new Date().toISOString(),
            model: "supabase-edge-deterministic",
          },
          job,
          candidates,
        },
      });
    }

    if (path === "/api/v1/outposthr/writebacks/drafts" && request.method === "POST") {
      const payload = await request.json().catch(() => ({}));
      return json({
        data: {
          id: `draft-${crypto.randomUUID().slice(0, 12)}`,
          applicationId: payload.applicationId || "",
          writebackType: payload.writebackType || "comment",
          body: payload.body || "",
          bambooStatusId: payload.bambooStatusId || null,
          status: "drafted",
          createdAt: new Date().toISOString(),
          confirmationRequired: true,
        },
      }, 201);
    }

    if (path.includes("/resume")) {
      return error(
        501,
        "edge_resume_unavailable",
        "Resume preview and download require the local Python backend in this MVP.",
      );
    }

    return error(404, "not_found", "OutpostHR Edge route not found.");
  } catch (cause) {
    const message = cause instanceof Error ? cause.message : "OutpostHR Edge request failed.";
    return error(500, "outposthr_edge_error", message);
  }
});

function routePath(request: Request): string {
  const pathname = new URL(request.url).pathname;
  return pathname.replace(/^\/outposthr(?=\/|$)/, "") || "/";
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { ...CORS_HEADERS, "Content-Type": "application/json" },
  });
}

function error(status: number, code: string, message: string): Response {
  return json({ detail: { code, message } }, status);
}

function requestDomain(request: Request): string {
  return normalizeDomain(request.headers.get("x-outposthr-bamboohr-host"));
}

function normalizeDomain(value: unknown): string {
  const text = String(value || "").trim().toLowerCase();
  if (!text) return "";
  const withProtocol = text.includes("://") ? text : `https://${text}`;
  let hostname = "";
  try {
    hostname = new URL(withProtocol).hostname;
  } catch {
    hostname = text.split("/", 1)[0] || "";
  }
  return hostname.replace(/\.bamboohr\.com$/, "").replace(/^\.+|\.+$/g, "");
}

async function requireIntegration(request: Request): Promise<Integration> {
  const domain = requestDomain(request);
  if (!domain) {
    throw new Error("Open OutpostHR from a BambooHR workspace to connect it.");
  }
  const integration = await findIntegration(domain);
  if (!integration) {
    throw new Error(
      `No active OutpostHR BambooHR integration is configured for ${domain}. Connect this BambooHR workspace first.`,
    );
  }
  return integration;
}

async function findIntegration(companyDomain: string): Promise<Integration | null> {
  const rows = await supabaseRpc("get_outposthr_bamboohr_integration", {
    p_company_domain: companyDomain,
    p_secret: integrationSecret(),
  });
  const row = Array.isArray(rows) ? rows[0] : null;
  if (!row?.api_key) return null;
  return {
    companyDomain: row.company_domain,
    apiKey: row.api_key,
  };
}

async function upsertIntegration(integration: Integration): Promise<void> {
  await supabaseRpc("upsert_outposthr_bamboohr_integration", {
    p_company_domain: integration.companyDomain,
    p_api_key: integration.apiKey,
    p_secret: integrationSecret(),
  });
}

function integrationSecret(): string {
  const secret = Deno.env.get("OUTPOSTHR_INTEGRATION_SECRET");
  if (!secret) throw new Error("OUTPOSTHR_INTEGRATION_SECRET is not configured.");
  return secret;
}

async function supabaseRpc(name: string, body: Record<string, unknown>): Promise<unknown> {
  const response = await fetch(`${supabaseUrl()}/rest/v1/rpc/${name}`, {
    method: "POST",
    headers: {
      apikey: supabaseServiceKey(),
      Authorization: `Bearer ${supabaseServiceKey()}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(
      typeof payload?.message === "string" ? payload.message : `Supabase RPC ${name} failed.`,
    );
  }
  return payload;
}

function supabaseUrl(): string {
  const value = Deno.env.get("SUPABASE_URL");
  if (!value) throw new Error("SUPABASE_URL is not configured.");
  return value.replace(/\/+$/, "");
}

function supabaseServiceKey(): string {
  const legacy = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY");
  if (legacy) return legacy;
  const secretKeys = Deno.env.get("SUPABASE_SECRET_KEYS");
  if (secretKeys) {
    const parsed = JSON.parse(secretKeys);
    if (parsed.default) return parsed.default;
    const first = Object.values(parsed).find((item) => typeof item === "string");
    if (typeof first === "string") return first;
  }
  throw new Error("Supabase service role key is not configured.");
}

async function bambooGet(
  integration: Integration,
  path: string,
  params: Record<string, string | number> = {},
): Promise<unknown> {
  const url = new URL(path, `https://${integration.companyDomain}.bamboohr.com`);
  for (const [key, value] of Object.entries(params)) {
    url.searchParams.set(key, String(value));
  }
  const response = await fetch(url, {
    headers: {
      Accept: "application/json",
      Authorization: `Basic ${btoa(`${integration.apiKey}:x`)}`,
    },
  });
  const text = await response.text();
  if (!response.ok) {
    throw new Error(`BambooHR returned HTTP ${response.status}.`);
  }
  return text ? JSON.parse(text) : {};
}

async function bambooPublicJobDetail(integration: Integration, jobId: number): Promise<Record<string, unknown>> {
  if (!jobId) return {};
  const url = `https://${integration.companyDomain}.bamboohr.com/careers/${jobId}/detail`;
  try {
    const response = await fetch(url, { headers: { Accept: "application/json" } });
    if (!response.ok) return {};
    const payload = await response.json();
    return payload?.result?.jobOpening && typeof payload.result.jobOpening === "object"
      ? payload.result.jobOpening
      : {};
  } catch {
    return {};
  }
}

async function bambooJobs(integration: Integration): Promise<BambooJob[]> {
  const payload = await bambooGet(integration, "/api/v1/applicant_tracking/jobs", {
    statusGroups: "DRAFT_AND_OPEN",
  });
  const items = ensureList(payload);
  const jobs: BambooJob[] = [];
  for (const item of items) {
    const bambooJobId = Number(item.id || 0);
    const detail = await bambooPublicJobDetail(integration, bambooJobId);
    jobs.push(jobFromBamboo(item, detail));
  }
  return jobs;
}

async function findJob(integration: Integration, jobId: string): Promise<BambooJob> {
  const jobs = await bambooJobs(integration);
  const job = jobs.find((item) => item.id === jobId);
  if (!job) throw new Error("Job not found.");
  return job;
}

async function bambooCandidates(
  integration: Integration,
  job: BambooJob,
  weights?: ScoreWeights,
): Promise<Candidate[]> {
  const payload = await bambooGet(integration, "/api/v1/applicant_tracking/applications", {
    jobId: job.bambooJobId,
    applicationStatus: "ALL",
  });
  const candidates: Candidate[] = [];
  for (const summary of ensureList(payload)) {
    if (!summary.id) continue;
    const detail = await bambooGet(
      integration,
      `/api/v1/applicant_tracking/applications/${summary.id}`,
    );
    candidates.push(scoreCandidate(candidateFromBamboo(summary, detail, job), job, weights));
  }
  return candidates.sort(
    (left, right) =>
      Number(right.analysis?.overallScore || 0) - Number(left.analysis?.overallScore || 0),
  );
}

function ensureList(payload: unknown): Array<Record<string, unknown>> {
  if (Array.isArray(payload)) return payload.filter(isRecord);
  if (isRecord(payload)) {
    for (const key of ["jobs", "applications", "items", "data"]) {
      const values = payload[key];
      if (Array.isArray(values)) return values.filter(isRecord);
    }
  }
  return [];
}

function jobFromBamboo(
  item: Record<string, unknown>,
  detail: Record<string, unknown>,
): BambooJob {
  const bambooJobId = Number(item.id || detail.id || 0);
  const description = cleanText(
    stringValue(detail.descriptionHtml) ||
      stringValue(detail.description) ||
      stringValue(item.descriptionHtml) ||
      stringValue(item.description) ||
      `${label(item.title, "BambooHR role")} role imported from BambooHR.`,
  );
  return {
    id: `bamboohr-job-${bambooJobId}`,
    bambooJobId,
    title: label(item.title || detail.title, `BambooHR Job ${bambooJobId}`),
    department: label(item.department || detail.department, "BambooHR"),
    location: label(item.location || detail.location, "Not listed"),
    status: label(item.status || detail.status, "Open"),
    hiringLead: label(item.hiringLead || item.hiring_lead, "Hiring Team"),
    postedAt: parseDate(item.postedDate || item.createdDate || detail.postedDate),
    candidateCount: Number(item.applicantCount || item.candidateCount || 0),
    newCandidateCount: Number(item.newApplicantCount || item.newCandidateCount || 0),
    postingUrl: stringValue(detail.postingUrl || item.postingUrl),
    description,
    requirements: requirementsFromText(description),
  };
}

function candidateFromBamboo(
  summary: Record<string, unknown>,
  detailPayload: unknown,
  job: BambooJob,
): Candidate {
  const detail = isRecord(detailPayload) ? detailPayload : {};
  const applicant = isRecord(detail.applicant) ? detail.applicant : {};
  const firstName = stringValue(applicant.firstName || applicant.first_name);
  const lastName = stringValue(applicant.lastName || applicant.last_name);
  const name = cleanText(
    stringValue(applicant.name) || `${firstName} ${lastName}` || `Application ${summary.id}`,
  );
  const resumeText = comparisonText(detail);
  const status = label(detail.status || summary.status, "New");
  const bambooApplicationId = Number(summary.id || detail.id || 0);
  return {
    id: `bamboohr-app-${bambooApplicationId}`,
    bambooApplicationId,
    bambooCandidateId: Number(applicant.id || detail.candidateId || 0),
    jobId: job.id,
    candidateName: name,
    email: stringValue(applicant.email),
    phone: stringValue(applicant.phone || applicant.phoneNumber),
    location: label(applicant.location, ""),
    source: label(detail.source || summary.source, "BambooHR"),
    status,
    rating: numberOrNull(detail.rating || summary.rating),
    appliedAt: parseDate(detail.appliedDate || summary.appliedDate || summary.createdDate),
    resumeText,
    resumeTextSource: resumeText ? "bamboohr_application" : "fallback",
    resumeParseStatus: resumeText ? "partial" : "missing",
    resumeParseNote: resumeText
      ? "Edge MVP used BambooHR application answers/fields as comparison text."
      : "No application comparison text was available in the Edge MVP.",
    resumeTextLength: resumeText.length,
    signals: [{ source: "status", label: "BambooHR status", value: status, sentiment: "neutral" }],
  };
}

function scoreCandidate(candidate: Candidate, job: BambooJob, weights?: ScoreWeights): Candidate {
  const text = candidate.resumeText.toLowerCase();
  const requirements = job.requirements;
  const matched = requirements.filter((requirement) =>
    requirement.keywords.some((keyword) => text.includes(keyword.toLowerCase())),
  );
  const missing = requirements.filter((requirement) => !matched.includes(requirement));
  const required = requirements.filter((requirement) => requirement.importance !== "preferred");
  const preferred = requirements.filter((requirement) => requirement.importance === "preferred");
  const matchedRequired = matched.filter((requirement) => requirement.importance !== "preferred");
  const matchedPreferred = matched.filter((requirement) => requirement.importance === "preferred");
  const requiredScore = Math.round((matchedRequired.length / Math.max(1, required.length)) * 100);
  const preferredScore = preferred.length
    ? Math.round((matchedPreferred.length / preferred.length) * 100)
    : 0;
  const requirementScore = requirements.length
    ? Math.round((matched.length / requirements.length) * 100)
    : 0;
  const ratingScore = candidate.rating ? candidate.rating * 20 : 50;
  const resumeScore = candidate.resumeText ? 55 : 0;
  const signalsScore = candidate.status ? 50 : 0;
  const overallScore = candidate.resumeText
    ? weightedScore(
        weights,
        {
          resume: resumeScore,
          required: requiredScore,
          preferred: preferredScore,
          rating: ratingScore,
          signals: signalsScore,
        },
        Math.round(requirementScore * 0.75 + ratingScore * 0.25),
      )
    : 20;
  const band = overallScore >= 75 ? "strong" : overallScore >= 55 ? "qualified" : overallScore >= 35 ? "review" : "low";
  return {
    ...candidate,
    analysis: {
      overallScore,
      band,
      confidence: candidate.resumeText ? "medium" : "low",
      dimensionScores: [
        { name: "Skills", score: requirementScore, rationale: `${matched.length} of ${requirements.length} requirements matched.` },
        { name: "Experience", score: candidate.resumeText ? 55 : 0, rationale: "Estimated from BambooHR application text in the Edge MVP." },
        { name: "Role", score: requirementScore, rationale: "Measures overlap with job requirements." },
        { name: "Education", score: 50, rationale: "Education is neutral in the Edge MVP." },
      ],
      requirementAssessments: requirements.map((requirement) => ({
        name: requirement.label,
        normalizedName: requirement.label.toLowerCase(),
        category: "responsibility",
        importance: requirement.importance,
        status: matched.includes(requirement) ? "matched" : "missing",
        sourceText: requirement.label,
        evidence: matched.includes(requirement) ? [requirement.label] : [],
        rationale: matched.includes(requirement)
          ? "Application text includes related evidence."
          : "No clear application text evidence was found.",
      })),
      matchedResumeEvidence: matched.map((item) => item.label),
      missingJobRequirements: missing.map((item) => item.label),
      risksOrConcerns: missing.slice(0, 3).map((item) => `Confirm ${item.label}.`),
      limitations: ["Supabase Edge MVP uses BambooHR application fields and does not render resume attachments."],
      signalSummary: `${overallScore}/100 Edge MVP match based on BambooHR application text.`,
      suggestedNextAction: overallScore >= 75 ? "Advance with focused follow-up." : "Review evidence before advancing.",
      interviewQuestions: missing.slice(0, 4).map((item) => `What experience proves ${item.label.toLowerCase()}?`),
    },
  };
}

function weightedScore(
  weights: ScoreWeights | undefined,
  components: ScoreWeights,
  fallback: number,
): number {
  if (!weights) return fallback;
  const total = Object.values(weights).reduce((sum, value) => sum + value, 0);
  if (!total) return fallback;
  return Math.round(
    Object.entries(weights).reduce(
      (sum, [key, weight]) => sum + components[key as keyof ScoreWeights] * weight,
      0,
    ) / total,
  );
}

function normalizeWeights(value: unknown): ScoreWeights | undefined {
  if (!isRecord(value)) return undefined;
  const weights: ScoreWeights = {
    resume: boundedWeight(value.resume, 50),
    required: boundedWeight(value.required, 35),
    preferred: boundedWeight(value.preferred, 15),
    rating: boundedWeight(value.rating, 0),
    signals: boundedWeight(value.signals, 0),
  };
  return Object.values(weights).some((item) => item > 0) ? weights : undefined;
}

function boundedWeight(value: unknown, fallback: number): number {
  const numberValue = Number(value);
  return Number.isFinite(numberValue) ? Math.max(0, Math.min(100, numberValue)) : fallback;
}

function requirementsFromText(text: string): Array<{ label: string; importance: string; keywords: string[] }> {
  const words = [...new Set(cleanText(text).toLowerCase().match(/[a-z][a-z0-9+#.-]{2,}/g) || [])]
    .filter((word) => !STOP_WORDS.has(word))
    .slice(0, 8);
  return words.length
    ? words.map((word) => ({ label: titleCase(word), importance: "required", keywords: [word] }))
    : [{ label: "Relevant role experience", importance: "required", keywords: ["experience"] }];
}

function comparisonText(detail: Record<string, unknown>): string {
  const fields = [
    detail.resumeText,
    detail.coverLetter,
    detail.summary,
    detail.notes,
    detail.answers,
    detail.questionsAndAnswers,
  ];
  return fields.flatMap(textFragments).map(cleanText).filter(Boolean).join("\n\n");
}

function textFragments(value: unknown): string[] {
  if (typeof value === "string") return [value];
  if (Array.isArray(value)) return value.flatMap(textFragments);
  if (isRecord(value)) return Object.values(value).flatMap(textFragments);
  return [];
}

function label(value: unknown, fallback = ""): string {
  if (isRecord(value)) return stringValue(value.label || value.name || fallback);
  return stringValue(value || fallback);
}

function stringValue(value: unknown): string {
  return typeof value === "string" || typeof value === "number" ? String(value) : "";
}

function cleanText(value: string): string {
  return value.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim();
}

function parseDate(value: unknown): string {
  const parsed = new Date(stringValue(value));
  return Number.isNaN(parsed.getTime()) ? new Date().toISOString() : parsed.toISOString();
}

function numberOrNull(value: unknown): number | null {
  const numberValue = Number(value);
  return Number.isFinite(numberValue) ? numberValue : null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value && typeof value === "object" && !Array.isArray(value));
}

function titleCase(value: string): string {
  return value.replace(/\b[a-z]/g, (letter) => letter.toUpperCase());
}

const STOP_WORDS = new Set([
  "and",
  "the",
  "for",
  "with",
  "from",
  "this",
  "that",
  "you",
  "your",
  "are",
  "will",
  "our",
  "job",
  "role",
  "team",
  "work",
  "experience",
]);
