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

type RequirementAssessment = {
  name: string;
  normalizedName: string;
  category: string;
  importance: string;
  status: string;
  sourceText: string;
  evidence: string[];
  rationale: string;
};

type ScoreWeights = {
  resume: number;
  required: number;
  preferred: number;
  rating: number;
  signals: number;
};

type GeminiScoreAttempt = {
  candidate: Candidate | null;
  fallbackReason: string;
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
    const candidate = candidateFromBamboo(summary, detail, job);
    candidates.push(await scoreCandidate(candidate, job, weights));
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

async function scoreCandidate(
  candidate: Candidate,
  job: BambooJob,
  weights?: ScoreWeights,
): Promise<Candidate> {
  const geminiAttempt = await scoreCandidateWithGemini(candidate, job, weights);
  if (geminiAttempt.candidate) return geminiAttempt.candidate;
  return scoreCandidateDeterministically(candidate, job, weights, geminiAttempt.fallbackReason);
}

function scoreCandidateDeterministically(
  candidate: Candidate,
  job: BambooJob,
  weights?: ScoreWeights,
  fallbackReason = "",
): Candidate {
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
      limitations: [
        fallbackReason ? `Gemini fallback reason: ${fallbackReason}` : "",
        "Supabase Edge fallback uses BambooHR application fields and does not render resume attachments.",
      ].filter(Boolean),
      signalSummary: `${overallScore}/100 fallback match based on BambooHR application text${fallbackReason ? ` (${fallbackReason})` : ""}.`,
      suggestedNextAction: overallScore >= 75 ? "Advance with focused follow-up." : "Review evidence before advancing.",
      interviewQuestions: missing.slice(0, 4).map((item) => `What experience proves ${item.label.toLowerCase()}?`),
    },
  };
}

async function scoreCandidateWithGemini(
  candidate: Candidate,
  job: BambooJob,
  weights?: ScoreWeights,
): Promise<GeminiScoreAttempt> {
  const apiKey = Deno.env.get("GEMINI_API_KEY");
  if (!apiKey) return { candidate: null, fallbackReason: "GEMINI_API_KEY is not visible to the Edge Function" };
  if (!candidate.resumeText.trim()) return { candidate: null, fallbackReason: "no BambooHR application text available" };

  const model = Deno.env.get("GEMINI_MODEL") || "gemini-3.1-flash-lite";
  let response: Response;
  try {
    response = await fetch(
      `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(model)}:generateContent?key=${encodeURIComponent(apiKey)}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          contents: [
            {
              role: "user",
              parts: [{ text: geminiScoringPrompt(candidate, job) }],
            },
          ],
          generationConfig: {
            temperature: 0.15,
            responseMimeType: "application/json",
          },
        }),
      },
    );
  } catch (error) {
    return {
      candidate: null,
      fallbackReason: `Gemini network error: ${error instanceof Error ? error.message : "unknown error"}`,
    };
  }
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    return {
      candidate: null,
      fallbackReason: `Gemini HTTP ${response.status}: ${geminiErrorMessage(payload)}`,
    };
  }

  const payload = await response.json().catch(() => ({}));
  const text = payload?.candidates?.[0]?.content?.parts?.[0]?.text;
  if (typeof text !== "string" || !text.trim()) {
    return { candidate: null, fallbackReason: "Gemini returned no text" };
  }

  const parsed = parseJsonObject(text);
  if (!parsed) return { candidate: null, fallbackReason: "Gemini returned invalid JSON" };

  const requirementAssessments = normalizeRequirementAssessments(
    parsed.requirementAssessments,
    job.requirements,
  );
  const matched = requirementAssessments.filter((item) => item.status === "matched");
  const missing = requirementAssessments.filter((item) => item.status !== "matched");
  const skillsScore = boundedScore(parsed.skillsScore, matchedPercent(matched, requirementAssessments, 50));
  const experienceScore = boundedScore(parsed.experienceScore, 50);
  const roleScore = boundedScore(parsed.roleAlignmentScore, skillsScore);
  const educationScore = boundedScore(parsed.educationScore, 50);
  const overallScore = weightedScore(
    weights,
    {
      resume: Math.round((experienceScore + roleScore) / 2),
      required: matchedPercent(
        matched.filter((item) => item.importance !== "preferred"),
        requirementAssessments.filter((item) => item.importance !== "preferred"),
        skillsScore,
      ),
      preferred: matchedPercent(
        matched.filter((item) => item.importance === "preferred"),
        requirementAssessments.filter((item) => item.importance === "preferred"),
        0,
      ),
      rating: candidate.rating ? candidate.rating * 20 : 50,
      signals: candidate.status ? 50 : 0,
    },
    boundedScore(parsed.overallScore, skillsScore),
  );

  return {
    candidate: {
      ...candidate,
      resumeParseNote:
        "Gemini assessed BambooHR application fields through the Supabase Edge backend.",
      analysis: {
      overallScore,
      band: scoreBand(overallScore),
      confidence: "medium",
      dimensionScores: [
        { name: "Skills", score: skillsScore, rationale: stringValue(parsed.skillsRationale) || "Gemini assessed requirement evidence." },
        { name: "Experience", score: experienceScore, rationale: stringValue(parsed.experienceRationale) || "Gemini assessed experience evidence." },
        { name: "Role", score: roleScore, rationale: stringValue(parsed.roleRationale) || "Gemini assessed role alignment." },
        { name: "Education", score: educationScore, rationale: stringValue(parsed.educationRationale) || "Gemini assessed education evidence." },
      ],
      requirementAssessments,
      matchedResumeEvidence: matched.map((item) => item.name).slice(0, 6),
      missingJobRequirements: missing.map((item) => item.name),
      risksOrConcerns: listOfStrings(parsed.risksOrConcerns).slice(0, 5),
      limitations: [
        "Supabase Edge backend uses BambooHR application fields; resume attachment rendering remains local-backend only.",
      ],
      signalSummary:
        stringValue(parsed.signalSummary) ||
        `${overallScore}/100 Gemini-assisted match based on BambooHR application text.`,
      suggestedNextAction:
        stringValue(parsed.suggestedNextAction) ||
        (overallScore >= 75 ? "Advance with focused follow-up." : "Review evidence before advancing."),
      interviewQuestions: listOfStrings(parsed.interviewQuestions).slice(0, 4),
      },
    },
    fallbackReason: "",
  };
}

function geminiErrorMessage(payload: unknown): string {
  if (isRecord(payload)) {
    const errorValue = payload.error;
    if (isRecord(errorValue) && typeof errorValue.message === "string") {
      return errorValue.message.slice(0, 220);
    }
    if (typeof payload.message === "string") return payload.message.slice(0, 220);
  }
  return "request failed";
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

function geminiScoringPrompt(candidate: Candidate, job: BambooJob): string {
  return `You are scoring a BambooHR applicant for a hiring team.

Return only valid JSON with this exact shape:
{
  "overallScore": 0-100,
  "skillsScore": 0-100,
  "experienceScore": 0-100,
  "roleAlignmentScore": 0-100,
  "educationScore": 0-100,
  "skillsRationale": "short sentence",
  "experienceRationale": "short sentence",
  "roleRationale": "short sentence",
  "educationRationale": "short sentence",
  "requirementAssessments": [
    {
      "name": "requirement name",
      "importance": "required or preferred",
      "status": "matched, partial, missing, or not_applicable",
      "evidence": ["short application-text evidence"],
      "rationale": "short sentence"
    }
  ],
  "risksOrConcerns": ["short concern"],
  "signalSummary": "short hiring summary",
  "suggestedNextAction": "short next action",
  "interviewQuestions": ["question"]
}

Use only the BambooHR application text as evidence. Do not invent facts.

Job:
Title: ${job.title}
Department: ${job.department}
Location: ${job.location}
Description:
${job.description.slice(0, 6000)}

Known requirements:
${job.requirements.map((item) => `- ${item.label} (${item.importance})`).join("\n")}

Candidate application:
Status: ${candidate.status}
Rating: ${candidate.rating ?? "not rated"}
Application text:
${candidate.resumeText.slice(0, 6000)}
`;
}

function parseJsonObject(value: string): Record<string, unknown> | null {
  try {
    const parsed = JSON.parse(value);
    return isRecord(parsed) ? parsed : null;
  } catch {
    const match = value.match(/\{[\s\S]*\}/);
    if (!match) return null;
    try {
      const parsed = JSON.parse(match[0]);
      return isRecord(parsed) ? parsed : null;
    } catch {
      return null;
    }
  }
}

function normalizeRequirementAssessments(
  value: unknown,
  fallbackRequirements: BambooJob["requirements"],
): RequirementAssessment[] {
  const items = Array.isArray(value) ? value.filter(isRecord) : [];
  const assessments = items
    .map((item) => {
      const name = cleanText(stringValue(item.name));
      if (!isUsefulRequirement(name)) return null;
      const status = normalizedRequirementStatus(item.status);
      return {
        name,
        normalizedName: name.toLowerCase(),
        category: "responsibility",
        importance: normalizedImportance(item.importance),
        status,
        sourceText: name,
        evidence: listOfStrings(item.evidence).slice(0, 3),
        rationale: cleanText(stringValue(item.rationale)) || "Gemini assessed this requirement.",
      } satisfies RequirementAssessment;
    })
    .filter((item): item is RequirementAssessment => Boolean(item));
  if (assessments.length) return assessments.slice(0, 12);
  return fallbackRequirements.map((requirement) => ({
    name: requirement.label,
    normalizedName: requirement.label.toLowerCase(),
    category: "responsibility",
    importance: requirement.importance,
    status: "missing",
    sourceText: requirement.label,
    evidence: [],
    rationale: "No clear application text evidence was found.",
  }));
}

function normalizedRequirementStatus(value: unknown): string {
  const status = stringValue(value).toLowerCase();
  return ["matched", "partial", "missing", "not_applicable"].includes(status)
    ? status
    : "missing";
}

function normalizedImportance(value: unknown): string {
  return stringValue(value).toLowerCase() === "preferred" ? "preferred" : "required";
}

function boundedScore(value: unknown, fallback: number): number {
  const numberValue = Number(value);
  return Number.isFinite(numberValue)
    ? Math.round(Math.max(0, Math.min(100, numberValue)))
    : fallback;
}

function matchedPercent(
  matched: RequirementAssessment[],
  total: RequirementAssessment[],
  fallback: number,
): number {
  if (!total.length) return fallback;
  return Math.round((matched.length / total.length) * 100);
}

function scoreBand(score: number): string {
  if (score >= 75) return "strong";
  if (score >= 55) return "qualified";
  if (score >= 35) return "review";
  return "low";
}

function listOfStrings(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.map((item) => cleanText(stringValue(item))).filter(Boolean);
}

function requirementsFromText(text: string): Array<{ label: string; importance: string; keywords: string[] }> {
  const phrases = candidateRequirementPhrases(text).slice(0, 8);
  return phrases.length
    ? phrases.map((phrase) => ({
        label: titleCase(phrase),
        importance: "required",
        keywords: phraseKeywords(phrase),
      }))
    : [{ label: "Relevant role experience", importance: "required", keywords: ["experience"] }];
}

function candidateRequirementPhrases(text: string): string[] {
  const sections = cleanText(text)
    .split(/(?:requirements?|qualifications?|responsibilities|what you.?ll do|you will|must have|nice to have)[:\s-]*/i)
    .flatMap((section) => section.split(/[.;\n\r•]+/))
    .map((section) => cleanRequirementPhrase(section))
    .filter(isUsefulRequirement);
  return [...new Set(sections)];
}

function cleanRequirementPhrase(value: string): string {
  const words = cleanText(value)
    .toLowerCase()
    .replace(/^[\d.)\-\s]+/, "")
    .split(/\s+/)
    .filter((word) => !STOP_WORDS.has(word))
    .slice(0, 8);
  return words.join(" ");
}

function isUsefulRequirement(value: string): boolean {
  const words = value.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length < 2) return false;
  if (words.every((word) => STOP_WORDS.has(word))) return false;
  return words.some((word) => word.length >= 4 && !STOP_WORDS.has(word));
}

function phraseKeywords(value: string): string[] {
  const words = value.toLowerCase().split(/\s+/).filter((word) => !STOP_WORDS.has(word));
  return [value.toLowerCase(), ...words.slice(0, 5)];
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
  "about",
  "mission",
  "simple",
  "people",
  "want",
  "sets",
  "set",
  "company",
  "business",
  "including",
  "provide",
  "ability",
  "skills",
  "strong",
]);
