import hashlib
import hmac
import time


def sign(subject, expiry, secret):
    body = f"{subject}.{int(expiry)}"
    return body + "." + hmac.new(secret, body.encode(), hashlib.sha256).hexdigest()


def verify(token, secret, now=None):
    if not isinstance(token, str) or len(token) > 512 or not token.isascii():
        return False, None
    try:
        subject, exp, sig = token.rsplit(".", 2)
        expected = sign(subject, int(exp), secret)
        if subject and hmac.compare_digest(expected, token) and int(exp) > (time.time() if now is None else now):
            return True, subject
    except (ValueError, TypeError):
        pass
    return False, None
