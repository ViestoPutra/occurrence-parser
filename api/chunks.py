"""POST /api/chunks -> treatment-aware chunks for browser-side Gemini calls."""

from occurrence_parser.webapi import ApiHandler


class handler(ApiHandler):
    endpoint = "chunks"
