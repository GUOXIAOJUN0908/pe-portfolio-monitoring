"""The report is complete: no unfilled placeholders, every root cause covered, figures referenced exist."""
import re

from pemon import report


def _render(result):
    template = (report.REPORTS / "report_template.md").read_text(encoding="utf-8")
    return template.format_map(report.context(result))


def test_report_has_no_unfilled_values(result):
    text = _render(result)
    assert "{" not in text and "}" not in text
    assert not re.search(r"\bnan\b|\bNaN\b|n/a", text)


def test_report_covers_every_root_cause(result):
    text = _render(result)
    for cat in result["rec"]["issues"].category:
        assert cat in text


def test_report_figures_exist(result):
    text = _render(result)
    for path in re.findall(r"\(figures/([\w.]+)\)", text):
        assert (report.FIGURES / path).exists(), path
