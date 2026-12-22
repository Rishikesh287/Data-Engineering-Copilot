"""Bounded multipart upload adapter."""

from fastapi import HTTPException

from dec.core.security import Forbidden, NotFound, authorize


def ingest_upload(service, user, p, file, revision, category):
    authorize(service.db, user, p, "write")
    data = file.file.read(service.settings.max_upload + 1)
    try:
        return service.ingest(user, p, file.filename or "upload", data, revision, category)
    except Exception as e:
        if isinstance(e, (ValueError, Forbidden, NotFound)):
            raise
        raise HTTPException(
            422, "Document could not be parsed. Verify file format and OCR installation."
        )
    finally:
        file.file.close()
