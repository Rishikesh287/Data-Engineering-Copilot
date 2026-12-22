"""Synthetic-only Rebate Management exercise, isolated from pre-existing projects."""

from io import BytesIO

from openpyxl import Workbook


def workbook(version):
    book = Workbook()
    sheet = book.active
    sheet.title = "Settlement"
    sheet.append(
        [
            "source_table",
            "source_column",
            "source_type",
            "target_table",
            "target_column",
            "data_type",
            "primary_key",
            "business_key",
            "mandatory",
            "transformation",
        ]
    )

    def add(name, src, dst, key="no", rule="direct"):
        sheet.append(["bronze.rebates", name, src, "gold.settlements", name, dst, key, key, "yes", rule])

    add("rebate_id", "STRING", "BIGINT", "yes")
    add("region", "STRING", "STRING", rule="upper" if version == 2 else "direct")
    add("amount", "DECIMAL(12,2)", "DECIMAL(12,2)", rule="Apply active tier after returns")
    if version == 2:
        add("currency", "STRING", "STRING")
        detail = book.create_sheet("Monthly tiers")
        detail.append([cell.value for cell in sheet[1]])
        for table, source, target, typ, pk, rule in [
            ("bronze.rebates", "partner_id", "partner_id", "STRING", "yes", "direct"),
            ("bronze.rebates", "month_id", "month_id", "STRING", "yes", "direct"),
            (
                "bronze.rebates",
                "amount",
                "eligible",
                "DECIMAL(12,2)",
                "no",
                "SUM(amount - COALESCE(returns,0)) by partner_id and month_id",
            ),
            (
                "silver.tiers",
                "rate",
                "rate",
                "DECIMAL(6,4)",
                "no",
                "Lookup active rate, join on partner_id and month_id. Confirm overlapping tier policy",
            ),
            (
                "bronze.rebates",
                "amount",
                "payout",
                "DECIMAL(12,2)",
                "no",
                "CASE WHEN eligible > 0 THEN eligible * rate ELSE 0 END. Reconcile payout to monthly totals",
            ),
        ]:
            detail.append([table, source, typ, "gold.monthly", target, typ, pk, pk, "yes", rule])
    buf = BytesIO()
    book.save(buf)
    return buf.getvalue()


def large_query():
    parts = [
        f"""tier_{i} AS (
    SELECT DISTINCT *
    FROM bronze.rebates
    WHERE lower(region) = 'zone{i}'
)"""
        for i in range(260)
    ]
    parts.extend(
        [
            "net AS (SELECT rebate_id, amount FROM tier_0 WHERE amount IS NOT NULL)",
            "by_id AS (SELECT rebate_id, SUM(amount) AS amount FROM net GROUP BY rebate_id)",
            "qualified AS (SELECT t.* FROM tier_0 t JOIN by_id b ON t.rebate_id=b.rebate_id WHERE b.amount>0)",
        ]
    )
    return (
        "WITH "
        + ",\n".join(parts)
        + "\n"
        + "\nUNION\n".join(f"SELECT * FROM tier_{i}" for i in range(260))
        + "\nUNION\nSELECT * FROM qualified"
        + "\nORDER BY rebate_id"
    )


def samples():
    yield (
        "BRD.md",
        "BRD",
        "# Aurora Market rebates\nSettle fictional monthly partner rebates once per rebate_id. Finance signs off on every discrepancy before payout. Monthly eligibility sums amounts less returns (missing returns count as zero). Positive eligible amounts use the active partner rate. Other payouts are zero. Escalate overlapping tiers.",
    )
    yield (
        "FSD.md",
        "FSD",
        "# Processing\nTrim region codes, normalize to uppercase, and retain currency. Returns reduce eligible sales before monthly tier selection. Reject missing keys. Databricks Spark SQL review guide: check SELECT * projections, DISTINCT and UNION shuffles, repeated scans and global sorting before changing semantics.",
    )
    yield (
        "model.md",
        "PDM",
        "# gold.settlements\nrebate_id BIGINT PRIMARY KEY, region STRING NOT NULL, amount DECIMAL(12,2), currency STRING. Grain is one rebate per settlement. gold.monthly has a composite key (partner_id, month_id), eligible, rate and payout. silver.tiers joins by partner_id and month_id.",
    )
    yield (
        "settlement.sql",
        "SQL Script",
        "WITH stage AS (SELECT * FROM bronze.rebates)\nSELECT DISTINCT * FROM stage s JOIN gold.settlements t ON s.rebate_id=t.rebate_id WHERE lower(s.region)='north' ORDER BY s.amount",
    )
    yield "monthly.sql", "SQL Script", large_query()
    yield (
        "normalize.py",
        "PySpark Script",
        "from pyspark.sql import functions as F\ndef normalize(df):\n    return df.withColumn('region', F.upper(F.trim('region')))",
    )
    yield (
        "source.csv",
        "Source Dataset",
        "rebate_id,region,amount,currency\n1,north,90,INR\n2,east,12,INR\n3,west,42,INR",
    )
    yield (
        "target.csv",
        "Target Dataset",
        "rebate_id,region,amount,currency\n1,NORTH,90,INR\n2,EAST,14,INR\n4,WEST,42,INR",
    )
    yield (
        "rules.txt",
        "Data Quality Rules",
        "Unique rebate_id, nonnegative amounts, region required, ISO currency required. Compare net amounts after returns. Expected scenarios include duplicate monthly keys, missing rate, overlapping tiers and negative net amounts. For amount 100, returns 20 and rate 0.10 expect payout 8.",
    )


def seed(service, name, *, phase3=False):
    owner = service.db.one("SELECT id FROM users WHERE name=?", (name.strip().lower(),))
    if not owner:
        raise ValueError("Create the owner account first")
    user = owner["id"]
    title = "Rebate Management · Synthetic"
    if phase3:
        title += " - Phase 3"
    existing = service.db.one(
        "SELECT p.id FROM projects p JOIN members m ON m.project_id=p.id WHERE p.name=? AND m.role='owner' AND m.user_id=?",
        (title, user),
    )
    if existing:
        return existing["id"]
    p = service.create_project(user, title)
    for filename, category, content in samples():
        service.ingest(user, p, filename, content.encode(), "1", category)
    for version in (1, 2):
        service.ingest(
            user, p, "rebate_mapping.xlsx", workbook(version), str(version), "Source-to-Target Mapping"
        )
    return p
