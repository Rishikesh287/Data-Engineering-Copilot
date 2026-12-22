from dec.workflows.sql_optimizer.advisory import check_query


def scenarios(output, items, hits, rows=()):
    result = []
    for case in output["scenarios"]:
        requirement = items[case["rule_index"]]
        if requirement["source_id"] not in case["citations"]:
            raise ValueError("Missing mapping row reference")
        if requirement.get("classification") in {"unsupported", "ambiguous"}:
            if (
                not any(case["missing_information"])
                or case["draft_sql"] is not None
                or not case["expected_result"]
                .lower()
                .startswith(("confirm", "clarify", "verify", "unknown", "pending"))
            ):
                raise ValueError("Unresolved transformation requires clarification")
            case = dict(case, review="Confirm business rule, keys and grain with owner")
        check_query(case["draft_sql"])
        if case["draft_sql"]:
            import re

            import sqlglot
            from sqlglot import exp

            evidence = " ".join(h["content"] for h in hits if h["id"] in case["citations"])
            known = set(re.findall(r"[\w]+", evidence.casefold()))
            if rows:
                known &= {
                    name
                    for row in rows
                    for key in ("source_table", "target_table", "source_column", "target_column")
                    for name in row[key].lower().split(".")
                }
            tree = sqlglot.parse_one(case["draft_sql"], read="databricks")
            if any(
                identifier.name.casefold() not in known
                for identifier in tree.find_all(exp.Identifier)
                if not isinstance(identifier.parent, exp.Alias)
            ):
                raise ValueError("Unverified schema identifier")
        result.append(dict(case, requirement=items[case["rule_index"]]))
    return result
