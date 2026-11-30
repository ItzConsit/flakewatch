from pathlib import Path

import pytest

from flakewatch.junit import (
    ERROR,
    FAILED,
    PASSED,
    RETRIED,
    SKIPPED,
    JUnitParseError,
    parse_file,
    parse_string,
)

FIXTURES = Path(__file__).parent / "fixtures"


def by_id(results):
    return {r.test_id: r for r in results}


def test_pytest_report():
    results = by_id(parse_file(FIXTURES / "pytest.xml"))
    assert len(results) == 5
    assert results["tests.test_api::test_login"].status == PASSED
    assert results["tests.test_api::test_login"].duration == pytest.approx(0.12)

    logout = results["tests.test_api::test_logout"]
    assert logout.status == FAILED
    assert logout.message == "AssertionError: expected 200, got 503"

    assert results["tests.test_db::test_migration"].status == ERROR
    assert results["tests.test_db::test_seed[sqlite]"].status == SKIPPED
    assert results["tests.test_db::test_seed[postgres]"].status == PASSED


def test_surefire_flaky_failure_is_retried():
    results = by_id(parse_file(FIXTURES / "surefire.xml"))
    cancel = results["com.example.OrderServiceTest::cancelsOrder"]
    assert cancel.status == RETRIED
    assert "CANCELLED" in cancel.message
    assert results["com.example.OrderServiceTest::createsOrder"].status == PASSED


def test_nested_suites_and_missing_classname():
    xml = """
    <testsuites>
      <testsuite name="outer">
        <testsuite name="inner">
          <testcase name="a" />
        </testsuite>
        <testcase name="b" time="1,500.5" />
      </testsuite>
    </testsuites>
    """
    results = by_id(parse_string(xml))
    assert set(results) == {"inner::a", "outer::b"}
    assert results["outer::b"].duration == pytest.approx(1500.5)


def test_failure_message_falls_back_to_text():
    xml = (
        '<testsuite name="s"><testcase classname="c" name="t">'
        "<failure>\n  boom\n  more</failure></testcase></testsuite>"
    )
    (result,) = parse_string(xml)
    assert result.status == FAILED
    assert result.message == "boom"


def test_failure_wins_over_rerun_failures():
    xml = """
    <testsuite name="s">
      <testcase classname="c" name="t">
        <failure message="final" />
        <rerunFailure message="first" />
      </testcase>
    </testsuite>
    """
    (result,) = parse_string(xml)
    assert result.status == FAILED
    assert result.message == "final"


def test_invalid_xml():
    with pytest.raises(JUnitParseError):
        parse_string("<testsuite>")


def test_wrong_root_element():
    with pytest.raises(JUnitParseError, match="unexpected root"):
        parse_string("<html></html>")


def test_missing_file(tmp_path):
    with pytest.raises(JUnitParseError):
        parse_file(tmp_path / "nope.xml")
