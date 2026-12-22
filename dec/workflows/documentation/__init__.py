from dec.workflows.mapping_analyzer import analyze_mapping


def summarize(doc):
    snippets = []
    for page in doc["pages"][:12]:
        snippets.append({"location": page["location"], "excerpt": page["text"][:450]})
    return {
        "summary": "Extractive document overview (not an LLM-generated interpretation).",
        "sections": snippets,
        "section_count": len(doc["pages"]),
    }


def documentation(doc):
    if doc.get("mapping"):
        a = analyze_mapping(doc)
        return {
            "summary": "Generated technical mapping specification draft.",
            "source_tables": a["source_tables"],
            "target_tables": a["target_tables"],
            "mappings": a["rows"],
            "open_questions": a["issues"],
        }
    return summarize(doc)
