"""Key-based snapshot reconciliation."""

import collections
from decimal import Decimal, DecimalException


def reconcile(a, b, keys):
    if not keys or len(set(keys)) != len(keys):
        raise ValueError("Provide unique reconciliation key column names")

    def snapshot(d):
        tables = d.get("tables", [])
        if len(tables) != 1:
            raise ValueError("Reconciliation requires exactly one table per document")
        rows = tables[0]["rows"]
        if not rows:
            raise ValueError("Empty snapshot")
        if any(k not in rows[0] for k in keys):
            raise ValueError("Key columns not found in both snapshots")
        return rows

    left, right = snapshot(a), snapshot(b)

    def index(rows):
        grouped = collections.defaultdict(list)
        missing = 0
        for r in rows:
            k = tuple(r.get(x, "") for x in keys)
            if any(v == "" for v in k):
                missing += 1
            else:
                grouped[k].append(r)
        return grouped, missing

    l, ln = index(left)
    r, rn = index(right)
    common = set(l) & set(r)
    dup_l = [list(k) for k, v in l.items() if len(v) > 1]
    dup_r = [list(k) for k, v in r.items() if len(v) > 1]
    fields = sorted((set(left[0]) & set(right[0])) - set(keys))
    diffs = []
    mismatches = 0
    for k in sorted(common):
        if len(l[k]) != 1 or len(r[k]) != 1:
            continue
        changed = [f for f in fields if l[k][0].get(f) != r[k][0].get(f)]
        if changed:
            mismatches += 1
            if len(diffs) < 100:
                numeric = {}
                for field in changed:
                    try:
                        right_value, left_value = Decimal(r[k][0][field]), Decimal(l[k][0][field])
                        delta = right_value - left_value
                        if delta.is_finite():
                            numeric[field] = str(delta)
                    except (DecimalException, ValueError, OverflowError):
                        continue
                diffs.append(
                    {"key": list(k), "changed_columns": changed, "target_minus_source": numeric}
                )
    return {
        "summary": "Key-based source/target reconciliation; exact normalized string comparison.",
        "source_count": len(left),
        "target_count": len(right),
        "only_source_count": len(set(l) - set(r)),
        "only_target_count": len(set(r) - set(l)),
        "only_source": [list(k) for k in sorted(set(l) - set(r))[:100]],
        "only_target": [list(k) for k in sorted(set(r) - set(l))[:100]],
        "duplicate_source_count": len(dup_l),
        "duplicate_target_count": len(dup_r),
        "duplicates_source": dup_l[:100],
        "duplicates_target": dup_r[:100],
        "null_key_source": ln,
        "null_key_target": rn,
        "mismatch_count": mismatches,
        "mismatches": diffs,
        "compared_columns": fields,
        "source_only_columns": sorted(set(left[0]) - set(right[0])),
        "target_only_columns": sorted(set(right[0]) - set(left[0])),
        "limitation": "Exact text values only; duplicate keys excluded from value comparison; no external database connection.",
    }
