"""POST /api/parse -> deterministic pipeline (no network, no API key)."""

from occurrence_parser.webapi import ApiHandler


class handler(ApiHandler):
    endpoint = "parse"
