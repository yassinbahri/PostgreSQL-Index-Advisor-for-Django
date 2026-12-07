<p align="center">
  <img src="https://raw.githubusercontent.com/yassinbahri/PostgreSQL-Index-Advisor-for-Django/main/docs/assets/hero.png" alt="Database query paths are analyzed and transformed into an efficient index tree" width="100%">
</p>

<h1 align="center">PostgreSQL Index Advisor for Django</h1>

<p align="center">
  <strong>A workload-driven PostgreSQL Index Advisor for Django.</strong>
</p>

<p align="center">
  <a href="https://pypi.org/project/django-index-optimizer/"><img alt="PyPI version" src="https://img.shields.io/pypi/v/django-index-optimizer.svg"></a>
  <a href="https://pypistats.org/packages/django-index-optimizer"><img alt="Monthly downloads" src="https://img.shields.io/pypi/dm/django-index-optimizer?color=44B78B"></a>
  <a href="https://www.python.org/downloads/"><img alt="Python 3.10+" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white"></a>
  <a href="https://www.djangoproject.com/"><img alt="Django 5.2–6.1" src="https://img.shields.io/badge/Django-5.2%E2%80%936.1-0C4B33?logo=django&logoColor=white"></a>
  <a href="LICENSE"><img alt="BSD 2-Clause license" src="https://img.shields.io/badge/License-BSD%202--Clause-35c978"></a>
  <a href="ROADMAP.md"><img alt="Status alpha" src="https://img.shields.io/badge/Status-alpha-f0b45d"></a>
</p>

**PostgreSQL Index Advisor for Django** learns from PostgreSQL's
`pg_stat_statements` data. It identifies repeated query patterns, compares them
with existing indexes, and produces recommendations that a developer can
understand before changing the database.

The project is distributed on PyPI as `django-index-optimizer` and installed as
the Django app `optimizer`. Those technical names remain stable for existing
users.

Version `0.2.1` is preview-only: it produces evidence and safely quoted SQL for
review but never changes the database.

## How it works

```text
pg_stat_statements
        │
        ▼
 recurring query patterns
        │
        ▼
 existing-index comparison
        │
        ▼
 explained recommendations
        │
        ▼
 review first ──► migration or database change process
```

The `0.2.0` workflow:

1. collects slow or frequently executed PostgreSQL statements;
2. parses PostgreSQL filter predicates into schema, table, and column evidence;
3. ignores recommendations already covered by an index prefix;
4. maps database tables and columns back to managed Django models and fields;
5. explains the evidence behind each candidate;
6. generates both a Django `models.Index` suggestion and safely quoted SQL;
7. never changes the database.

Correctness and database safety take priority over generating a large number
of suggestions.

## Installation

```console
python -m pip install django-index-optimizer
```

Add the app:

```python
INSTALLED_APPS = [
    # ...
    "optimizer",
]
```

Enable `pg_stat_statements` in PostgreSQL:

```conf
shared_preload_libraries = 'pg_stat_statements'
```

```sql
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
```

Preview recommendations:

```console
python manage.py optimize_indexes
```

```console
python manage.py optimize_indexes --limit 100 --min-calls 10
```

For setup and troubleshooting, see the [`pg_stat_statements` guide](docs/pg-stat-statements.md).

Each recommendation includes the affected table and columns, workload calls,
total execution time, the reason it was selected, and safely quoted
`CREATE INDEX CONCURRENTLY` SQL. The SQL is printed for review and is never
executed.

Recommendations are ranked with an explainable score:

```text
Score: 60/100 (workload 30, table 15, reads 15, write penalty 0)
Table statistics: 100000 estimated rows, 104857600 bytes, 1000 sequential scans, 20 writes
```

The score uses read-only PostgreSQL catalog statistics. Every component is
included in text and JSON reports; it is not a machine-learning confidence
number. If statistics are unavailable, the advisor keeps the candidate and
applies no size or write penalty rather than inventing evidence.

When a table belongs to one managed Django model, the report also includes a
reviewable model suggestion:

```text
Django model: library.Book
Django fields: author
Django suggestion: models.Index(fields=["author"])
```

Database columns such as `author_id` and custom `db_column` values are mapped
back to their Django field names. Schema-qualified `db_table` values are
supported. Unmanaged, missing, or ambiguous model mappings are reported
explicitly and never guessed.

For CI, scripts, or a review artifact:

```console
python manage.py optimize_indexes --limit 100 --min-calls 10 --format json \
  > index-recommendations.json
```

To make recommendations fail an opt-in CI policy check while preserving the
complete report:

```console
python manage.py optimize_indexes --format json --fail-on-recommendations \
  > index-recommendations.json
```

The command exits successfully when the report is empty and unsuccessfully
when it contains one or more candidates. Recommendations remain review
artifacts: this option does not mean every suggestion should become a
migration or be applied automatically.

Normalized SQL text from `pg_stat_statements` is parsed in memory but is not
included in reports. Query IDs are included so a recommendation can be traced
back without copying potentially sensitive literals into an artifact.

See [Understanding recommendations](docs/recommendations.md) for the evidence
model, existing-index rules, JSON fields, and the checks to perform before
using a SQL preview.

### Ignore a reviewed recommendation

Copy its fingerprint from the text or JSON output into Django settings:

```python
INDEX_OPTIMIZER_IGNORE_FINGERPRINTS = [
    # "v1:<64 lowercase hexadecimal digits copied from the report>",
]
```

A `v1` fingerprint hashes a compact JSON array of the database alias, schema,
table, and ordered column names (in that order) using SHA-256. A change in
workload measurements does not change it. Matching candidates are counted as
ignored and omitted from the recommendations in both formats. JSON includes
`ignored_count`; `--fail-on-recommendations` applies only to remaining items.

### Current conservative limits

- Only filter predicates that can be mapped unambiguously to one table are
  considered.
- Recommendations are currently single-column B-tree candidates.
- Django suggestions are review artifacts and are never inserted into model or
  migration files automatically.
- PostgreSQL system catalogs and the advisor's own queries are ignored.
- Candidates for tables below both 1,000 estimated rows and 1 MiB are
  suppressed because PostgreSQL will commonly prefer a sequential scan.
- Strongly write-heavy candidates are suppressed when at least 1,000 writes
  exceed observed candidate read pressure by four times.
- Planner validation, joins, ordering, partial indexes, and multi-column
  candidates are planned rather than guessed prematurely.

Supported combinations follow Django: Django 5.2 supports PostgreSQL 14+, and
Django 6.1 supports PostgreSQL 15+. Python 3.10–3.14 is supported where the
selected Django release supports it. PostgreSQL 14–17 are covered by the
project's integration-test matrix.

## Download statistics

<p>
  <a href="https://pypistats.org/packages/django-index-optimizer"><img alt="django-index-optimizer monthly downloads" src="https://img.shields.io/pypi/dm/django-index-optimizer?style=for-the-badge&color=44B78B"></a>
</p>

PyPI download counts include automated environments such as CI and are not a
count of unique users. [View the current breakdown on PyPI Stats](https://pypistats.org/packages/django-index-optimizer).

## Contributing

New contributors are welcome, including developers who are still learning
Django or PostgreSQL internals.

1. Choose an unassigned [`good first issue`](https://github.com/yassinbahri/PostgreSQL-Index-Advisor-for-Django/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22).
2. Comment with the approach you want to take and wait for confirmation.
3. Follow the environment, test, and pull-request steps in
   [CONTRIBUTING.md](CONTRIBUTING.md).

Most beginner issues use unit tests and do not require a local PostgreSQL
server unless the issue explicitly says otherwise.

## Security

Report database-safety or SQL-injection concerns privately through
[GitHub security advisories](https://github.com/yassinbahri/PostgreSQL-Index-Advisor-for-Django/security/advisories/new).
Never include credentials or sensitive production queries in a public issue.

## License

BSD 2-Clause. See [LICENSE](LICENSE).
