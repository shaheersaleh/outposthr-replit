"""Exercise the profile fact-bank API against a running local Outpost backend."""

from __future__ import annotations

import json
import os
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPCookieProcessor, Request, build_opener
from uuid import uuid4

import psycopg
from psycopg.errors import CheckViolation

from app.config import get_settings


API_BASE_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:4000").rstrip("/")


class ApiClient:
    def __init__(self) -> None:
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()))

    def request(
        self,
        method: str,
        path: str,
        payload: dict | None = None,
        expected_status: int = 200,
    ) -> dict | None:
        data = json.dumps(payload).encode() if payload is not None else None
        request = Request(
            f"{API_BASE_URL}{path}",
            data=data,
            method=method,
            headers={"Content-Type": "application/json"} if data else {},
        )
        try:
            with self.opener.open(request, timeout=10) as response:
                status = response.status
                raw_body = response.read()
        except HTTPError as error:
            status = error.code
            raw_body = error.read()

        if status != expected_status:
            details = raw_body.decode(errors="replace")
            raise AssertionError(
                f"{method} {path} returned {status}; expected {expected_status}: {details}"
            )
        return json.loads(raw_body) if raw_body else None


def signup(client: ApiClient, email: str) -> str:
    response = client.request(
        "POST",
        "/api/auth/signup",
        {
            "email": email,
            "password": "OutpostCrudTest!2026",
            "full_name": "CRUD Smoke Test",
        },
        expected_status=201,
    )
    assert response is not None
    return response["user"]["id"]


def assert_database_rejects_unverified(user_id: str) -> None:
    with psycopg.connect(get_settings().database_url, autocommit=True) as connection:
        try:
            connection.execute(
                """
                INSERT INTO profile_facts (
                  user_id, fact_type, label, value, is_verified
                ) VALUES (%s, 'personal', 'Location', %s::jsonb, false)
                """,
                (user_id, json.dumps("Blocked by constraint")),
            )
        except CheckViolation:
            return
    raise AssertionError("PostgreSQL accepted an unverified profile fact")


def cleanup_test_users(emails: list[str]) -> None:
    with psycopg.connect(get_settings().database_url) as connection:
        connection.execute("DELETE FROM users WHERE email = ANY(%s)", (emails,))


def main() -> None:
    run_id = uuid4().hex
    owner_email = f"crud-owner-{run_id}@outpost.test"
    other_email = f"crud-other-{run_id}@outpost.test"
    test_emails = [owner_email, other_email]

    owner = ApiClient()
    other = ApiClient()
    created: dict[str, dict] = {}

    facts = {
        "personal": {
            "label": "LinkedIn",
            "value": "https://linkedin.com/in/outpost-crud-test",
        },
        "education": {
            "label": "NUST — BS Computer Science",
            "value": {"institution": "NUST", "degree": "BS Computer Science"},
        },
        "work_experience": {
            "label": "Outpost — Engineer",
            "value": {"company": "Outpost", "title": "Engineer", "current": True},
        },
        "project": {
            "label": "Outpost API",
            "value": {"name": "Outpost API", "description": "CRUD smoke test"},
        },
        "skill": {"label": "FastAPI", "value": "FastAPI"},
        "target_preference": {
            "label": "Search preferences",
            "value": {
                "keywords": ["Backend Engineer"],
                "locations": ["Remote"],
                "minimumMatchThreshold": 80,
            },
        },
    }

    updates = {
        "personal": {"value": "https://linkedin.com/in/outpost-updated"},
        "education": {
            "value": {"institution": "NUST", "degree": "BS Software Engineering"}
        },
        "work_experience": {
            "value": {"company": "Outpost", "title": "Senior Engineer", "current": True}
        },
        "project": {
            "value": {"name": "Outpost API", "description": "Updated CRUD smoke test"}
        },
        "skill": {"label": "PostgreSQL", "value": "PostgreSQL"},
        "target_preference": {
            "value": {
                "keywords": ["Backend Engineer"],
                "locations": ["Remote"],
                "minimumMatchThreshold": 85,
            }
        },
    }

    try:
        owner_id = signup(owner, owner_email)
        other_id = signup(other, other_email)
        collection_path = f"/api/v1/users/{owner_id}/profile-facts"

        for fact_type, fact in facts.items():
            response = owner.request(
                "POST",
                collection_path,
                {"factType": fact_type, "isVerified": True, **fact},
                expected_status=201,
            )
            assert response is not None
            created[fact_type] = response["data"]
            assert created[fact_type]["factType"] == fact_type
            assert created[fact_type]["isVerified"] is True

        listed = owner.request("GET", collection_path)
        assert listed is not None and len(listed["data"]) == len(facts)

        for fact_type, fact in created.items():
            filtered = owner.request(
                "GET", f"{collection_path}?factType={quote(fact_type)}"
            )
            assert filtered is not None and len(filtered["data"]) == 1
            assert filtered["data"][0]["id"] == fact["id"]

            item_path = f"{collection_path}/{fact['id']}"
            fetched = owner.request("GET", item_path)
            assert fetched is not None and fetched["data"]["id"] == fact["id"]

            updated = owner.request("PATCH", item_path, updates[fact_type])
            assert updated is not None and updated["data"]["updatedAt"] is not None
            assert updated["data"]["isVerified"] is True

        first_fact_id = next(iter(created.values()))["id"]
        other.request(
            "GET",
            f"/api/v1/users/{owner_id}/profile-facts/{first_fact_id}",
            expected_status=403,
        )

        owner.request(
            "POST",
            collection_path,
            {
                "factType": "personal",
                "label": "Location",
                "value": "Unverified",
                "isVerified": False,
            },
            expected_status=400,
        )
        owner.request(
            "POST",
            collection_path,
            {
                "factType": "education",
                "label": "Unsupported free text",
                "value": "Unstructured claim",
                "isVerified": True,
            },
            expected_status=400,
        )
        assert_database_rejects_unverified(owner_id)

        for fact in created.values():
            owner.request(
                "DELETE",
                f"{collection_path}/{fact['id']}",
                expected_status=204,
            )

        empty = owner.request("GET", collection_path)
        assert empty is not None and empty["data"] == []

        print(
            "PASS: all six fact types completed create/list/filter/get/update/delete; "
            "ownership, structured validation, and the verified-only DB constraint passed."
        )
        print(f"Owner: {owner_id}; secondary ownership-check user: {other_id}")
    finally:
        cleanup_test_users(test_emails)


if __name__ == "__main__":
    main()
