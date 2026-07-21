from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pydantic import ValidationError

from app.errors import AppError
from app.resume_pdf import ResumeTooLong, render_resume_latex
from app.routers.resume_tailoring import (
    ApplicationEmailRequest,
    ProviderRequestError,
    ResumePdfRequest,
    ResumeDraft,
    ResumeTailoringPlan,
    ResumeTailoringRequest,
    ResumeTailoringResult,
    _apply_tailoring_plan,
    _draft_application_email_with_openai_api,
    _generate,
    _generate_with_groq,
    _generate_with_ollama,
    _gemini_plan_schema,
    _post_json,
    _validate_application_email,
    _require_delegated_followup_action,
    _require_named_additional_item_edit,
    _require_named_project_edit,
    _require_requested_visibility_edits,
    _require_suggestion_only_answered,
    _resolved_instruction,
    _validate_plan,
    build_prompt,
    build_application_email,
    build_application_email_prompt,
    build_application_email_source,
    build_resume_tailoring_response,
    generate_resume_tailoring,
)


def request_payload() -> dict:
    return {
        "instruction": "Make the summary more concise",
        "fullName": "Alex Example",
        "draft": {
            "headline": "Backend Engineer",
            "summary": "Backend engineer focused on reliable Python services.",
            "contact": {
                "email": "alex@example.com",
                "phone": "",
                "linkedin": "",
                "location": "",
                "website": "",
                "showPhone": True,
                "showLinkedin": True,
            },
            "visibility": {
                "summary": True,
                "experience": True,
                "projects": True,
                "education": True,
                "skills": True,
            },
            "skills": ["Python", "FastAPI"],
            "experiences": [],
            "projects": [],
            "education": [],
        },
        "documentSource": "\\documentclass{article}\\begin{document}Resume\\end{document}",
        "job": {
            "title": "Backend Engineer",
            "company": "Outpost",
            "description": "Build reliable APIs.",
            "matches": ["Python"],
            "missing": "Kubernetes",
        },
        "messages": [{"role": "user", "text": "Keep it factual."}],
    }


def provider_settings(**overrides):
    values = {
        "gemini_api_key": "gemini-key",
        "gemini_model": "gemini-3.5-flash",
        "xai_api_key": None,
        "xai_model": "grok-4.3",
        "xai_base_url": "https://api.x.ai/v1",
        "groq_api_key": None,
        "groq_model": "openai/gpt-oss-120b",
        "ollama_model": None,
        "ollama_base_url": "http://127.0.0.1:11434",
        "ai_provider_timeout_seconds": 30,
        "ollama_timeout_seconds": 120,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def plan_json(
    operations: list[dict] | None = None,
    *,
    action: str = "answered",
    reply: str = "The summary is already concise. What should I emphasize?",
) -> str:
    return json.dumps(
        {
            "operations": operations or [],
            "reply": reply,
            "scope": "resume",
            "action": action,
        }
    )


def plan_model(
    operations: list[dict] | None = None,
    *,
    action: str = "answered",
) -> ResumeTailoringPlan:
    return ResumeTailoringPlan.model_validate_json(
        plan_json(operations, action=action)
    )


class ResumeTailoringSchemaTests(unittest.TestCase):
    def test_rejects_inferred_skill_that_is_not_in_resume(self) -> None:
        payload = request_payload()
        request = ApplicationEmailRequest.model_validate(
            {
                "fullName": payload["fullName"],
                "draft": payload["draft"],
                "job": payload["job"],
            }
        )

        with self.assertRaises(ProviderRequestError):
            _validate_application_email(
                json.dumps(
                    {
                        "subject": "Backend Engineer application",
                        "body": "Dear Hiring Team,\n\nI have extensive Kubernetes experience.\n\nBest regards,\nAlex Example",
                    }
                ),
                "test-provider",
                request,
            )

    def test_rejects_email_that_copies_a_resume_line_verbatim(self) -> None:
        payload = request_payload()
        copied_line = (
            "Designed and delivered reliable backend services that reduced "
            "processing time by forty percent."
        )
        payload["draft"]["summary"] = copied_line
        request = ApplicationEmailRequest.model_validate(
            {
                "fullName": payload["fullName"],
                "draft": payload["draft"],
                "job": payload["job"],
            }
        )

        with self.assertRaises(ProviderRequestError):
            _validate_application_email(
                json.dumps(
                    {
                        "subject": "Backend Engineer application",
                        "body": f"Dear Hiring Team,\n\n{copied_line}\n\nBest regards,\nAlex Example",
                    }
                ),
                "test-provider",
                request,
            )

    @patch("app.routers.resume_tailoring._post_json")
    def test_drafts_email_with_direct_openai_compatible_llm_call(
        self, post_json
    ) -> None:
        payload = request_payload()
        request = ApplicationEmailRequest.model_validate(
            {
                "fullName": payload["fullName"],
                "draft": payload["draft"],
                "job": payload["job"],
            }
        )
        post_json.return_value = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "subject": "Backend Engineer — Alex Example",
                                "body": "Dear Hiring Team,\n\nI am applying for the Backend Engineer role at Outpost.\n\nBest regards,\nAlex Example",
                            }
                        )
                    }
                }
            ]
        }

        email = _draft_application_email_with_openai_api(
            request,
            provider="groq",
            api_key="groq-key",
            model="llama-3.3-70b-versatile",
            base_url="https://api.groq.com/openai/v1",
            timeout=30,
            strict_schema=False,
        )

        self.assertIn("Backend Engineer", email.subject)
        self.assertEqual(
            post_json.call_args.args[0],
            "https://api.groq.com/openai/v1/chat/completions",
        )
        self.assertEqual(
            post_json.call_args.args[1]["response_format"],
            {"type": "json_object"},
        )

    def test_application_email_prompt_contains_grounding_and_schema(self) -> None:
        payload = request_payload()
        request = ApplicationEmailRequest.model_validate(
            {
                "fullName": payload["fullName"],
                "draft": payload["draft"],
                "job": payload["job"],
            }
        )

        prompt = build_application_email_prompt(request)

        self.assertIn("Never invent", prompt)
        self.assertIn("never copy a complete sentence", prompt)
        self.assertIn('"subject"', prompt)
        self.assertIn("Alex Example", prompt)
        self.assertIn("Backend Engineer", prompt)
        self.assertIn("Outpost", prompt)
        self.assertIn("Build reliable APIs.", prompt)
        self.assertIn("Kubernetes", prompt)
        self.assertIn("Never claim a missing skill", prompt)

    def test_email_source_separates_resume_evidence_from_inferred_context(self) -> None:
        payload = request_payload()
        payload["draft"]["visibility"]["skills"] = False
        request = ApplicationEmailRequest.model_validate(
            {
                "fullName": payload["fullName"],
                "draft": payload["draft"],
                "job": payload["job"],
            }
        )

        source = build_application_email_source(request)

        self.assertEqual(source["candidateName"], "Alex Example")
        self.assertNotIn("skills", source["resume"])
        self.assertEqual(
            source["applicationContext"]["targetRole"], "Backend Engineer"
        )
        self.assertEqual(source["applicationContext"]["targetCompany"], "Outpost")
        self.assertEqual(
            source["applicationContext"]["jobDescription"], "Build reliable APIs."
        )
        self.assertEqual(
            source["applicationContext"]["inferredMissingSkill"], "Kubernetes"
        )

    def test_builds_factual_application_email_from_resume_and_job(self) -> None:
        payload = request_payload()
        request = ApplicationEmailRequest.model_validate(
            {
                "fullName": payload["fullName"],
                "draft": payload["draft"],
                "job": payload["job"],
            }
        )

        email = build_application_email(request)

        self.assertIn("Backend Engineer", email.subject)
        self.assertIn("Outpost", email.subject)
        self.assertIn("Python", email.body)
        self.assertIn("attached my resume", email.body)
        self.assertNotIn(payload["draft"]["summary"], email.body)

    def test_builds_general_email_when_no_job_is_selected(self) -> None:
        payload = request_payload()
        request = ApplicationEmailRequest.model_validate(
            {"fullName": payload["fullName"], "draft": payload["draft"]}
        )

        email = build_application_email(request)

        self.assertIn("Backend Engineer", email.subject)
        self.assertIn("opportunities", email.body)

    def test_accepts_frontend_camel_case_payload(self) -> None:
        body = ResumeTailoringRequest.model_validate(request_payload())

        self.assertEqual(body.full_name, "Alex Example")
        self.assertTrue(body.draft.contact.show_phone)
        self.assertEqual(body.job.company, "Outpost")

    def test_prompt_requires_llm_patch_operations_and_factuality(self) -> None:
        body = ResumeTailoringRequest.model_validate(request_payload())

        prompt = build_prompt(body)

        self.assertIn("Never invent", prompt)
        self.assertIn("Make the summary more concise", prompt)
        self.assertIn('"currentDraft"', prompt)
        self.assertIn('"currentLatexSource"', prompt)
        self.assertNotIn('"latexDocument"', prompt)
        self.assertIn("JSON Patch-style operations", prompt)
        self.assertIn("/visibility/skills", prompt)
        self.assertIn("There is no /sections root", prompt)
        self.assertIn("Section ordering", prompt)
        self.assertIn("one page", prompt)
        self.assertIn("If the user asks for suggestions", prompt)
        self.assertIn("Only apply/add/use those suggestions", prompt)

    def test_suggestion_only_request_cannot_modify_resume(self) -> None:
        payload = request_payload()
        payload["instruction"] = "What suggestions do you have to improve this resume?"
        body = ResumeTailoringRequest.model_validate(payload)
        plan = ResumeTailoringPlan.model_validate(
            {
                "operations": [
                    {
                        "op": "replace",
                        "path": "/summary",
                        "value": "Rewritten without approval.",
                    }
                ],
                "latexSource": None,
                "reply": "I updated the summary.",
                "scope": "resume",
                "action": "edited",
            }
        )

        with self.assertRaisesRegex(ProviderRequestError, "suggestions only"):
            _require_suggestion_only_answered(body, plan)

    def test_suggestion_only_request_accepts_answered_plan(self) -> None:
        payload = request_payload()
        payload["instruction"] = "Can you recommend stronger bullets first?"
        body = ResumeTailoringRequest.model_validate(payload)
        plan = ResumeTailoringPlan.model_validate(
            {
                "operations": [],
                "latexSource": None,
                "reply": "I would tighten the summary and add one measurable backend impact if you can verify it.",
                "scope": "resume",
                "action": "answered",
            }
        )

        _require_suggestion_only_answered(body, plan)

    def test_out_of_scope_plan_cannot_modify_resume(self) -> None:
        body = ResumeTailoringRequest.model_validate(request_payload())
        plan = ResumeTailoringPlan.model_validate(
            {
                "operations": [
                    {"op": "replace", "path": "/headline", "value": "Weather reporter"}
                ],
                "reply": "Here is the weather.",
                "scope": "out_of_scope",
                "action": "out_of_scope",
            }
        )

        result = _apply_tailoring_plan(body, plan)

        self.assertEqual(result.draft, body.draft)
        self.assertEqual(result.changed, [])
        self.assertEqual(result.action, "out_of_scope")
        self.assertIn("only help with your resume", result.reply)

    def test_rejects_unknown_draft_fields(self) -> None:
        payload = request_payload()
        payload["draft"]["madeUpSection"] = "not allowed"

        with self.assertRaises(ValidationError):
            ResumeTailoringRequest.model_validate(payload)

    @patch("app.routers.resume_tailoring._generate")
    def test_every_chat_command_uses_the_provider_chain(self, generate) -> None:
        payload = request_payload()
        payload["instruction"] = "Please remove the skills section"
        body = ResumeTailoringRequest.model_validate(payload)
        edited = body.draft.model_copy(deep=True)
        edited.visibility.skills = False
        provider_result = ResumeTailoringResult(
            draft=edited,
            reply="I removed the skills section.",
            changed=["Skills"],
            scope="resume",
            action="edited",
        )
        generate.return_value = SimpleNamespace(result=provider_result)

        result = generate_resume_tailoring(body, "request-structural")

        self.assertFalse(result.draft.visibility.skills)
        self.assertEqual(result.changed, ["Skills"])
        generate.assert_called_once_with(body, "request-structural")

    def test_llm_operations_apply_structural_and_wording_edits(self) -> None:
        body = ResumeTailoringRequest.model_validate(request_payload())
        plan = ResumeTailoringPlan.model_validate(
            {
                "operations": [
                    {
                        "op": "replace",
                        "path": "/summary",
                        "value": "Backend engineer building reliable APIs.",
                    },
                    {
                        "op": "replace",
                        "path": "/visibility/skills",
                        "value": False,
                    },
                ],
                "reply": "I tightened the summary and removed Skills.",
                "scope": "resume",
                "action": "edited",
            }
        )

        result = _apply_tailoring_plan(body, plan)

        self.assertEqual(result.draft.summary, "Backend engineer building reliable APIs.")
        self.assertFalse(result.draft.visibility.skills)
        self.assertEqual(result.changed, ["Summary", "Skills"])
        self.assertIn("- Updated summary: Backend engineer building reliable APIs.", result.reply)
        self.assertIn("- Updated skills visibility: hidden.", result.reply)

    def test_job_tailoring_rejects_header_field_changes(self) -> None:
        body = ResumeTailoringRequest.model_validate(request_payload())
        plan = ResumeTailoringPlan.model_validate(
            {
                "operations": [
                    {
                        "op": "replace",
                        "path": "/headline",
                        "value": "AI Product Engineer",
                    }
                ],
                "reply": "I updated the headline.",
                "scope": "resume",
                "action": "edited",
            }
        )

        with self.assertRaisesRegex(ProviderRequestError, "cannot change the resume header"):
            _apply_tailoring_plan(body, plan)

    def test_job_tailoring_rejects_rendered_latex_header_changes(self) -> None:
        payload = request_payload()
        payload["documentSource"] = (
            "\\documentclass{article}\\begin{document}\\begin{center}"
            "{\\LARGE\\bfseries Alex Example}\\par"
            "{\\normalsize Backend Engineer}\\par"
            "\\end{center}\\section*{Profile}Old\\end{document}"
        )
        body = ResumeTailoringRequest.model_validate(payload)
        plan = ResumeTailoringPlan.model_validate(
            {
                "operations": [],
                "latexSource": (
                    "\\documentclass{article}\\begin{document}\\begin{center}"
                    "{\\LARGE\\bfseries Alex Example}\\par"
                    "{\\normalsize AI Product Engineer}\\par"
                    "\\end{center}\\section*{Profile}Old\\end{document}"
                ),
                "reply": "I changed the layout.",
                "scope": "resume",
                "action": "edited",
            }
        )

        with self.assertRaisesRegex(ProviderRequestError, "rendered resume header"):
            _apply_tailoring_plan(body, plan)

    def test_multi_part_named_project_edit_allows_requested_section_visibility(self) -> None:
        payload = request_payload()
        payload["instruction"] = (
            "Remove the skills section and rewrite Q-Khez to state 60% accuracy."
        )
        payload["draft"]["projects"] = [
            {
                "id": "project-q-khez",
                "name": "Q-Khez",
                "role": "Developer",
                "dates": "2025",
                "description": "Built a flood response classifier.",
                "url": "",
            }
        ]
        body = ResumeTailoringRequest.model_validate(payload)
        plan = plan_model(
            [
                {
                    "op": "replace",
                    "path": "/visibility/skills",
                    "value": False,
                },
                {
                    "op": "replace",
                    "path": "/projects/0/description",
                    "value": "Optimized a flood response classifier to about 60% accuracy.",
                },
            ],
            action="edited",
        )

        _require_named_project_edit(body, plan)
        _require_requested_visibility_edits(body, plan)

    def test_requested_section_removal_cannot_succeed_as_a_partial_edit(self) -> None:
        payload = request_payload()
        payload["instruction"] = "Remove the Skills section and shorten my summary."
        body = ResumeTailoringRequest.model_validate(payload)
        partial = plan_model(
            [{"op": "replace", "path": "/summary", "value": "API engineer."}],
            action="edited",
        )

        with self.assertRaisesRegex(RuntimeError, "/visibility/skills=false"):
            _require_requested_visibility_edits(body, partial)

    def test_delegated_followup_resolves_pending_wording_request(self) -> None:
        payload = request_payload()
        payload["instruction"] = "do it on your own."
        payload["messages"] = [
            {
                "role": "user",
                "text": "Improve the Deputy Director, NUST Chess Club bullet.",
            },
            {
                "role": "assistant",
                "text": "Could you provide the exact wording you'd like?",
            },
        ]
        body = ResumeTailoringRequest.model_validate(payload)

        resolved = _resolved_instruction(body)

        self.assertIn("Improve the Deputy Director", resolved)
        self.assertIn("do it on your own", resolved)

    def test_delegated_wording_request_must_edit_instead_of_reclarifying(self) -> None:
        payload = request_payload()
        payload["instruction"] = "you decide"
        payload["messages"] = [
            {"role": "user", "text": "Rewrite my leadership bullet."},
            {"role": "assistant", "text": "What exact wording would you like?"},
        ]
        body = ResumeTailoringRequest.model_validate(payload)

        with self.assertRaisesRegex(RuntimeError, "complete the edit"):
            _require_delegated_followup_action(
                body, plan_model(action="clarification")
            )

    def test_named_additional_item_rewrite_preserves_existing_metric(self) -> None:
        payload = request_payload()
        payload["instruction"] = "do it on your own."
        payload["messages"] = [
            {
                "role": "user",
                "text": "Make the Director, NUST Chess Club bullet stronger.",
            },
            {
                "role": "assistant",
                "text": "Could you provide exact wording for the Director, NUST Chess Club bullet?",
            },
        ]
        payload["draft"]["additionalSections"] = [
            {
                "id": "leadership",
                "title": "Leadership & Community",
                "items": [
                    "Deputy Director, NUST Chess Club - organized multiple FIDE-rated tournaments, grew active membership, and boosted participation by 20%."
                ],
            }
        ]
        body = ResumeTailoringRequest.model_validate(payload)
        plan = plan_model(
            [
                {
                    "op": "replace",
                    "path": "/additionalSections/0/items/0",
                    "value": (
                        "Deputy Director, NUST Chess Club - led multiple FIDE-rated "
                        "tournaments, expanded active membership, and increased participation by 20%."
                    ),
                }
            ],
            action="edited",
        )

        _require_delegated_followup_action(body, plan)
        _require_named_additional_item_edit(body, plan)

    def test_gemini_schema_removes_unsupported_string_constraints(self) -> None:
        schema = _gemini_plan_schema()
        encoded = json.dumps(schema)
        value_branches = schema["$defs"]["ResumePatchOperation"]["properties"][
            "value"
        ]["anyOf"]

        self.assertNotIn('"pattern"', encoded)
        self.assertNotIn('"minLength"', encoded)
        self.assertNotIn('"maxLength"', encoded)
        self.assertNotIn("object", {branch.get("type") for branch in value_branches})

    def test_json_encoded_complete_entry_is_decoded_and_validated(self) -> None:
        body = ResumeTailoringRequest.model_validate(request_payload())
        encoded_project = json.dumps(
            {
                "id": "project-new",
                "name": "Resume Quality Checker",
                "role": "Developer",
                "dates": "2026",
                "description": "Validated resume structure and wording.",
                "url": "",
            }
        )
        plan = plan_model(
            [{"op": "add", "path": "/projects/-", "value": encoded_project}],
            action="edited",
        )

        result = _apply_tailoring_plan(body, plan)

        self.assertEqual(result.draft.projects[-1].name, "Resume Quality Checker")

    def test_provider_cannot_modify_stable_resume_ids(self) -> None:
        with self.assertRaises(ValidationError):
            ResumeTailoringPlan.model_validate(
                {
                    "operations": [
                        {"op": "replace", "path": "/experiences/0/id", "value": "changed"}
                    ],
                    "reply": "Updated.",
                    "scope": "resume",
                    "action": "edited",
                }
            )

    def test_provider_cannot_replace_an_entire_resume_collection(self) -> None:
        with self.assertRaises(ValidationError):
            ResumeTailoringPlan.model_validate(
                {
                    "operations": [
                        {"op": "replace", "path": "/skills", "value": []}
                    ],
                    "reply": "I removed the skills section.",
                    "scope": "resume",
                    "action": "edited",
                }
            )

    def test_provider_must_replace_visibility_instead_of_deleting_field(self) -> None:
        body = ResumeTailoringRequest.model_validate(request_payload())
        plan = ResumeTailoringPlan.model_validate(
            {
                "operations": [
                    {"op": "remove", "path": "/visibility/skills", "value": False},
                    {"op": "replace", "path": "/summary", "value": "Concise."},
                ],
                "reply": "I removed Skills and shortened the summary.",
                "scope": "resume",
                "action": "edited",
            }
        )

        with self.assertRaisesRegex(RuntimeError, "use replace with false"):
            _apply_tailoring_plan(body, plan)

    def test_generic_sections_path_is_rejected_by_provider_schema(self) -> None:
        with self.assertRaises(ValidationError):
            ResumeTailoringPlan.model_validate(
                {
                    "operations": [
                        {"op": "replace", "path": "/sections/0/content", "value": "Updated"}
                    ],
                    "reply": "Updated.",
                    "scope": "resume",
                    "action": "edited",
                }
            )

    def test_claimed_edit_must_include_effective_operations(self) -> None:
        body = ResumeTailoringRequest.model_validate(request_payload())
        no_op = ResumeTailoringPlan.model_validate(
            {
                "operations": [
                    {
                        "op": "replace",
                        "path": "/summary",
                        "value": body.draft.summary,
                    }
                ],
                "reply": "I changed the wording.",
                "scope": "resume",
                "action": "edited",
            }
        )

        with self.assertRaisesRegex(RuntimeError, "did not change"):
            _apply_tailoring_plan(body, no_op)

    def test_latex_only_layout_edit_updates_source_without_draft_patch(self) -> None:
        payload = request_payload()
        payload["instruction"] = "education on top rest the same"
        payload["documentSource"] = "\n".join(
            [
                r"\documentclass{article}",
                r"\begin{document}",
                r"\section*{Experience}",
                "Experience text.",
                r"\section*{Education}",
                "Education text.",
                r"\end{document}",
            ]
        )
        body = ResumeTailoringRequest.model_validate(payload)
        reordered_source = "\n".join(
            [
                r"\documentclass{article}",
                r"\begin{document}",
                r"\section*{Education}",
                "Education text.",
                r"\section*{Experience}",
                "Experience text.",
                r"\end{document}",
            ]
        )
        plan = ResumeTailoringPlan.model_validate(
            {
                "operations": [],
                "latexSource": reordered_source,
                "reply": "I moved Education above Experience and left the rest unchanged.",
                "scope": "resume",
                "action": "edited",
            }
        )

        result = _apply_tailoring_plan(body, plan)
        response = build_resume_tailoring_response(body, result)

        self.assertEqual(result.draft, body.draft)
        self.assertEqual(result.changed, ["Layout"])
        self.assertLess(
            response.latex_source.index(r"\section*{Education}"),
            response.latex_source.index(r"\section*{Experience}"),
        )
        self.assertIn(r"\titlerule", response.latex_source)

    @patch("app.routers.resume_tailoring._generate")
    def test_section_reorder_is_local_when_providers_are_unavailable(self, generate) -> None:
        payload = request_payload()
        payload["instruction"] = "Change the position of education section above experience"
        payload["documentSource"] = "\n".join(
            [
                r"\documentclass{article}",
                r"\begin{document}",
                r"\section*{Experience}",
                "Experience text.",
                r"\section*{Education}",
                "Education text.",
                r"\end{document}",
            ]
        )
        body = ResumeTailoringRequest.model_validate(payload)

        result = generate_resume_tailoring(body, "request-local-layout")
        response = build_resume_tailoring_response(body, result)

        generate.assert_not_called()
        self.assertEqual(result.changed, ["Layout"])
        self.assertLess(
            response.latex_source.index(r"\section*{Education}"),
            response.latex_source.index(r"\section*{Experience}"),
        )

    @patch("app.routers.resume_tailoring._generate")
    @patch("app.routers.resume_tailoring.compile_one_page_resume_pdf")
    def test_margin_repair_is_local_when_providers_are_unavailable(
        self, compile_pdf, generate
    ) -> None:
        compile_pdf.return_value = b"%PDF-1.7"
        payload = request_payload()
        payload["instruction"] = "Fix the margins and spacing"
        payload["documentSource"] = render_resume_latex(
            payload["fullName"],
            ResumeDraft.model_validate(payload["draft"]),
            compact_level=3,
        )
        body = ResumeTailoringRequest.model_validate(payload)

        result = generate_resume_tailoring(body, "request-local-margin")
        response = build_resume_tailoring_response(body, result)

        generate.assert_not_called()
        self.assertEqual(result.changed, ["Layout"])
        self.assertIn("margin=0.28in", response.latex_source)
        self.assertIn("preserving the current A4 margins", result.reply)

    @patch("app.routers.resume_tailoring._generate")
    @patch("app.routers.resume_tailoring.compile_exact_one_page_resume_pdf")
    def test_empty_bottom_space_expands_layout_without_calling_providers(
        self, compile_pdf, generate
    ) -> None:
        compile_pdf.side_effect = [
            ResumeTooLong("baseline too long"),
            b"%PDF-compact-1",
            b"%PDF-relaxed-1",
            ResumeTooLong("too long"),
        ]
        payload = request_payload()
        payload["instruction"] = (
            "There is still empty space at the bottom, so increase spacing."
        )
        payload["documentSource"] = render_resume_latex(
            payload["fullName"],
            ResumeDraft.model_validate(payload["draft"]),
        )
        body = ResumeTailoringRequest.model_validate(payload)

        result = generate_resume_tailoring(body, "request-local-underfill")
        response = build_resume_tailoring_response(body, result)

        generate.assert_not_called()
        self.assertEqual(result.changed, ["Layout"])
        self.assertEqual(result.draft, body.draft)
        self.assertIn(r"\fontsize{8.95}{10.2}\selectfont", response.latex_source)
        self.assertIn("use more of the A4 page", result.reply)
        self.assertIn("exactly one page", result.reply)

    @patch("app.routers.resume_tailoring._generate")
    @patch("app.routers.resume_tailoring.compile_one_page_resume_pdf")
    def test_margin_repair_trims_lower_priority_skills_when_still_too_long(
        self, compile_pdf, generate
    ) -> None:
        compile_pdf.side_effect = [
            ResumeTooLong("too long"),
            ResumeTooLong("too long"),
            b"%PDF-1.7",
        ]
        payload = request_payload()
        payload["instruction"] = "Make it fit on one page by fixing margins"
        payload["draft"]["skills"] = [
            "Python",
            "FastAPI",
            "PostgreSQL",
            "Docker",
            "Kubernetes",
            "React",
            "NodeJS",
            "JavaScript",
            "TypeScript",
            "Machine Learning",
            "TensorFlow",
            "PyTorch",
            "LangChain",
            "GCP Vision",
            "NLP",
            "Computer Vision",
            "spaCy",
            "HuggingFace",
            "Transformers",
            "UI/UX",
        ]
        payload["job"]["matches"] = ["Python", "FastAPI"]
        payload["job"]["description"] = "Build Python and FastAPI services."
        payload["documentSource"] = "\n".join(
            [
                r"\documentclass[10pt,a4paper]{article}",
                r"\usepackage[a4paper,margin=0.5in]{geometry}",
                r"\begin{document}",
                r"\section*{Skills}",
                "Skills text.",
                r"\end{document}",
            ]
        )
        body = ResumeTailoringRequest.model_validate(payload)

        result = generate_resume_tailoring(body, "request-local-skill-trim")

        generate.assert_not_called()
        self.assertIn("Skills", result.changed)
        self.assertIn("Layout", result.changed)
        self.assertLess(len(result.draft.skills), len(body.draft.skills))
        self.assertIn("Python", result.draft.skills)
        self.assertIn("FastAPI", result.draft.skills)
        self.assertIn("removed lower-priority skills", result.reply)

    def test_latex_source_must_not_render_hidden_sections(self) -> None:
        body = ResumeTailoringRequest.model_validate(request_payload())
        plan = ResumeTailoringPlan.model_validate(
            {
                "operations": [
                    {
                        "op": "replace",
                        "path": "/visibility/skills",
                        "value": False,
                    }
                ],
                "latexSource": "\n".join(
                    [
                        r"\documentclass{article}",
                        r"\begin{document}",
                        r"\section*{Skills}",
                        "Python",
                        r"\end{document}",
                    ]
                ),
                "reply": "I hid Skills.",
                "scope": "resume",
                "action": "edited",
            }
        )

        with self.assertRaisesRegex(RuntimeError, "hidden section Skills"):
            _apply_tailoring_plan(body, plan)

    def test_llm_result_generates_matching_canonical_latex(self) -> None:
        body = ResumeTailoringRequest.model_validate(request_payload())
        result = _apply_tailoring_plan(
            body,
            ResumeTailoringPlan.model_validate(
                {
                    "operations": [
                        {
                            "op": "replace",
                            "path": "/summary",
                            "value": "Reworded backend systems summary.",
                        },
                        {
                            "op": "replace",
                            "path": "/visibility/skills",
                            "value": False,
                        },
                    ],
                    "reply": "I updated the summary and Skills section.",
                    "scope": "resume",
                    "action": "edited",
                }
            ),
        )

        response = build_resume_tailoring_response(body, result)

        self.assertIn("Reworded backend systems summary.", response.latex_source)
        self.assertNotIn("focused on reliable Python services", response.latex_source)
        self.assertNotIn(r"\section*{Skills}", response.latex_source)

    def test_latex_source_is_accepted_for_pdf(self) -> None:
        payload = request_payload()
        source = "\\documentclass{article}\\begin{document}Edited\\end{document}"

        pdf_request = ResumePdfRequest.model_validate(
            {"fullName": "Alex Example", "draft": payload["draft"], "latexSource": source}
        )

        self.assertEqual(pdf_request.latex_source, source)

    @patch("app.routers.resume_tailoring.genai.Client")
    @patch("app.routers.resume_tailoring.get_settings")
    def test_generation_requests_structured_patch_output(
        self, get_settings, client_type
    ) -> None:
        body = ResumeTailoringRequest.model_validate(request_payload())
        get_settings.return_value = provider_settings()
        client = Mock()
        client.models.generate_content.return_value = SimpleNamespace(text=plan_json())
        client_type.return_value = client

        generation = _generate(body, "request-123")

        self.assertEqual(generation.result.changed, [])
        self.assertEqual(generation.provider, "gemini")
        request = client.models.generate_content.call_args.kwargs
        self.assertEqual(request["model"], "gemini-3.5-flash")
        self.assertEqual(request["config"].response_mime_type, "application/json")
        schema = request["config"].response_json_schema
        self.assertIn("operations", schema["properties"])

    @patch("app.routers.resume_tailoring.get_settings")
    def test_generation_requires_at_least_one_provider(self, get_settings) -> None:
        get_settings.return_value = provider_settings(
            gemini_api_key=None,
            groq_api_key=None,
            ollama_model=None,
        )

        with self.assertRaisesRegex(AppError, "No resume AI provider"):
            _generate(ResumeTailoringRequest.model_validate(request_payload()))

    @patch("app.routers.resume_tailoring._generate_with_ollama")
    @patch("app.routers.resume_tailoring._generate_with_groq")
    @patch("app.routers.resume_tailoring._generate_with_gemini")
    @patch("app.routers.resume_tailoring.get_settings")
    def test_falls_back_from_gemini_to_groq(
        self, get_settings, gemini, groq, ollama
    ) -> None:
        body = ResumeTailoringRequest.model_validate(request_payload())
        get_settings.return_value = provider_settings(
            groq_api_key="groq-key",
            ollama_model="llama3:latest",
        )
        gemini.side_effect = RuntimeError("Gemini overloaded")
        groq.return_value = plan_model()

        generation = _generate(body)

        self.assertEqual(generation.provider, "groq")
        gemini.assert_called_once()
        groq.assert_called_once()
        ollama.assert_not_called()

    @patch("app.routers.resume_tailoring._generate_with_ollama")
    @patch("app.routers.resume_tailoring._generate_with_groq")
    @patch("app.routers.resume_tailoring._generate_with_gemini")
    @patch("app.routers.resume_tailoring.get_settings")
    def test_falls_back_to_ollama_after_cloud_failures(
        self, get_settings, gemini, groq, ollama
    ) -> None:
        body = ResumeTailoringRequest.model_validate(request_payload())
        get_settings.return_value = provider_settings(
            groq_api_key="groq-key",
            ollama_model="llama3:latest",
        )
        gemini.side_effect = RuntimeError("Gemini overloaded")
        groq.side_effect = RuntimeError("Groq unavailable")
        ollama.return_value = plan_model()

        generation = _generate(body)

        self.assertEqual(generation.provider, "ollama")
        ollama.assert_called_once()

    @patch("app.routers.resume_tailoring.Groq")
    def test_groq_uses_server_validated_json_schema(self, groq_type) -> None:
        body = ResumeTailoringRequest.model_validate(request_payload())
        client = Mock()
        client.chat.completions.create.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=plan_json()))]
        )
        groq_type.return_value = client

        result = _generate_with_groq(
            body,
            api_key="groq-key",
            model="openai/gpt-oss-120b",
            timeout=30,
        )

        self.assertEqual(result.operations, [])
        call = client.chat.completions.create.call_args.kwargs
        self.assertEqual(call["model"], "openai/gpt-oss-120b")
        self.assertEqual(call["max_completion_tokens"], 8_192)
        self.assertFalse(call["response_format"]["json_schema"]["strict"])

    @patch("app.routers.resume_tailoring._post_json")
    def test_ollama_uses_local_structured_patch(self, post_json) -> None:
        body = ResumeTailoringRequest.model_validate(request_payload())
        post_json.return_value = {"message": {"content": plan_json()}}

        result = _generate_with_ollama(
            body,
            model="llama3:latest",
            base_url="http://127.0.0.1:11434",
            timeout=120,
        )

        self.assertEqual(result.operations, [])
        call = post_json.call_args
        self.assertEqual(call.args[0], "http://127.0.0.1:11434/api/chat")
        self.assertFalse(call.args[1]["stream"])
        self.assertEqual(call.args[1]["format"]["type"], "object")

    @patch("app.routers.resume_tailoring._post_json")
    def test_ollama_retries_invalid_or_noop_operations(self, post_json) -> None:
        body = ResumeTailoringRequest.model_validate(request_payload())
        no_op = plan_json(
            [{"op": "replace", "path": "/summary", "value": body.draft.summary}],
            action="edited",
        )
        applied = plan_json(
            [{"op": "replace", "path": "/visibility/skills", "value": False}],
            action="edited",
        )
        post_json.side_effect = [
            {"message": {"content": no_op}},
            {"message": {"content": applied}},
        ]

        result = _generate_with_ollama(
            body,
            model="llama3:latest",
            base_url="http://127.0.0.1:11434",
            timeout=120,
        )

        self.assertEqual(result.operations[0].path, "/visibility/skills")
        self.assertEqual(post_json.call_count, 2)
        retry_messages = post_json.call_args.args[1]["messages"]
        self.assertEqual(len(retry_messages), 4)

    @patch("app.routers.resume_tailoring._post_json")
    def test_ollama_retries_schema_invalid_paths(self, post_json) -> None:
        body = ResumeTailoringRequest.model_validate(request_payload())
        invalid = plan_json(
            [{"op": "replace", "path": "/sections/0/content", "value": "Wrong path"}],
            action="edited",
        )
        applied = plan_json(
            [{"op": "replace", "path": "/summary", "value": "Concise API engineer."}],
            action="edited",
        )
        post_json.side_effect = [
            {"message": {"content": invalid}},
            {"message": {"content": applied}},
        ]

        result = _generate_with_ollama(
            body,
            model="llama3:latest",
            base_url="http://127.0.0.1:11434",
            timeout=120,
        )

        self.assertEqual(result.operations[0].path, "/summary")
        self.assertEqual(post_json.call_count, 2)

    @patch("app.routers.resume_tailoring._post_json")
    def test_ollama_targets_named_project_and_preserves_user_metric(
        self, post_json
    ) -> None:
        payload = request_payload()
        payload["instruction"] = (
            "In Q-Khez talk more about optimization and add 60% accuracy"
        )
        payload["draft"]["projects"] = [
            {
                "id": "project-q-khez",
                "name": "Q-Khez",
                "role": "",
                "dates": "",
                "description": "Built a flood response system.",
                "url": "",
            }
        ]
        body = ResumeTailoringRequest.model_validate(payload)
        wrong_section = plan_json(
            [{"op": "replace", "path": "/summary", "value": "Q-Khez update"}],
            action="edited",
        )
        missing_metric = plan_json(
            [
                {
                    "op": "replace",
                    "path": "/projects/0/description",
                    "value": "Optimized flood response planning.",
                }
            ],
            action="edited",
        )
        applied = plan_json(
            [
                {
                    "op": "replace",
                    "path": "/projects/0/description",
                    "value": "Optimized flood response planning with 60% accuracy.",
                }
            ],
            action="edited",
        )
        post_json.side_effect = [
            {"message": {"content": wrong_section}},
            {"message": {"content": missing_metric}},
            {"message": {"content": applied}},
        ]

        result = _generate_with_ollama(
            body,
            model="llama3:latest",
            base_url="http://127.0.0.1:11434",
            timeout=120,
        )

        self.assertEqual(result.operations[0].path, "/projects/0/description")
        self.assertIn("60%", str(result.operations[0].value))
        self.assertEqual(post_json.call_count, 3)

    @patch("app.routers.resume_tailoring.urlopen")
    def test_http_provider_helper_posts_json(self, urlopen) -> None:
        response = Mock()
        response.read.return_value = b'{"ok": true}'
        urlopen.return_value.__enter__.return_value = response

        result = _post_json(
            "http://127.0.0.1:11434/api/chat",
            {"model": "llama3:latest"},
            timeout=30,
        )

        self.assertEqual(result, {"ok": True})
        request = urlopen.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(json.loads(request.data), {"model": "llama3:latest"})
        self.assertEqual(request.get_header("User-agent"), "Outpost/1.0")
        self.assertEqual(request.get_header("Accept"), "application/json")

    def test_accepts_fenced_local_patch_json(self) -> None:
        plan = _validate_plan(
            f"Here is the edit:\n```json\n{plan_json()}\n```",
            "ollama",
        )

        self.assertEqual(plan.operations, [])
        self.assertEqual(plan.action, "answered")

    def test_normalizes_ollama_legacy_full_draft_to_operations(self) -> None:
        body = ResumeTailoringRequest.model_validate(request_payload())
        edited = body.draft.model_copy(deep=True)
        edited.visibility.skills = False
        content = json.dumps(
            {
                "draft": edited.model_dump(by_alias=True),
                "reply": "I removed the skills section.",
                "scope": "resume",
                "action": "edited",
            }
        )

        plan = _validate_plan(content, "ollama", body.draft)
        result = _apply_tailoring_plan(body, plan)

        self.assertFalse(result.draft.visibility.skills)
        self.assertEqual(result.changed, ["Skills"])

    def test_normalizes_ollama_operation_aliases(self) -> None:
        body = ResumeTailoringRequest.model_validate(request_payload())
        content = json.dumps(
            {
                "edits": [
                    {
                        "operation": "set",
                        "path": "visibility.skills",
                        "newValue": False,
                    }
                ],
                "reply": "I removed the skills section.",
                "scope": "resume",
                "action": "edited",
            }
        )

        plan = _validate_plan(content, "ollama", body.draft)
        result = _apply_tailoring_plan(body, plan)

        self.assertFalse(result.draft.visibility.skills)


if __name__ == "__main__":
    unittest.main()
