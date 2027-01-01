"""Shared bounded column facets and exact dropdown filtering.

Callers supply only authorized, canonical projections or trusted SQL expressions.
The client never supplies SQL identifiers. None means cardinality > 10 or unknown.
"""
LIMIT = 10
EXACT_PREFIX = "=waarde:"
EMPTY_CHOICE = "=leeg:keuze"


def normalized(value):
    return str(value if value is not None else "").strip().lower()


def _normalized_query(query):
    # FastAPI route defaults are Query metadata in direct Python calls,
    # whereas HTTP filter parameters are strings. Do not stringify metadata
    # (or other non-text inputs) into a predicate that excludes all records.
    return normalized(query) if isinstance(query, str) else ""


def matches_column_filter(value, query):
    term = _normalized_query(query)
    candidate = normalized(value)
    if term in (EMPTY_CHOICE, "=leeg"):
        return not candidate
    if term == "=nietleeg":
        return bool(candidate)
    if term.startswith(EXACT_PREFIX):
        return bool(candidate) and candidate == term[len(EXACT_PREFIX):]
    return not term or term in candidate


def collect_column_values(rows, getters):
    values = {key: {} for key in getters}
    for row in rows:
        for key, getter in getters.items():
            bucket = values[key]
            if bucket is None:
                continue
            raw = getter(row)
            label = str(raw if raw is not None else "").strip()
            bucket.setdefault(normalized(raw), label or None)
            if len(bucket) > LIMIT:
                values[key] = None
    return {key: list(bucket.values()) if bucket is not None else None
            for key, bucket in values.items()}


def _sql_trimmed_text(expression):
    # PostgreSQL TRIM alone does not remove tabs/newlines. Match the shared
    # Python/JS empty-cell and exact-choice semantics for whitespace.
    return f"REGEXP_REPLACE(COALESCE(CAST({expression} AS TEXT), ''), '^[[:space:]]+|[[:space:]]+$', '', 'g')"


def sql_filter_condition(expression, key, query, *, escape_like=False):
    """Build a bound predicate against a caller-owned scalar SQL expression."""
    term = _normalized_query(query)
    if not term:
        return None, {}
    candidate = f"LOWER({_sql_trimmed_text(expression)})"
    if term in (EMPTY_CHOICE, "=leeg"):
        return f"NULLIF({candidate}, '') IS NULL", {}
    if term == "=nietleeg":
        return f"NULLIF({candidate}, '') IS NOT NULL", {}
    bind = f"filter_{key}" if escape_like else key
    if term.startswith(EXACT_PREFIX):
        return f"{candidate} = :{bind}", {bind: term[len(EXACT_PREFIX):]}
    original = f"LOWER(CAST({expression} AS TEXT))"
    if escape_like:
        safe = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return f"{original} LIKE :{bind} ESCAPE '\\'", {bind: f"%{safe}%"}
    return f"{original} LIKE :{bind}", {bind: f"%{term}%"}


def sql_column_values(conn, from_sql, expressions, params=None):
    """Return no more than 10 distinct display values per authorized column."""
    from sqlalchemy import text

    options = {}
    for key, expression in expressions.items():
        raw = _sql_trimmed_text(expression)
        rows = conn.execute(text(
            f"SELECT MIN({raw}) AS label {from_sql} "
            f"GROUP BY LOWER({raw}) LIMIT {LIMIT + 1}"
        ), params or {}).scalars().all()
        options[key] = [value or None for value in rows] if len(rows) <= LIMIT else None
    return options
