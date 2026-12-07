import hashlib
import json
import re

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DEFAULT_DB_ALIAS, connections
from django.db.utils import ConnectionDoesNotExist

from optimizer.analyzer import (
    QueryCollectionError,
    extract_query_patterns,
    get_frequent_queries,
)
from optimizer.model_mapping import build_model_map
from optimizer.recommender import recommend_indexes
from optimizer.rendering import create_index_sql

JSON_REPORT_VERSION = 1
IGNORE_SETTING = "INDEX_OPTIMIZER_IGNORE_FINGERPRINTS"
FINGERPRINT_PATTERN = re.compile(r"v1:[0-9a-f]{64}")


def recommendation_fingerprint(database, recommendation):
    identity = [
        database,
        recommendation.schema,
        recommendation.table,
        recommendation.columns,
    ]
    serialized = json.dumps(identity, ensure_ascii=True, separators=(",", ":"))
    return f"v1:{hashlib.sha256(serialized.encode('utf-8')).hexdigest()}"


def configured_ignored_fingerprints():
    fingerprints = getattr(settings, IGNORE_SETTING, ()) if settings.configured else ()
    if not isinstance(fingerprints, (list, tuple)) or any(
        not isinstance(value, str) or not FINGERPRINT_PATTERN.fullmatch(value)
        for value in fingerprints
    ):
        raise CommandError(
            f"{IGNORE_SETTING} must be a list or tuple of fingerprints copied "
            "from optimize_indexes output (v1: followed by 64 lowercase hex digits)."
        )
    return frozenset(fingerprints)


class Command(BaseCommand):
    help = "Preview index recommendations from pg_stat_statements."

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit",
            type=int,
            default=50,
            help="Number of statements to inspect (default: 50).",
        )
        parser.add_argument(
            "--database",
            default=DEFAULT_DB_ALIAS,
            help="Database alias from settings.DATABASES (default: default).",
        )
        parser.add_argument(
            "--min-calls",
            type=int,
            default=5,
            help="Ignore query patterns executed fewer than this many times.",
        )
        parser.add_argument(
            "--format",
            choices=("text", "json"),
            default="text",
            help="Output human-readable text or machine-readable JSON.",
        )
        parser.add_argument(
            "--fail-on-recommendations",
            action="store_true",
            help="Exit unsuccessfully after reporting one or more recommendations.",
        )

    def handle(self, *args, **kwargs):
        limit = kwargs.get("limit", 50)
        min_calls = kwargs.get("min_calls", 5)
        output_format = kwargs.get("format", "text")
        fail_on_recommendations = kwargs.get("fail_on_recommendations", False)
        database = kwargs.get("database", DEFAULT_DB_ALIAS)
        if limit <= 0:
            raise CommandError("--limit must be a positive integer.")
        if min_calls <= 0:
            raise CommandError("--min-calls must be a positive integer.")

        ignored_fingerprints = configured_ignored_fingerprints()
        try:
            database_connection = connections[database]
        except ConnectionDoesNotExist as exc:
            raise CommandError(f"Unknown database alias: {database}") from exc
        if database_connection.vendor != "postgresql":
            raise CommandError(
                f"Database alias '{database}' uses {database_connection.vendor}, but "
                "PostgreSQL Index Advisor for Django supports PostgreSQL only."
            )

        try:
            query_stats = get_frequent_queries(limit=limit, using=database)
        except QueryCollectionError as exc:
            raise CommandError(str(exc)) from exc
        patterns = extract_query_patterns(query_stats)
        model_map = build_model_map()
        recommendations = recommend_indexes(
            patterns,
            min_calls=min_calls,
            using=database,
            model_map=model_map,
        )

        visible = []
        for recommendation in recommendations:
            fingerprint = recommendation_fingerprint(database, recommendation)
            if fingerprint not in ignored_fingerprints:
                visible.append((recommendation, fingerprint))
        ignored_count = len(recommendations) - len(visible)
        recommendations = [recommendation for recommendation, _ in visible]

        if output_format == "json":
            recommendation_payload = []
            for recommendation, fingerprint in visible:
                item = recommendation.as_dict()
                item["fingerprint"] = fingerprint
                item["create_sql"] = create_index_sql(
                    recommendation, database_connection.ops.quote_name
                )
                recommendation_payload.append(item)
            payload = {
                "report_version": JSON_REPORT_VERSION,
                "ignored_count": ignored_count,
                "recommendations": recommendation_payload,
            }
            self.stdout.write(json.dumps(payload, indent=2))
            self._fail_if_requested(recommendations, fail_on_recommendations)
            return

        self.stdout.write(f"Ignored {ignored_count} recommendation(s).")
        if not recommendations:
            message = (
                "No unignored recommendations."
                if ignored_count
                else "No missing indexes detected."
            )
            self.stdout.write(self.style.SUCCESS(message))
            return

        self.stdout.write(
            self.style.WARNING(
                f"{len(recommendations)} recommendation(s). Review before applying."
            )
        )
        for recommendation, fingerprint in visible:
            columns = ", ".join(recommendation.columns)
            self.stdout.write(
                f"\n{recommendation.schema}.{recommendation.table} ({columns})"
            )
            self.stdout.write(f"  Suggested name: {recommendation.index_name}")
            self.stdout.write(f"  Fingerprint: {fingerprint}")
            self.stdout.write(f"  Evidence: {recommendation.reason}")
            self._write_score(recommendation)
            self._write_django_mapping(recommendation)
            self.stdout.write(
                "  SQL preview: "
                + create_index_sql(recommendation, database_connection.ops.quote_name)
            )
        self._fail_if_requested(recommendations, fail_on_recommendations)

    def _write_score(self, recommendation):
        score = recommendation.score
        if score is None:
            return
        self.stdout.write(
            f"  Score: {score.total}/100 "
            f"(workload {score.workload}, table {score.table_impact}, "
            f"reads {score.read_pressure}, write penalty {score.write_penalty})"
        )
        statistics = recommendation.table_statistics
        if statistics is None:
            self.stdout.write("  Table statistics: unavailable")
            return
        self.stdout.write(
            f"  Table statistics: {statistics.estimated_rows} estimated rows, "
            f"{statistics.table_bytes} bytes, "
            f"{statistics.sequential_scans} sequential scans, "
            f"{statistics.writes} writes"
        )

    def _write_django_mapping(self, recommendation):
        if recommendation.model_mapping == "matched":
            fields = ", ".join(recommendation.django_fields)
            self.stdout.write(f"  Django model: {recommendation.django_model}")
            self.stdout.write(f"  Django fields: {fields}")
            self.stdout.write(f"  Django suggestion: {recommendation.django_index}")
            return
        messages = {
            "unmapped_table": "no managed Django model found",
            "ambiguous_table": "multiple Django models use this table",
            "unmapped_column": "model found, but one or more columns are unmapped",
        }
        if recommendation.model_mapping in messages:
            self.stdout.write(
                f"  Django mapping: {messages[recommendation.model_mapping]}"
            )

    @staticmethod
    def _fail_if_requested(recommendations, fail_on_recommendations):
        if fail_on_recommendations and recommendations:
            raise CommandError(
                f"Index advisor found {len(recommendations)} recommendation(s)."
            )
