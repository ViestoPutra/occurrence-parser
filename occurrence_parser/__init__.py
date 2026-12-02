"""Pure-Python occurrence parser toolkit.

The package wraps the format-specific parsers in ``pythonOnly/`` behind a
small adapter interface, then adds JSON-free pipeline plumbing:

    PDF / Markdown -> prepare_markdown() -> run_pipeline() -> records

No LLM is used anywhere in this package.
"""

__version__ = "0.1.0"
