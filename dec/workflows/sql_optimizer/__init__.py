"""Static Databricks review. Source offsets refer to the original, never the formatted SQL."""

import logging
import re
from bisect import bisect_right
from collections import Counter

import sqlglot
from pydantic import BaseModel
from sqlglot import exp

from dec.core.security import redact

# Unsupported statement warnings may include raw query text.
logging.getLogger("sqlglot").setLevel(logging.ERROR)


class Finding(BaseModel):
    rule_id: str
    rule: str
    file: str
    section: str
    line: int
    severity: str
    category: str
    original: str
    recommendation: str
    suggested_sql: str | None = None
    explanation: str
    benefit: str
    confidence: str = "medium"
    runtime_validation: bool = True


# Pattern, title, possible Spark cost, reason, conditional remediation.
RULES = {
    "projection": (
        r"\bselect\s+(?:distinct\s+)?(?:\w+\.)?\*",
        "SELECT *",
        "Storage",
        "Wide projections can read extra columns.",
        "List required fields after checking schema contracts.",
    ),
    "union": (
        r"\bunion\b(?!\s+all\b)",
        "UNION distinct",
        "Shuffle",
        "Deduplication can redistribute rows.",
        "Consider UNION ALL only when duplicates are acceptable.",
    ),
    "distinct": (
        r"\bselect\s+distinct\b",
        "DISTINCT",
        "Shuffle",
        "Deduplication can hide many-to-many joins.",
        "Verify output grain before dropping DISTINCT.",
    ),
    "sort": (
        r"\border\s+by\b",
        "ORDER BY",
        "Spill",
        "Sorting may require large buffers.",
        "Verify ordering contracts and window semantics.",
    ),
    "cartesian": (
        r"\bcross\s+join\b",
        "CROSS JOIN",
        "Skew",
        "Row products can magnify hot keys.",
        "Confirm the product is intentional or supply validated join keys.",
    ),
    "join": (
        r"\bon\b[^;\n]*(?:\bor\b|<>|!=|>=|<=)",
        "Complex join",
        "Skew",
        "Non-equijoins can expand intermediate results.",
        "Check join cardinality and equijoin alternatives.",
    ),
    "nulls": (
        r"\bnot\s+in\s*\(|(?:=|<>)\s*null\b",
        "Null handling",
        "Correctness",
        "NULL can produce UNKNOWN.",
        "Check IS NULL or NOT EXISTS against three-valued logic.",
    ),
    "aggregate": (
        r"\b(?:group\s+by|count\s*\(\s*distinct|collect_(?:list|set)\s*\()",
        "Aggregation",
        "Spill",
        "High-cardinality groups can consume memory.",
        "Inspect distinct counts and partial aggregation.",
    ),
    "window": (
        r"\bover\s*\(",
        "Window function",
        "Shuffle",
        "Partitions may require sorting and exchange.",
        "Validate partition keys, frame and ordering.",
    ),
    "function": (
        r"\b(?:where|on|and|or)\s+(?:cast|try_cast|date_format|to_date|upper|lower|trim|coalesce)\s*\(",
        "Wrapped predicate",
        "Storage",
        "Column expressions can inhibit pruning.",
        "Check pushed filters and safe literal conversion.",
    ),
    "udf": (
        r"\b(?:python_udf|udf_\w+)\s*\(",
        "Possible UDF",
        "Serialization",
        "Language boundaries may involve serialization.",
        "Confirm implementation and compare equivalent built-ins.",
    ),
    "layout": (
        r"(?m)^[^\n]{160,}",
        "Long line",
        "Readability",
        "Dense expressions obscure review.",
        "Inspect the formatted preview.",
    ),
    "write": (
        r"\b(?:drop|truncate|delete|update|insert|merge|alter|create)\b",
        "Write/DDL operation",
        "Correctness",
        "Statements may mutate persistent state.",
        "Require privilege, impact and rollback review.",
    ),
    "repeat": (
        None,
        "Repeated relation",
        "Storage",
        "Repeated references may scan the same relation.",
        "Inspect plan reuse and filters before materializing.",
    ),
    "unused": (
        None,
        "Unused CTE",
        "Readability",
        "No name reference detected.",
        "Confirm scope and remove only after dependency review.",
    ),
    "pushdown": (
        None,
        "Filter after join",
        "Storage",
        "Large intermediates may be avoidable.",
        "Inspect scan predicates. Preserve outer join semantics.",
    ),
    "types": (
        None,
        "Different declared types",
        "Correctness",
        "Implicit conversion may affect precision or join matches.",
        "Validate mapping types, ranges and explicit conversion.",
    ),
    "missing_on": (
        None,
        "Join without condition",
        "Skew",
        "A missing predicate may produce a row product.",
        "Check intended grain and join condition.",
    ),
}
BENEFIT = {
    "Storage": "Lower scan volume",
    "Skew": "More balanced tasks",
    "Spill": "Lower memory pressure",
    "Shuffle": "Less exchange traffic",
    "Serialization": "Lower conversion cost",
    "Correctness": "Reduced semantic risk",
    "Readability": "Easier review",
}


def parse_statements(sql):
    sql = redact(sql)
    masked = re.sub(
        r"/\*.*?\*/|--[^\n]*|'(?:''|[^'])*'|" + r'"(?:""|[^"])*"',
        lambda m: re.sub(r"[^\n]", " ", m.group()),
        sql,
        flags=re.DOTALL,
    )
    sql.splitlines() or [""]
    starts = [0] + [m.end() for m in re.finditer("\n", sql)]
    statements = []
    start = 0
    for end in [m.start() for m in re.finditer(";", masked)] + [len(sql)]:
        base = start
        start = end + 1
        chunk = masked[base:end]
        if not chunk.strip():
            continue
        title = f"Statement {len(statements) + 1}"
        text = sql[base:end]

        try:
            tree = sqlglot.parse_one(text, read="databricks")
            if isinstance(tree, exp.Command):
                raise TypeError("Unsupported SQL command")
            fmt = tree.sql(dialect="databricks", pretty=True)
        except (
            sqlglot.errors.SqlglotError,
            TypeError,
            ValueError,
            AttributeError,
            RecursionError,
            KeyError,
            IndexError,
            OverflowError,
        ):
            tree = None
            fmt = text
        statements.append((base, end, chunk, title, text, tree, fmt))
    return sql, starts, statements


def extract_sections(parsed):
    _, starts, statements = parsed
    sections = []
    unused = []
    for base, end, chunk, title, text, tree, fmt in statements:
        if tree is None:
            continue

        def describe(node, name, lo, hi):
            def render(e):
                return e.sql(dialect="databricks")

            return {
                "name": name,
                "start": lo,
                "end": hi,
                "line": bisect_right(starts, lo),
                "end_line": bisect_right(starts, hi),
                "tables": sorted({".".join(x.name for x in t.parts) for t in node.find_all(exp.Table)}),
                "dependencies": sorted({render(t) for t in node.find_all(exp.Table)}),
                "joins": [render(e) for e in node.find_all(exp.Join)],
                "filters": [render(e) for e in node.find_all(exp.Where)],
                "aggregations": [render(e) for e in node.find_all(exp.AggFunc)],
            }

        try:
            sections.append(describe(tree, title, base + len(chunk) - len(chunk.lstrip()), end))
            tables = list(tree.find_all(exp.Table))
            for cte in tree.find_all(exp.CTE):
                alias = cte.args["alias"].this
                pos = alias.meta.get("start", 0)
                body = re.search(r"\bAS\s*\(", chunk[alias.meta.get("end", pos) + 1 :], re.IGNORECASE)
                if not body:
                    continue
                opening = alias.meta.get("end", pos) + body.end()
                depth = 0
                for match in re.finditer(r"[()]", chunk[max(0, opening) :]):
                    depth += 1 if match[0] == "(" else -1
                    if not depth:
                        break
                hi = opening + match.start()
                sections.append(describe(cte.this, cte.alias, base + pos, base + hi))
                if not any(t.name.lower() == cte.alias.lower() for t in tables):
                    unused.append(base + pos)
        except (
            sqlglot.errors.SqlglotError,
            TypeError,
            ValueError,
            AttributeError,
            RecursionError,
            KeyError,
            IndexError,
            OverflowError,
        ):
            continue
    return sections, unused


def review_sql(sql, filename="query.sql", options=None, *, parsed=None, extracted=None):
    options = options or {}
    parsed = parsed or parse_statements(sql)
    sql, starts, statements = parsed
    lines = sql.splitlines() or [""]
    sections, unused = extracted or extract_sections(parsed)
    findings = []
    warnings = []
    counts = Counter()
    disabled = set(options.get("disabled_rules", []))
    if disabled - set(RULES):
        raise ValueError("Unknown disabled SQL rule")
    schema = {}
    for row in options.get("schema", []):
        for side, field in (("source", "source_type"), ("target", "data_type")):
            if row.get(field):
                schema[(row[side + "_table"].lower(), row[side + "_column"].lower())] = row[
                    field
                ].upper()

    def emit(code, offset):
        if code in disabled:
            return
        counts[code] += 1
        if counts[code] > 40:
            return
        line = bisect_right(starts, offset)
        section = next(
            (c["name"] for c in reversed(sections) if c["start"] <= offset <= c["end"]), title
        )
        _, label, category, reason, advice = RULES[code]
        findings.append(
            Finding(
                rule_id=code,
                rule=label,
                file=filename,
                line=line,
                section=section,
                severity="high"
                if code in ("cartesian", "write", "missing_on")
                else "info"
                if category == "Readability"
                else "medium",
                category=category,
                original=lines[line - 1][:1000] if line <= len(lines) else "",
                recommendation=advice,
                suggested_sql={
                    "union": "UNION ALL",
                    "projection": "SELECT <required_columns> FROM <relation>",
                    "nulls": "<expression> IS NULL",
                    "cartesian": "JOIN <relation> ON <validated_key_predicate>",
                    "function": "WHERE <partition_column> >= <typed_literal>",
                    "distinct": "SELECT <columns> FROM <unique_input>",
                    "types": "TRY_CAST(<column> AS <validated_type>)",
                }.get(code),
                explanation=reason,
                benefit=BENEFIT[category],
                confidence="low" if code in ("udf", "pushdown", "join") else "medium",
                runtime_validation=category != "Readability",
            ).model_dump()
        )

    formatted = []
    for base, end, chunk, title, text, tree, fmt in statements:
        try:
            if tree is None:
                raise ValueError
            tables = list(tree.find_all(exp.Table))
            aliases = {
                t.alias_or_name.lower(): ".".join(x.name for x in t.parts).lower() for t in tables
            }
            for pos in unused:
                if base <= pos < end:
                    emit("unused", pos)
            seen = set()
            for table in tables:
                name = tuple(x.name.lower() for x in table.parts)
                if name in seen:
                    emit("repeat", base + table.this.meta.get("start", 0))
                seen.add(name)
            for join in tree.find_all(exp.Join):
                if not any(join.args.get(k) for k in ("on", "using", "method")) and join.kind != "CROSS":
                    emit("missing_on", base + getattr(join.this.this, "meta", {}).get("start", 0))
            for eq in tree.find_all(exp.EQ):
                if not all(isinstance(x, exp.Column) for x in (eq.left, eq.right)):
                    continue
                a, b = [
                    schema.get((aliases.get(x.table.lower(), ""), x.name.lower()))
                    for x in (eq.left, eq.right)
                ]
                if a and b and a != b:
                    emit("types", base + eq.left.this.meta.get("start", 0))
            if tree.find(exp.Join) and tree.find(exp.Where):
                where = re.search(r"\bwhere\b", chunk, re.IGNORECASE)
                if where:
                    emit("pushdown", base + where.start())
        except (
            sqlglot.errors.SqlglotError,
            TypeError,
            ValueError,
            AttributeError,
            RecursionError,
            KeyError,
            IndexError,
            OverflowError,
        ):
            warnings.append(
                title + " could not be fully parsed. Check syntax manually. Pattern checks only."
            )
            fmt = text
        formatted.append(fmt)
        for code, (pattern, *_) in RULES.items():
            if pattern:
                for match in re.finditer(pattern, chunk, re.IGNORECASE):
                    emit(code, base + match.start())
    return {
        "summary": f"{sum(counts.values())} static observations in {filename}.",
        "findings": sorted(findings, key=lambda x: x["line"]),
        "sections": sections,
        "formatted": ";\n\n".join(formatted),
        "warnings": warnings,
        "counts": dict(counts),
        "disabled_rules": sorted(disabled),
        "execution": "Static only. Up to 40 examples per rule. No SQL executed. Validate semantics with the data owner and performance with plans, Spark UI and cluster metrics.",
    }
