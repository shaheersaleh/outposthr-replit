from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from ..database import get_connection
from ..auth.context import require_current_user_id
from ..models import SkillGapCreate


router = APIRouter(prefix="/skill-gaps", tags=["skill gaps"])
Connection = Annotated[AsyncConnection, Depends(get_connection)]

SKILL_GAP_PROJECTION = """
  id, user_id AS "userId", job_id AS "jobId", application_id AS "applicationId",
  skill_name AS "skillName", normalized_skill_name AS "normalizedSkillName",
  occurrence_count AS "occurrenceCount", market_demand_percentage AS "marketDemandPercentage",
  estimated_score_impact AS "estimatedScoreImpact", evidence, detected_at AS "detectedAt",
  resolved_at AS "resolvedAt", created_at AS "createdAt", updated_at AS "updatedAt"
"""


def normalize_skill_name(skill_name: str) -> str:
    return " ".join(skill_name.split()).casefold()


@router.get("/")
async def list_skill_gaps(
    connection: Connection,
    request: Request,
    user_id: UUID = Query(alias="userId"),
    include_resolved: bool = Query(default=False, alias="includeResolved"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    require_current_user_id(request, user_id)
    resolved_filter = "" if include_resolved else "AND resolved_at IS NULL"
    cursor = await connection.execute(
        f"""
        SELECT {SKILL_GAP_PROJECTION} FROM skill_gap_log
        WHERE user_id = %s {resolved_filter}
        ORDER BY occurrence_count DESC, market_demand_percentage DESC NULLS LAST, detected_at DESC
        LIMIT %s OFFSET %s
        """,
        (user_id, limit, offset),
    )
    return {"data": await cursor.fetchall(), "pagination": {"limit": limit, "offset": offset}}


@router.get("/analytics")
async def list_skill_gap_analytics(
    connection: Connection,
    request: Request,
    user_id: UUID = Query(alias="userId"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    require_current_user_id(request, user_id)
    cursor = await connection.execute(
        """
        WITH latest_scores AS (
          SELECT DISTINCT ON (score.user_id, score.job_id)
            score.user_id, score.job_id, score.final_score, score.route,
            score.assessment, score.updated_at
          FROM user_job_fit_scores AS score
          JOIN user_job_discoveries AS discovery
            ON discovery.user_id = score.user_id AND discovery.job_id = score.job_id
          JOIN jobs AS job ON job.id = score.job_id
          WHERE score.user_id = %s
            AND discovery.state <> 'ignored'
            AND job.status = 'active'
          ORDER BY score.user_id, score.job_id, score.updated_at DESC
        ),
        totals AS (
          SELECT count(*)::numeric AS scored_jobs
          FROM latest_scores
        ),
        requirement_missing_raw AS (
          SELECT
            latest.user_id,
            latest.job_id,
            latest.final_score,
            latest.updated_at,
            job.title AS job_title,
            job.company_name,
            nullif(btrim(
              CASE
                WHEN requirement.value->>'category' = 'professional_experience'
                  AND nullif(btrim(requirement.value->>'normalizedName'), '') ~
                    '(python|javascript|typescript|java|react|node|django|flask|fastapi|postgres|postgresql|mysql|sql|aws|docker|kubernetes|qa|testing|automation|playwright|cypress|jmeter|api|rest|graphql|genai|llm|rag|machine learning|data)'
                THEN regexp_replace(
                  coalesce(nullif(btrim(requirement.value->>'normalizedName'), ''), btrim(requirement.value->>'name')),
                  '(^|\\s)(\\d+\\+?|[0-9]+\\s*[-–]\\s*[0-9]+)\\s*(years?|yrs?)\\s+(of\\s+)?',
                  '',
                  'gi'
                )
                ELSE requirement.value->>'name'
              END
            ), '') AS skill_name,
            coalesce(
              nullif(btrim(
                CASE
                  WHEN requirement.value->>'category' = 'professional_experience'
                    AND nullif(btrim(requirement.value->>'normalizedName'), '') ~
                      '(python|javascript|typescript|java|react|node|django|flask|fastapi|postgres|postgresql|mysql|sql|aws|docker|kubernetes|qa|testing|automation|playwright|cypress|jmeter|api|rest|graphql|genai|llm|rag|machine learning|data)'
                  THEN regexp_replace(
                    requirement.value->>'normalizedName',
                    '(^|\\s)(\\d+\\+?|[0-9]+\\s*[-–]\\s*[0-9]+)\\s*(years?|yrs?)\\s+(of\\s+)?',
                    '',
                    'gi'
                  )
                  ELSE requirement.value->>'normalizedName'
                END
              ), ''),
              lower(regexp_replace(btrim(requirement.value->>'name'), '\\s+', ' ', 'g'))
            ) AS normalized_skill_name,
            CASE
              WHEN requirement.value->>'importance' = 'required' THEN 'required'
              ELSE 'preferred'
            END AS importance,
            nullif(btrim(requirement.value->>'rationale'), '') AS rationale,
            nullif(btrim(requirement.value->>'userFriendlyReason'), '') AS user_friendly_reason,
            nullif(btrim(requirement.value->>'recommendedAction'), '') AS recommended_action,
            nullif(btrim(requirement.value->>'evidenceGapType'), '') AS evidence_gap_type,
            nullif(btrim(requirement.value->>'learningPriority'), '') AS learning_priority
          FROM latest_scores AS latest
          JOIN jobs AS job ON job.id = latest.job_id
          CROSS JOIN LATERAL jsonb_array_elements(
            coalesce(latest.assessment->'requirementAssessments', '[]'::jsonb)
          ) AS requirement(value)
          WHERE latest.route = 'sub_threshold'
            AND requirement.value->>'status' IN ('missing', 'partial')
            AND coalesce(requirement.value->>'category', '') IN (
              'technical_skill',
              'tool_or_platform',
              'domain_knowledge',
              'education_or_certification'
            )
            AND coalesce(requirement.value->>'evidenceGapType', '') NOT IN (
              'missing_professional_experience',
              'missing_seniority'
            )
        ),
        legacy_missing_raw AS (
          SELECT
            latest.user_id,
            latest.job_id,
            latest.final_score,
            latest.updated_at,
            job.title AS job_title,
            job.company_name,
            nullif(btrim(missing.value->>'skill'), '') AS skill_name,
            lower(regexp_replace(btrim(missing.value->>'skill'), '\\s+', ' ', 'g'))
              AS normalized_skill_name,
            CASE
              WHEN missing.value->>'importance' = 'required' THEN 'required'
              ELSE 'preferred'
            END AS importance,
            nullif(btrim(missing.value->>'rationale'), '') AS rationale,
            nullif(btrim(missing.value->>'userFriendlyReason'), '') AS user_friendly_reason,
            nullif(btrim(missing.value->>'recommendedAction'), '') AS recommended_action,
            nullif(btrim(missing.value->>'evidenceGapType'), '') AS evidence_gap_type,
            nullif(btrim(missing.value->>'learningPriority'), '') AS learning_priority
          FROM latest_scores AS latest
          JOIN jobs AS job ON job.id = latest.job_id
          CROSS JOIN LATERAL jsonb_array_elements(
            coalesce(latest.assessment->'missingSkills', '[]'::jsonb)
          ) AS missing(value)
          WHERE latest.route = 'sub_threshold'
            AND jsonb_array_length(coalesce(latest.assessment->'requirementAssessments', '[]'::jsonb)) = 0
        ),
        missing_raw AS (
          SELECT * FROM requirement_missing_raw
          UNION ALL
          SELECT * FROM legacy_missing_raw
        ),
        missing_deduped AS (
          SELECT DISTINCT ON (job_id, normalized_skill_name)
            *
          FROM missing_raw
          WHERE skill_name IS NOT NULL AND normalized_skill_name <> ''
          ORDER BY job_id, normalized_skill_name,
            CASE importance WHEN 'required' THEN 0 ELSE 1 END,
            updated_at DESC
        ),
        ranked_evidence AS (
          SELECT
            missing_deduped.*,
            row_number() OVER (
              PARTITION BY normalized_skill_name
              ORDER BY final_score ASC, updated_at DESC
            ) AS evidence_rank
          FROM missing_deduped
        ),
        stats AS (
          SELECT
            normalized_skill_name,
            (array_agg(skill_name ORDER BY length(skill_name), skill_name))[1] AS skill_name,
            count(*)::integer AS sub_threshold_job_count,
            count(*) FILTER (WHERE importance = 'required')::integer AS required_count,
            count(*) FILTER (WHERE importance = 'preferred')::integer AS preferred_count,
            (array_remove(array_agg(user_friendly_reason ORDER BY
              CASE importance WHEN 'required' THEN 0 ELSE 1 END,
              final_score ASC, updated_at DESC), NULL))[1] AS user_friendly_reason,
            (array_remove(array_agg(recommended_action ORDER BY
              CASE importance WHEN 'required' THEN 0 ELSE 1 END,
              final_score ASC, updated_at DESC), NULL))[1] AS recommended_action,
            (array_remove(array_agg(evidence_gap_type ORDER BY
              CASE importance WHEN 'required' THEN 0 ELSE 1 END,
              final_score ASC, updated_at DESC), NULL))[1] AS evidence_gap_type,
            (array_remove(array_agg(learning_priority ORDER BY
              CASE learning_priority
                WHEN 'focus_now' THEN 0
                WHEN 'near_term' THEN 1
                WHEN 'optional' THEN 2
                ELSE 3
              END,
              final_score ASC, updated_at DESC), NULL))[1] AS learning_priority,
            round(
              avg(
                greatest(0, 50 - final_score)
                * CASE importance WHEN 'required' THEN 1.0 ELSE 0.6 END
              ),
              2
            ) AS estimated_score_impact,
            max(updated_at) AS last_detected_at
          FROM missing_deduped
          GROUP BY normalized_skill_name
        ),
        evidence AS (
          SELECT
            normalized_skill_name,
            jsonb_agg(
              jsonb_build_object(
                'jobId', job_id,
                'jobTitle', job_title,
                'companyName', company_name,
                'score', final_score,
                'importance', importance,
                'rationale', rationale,
                'userFriendlyReason', user_friendly_reason,
                'recommendedAction', recommended_action,
                'evidenceGapType', evidence_gap_type,
                'learningPriority', learning_priority
              )
              ORDER BY final_score ASC, updated_at DESC
            ) AS examples
          FROM ranked_evidence
          WHERE evidence_rank <= 5
          GROUP BY normalized_skill_name
        )
        SELECT
          gen_random_uuid() AS id,
          stats.skill_name AS "skillName",
          stats.normalized_skill_name AS "normalizedSkillName",
          stats.sub_threshold_job_count AS "subThresholdJobCount",
          stats.sub_threshold_job_count AS "occurrenceCount",
          coalesce(totals.scored_jobs::integer, 0) AS "totalScoredJobs",
          CASE
            WHEN totals.scored_jobs > 0 THEN
              round(stats.sub_threshold_job_count::numeric / totals.scored_jobs * 100, 2)
            ELSE 0
          END AS "marketDemandPercentage",
          stats.estimated_score_impact AS "estimatedScoreImpact",
          stats.required_count AS "requiredCount",
          stats.preferred_count AS "preferredCount",
          stats.user_friendly_reason AS "userFriendlyReason",
          stats.recommended_action AS "recommendedAction",
          stats.evidence_gap_type AS "evidenceGapType",
          stats.learning_priority AS "learningPriority",
          coalesce(evidence.examples, '[]'::jsonb) AS evidence,
          stats.last_detected_at AS "lastDetectedAt"
        FROM stats
        CROSS JOIN totals
        LEFT JOIN evidence ON evidence.normalized_skill_name = stats.normalized_skill_name
        ORDER BY stats.sub_threshold_job_count DESC,
          "marketDemandPercentage" DESC,
          stats.estimated_score_impact DESC NULLS LAST,
          stats.last_detected_at DESC
        LIMIT %s OFFSET %s
        """,
        (user_id, limit, offset),
    )
    return {"data": await cursor.fetchall(), "pagination": {"limit": limit, "offset": offset}}


@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_skill_gap(body: SkillGapCreate, connection: Connection, request: Request):
    require_current_user_id(request, body.user_id)
    cursor = await connection.execute(
        f"""
        INSERT INTO skill_gap_log (
          user_id, job_id, application_id, skill_name, normalized_skill_name,
          occurrence_count, market_demand_percentage, estimated_score_impact, evidence
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (user_id, job_id, normalized_skill_name) DO UPDATE SET
          application_id = coalesce(EXCLUDED.application_id, skill_gap_log.application_id),
          skill_name = EXCLUDED.skill_name,
          occurrence_count = skill_gap_log.occurrence_count + EXCLUDED.occurrence_count,
          market_demand_percentage = coalesce(EXCLUDED.market_demand_percentage, skill_gap_log.market_demand_percentage),
          estimated_score_impact = coalesce(EXCLUDED.estimated_score_impact, skill_gap_log.estimated_score_impact),
          evidence = skill_gap_log.evidence || EXCLUDED.evidence,
          detected_at = now(), resolved_at = NULL
        RETURNING {SKILL_GAP_PROJECTION}
        """,
        (
            body.user_id, body.job_id, body.application_id, body.skill_name,
            normalize_skill_name(body.skill_name), body.occurrence_count,
            body.market_demand_percentage, body.estimated_score_impact, Jsonb(body.evidence),
        ),
    )
    return {"data": await cursor.fetchone()}
