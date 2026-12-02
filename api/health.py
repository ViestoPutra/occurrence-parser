"""GET /api/health -> runtime metadata, adapters and baselines."""

from occurrence_parser.webapi import ApiHandler


class handler(ApiHandler):
    endpoint = "health"
