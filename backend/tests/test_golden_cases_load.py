"""TDD: golden eval case file integrity."""

from app.eval.golden import GOLDEN_CASES_PATH, load_golden_cases


class TestGoldenCasesLoad:
    def test_loads_at_least_twenty_cases(self):
        cases = load_golden_cases()
        assert len(cases) >= 20

    def test_each_case_has_query_and_expectations(self):
        for case in load_golden_cases():
            assert "query" in case and case["query"].strip()
            assert "expected_source_substrings" in case
            assert isinstance(case["expected_source_substrings"], list)

    def test_default_path_exists(self):
        assert GOLDEN_CASES_PATH.is_file()
