"""Read-only Azure Repos Git Items adapter. Never accept an endpoint or PAT from the browser."""

import re
from datetime import UTC, datetime
from urllib.parse import quote

import httpx

from dec.core.security import authorize, redact

SAMPLES = {
    "/rebates.sql": b"SELECT DISTINCT * FROM bronze.rebates ORDER BY rebate_id",
    "/discounts.sql": b"SELECT * FROM bronze.discounts CROSS JOIN bronze.regions",
}


class AzureRepos:
    def __init__(self, settings, transport=None):
        self.settings = settings
        self.transport = transport

    def files(self, p, config, probe=False):
        path = "/" + config.path.strip("/")
        if ".." in path.split("/") or "\\" in path:
            raise ValueError("Invalid repository path")
        if config.sample:
            for name, data in SAMPLES.items():
                if path in ("/", name):
                    yield name, "synthetic-v1", data
            return
        parts = (config.organization, config.project, config.repository)
        if any(not re.fullmatch(r"[\w][\w .-]*", s) or s.endswith((" ", ".")) for s in parts):
            raise ValueError("Invalid repository settings")
        if not self.settings.azure_pat or self.settings.azure_scope != "/".join((p, *parts)):
            raise ValueError("Live repository is not enabled for this workspace")
        org, project, repo = [quote(x, safe="") for x in parts]
        url = f"https://dev.azure.com/{org}/{project}/_apis/git/repositories/{repo}/items"
        params = {
            "api-version": "7.1",
            "versionDescriptor.version": config.branch,
            "versionDescriptor.versionType": "branch",
            "scopePath": path,
            "recursionLevel": "Full",
            "$format": "json",
        }
        try:
            with httpx.Client(
                auth=("", self.settings.azure_pat),
                transport=self.transport,
                timeout=25,
                trust_env=False,
                follow_redirects=False,
            ) as client:
                seen = set()
                files = {}
                for _ in range(50):
                    response = client.get(url, params=params)
                    response.raise_for_status()
                    for item in response.json()["value"]:
                        name = item["path"]
                        if item.get("isFolder") or not name.lower().endswith(".sql"):
                            continue
                        if name != path and not name.startswith(path.rstrip("/") + "/"):
                            continue
                        commit = item["commitId"]
                        if not re.fullmatch("[a-fA-F0-9]{40}", commit):
                            raise ValueError("Invalid commit")
                        files[name] = commit
                        if len(files) > 50:
                            raise ValueError("Choose a smaller folder (50 SQL files maximum)")
                    token = response.headers.get("x-ms-continuationtoken")
                    if not token:
                        break
                    if token in seen:
                        raise ValueError("Repeated continuation token")
                    seen.add(token)
                    params["continuationToken"] = token
                else:
                    raise ValueError("Too many repository pages")
                for name, commit in files.items():
                    if probe:
                        yield name, commit, b""
                        continue
                    query = {
                        "api-version": "7.1",
                        "path": name,
                        "versionDescriptor.versionType": "commit",
                        "versionDescriptor.version": commit,
                        "$format": "octetStream",
                    }
                    with client.stream(
                        "GET", url, params=query, headers={"Accept": "application/octet-stream"}
                    ) as response:
                        response.raise_for_status()
                        data = bytearray()
                        for chunk in response.iter_bytes():
                            data.extend(chunk)
                            if len(data) > self.settings.max_upload:
                                raise ValueError("SQL file too large")
                        yield name, commit, bytes(data)
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            raise ValueError(
                {
                    401: "Azure authentication failed",
                    403: "Repository access denied",
                    404: "Branch or path not found",
                }.get(code, "Azure request failed")
            ) from None
        except httpx.HTTPError:
            raise ValueError("Azure network error") from None
        except (KeyError, TypeError, AttributeError, IndexError):
            raise ValueError("Unexpected Azure response") from None

    def run(self, service, user, p, config, probe):
        authorize(service.db, user, p, "write" if config.sample else "admin")
        service.db.audit(
            user, p, "azure.test" if probe else "azure.import", "sample" if config.sample else "live"
        )
        results = []
        try:
            for path, commit, data in self.files(p, config, probe):
                name = path.split("/")[-1]
                meta = {
                    "repository": "DEC samples" if config.sample else config.repository,
                    "branch": "main" if config.sample else config.branch,
                    "commit": commit,
                    "path": path,
                    "retrieved": datetime.now(UTC).isoformat(),
                }
                meta = {key: redact(value) for key, value in meta.items()}
                result = (
                    {}
                    if probe
                    else service.ingest(user, p, name, data, commit, "SQL Script", "AZURE_DEVOPS", meta)
                )
                results.append(dict(result, filename=meta["path"], repository=meta))
        except ValueError as exc:
            if type(exc) is not ValueError:
                raise ValueError("Invalid repository response") from None
            if not results:
                raise
            results.append({"status": "failed", "reason": str(exc), "filename": "Remaining files"})
        if not results:
            raise ValueError("No SQL files found at this path")
        return results
