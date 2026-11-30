"""Parsing of JUnit XML reports.

The JUnit XML format has no formal standard, so this parser accepts the common
dialects written by pytest, Maven Surefire, Gradle, Jest (jest-junit), Go
(gotestsum), PHPUnit and others. Only a small subset is needed: the test
identity, its outcome and its duration.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional

PASSED = "passed"
FAILED = "failed"
ERROR = "error"
SKIPPED = "skipped"
# Passed, but only after one or more retries inside the same run
# (Surefire/Gradle <flakyFailure>, <flakyError>).
RETRIED = "retried"

STATUSES = (PASSED, FAILED, ERROR, SKIPPED, RETRIED)

_MAX_MESSAGE = 500


class JUnitParseError(ValueError):
    """Raised when a file is not a readable JUnit XML report."""


@dataclass(frozen=True)
class TestResult:
    test_id: str
    status: str
    duration: float = 0.0
    message: Optional[str] = None

    # Keep pytest from trying to collect this class.
    __test__ = False


def parse_file(path: str | Path) -> list[TestResult]:
    try:
        tree = ET.parse(path)
    except ET.ParseError as exc:
        raise JUnitParseError(f"{path}: invalid XML ({exc})") from exc
    except OSError as exc:
        raise JUnitParseError(f"{path}: {exc.strerror or exc}") from exc
    try:
        return list(_iter_results(tree.getroot()))
    except JUnitParseError as exc:
        raise JUnitParseError(f"{path}: {exc}") from exc


def parse_string(text: str) -> list[TestResult]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise JUnitParseError(f"invalid XML ({exc})") from exc
    return list(_iter_results(root))


def _iter_results(root: ET.Element) -> Iterator[TestResult]:
    if root.tag not in ("testsuites", "testsuite"):
        raise JUnitParseError(f"unexpected root element <{root.tag}>")
    for suite in _iter_suites(root):
        suite_name = suite.get("name") or ""
        for case in suite.findall("testcase"):
            yield _parse_case(case, suite_name)


def _iter_suites(elem: ET.Element) -> Iterator[ET.Element]:
    if elem.tag == "testsuite":
        yield elem
    for child in elem:
        if child.tag in ("testsuite", "testsuites"):
            yield from _iter_suites(child)


def _parse_case(case: ET.Element, suite_name: str) -> TestResult:
    name = case.get("name") or ""
    owner = case.get("classname") or suite_name or case.get("file") or ""
    test_id = f"{owner}::{name}" if owner else name

    failure = case.find("failure")
    error = case.find("error")
    skipped = case.find("skipped")
    retried = case.find("flakyFailure")
    if retried is None:
        retried = case.find("flakyError")

    if failure is not None:
        status, detail = FAILED, failure
    elif error is not None:
        status, detail = ERROR, error
    elif skipped is not None:
        status, detail = SKIPPED, skipped
    elif retried is not None:
        status, detail = RETRIED, retried
    else:
        status, detail = PASSED, None

    return TestResult(
        test_id=test_id,
        status=status,
        duration=_to_float(case.get("time")),
        message=_message(detail),
    )


def _to_float(value: Optional[str]) -> float:
    if not value:
        return 0.0
    try:
        return max(float(value.replace(",", "")), 0.0)
    except ValueError:
        return 0.0


def _message(elem: Optional[ET.Element]) -> Optional[str]:
    if elem is None:
        return None
    text = elem.get("message") or ""
    if not text.strip() and elem.text:
        text = elem.text
    text = text.strip()
    if not text:
        return None
    first_line = text.splitlines()[0].strip()
    if len(first_line) > _MAX_MESSAGE:
        first_line = first_line[: _MAX_MESSAGE - 1] + "…"
    return first_line
