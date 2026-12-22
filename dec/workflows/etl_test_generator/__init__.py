"""Draft Spark SQL checks for mapping specifications."""

import collections
import re

from ..mapping_analyzer import column, ident, mapping, required, truth


def generate_tests(doc):
    rows = mapping(doc)
    tests = []
    warnings = []
    groups = collections.defaultdict(list)
    seen = set()

    def add(category, target, sql, expected, rationale):
        tests.append(
            {
                "id": f"TC-{len(tests) + 1:03d}",
                "category": category,
                "target": target,
                "sql": sql,
                "expected": expected,
                "rationale": rationale,
            }
        )

    for r in rows:
        try:
            t = ident(r["target_table"])
            c = column(r["target_column"])
        except ValueError as e:
            warnings.append(str(e))
            continue
        groups[t].append(r)
        if (t, c) in seen:
            continue
        seen.add((t, c))
        if required(r["nullable"]) or truth(r["primary_key"]) or truth(r.get("mandatory")):
            add(
                "Not-null",
                t + "." + c,
                f"SELECT COUNT(*) AS violations FROM {t} WHERE {c} IS NULL",
                "0 violations",
                "Required or key column; NULLs invalid",
            )
        datatype = r["data_type"].strip().upper()
        # Permit only explicit Spark SQL datatypes, not arbitrary SQL fragments.
        if (
            re.fullmatch(
                r"(?:STRING|INT|INTEGER|BIGINT|SMALLINT|TINYINT|DOUBLE|FLOAT|BOOLEAN|DATE|TIMESTAMP|DECIMAL\([1-9][0-9]?,\s*[0-9]{1,2}\))",
                datatype,
            )
            and datatype != "STRING"
        ):
            if datatype.startswith("DECIMAL"):
                p, s = map(int, re.findall(r"\d+", datatype))
                if not (1 <= p <= 38 and 0 <= s <= p):
                    warnings.append("Invalid decimal type for " + c)
                    continue
            add(
                "Type convertibility",
                t + "." + c,
                f"SELECT COUNT(*) AS violations FROM {t} WHERE {c} IS NOT NULL AND TRY_CAST({c} AS {datatype}) IS NULL",
                "0 violations",
                "Checks convertibility; verify physical schema separately",
            )
        rule = r["transformation"].strip().lower()
        if rule not in {"direct", "identity", "1:1", "copy", "upper", "lower", "trim"}:
            warnings.append(
                f"{r['target_table']}.{r['target_column']}: manually derive expected values from rule '{r['transformation'][:160]}'. No arbitrary transformation SQL executed."
            )
        else:
            try:
                src = ident(r["source_table"])
                field = column(r["source_column"])
            except ValueError as exc:
                warnings.append(str(exc))
                continue
            expr = f"{rule.upper()}({field})" if rule in ("upper", "lower", "trim") else field
            add(
                "Mapping validation",
                t + "." + c,
                f"SELECT {expr} AS expected FROM {src} EXCEPT ALL SELECT {c} FROM {t}",
                "0 rows for full 1:1 loads",
                "One-way value multiset comparison. Verify grain, key alignment and load filters separately.",
            )
    for t, rs in groups.items():
        business = list(
            dict.fromkeys(column(r["target_column"]) for r in rs if truth(r.get("business_key")))
        )
        if business:
            cols = ", ".join(business)
            add(
                "Duplicate business keys",
                t,
                f"SELECT {cols}, COUNT(*) FROM {t} GROUP BY {cols} HAVING COUNT(*)>1",
                "0 rows",
                "Confirm business grain",
            )
        sources = {r["source_table"] for r in rs}
        if len(sources) == 1:
            try:
                src = ident(next(iter(sources)))
            except ValueError as exc:
                warnings.append(str(exc))
            else:
                add(
                    "Record count comparison",
                    t,
                    f"SELECT (SELECT COUNT(*) FROM {src}) AS source_rows, (SELECT COUNT(*) FROM {t}) AS target_rows",
                    "Equal only for full one-to-one loads",
                    "Adjust for aggregation and filters",
                )
        keys = list(dict.fromkeys(column(r["target_column"]) for r in rs if truth(r["primary_key"])))
        if keys:
            cols = ", ".join(keys)
            add(
                "Composite PK uniqueness",
                t,
                f"SELECT {cols}, COUNT(*) AS duplicates FROM {t} GROUP BY {cols} HAVING COUNT(*) > 1",
                "0 rows",
                "All marked primary-key columns form a composite key",
            )
        else:
            warnings.append(f"{t}: no primary key declared; uniqueness test not generated")
        add(
            "Target row count",
            t,
            f"SELECT COUNT(*) AS row_count FROM {t}",
            "Compare with agreed source/filter baseline",
            "Baseline is not assumed equal without mapping granularity and filters",
        )
    return {
        "summary": f"Generated {len(tests)} draft Databricks/Spark SQL checks.",
        "document": doc.get("filename"),
        "test_cases": tests,
        "rules_for_review": [
            {
                "sheet": row["sheet"],
                "row": row["row"],
                "rule": row["transformation"],
                "classification": "unsupported" if row["transformation"] else "ambiguous",
            }
            for row in rows
            if row["transformation"].strip().lower()
            not in {"direct", "identity", "1:1", "copy", "upper", "lower", "trim"}
        ],
        "warnings": warnings,
        "execution": "Not executed. DBA/data owner must review scope, joins, filters and expected values.",
    }
