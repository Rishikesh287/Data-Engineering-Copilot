"""Advisory output only. Source coordinates always come from static analysis."""

import re

import sqlglot
from sqlglot import exp


def check_query(sql):
    if sql is None:
        return
    statements = sqlglot.parse(sql, read="databricks")
    if (
        len(statements) != 1
        or not isinstance(statements[0], exp.Query)
        or statements[0].find(exp.DML, exp.DDL, exp.Into, exp.Command)
    ):
        raise ValueError("Expected one query")
    tree = statements[0]
    if (
        any(not s.expressions for s in tree.find_all(exp.Select))
        or not tree.find(exp.Select)
        or tree.find(exp.Anonymous, exp.Lock)
        or any(
            not isinstance(t.this, exp.Identifier) or "/" in t.name or "\\" in t.name
            for t in tree.find_all(exp.Table)
        )
        or re.search(
            r"(?i)://|(?:read_files|read_csv|read_parquet|remote_query|external_query|secret|java_method|reflect)\s*\(",
            sql,
        )
    ):
        raise ValueError("Incomplete query or unsupported external reference")


def semantic_checks(original, draft):
    if not draft:
        return ["No rewrite supplied"]
    try:
        before, after = [sqlglot.parse_one(s, read="databricks") for s in (original, draft)]
        risks = []
        for label, kinds in {
            "joins": (exp.Join,),
            "filters": (exp.Where, exp.Having, exp.Qualify),
            "grain": (exp.Group, exp.AggFunc, exp.Distinct, exp.Window),
            "null handling": (exp.Coalesce, exp.Null, exp.Nullif, exp.Case),
        }.items():
            if [str(n) for n in before.find_all(*kinds)] != [str(n) for n in after.find_all(*kinds)]:
                risks.append("Check changed " + label)
        return risks + ["Verify full query semantics and runtime plan independently"]
    except (sqlglot.errors.SqlglotError, AttributeError):
        return ["Incomplete source fragment. Compare full query manually"]


def context(report):
    sections = {s["name"]: s for s in report["sections"]}
    return [
        dict(f, dependencies=sections.get(f["section"], {}).get("dependencies", [])[:6])
        for f in report["findings"][:8]
    ]


def validate_identifiers(sql, parsed, schema):
    if not sql:
        return
    known = {
        identifier.name.casefold()
        for *_, tree, _fmt in parsed[2]
        if tree is not None
        for identifier in tree.find_all(exp.Identifier)
    }
    for row in schema:
        for field in ("source_table", "source_column", "target_table", "target_column"):
            known.update(row[field].casefold().split("."))
    tree = sqlglot.parse_one(sql, read="databricks")
    if any(i.name.casefold() not in known for i in tree.find_all(exp.Identifier)):
        raise ValueError("Unknown SQL identifier")


def recommendations(output, items):
    result = []
    for rec in output["recommendations"]:
        source = items[rec["finding"]]
        check_query(rec["suggested_sql"])
        result.append(
            dict(
                rec,
                semantic_checks=semantic_checks(source["original"], rec["suggested_sql"]),
                issue=source["rule"],
                original_sql=source["original"],
                section=source["section"],
                line=source["line"],
                file=source["file"],
                spark_5s=source["category"],
                severity=source["severity"],
            )
        )
    return result
