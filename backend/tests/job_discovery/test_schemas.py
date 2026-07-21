from __future__ import annotations

import unittest

from app.job_discovery.schemas import ScrapeRunCreate


class ScrapeRunSchemaTests(unittest.TestCase):
    def test_normalizes_and_deduplicates_manual_search_values(self) -> None:
        request = ScrapeRunCreate(
            keywords=[" Backend Engineer ", "backend   engineer", "Python"],
            location=" Lahore,   Pakistan ",
        )

        self.assertEqual(request.keywords, ["Backend Engineer", "Python"])
        self.assertEqual(request.location, "Lahore, Pakistan")


if __name__ == "__main__":
    unittest.main()
