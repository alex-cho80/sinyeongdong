import hmac
import time

import pyotp

ISSUER = "Consent Management"


def new_totp_secret() -> str:
    return pyotp.random_base32()


STEP_S = 30


def verify_totp(secret: str, code: str) -> bool:
    return totp_step(secret, code) is not None


def totp_step(secret: str, code: str, last_step: int | None = None, now: float | None = None) -> int | None:
    """Time step of ``code`` if it is valid now (+-1 step of clock drift) AND newer than
    ``last_step`` (the last accepted step: replay protection); otherwise None."""
    if not (code.isascii() and code.isdigit() and len(code) == 6):
        return None
    totp = pyotp.TOTP(secret, interval=STEP_S)
    t = time.time() if now is None else now
    current = int(t) // STEP_S
    for step in (current, current - 1, current + 1):
        if last_step is not None and step <= last_step:
            continue
        if hmac.compare_digest(totp.at(step * STEP_S), code):
            return step
    return None


def provisioning_uri(secret: str, email: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name=ISSUER)
