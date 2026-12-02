from agent.mock_llm import MockLLM
from evaluation.run import CRITERIA, run, to_markdown


def test_evaluation_passes_in_mock_mode():
    report = run(MockLLM())
    failed = [c for c in report.checks if not c.passed]
    assert not failed, failed
    assert {c.criterion for c in report.checks} == {key for key, _ in CRITERIA}
    assert "| **Total** |" in to_markdown(report)
