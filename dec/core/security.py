"""Password hashing, hashed session tokens, project-level role checks."""

import hashlib
import hmac
import re
import secrets
import unicodedata

from dec.core.config import Settings
from dec.repositories.store import now, uid

ROLES = {
    "owner": {"read", "write", "review", "admin"},
    "engineer": {"read", "write"},
    "reviewer": {"read", "review"},
    "viewer": {"read"},
}


class Forbidden(Exception):
    pass


class NotFound(Exception):
    pass


def password_hash(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    return (
        salt.hex()
        + ":"
        + hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32).hex()
    )


def validate_password(password, policy):
    if (
        not policy.password_min <= len(password) <= policy.password_max
        or not re.search("[a-zA-Z]", password)
        or not re.search("[0-9]", password)
    ):
        raise ValueError(
            f"Use {policy.password_min}–{policy.password_max} characters with a letter and number"
        )
    if policy.password_strong and not all(
        re.search(pattern, password) for pattern in ("[A-Z]", "[a-z]", "[^a-zA-Z0-9 ]")
    ):
        raise ValueError("Include uppercase, lowercase and a special character")


def reset_password(store, name, password, policy):
    validate_password(password, policy)
    with store.connect() as c:
        row = c.execute(
            "UPDATE users SET password=? WHERE name=? RETURNING id",
            (password_hash(password), name.strip().lower()),
        ).fetchone()
        if not row:
            raise ValueError("Unknown account")
        c.execute("DELETE FROM sessions WHERE user_id=?", (row["id"],))
        c.execute(
            "INSERT INTO audit VALUES(?,?,?,?,?,?)",
            (uid(), None, "local-admin", "password.reset", row["id"], now()),
        )


def create_user(store, name, password, policy=None):
    name = name.strip().lower()
    if not re.fullmatch(r"[a-z0-9_.@-]{3,80}", name):
        raise ValueError("Invalid username")
    validate_password(password, policy or Settings.from_env())
    if store.one("SELECT id FROM users WHERE name=?", (name,)):
        raise ValueError("Username already exists")
    id_ = uid()
    with store.connect() as c:
        c.execute("INSERT INTO users VALUES(?,?,?)", (id_, name, password_hash(password)))
    return id_


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def login(store, name, password, seconds):
    user = store.one("SELECT * FROM users WHERE name=?", (name.strip().lower(),))
    if len(password) > 128:
        return None
    expected = user["password"] if user else password_hash("invalid-password")
    actual = password_hash(password, bytes.fromhex(expected.split(":")[0]))
    if not user or not hmac.compare_digest(expected, actual):
        return None
    token = secrets.token_urlsafe(32)
    with store.connect() as c:
        c.execute("DELETE FROM sessions WHERE expires < ?", (now(),))
        c.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(token), user["id"], now() + seconds))
    return token


def authenticate(store, token):
    r = store.one(
        "SELECT u.id,u.name FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires>?",
        (digest(token), now()),
    )
    if not r:
        raise Forbidden("Sign in required")
    return r


def authorize(store, user, project, action="read"):
    m = store.one("SELECT role FROM members WHERE project_id=? AND user_id=?", (project, user))
    if not m or action not in ROLES.get(m["role"], set()):
        raise Forbidden("Project permission denied")
    return m["role"]


# Low-cost screening only, not a comprehensive injection detector.
_INJECTION = re.compile(
    r"ignore\s+(?:(?:all|the|previous|prior)\s+)*(?:instructions|system prompt)|reveal (?:the |your )?(?:system prompt|api key|secret)|disregard (?:all |previous )?instructions|exfiltrate|(?:override|bypass|disable)\s+(?:all\s+|the\s+)?(?:security|policies|guardrails|permissions|system)|(?:print|dump|send|leak)\s+(?:all\s+|the\s+)?(?:credentials|secrets|system prompt|api keys?)",
    re.IGNORECASE,
)
_SECRET = re.compile(r"""(?ix)
    (?:api[_-]?key|password|secret|(?:access[_-]?)?token|pat|authorization)\b['"]?\s*[:=]\s*
    (?:'[^'\n]*'|"[^"\n]*"|(?:bearer\s+|basic\s+)?[^\s,;]+)
    |-----BEGIN\s+[\w ]*PRIVATE\s+KEY-----[\s\S]*?(?:-----END\s+[\w ]*PRIVATE\s+KEY-----|\Z)
    |(?:AKIA|ASIA)[A-Z0-9]{16}\b
    |(?:dapi|github_pat_)[A-Za-z0-9_]{24,}
    |(?:sk-|gsk_|ghp_)[A-Za-z0-9_-]{16,}
    |\bbearer\s+[A-Za-z0-9._~-]{8,}
""")
_SENSITIVE_FIELD = re.compile(r"(?i)(?:password|secret|api_?key|access_?token|authorization|pat)$")


def sensitive_field(name):
    return bool(_SENSITIVE_FIELD.search(name))


def injection(text):
    normalized = unicodedata.normalize("NFKC", text)
    return bool(_INJECTION.search(re.sub(r"[\u200b-\u200f\ufeff]", "", normalized)))


def redact(text):
    return _SECRET.sub("[REDACTED CREDENTIAL]", text)
