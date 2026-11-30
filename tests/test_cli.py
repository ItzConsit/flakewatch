import json
import sys
from pathlib import Path

import pytest

from flakewatch.cli import expand_paths, main

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for var in (
        "GITHUB_SHA",
        "GITHUB_RUN_ID",
        "GITHUB_RUN_ATTEMPT",
        "GITHUB_JOB",
        "GITHUB_HEAD_REF",
        "GITHUB_REF_NAME",
        "GITHUB_SERVER_URL",
        "GITHUB_REPOSITORY",
        "CI_COMMIT_SHA",
        "CI_JOB_ID",
        "FLAKEWATCH_DB",
    ):
        monkeypatch.delenv(var, raising=False)


def write_report(path, cases):
    body = []
    for name, status in cases.items():
        if status == "passed":
            body.append(f'<testcase classname="suite" name="{name}" time="0.1"/>')
        else:
            body.append(
                f'<testcase classname="suite" name="{name}"><failure message="nope"/></testcase>'
            )
    path.write_text(f'<testsuite name="suite">{"".join(body)}</testsuite>')
    return path


def ingest(db, report, commit, run_id):
    return main(
        [
            "ingest",
            str(report),
            "--db",
            str(db),
            "--commit",
            commit,
            "--branch",
            "main",
            "--run-id",
            run_id,
        ]
    )


def test_ingest_and_report_json(tmp_path, capsys):
    db = tmp_path / "h.db"
    report = tmp_path / "r.xml"
    runs = [
        ("c1", {"stable": "passed", "flaky": "passed"}),
        ("c1", {"stable": "passed", "flaky": "failed"}),  # re-run of the same commit
        ("c2", {"stable": "passed", "flaky": "passed"}),
    ]
    for i, (commit, cases) in enumerate(runs):
        write_report(report, cases)
        assert ingest(db, report, commit, f"run-{i}") == 0
    capsys.readouterr()

    assert main(["report", "--db", str(db), "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["runs_analyzed"] == 3
    assert data["summary"]["flaky"] == 1
    assert data["summary"]["stable"] == 1
    assert [t["test_id"] for t in data["tests"]] == ["suite::flaky"]
    assert data["tests"][0]["conflicting_commits"] == ["c1"]


def test_duplicate_run_id_is_skipped(tmp_path, capsys):
    db = tmp_path / "h.db"
    report = write_report(tmp_path / "r.xml", {"a": "passed"})
    assert ingest(db, report, "c1", "same") == 0
    assert ingest(db, report, "c1", "same") == 0
    assert "already recorded" in capsys.readouterr().err
    main(["report", "--db", str(db), "--format", "json"])
    assert json.loads(capsys.readouterr().out)["runs_analyzed"] == 1


def test_fail_on_flaky(tmp_path, capsys):
    db = tmp_path / "h.db"
    report = tmp_path / "r.xml"
    write_report(report, {"t": "passed"})
    ingest(db, report, "c1", "1")
    write_report(report, {"t": "failed"})
    ingest(db, report, "c1", "2")
    assert main(["report", "--db", str(db), "--fail-on", "flaky"]) == 1
    assert main(["report", "--db", str(db), "--fail-on", "never"]) == 0


def test_markdown_report_to_file(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/app")
    db = tmp_path / "h.db"
    report = tmp_path / "r.xml"
    write_report(report, {"t|x": "passed"})
    ingest(db, report, "abcdef123456", "1")
    write_report(report, {"t|x": "failed"})
    ingest(db, report, "abcdef123456", "2")

    out = tmp_path / "out" / "report.md"
    assert main(["report", "--db", str(db), "--format", "markdown", "-o", str(out)]) == 0
    text = out.read_text()
    assert text.startswith("<!-- flakewatch-report -->")
    assert "`suite::t\\|x`" in text
    assert "[`abcdef1`](https://github.com/acme/app/commit/abcdef123456)" in text

    main(["report", "--db", str(db), "--format", "markdown", "-o", str(out), "--append"])
    assert out.read_text().count("### Flaky test report") == 2


def test_ingest_without_reports(tmp_path, capsys):
    db = tmp_path / "h.db"
    assert main(["ingest", str(tmp_path / "missing*.xml"), "--db", str(db)]) == 2
    assert main(["ingest", str(tmp_path / "missing*.xml"), "--db", str(db), "--allow-empty"]) == 0


def test_ingest_invalid_xml(tmp_path, capsys):
    bad = tmp_path / "bad.xml"
    bad.write_text("<testsuite>")
    assert main(["ingest", str(bad), "--db", str(tmp_path / "h.db")]) == 2
    assert "invalid XML" in capsys.readouterr().err


def test_expand_paths(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "one.xml").write_text("")
    (tmp_path / "a" / "deep").mkdir()
    (tmp_path / "a" / "deep" / "two.xml").write_text("")
    (tmp_path / "a" / "notes.txt").write_text("")
    found = expand_paths([str(tmp_path / "a"), str(tmp_path / "a" / "*.xml")])
    assert sorted(p.name for p in found) == ["one.xml", "two.xml"]


def test_show(tmp_path, capsys):
    db = tmp_path / "h.db"
    report = tmp_path / "r.xml"
    for i, status in enumerate(["passed", "failed", "passed"]):
        write_report(report, {"login": status})
        ingest(db, report, f"c{i}", str(i))
    capsys.readouterr()
    assert main(["show", "login", "--db", str(db)]) == 0
    out = capsys.readouterr().out
    assert "suite::login" in out
    assert "✓✗✓" in out
    assert main(["show", "nothing", "--db", str(db)]) == 1


FLAKY_RUNNER = """
import sys
from pathlib import Path

out = Path(sys.argv[1])
counter = Path(sys.argv[2])
n = int(counter.read_text()) if counter.exists() else 0
counter.write_text(str(n + 1))
flaky = '<testcase classname="s" name="flaky"/>' if n % 2 == 0 else \\
    '<testcase classname="s" name="flaky"><failure message="race"/></testcase>'
out.write_text('<testsuite name="s"><testcase classname="s" name="ok"/>' + flaky + '</testsuite>')
sys.exit(n % 2)
"""


def test_rerun_detects_flaky_test(tmp_path, capsys):
    script = tmp_path / "runner.py"
    script.write_text(FLAKY_RUNNER)
    counter = tmp_path / "counter"
    code = main(
        [
            "rerun",
            "-n",
            "4",
            "--db",
            str(tmp_path / "h.db"),
            "--commit",
            "abc",
            "--format",
            "json",
            "--fail-on",
            "flaky",
            "--",
            sys.executable,
            str(script),
            "{junit}",
            str(counter),
        ]
    )
    data = json.loads(capsys.readouterr().out)
    assert code == 1
    assert data["runs_analyzed"] == 4
    assert [t["test_id"] for t in data["tests"]] == ["s::flaky"]
    assert data["tests"][0]["verdict"] == "flaky"

    # Reruns are kept out of the regular report unless asked for.
    main(["report", "--db", str(tmp_path / "h.db"), "--format", "json"])
    assert json.loads(capsys.readouterr().out)["runs_analyzed"] == 0


def test_rerun_requires_placeholder(tmp_path, capsys):
    assert main(["rerun", "--db", ":memory:", "--", "pytest"]) == 2
    assert "{junit}" in capsys.readouterr().err


def test_prune(tmp_path, capsys):
    db = tmp_path / "h.db"
    ingest(db, write_report(tmp_path / "r.xml", {"a": "passed"}), "c1", "1")
    assert main(["prune", "--db", str(db), "--older-than", "30"]) == 0
    assert "Removed 0 run(s)" in capsys.readouterr().out
