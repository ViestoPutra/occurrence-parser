"""POST /api/validate -> validate and flag raw Gemini rows."""

from occurrence_parser.webapi import ApiHandler


class handler(ApiHandler):
    endpoint = "validate"
