from __future__ import annotations

import unittest

from app.main import app


class RouteRegistrationTests(unittest.TestCase):
    def test_skill_gap_analytics_route_is_registered(self) -> None:
        paths = app.openapi()["paths"]
        self.assertIn("get", paths.get("/api/v1/skill-gaps/analytics", {}))

    def test_resume_to_application_workflow_routes_are_registered(self) -> None:
        """Keep the frontend's tailoring handoff aligned with the API contract."""

        paths = app.openapi()["paths"]
        required_operations = {
            ("/api/v1/users/{user_id}/resumes", "get"),
            ("/api/v1/users/{user_id}/resumes/select-for-job", "post"),
            ("/api/v1/users/{user_id}/resumes/score-for-job", "post"),
            ("/api/v1/users/{user_id}/resumes/prepare-for-job", "post"),
            ("/api/v1/users/{user_id}/resume-tailoring-sessions", "post"),
            ("/api/v1/users/{user_id}/resume-tailoring-sessions/{session_id}", "put"),
            (
                "/api/v1/users/{user_id}/resume-tailoring-sessions/{session_id}/complete",
                "post",
            ),
            ("/api/v1/resume-tailoring/chat", "post"),
            ("/api/v1/resume-tailoring/pdf", "post"),
            ("/api/v1/applications/", "get"),
            ("/api/v1/applications/", "post"),
            ("/api/v1/applications/{application_id}/status", "patch"),
            ("/api/v1/applications/{application_id}/email-draft", "put"),
            ("/api/v1/applications/{application_id}/tailored-resume", "put"),
        }

        missing = [
            f"{method.upper()} {path}"
            for path, method in required_operations
            if method not in paths.get(path, {})
        ]
        self.assertFalse(
            missing,
            f"Missing resume/application routes: {', '.join(missing)}",
        )


if __name__ == "__main__":
    unittest.main()
