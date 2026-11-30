# Writing JUnit XML with common test runners

flakewatch reads the JUnit XML format, which almost every test runner can
write. A few examples:

| Runner | How to get JUnit XML |
|---|---|
| pytest | `pytest --junitxml=reports/junit.xml` |
| Jest | add [`jest-junit`](https://github.com/jest-community/jest-junit) and run `jest --reporters=default --reporters=jest-junit` |
| Vitest | `vitest run --reporter=junit --outputFile=reports/junit.xml` |
| Go | `gotestsum --junitfile reports/junit.xml` |
| Maven | Surefire writes `target/surefire-reports/*.xml` by default |
| Gradle | Gradle writes `build/test-results/test/*.xml` by default |
| .NET | `dotnet test --logger "junit;LogFilePath=reports/junit.xml"` with `JunitXml.TestLogger` |
| PHPUnit | `phpunit --log-junit reports/junit.xml` |
| RSpec | add `rspec_junit_formatter` and run `rspec --format RspecJunitFormatter --out reports/junit.xml` |
| Cargo | `cargo nextest run --profile ci` with JUnit output enabled in `.config/nextest.toml` |

Directories and glob patterns work too:

```bash
flakewatch ingest target/surefire-reports/
flakewatch ingest "build/test-results/**/*.xml"
```

## Retries

If your runner retries failed tests, flakewatch can use that. Maven Surefire
(`-Dsurefire.rerunFailingTestsCount=2`) and Gradle's test-retry plugin record
tests that only passed on a retry as `<flakyFailure>`. flakewatch marks these as
flaky right away, without waiting for more runs.
