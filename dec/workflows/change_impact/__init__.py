import collections
import difflib

from dec.workflows.mapping_analyzer import key, mapping


def compare(a, b):
    if a.get("mapping") and b.get("mapping"):
        old = collections.defaultdict(list)
        new = collections.defaultdict(list)
        for r in mapping(a):
            old[key(r)].append({k: v for k, v in r.items() if k not in {"row", "sheet"} and v})
        for r in mapping(b):
            new[key(r)].append({k: v for k, v in r.items() if k not in {"row", "sheet"} and v})
        changes = []
        for k in sorted(set(old) | set(new)):
            x = old.get(k, [])
            y = new.get(k, [])
            sort = lambda rows: sorted(rows, key=lambda r: tuple(sorted(r.items())))
            status = (
                "added"
                if not x
                else "removed"
                if not y
                else "unchanged"
                if sort(x) == sort(y)
                else "modified"
            )
            impact = {
                "added": "New target column; check schema and downstream contracts",
                "removed": "Potential breaking change; check consumers and backfill",
                "modified": "Revalidate transformation, schema, keys and reconciliation",
                "unchanged": "No mapping change detected",
            }[status]
            changes.append(
                {"target": ".".join(k), "status": status, "old": x, "new": y, "impact": impact}
            )
        counts = dict(collections.Counter(r["status"] for r in changes))
        return {
            "summary": "Mapping diff grouped by target table and column.",
            "counts": counts,
            "changes": changes,
            "limitation": "Downstream impact is advisory; lineage graph not connected.",
        }
    x = "\n".join(p["text"] for p in a["pages"]).splitlines()
    y = "\n".join(p["text"] for p in b["pages"]).splitlines()
    if len(x) + len(y) > 10000:
        raise ValueError("Text diff line limit exceeded")
    diff = list(difflib.unified_diff(x, y, fromfile="reference", tofile="updated", lineterm=""))
    return {
        "summary": "Text-level change report; no semantic equivalence claim.",
        "diff": diff[:3000],
        "truncated": len(diff) > 3000,
    }
