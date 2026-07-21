"""Exercise the multi-category resume workflow against a running local API.

The script creates an isolated account and job, uploads the supplied PDF twice
with two reviewed drafts, verifies automatic selection and both completion
choices, compiles a PDF, and removes all test records before exiting.
"""

from __future__ import annotations

import argparse
import copy
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg

from app.config import get_settings


def checked(response: httpx.Response) -> httpx.Response:
    if response.is_success:
        return response
    try:
        payload = response.json()
    except ValueError:
        payload = response.text[:500]
    raise RuntimeError(f"HTTP {response.status_code}: {payload}")


def profile(role: str, summary: str, skills: list[str], company: str) -> dict:
    return {
        "summary": summary,
        "contactInfo": {
            "fullName": "Alex Smoke",
            "email": "alex.smoke@example.com",
            "phone": "+1 555 0100",
            "linkedinUrl": "https://linkedin.com/in/alex-smoke",
        },
        "education": [
            {
                "institution": "NUST",
                "degree": "BS",
                "fieldOfStudy": "Computer Science",
                "startDate": "2020",
                "endDate": "2024",
            }
        ],
        "workExperience": [
            {
                "company": company,
                "title": role,
                "startDate": "2024",
                "endDate": "Present",
                "highlights": [summary],
            }
        ],
        "projects": [],
        "skills": skills,
        "targetPreferences": {
            "targetRoles": [role],
            "preferredLocation": "Remote",
            "minMatchThreshold": 85,
        },
    }


def upload_and_finalize(
    client: httpx.Client, pdf_path: Path, reviewed_draft: dict
) -> dict:
    with pdf_path.open("rb") as pdf_file:
        response = checked(
            client.post(
                "/api/v1/onboarding/resumes",
                files={"file": (pdf_path.name, pdf_file, "application/pdf")},
            )
        )
    upload_id = response.json()["data"]["id"]
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        status = checked(
            client.get(f"/api/v1/onboarding/resumes/{upload_id}/status")
        ).json()["data"]
        if status["status"] == "completed":
            break
        if status["status"] == "failed":
            raise RuntimeError(status.get("errorMessage") or "PDF parsing failed")
        time.sleep(0.25)
    else:
        raise RuntimeError("PDF parsing timed out")
    checked(
        client.put(
            f"/api/v1/onboarding/resumes/{upload_id}/draft",
            json=reviewed_draft,
        )
    )
    result = checked(
        client.post(f"/api/v1/onboarding/resumes/{upload_id}/finalize")
    ).json()["data"]
    if not result.get("resume"):
        raise AssertionError("Finalize did not return the persisted category resume")
    return result["resume"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf", type=Path)
    parser.add_argument("output_pdf", type=Path)
    parser.add_argument("--base-url", default="http://127.0.0.1:4000")
    parser.add_argument("--skip-chat", action="store_true")
    arguments = parser.parse_args()
    if not arguments.pdf.is_file():
        raise SystemExit(f"Missing input PDF: {arguments.pdf}")

    marker = uuid4().hex
    email = f"resume-smoke-{marker}@example.com"
    user_id = None
    job_id = None
    try:
        with httpx.Client(base_url=arguments.base_url, timeout=180) as client:
            auth = checked(
                client.post(
                    "/api/auth/signup",
                    json={
                        "email": email,
                        "password": f"Smoke-{marker}!",
                        "full_name": "Alex Smoke",
                    },
                )
            ).json()
            user_id = auth["user"]["id"]

            software_profile = profile(
                "Associate Software Engineer",
                "Built reliable Python APIs with FastAPI and PostgreSQL.",
                ["Python", "FastAPI", "PostgreSQL", "Docker"],
                "Example Labs",
            )
            graphic_profile = profile(
                "Graphic Designer",
                "Created brand systems and production-ready campaign assets.",
                ["Graphic Design", "Illustrator", "Photoshop", "Typography"],
                "Example Studio",
            )
            first_software = upload_and_finalize(
                client, arguments.pdf, software_profile
            )
            graphic_uploaded = upload_and_finalize(
                client, arguments.pdf, graphic_profile
            )
            senior_software_profile = copy.deepcopy(software_profile)
            senior_software_profile["workExperience"][0]["title"] = (
                "Senior Software Engineer"
            )
            senior_software_profile["targetPreferences"]["targetRoles"] = [
                "Senior Software Engineer"
            ]
            senior_software_profile["summary"] = (
                "Led reliable Python API delivery with FastAPI and PostgreSQL."
            )
            replacement_software = upload_and_finalize(
                client, arguments.pdf, senior_software_profile
            )
            assert replacement_software["id"] == first_software["id"]
            assert replacement_software["revision"] == first_software["revision"] + 1
            assert graphic_uploaded["id"] != first_software["id"]

            resumes = checked(
                client.get(f"/api/v1/users/{user_id}/resumes")
            ).json()["data"]
            by_category = {resume["categoryKey"]: resume for resume in resumes}
            assert "software_engineering" in by_category, by_category.keys()
            assert "graphic_design" in by_category, by_category.keys()
            assert len(resumes) == 2, "Expected exactly one master per category"

            job = checked(
                client.post(
                    "/api/v1/jobs/",
                    json={
                        "source": "resume-library-smoke",
                        "externalId": marker,
                        "companyName": "API Test Labs",
                        "title": "Senior Software Engineer",
                        "description": (
                            "Build reliable Python and FastAPI backend services with "
                            "PostgreSQL, Docker, and REST APIs."
                        ),
                        "workplace": "remote",
                        "rawPayload": {},
                    },
                )
            ).json()["data"]
            job_id = job["id"]

            workflow_path = (
                "select-for-job" if arguments.skip_chat else "prepare-for-job"
            )
            selection = checked(
                client.post(
                    f"/api/v1/users/{user_id}/resumes/{workflow_path}",
                    json={"jobId": job_id},
                )
            ).json()["data"]
            selected = selection["selectedResume"]
            assert selected["categoryKey"] == "software_engineering", selection
            assert selection["matches"][0]["selected"] is True
            assert selection["matches"][0]["categoryKey"] == "software_engineering"

            if arguments.skip_chat:
                def start_session(_: int) -> dict:
                    return checked(client.post(
                        f"/api/v1/users/{user_id}/resume-tailoring-sessions",
                        json={"resumeId": selected["id"], "jobId": job_id},
                    )).json()["data"]

                with ThreadPoolExecutor(max_workers=2) as executor:
                    concurrent_sessions = list(executor.map(start_session, range(2)))
                assert concurrent_sessions[0]["id"] == concurrent_sessions[1]["id"]
                session = concurrent_sessions[0]
                assert session["draft"] == selected["draft"]
                assert session["latexSource"] == selected["latexSource"]
            else:
                automatic = selection["automaticTailoring"]
                assert "provider" not in automatic
                assert set(automatic) == {
                    "draft", "reply", "changed", "scope", "action", "latexSource"
                }
                assert automatic["scope"] == "resume"
                assert automatic["action"] in {"edited", "clarification"}
                session = selection["session"]
                assert session["draft"] == automatic["draft"]
                assert session["latexSource"] == automatic["latexSource"]
                assert session["resumeId"] == selected["id"]
                assert session["jobId"] == job_id
            stale_session = checked(
                client.post(
                    f"/api/v1/users/{user_id}/resume-tailoring-sessions",
                    json={"resumeId": selected["id"], "jobId": None},
                )
            ).json()["data"]

            working_draft = copy.deepcopy(session["draft"])
            working_draft["summary"] = "Smoke-tested tailored software summary."
            saved_session = checked(
                client.put(
                    f"/api/v1/users/{user_id}/resume-tailoring-sessions/{session['id']}",
                    json={"draft": working_draft},
                )
            ).json()["data"]
            assert "Smoke-tested" in saved_session["latexSource"]
            edited_latex = saved_session["latexSource"].replace(
                r"\end{document}",
                "% edited-in-outpost-latex-editor\n" + r"\end{document}",
            )
            saved_session = checked(
                client.put(
                    f"/api/v1/users/{user_id}/resume-tailoring-sessions/{session['id']}",
                    json={"draft": working_draft, "latexSource": edited_latex},
                )
            ).json()["data"]
            assert saved_session["latexSource"] == edited_latex

            before_complete = checked(
                client.get(f"/api/v1/users/{user_id}/resumes")
            ).json()["data"]
            before_master = next(item for item in before_complete if item["id"] == selected["id"])
            assert before_master["draft"] == selected["draft"]
            completed = checked(
                client.post(
                    f"/api/v1/users/{user_id}/resume-tailoring-sessions/{session['id']}/complete",
                    json={"updateCategoryResume": True},
                )
            ).json()["data"]
            updated_master = completed["resume"]
            assert updated_master["revision"] == selected["revision"] + 1
            assert updated_master["draft"]["summary"] == working_draft["summary"]
            assert updated_master["latexSource"] == edited_latex

            stale_draft = copy.deepcopy(stale_session["draft"])
            stale_draft["summary"] = "This stale session must not overwrite the master."
            checked(
                client.put(
                    f"/api/v1/users/{user_id}/resume-tailoring-sessions/{stale_session['id']}",
                    json={"draft": stale_draft},
                )
            )
            conflict = client.post(
                f"/api/v1/users/{user_id}/resume-tailoring-sessions/{stale_session['id']}/complete",
                json={"updateCategoryResume": True},
            )
            assert conflict.status_code == 409, conflict.text
            assert conflict.json()["error"]["code"] == "resume_revision_conflict"
            checked(
                client.delete(
                    f"/api/v1/users/{user_id}/resume-tailoring-sessions/{stale_session['id']}"
                )
            )

            graphic = by_category["graphic_design"]
            graphic_session = checked(
                client.post(
                    f"/api/v1/users/{user_id}/resume-tailoring-sessions",
                    json={"resumeId": graphic["id"], "jobId": None},
                )
            ).json()["data"]
            graphic_working = copy.deepcopy(graphic_session["draft"])
            graphic_working["summary"] = "Application-only graphic design copy."
            checked(
                client.put(
                    f"/api/v1/users/{user_id}/resume-tailoring-sessions/{graphic_session['id']}",
                    json={"draft": graphic_working},
                )
            )
            no_overwrite = checked(
                client.post(
                    f"/api/v1/users/{user_id}/resume-tailoring-sessions/{graphic_session['id']}/complete",
                    json={"updateCategoryResume": False},
                )
            ).json()["data"]
            assert no_overwrite["resume"] is None
            graphic_after = checked(
                client.get(f"/api/v1/users/{user_id}/resumes")
            ).json()["data"]
            graphic_master = next(item for item in graphic_after if item["id"] == graphic["id"])
            assert graphic_master["draft"] == graphic["draft"]
            assert graphic_master["revision"] == graphic["revision"]

            pdf_response = checked(
                client.post(
                    "/api/v1/resume-tailoring/pdf",
                    json={
                        "fullName": updated_master["fullName"],
                        "draft": working_draft,
                        "latexSource": edited_latex,
                    },
                )
            )
            assert pdf_response.headers["content-type"].startswith("application/pdf")
            assert pdf_response.content.startswith(b"%PDF-")
            arguments.output_pdf.parent.mkdir(parents=True, exist_ok=True)
            arguments.output_pdf.write_bytes(pdf_response.content)

            removal_session = checked(
                client.post(
                    f"/api/v1/users/{user_id}/resume-tailoring-sessions",
                    json={"resumeId": graphic["id"], "jobId": job_id},
                )
            ).json()["data"]
            checked(
                client.delete(
                    f"/api/v1/users/{user_id}/resumes/{graphic['id']}"
                )
            )
            after_graphic_removal = checked(
                client.get(f"/api/v1/users/{user_id}/resumes")
            ).json()["data"]
            assert all(item["id"] != graphic["id"] for item in after_graphic_removal)
            closed_session = client.put(
                f"/api/v1/users/{user_id}/resume-tailoring-sessions/{removal_session['id']}",
                json={"draft": removal_session["draft"]},
            )
            assert closed_session.status_code == 409, closed_session.text

            checked(
                client.delete(
                    f"/api/v1/users/{user_id}/resumes/{selected['id']}"
                )
            )
            after_last_removal = checked(
                client.get(f"/api/v1/users/{user_id}/resumes")
            ).json()["data"]
            assert after_last_removal == [], "Removed resumes must not be recreated by legacy backfill"
            print(
                "PASS: upload, category replacement, normalization, selection, "
                "automatic job tailoring, provider privacy, session persistence, "
                "editable LaTeX persistence, revision conflicts, both completion "
                "modes, exact-source PDF compilation, and safe resume removal"
            )
    finally:
        if user_id or job_id:
            with psycopg.connect(get_settings().database_url, autocommit=True) as connection:
                if user_id:
                    connection.execute("DELETE FROM users WHERE id = %s", (user_id,))
                if job_id:
                    connection.execute("DELETE FROM jobs WHERE id = %s", (job_id,))


if __name__ == "__main__":
    main()
