"""Staff sign-in for the panel and the staff API (HTTP Basic, one account from settings)."""

import secrets

from fastapi import Depends, HTTPException
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from app.config import settings

_basic = HTTPBasic(realm="Agent panel")


def staff(creds: HTTPBasicCredentials = Depends(_basic)) -> str:
    s = settings()
    ok = (
        bool(s.panel_user and s.panel_password)
        and secrets.compare_digest(creds.username, s.panel_user)
        and secrets.compare_digest(creds.password, s.panel_password)
    )
    if not ok:
        raise HTTPException(401, "Sign in required", headers={"WWW-Authenticate": 'Basic realm="Agent panel"'})
    return creds.username
