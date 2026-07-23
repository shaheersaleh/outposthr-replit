from __future__ import annotations

import unittest

from app.main import app


class RouteRegistrationTests(unittest.TestCase):
    def test_active_outposthr_routes_are_registered(self) -> None:
        paths = app.openapi()["paths"]
        required_operations = {
            ("/api/v1/health/live", "get"),
            ("/api/v1/health/ready", "get"),
            ("/api/v1/outposthr/integrations/bamboohr/current", "get"),
            ("/api/v1/outposthr/integrations/bamboohr", "post"),
            ("/api/v1/outposthr/workspace", "get"),
            ("/api/v1/outposthr/jobs", "get"),
            ("/api/v1/outposthr/jobs/{job_id}/candidates", "get"),
            ("/api/v1/outposthr/jobs/{job_id}/score", "post"),
            ("/api/v1/outposthr/writebacks/drafts", "post"),
        }

        missing = [
            f"{method.upper()} {path}"
            for path, method in required_operations
            if method not in paths.get(path, {})
        ]
        self.assertFalse(
            missing,
            f"Missing active OutpostHR routes: {', '.join(missing)}",
        )


if __name__ == "__main__":
    unittest.main()
