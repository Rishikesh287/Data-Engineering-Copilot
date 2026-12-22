"""Deterministic workflows for data engineering. SQL is never executed here."""

import collections
import re


def mapping(doc):
    if not doc.get("mapping"):
        raise ValueError(
            "Upload a mapping CSV/XLSX with source_table, source_column, target_table and target_column"
        )
    return doc["mapping"]


def key(r):
    return (r["target_table"].lower(), r["target_column"].lower())


def truth(v):
    return str(v).strip().lower() in {"1", "yes", "y", "true", "pk"}


def required(v):
    return str(v).strip().lower() in {"0", "no", "n", "false", "not null", "not_nullable", "required"}


def ident(s):
    parts = s.split(".")
    if not 1 <= len(parts) <= 3 or not all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", p) for p in parts):
        raise ValueError("Unsafe or unsupported SQL identifier: " + s[:80])
    return ".".join("`" + p + "`" for p in parts)


def column(s):
    if "." in s:
        raise ValueError("Expected an unqualified column identifier")
    return ident(s)


def analyze_mapping(doc):
    rows = mapping(doc)
    grouped = collections.defaultdict(list)
    for r in rows:
        grouped[key(r)].append(r)
    issues = []
    for k, rs in grouped.items():
        if len(rs) > 1:
            issues.append(
                {
                    "severity": "review",
                    "target": ".".join(k),
                    "issue": "Multiple mapping rows for target column; confirm source precedence or transformation",
                }
            )
    for r in rows:
        if not r["data_type"]:
            issues.append(
                {
                    "severity": "review",
                    "target": ".".join(key(r)),
                    "issue": "Target data type not specified",
                }
            )
        if not r["transformation"]:
            issues.append(
                {
                    "severity": "info",
                    "target": ".".join(key(r)),
                    "issue": "No transformation rule: confirm direct mapping",
                }
            )
        try:
            ident(r["source_table"])
            ident(r["target_table"])
            column(r["source_column"])
            column(r["target_column"])
        except ValueError as e:
            issues.append({"severity": "high", "target": ".".join(key(r)), "issue": str(e)})
    for r in rows:
        ref = {"file": doc.get("filename", ""), "sheet": r["sheet"], "row": r["row"]}
        missing = [
            x for x in ("source_table", "source_column", "target_table", "target_column") if not r[x]
        ]
        if missing:
            issues.append(
                {"severity": "high", "issue": "Missing mapping: " + ", ".join(missing), "reference": ref}
            )
        if (
            r.get("source_type")
            and r["data_type"]
            and r["source_type"].lower() != r["data_type"].lower()
        ):
            issues.append(
                {
                    "severity": "review",
                    "issue": "Verify conversion and range from "
                    + r["source_type"]
                    + " to "
                    + r["data_type"],
                    "reference": ref,
                }
            )
    return {
        "document": doc.get("filename"),
        "primary_keys": [key(r) for r in rows if truth(r["primary_key"])],
        "business_keys": [key(r) for r in rows if truth(r.get("business_key"))],
        "mandatory": [key(r) for r in rows if truth(r.get("mandatory")) or required(r["nullable"])],
        "summary": f"{len(rows)} mapping rows across {len({r['target_table'] for r in rows})} target tables.",
        "mapping_count": len(rows),
        "target_tables": sorted({r["target_table"] for r in rows}),
        "source_tables": sorted({r["source_table"] for r in rows}),
        "issues": issues,
        "rows": rows,
    }
