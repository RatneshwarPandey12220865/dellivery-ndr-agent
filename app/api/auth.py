"""Ops console protection: HTTP Basic auth when OPS_PASSWORD is set (any username).

The console shows customer names and conversations, so a deployed instance must set OPS_PASSWORD.
The customer chat (protected by its unguessable conversation link) and the graders' eval hooks
do not use this.
"""
import os
import secrets

from fastapi import Depends, HTTPException
from fastapi.security import HTTPBasic, HTTPBasicCredentials

_basic = HTTPBasic(auto_error=False)


def require_ops(creds: HTTPBasicCredentials | None = Depends(_basic)) -> str:
    password = os.getenv("OPS_PASSWORD", "")
    if not password:
        return creds.username if creds and creds.username else "desk"
    if creds and secrets.compare_digest(creds.password.encode(), password.encode()):
        return creds.username or "desk"
    raise HTTPException(401, "Sign in to the NDR desk", headers={"WWW-Authenticate": 'Basic realm="NDR desk"'})
