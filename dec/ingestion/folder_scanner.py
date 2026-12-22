"""Scan only the authorized workspace inbox and pass bytes to the shared pipeline."""

from dec.core.security import authorize, redact

from .parsers import SUPPORTED


def scan_folder(service, user, p, category="Other", revision=""):
    authorize(service.db, user, p, "write")
    results = []
    folder = service.inbox(p)
    for path in sorted(folder.iterdir()) + sorted((folder.parent / "documents").iterdir()):
        try:
            if (
                path.is_symlink()
                or path.is_junction()
                or not path.is_file()
                or path.stat().st_nlink != 1
                or path.suffix.lower() not in SUPPORTED
            ):
                outcome = {"status": "skipped", "reason": "Unsupported or linked file"}
            else:
                with path.open("rb") as stream:
                    data = stream.read(service.settings.max_upload + 1)
                outcome = service.ingest(
                    user, p, path.name, data, revision, category, "WORKSPACE_FOLDER"
                )
        except (OSError, ValueError) as exc:
            outcome = {
                "status": "failed",
                "reason": str(exc) if type(exc) is ValueError else "Cannot read file",
            }
        results.append(dict(outcome, filename=redact(path.name)))
    service.db.audit(user, p, "folder.scanned", str(len(results)))
    return results
