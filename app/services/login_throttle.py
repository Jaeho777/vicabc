"""Shared DB-backed login throttling; no plaintext IPs or usernames stored."""

import hashlib
import hmac
from datetime import datetime

from flask import current_app, request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.school import LoginThrottle


def begin_attempt(username):
    key = hmac.new(
        current_app.secret_key.encode(),
        f"{request.remote_addr}\0{username.lower()}".encode(),
        hashlib.sha256,
    ).hexdigest()
    now = datetime.utcnow()
    for attempt in range(2):
        record = db.session.execute(
            select(LoginThrottle).where(LoginThrottle.key == key).with_for_update()
        ).scalar_one_or_none()
        if record is None:
            record = LoginThrottle(key=key, window_started_at=now, attempts=0)
            db.session.add(record)
            try:
                db.session.flush()
            except IntegrityError:
                db.session.rollback()
                if attempt == 1:
                    raise
                continue
        elapsed = (now - record.window_started_at).total_seconds()
        if elapsed >= 900:
            record.window_started_at, record.attempts = now, 0
        if record.attempts >= 5:
            return record, max(1, int(900 - elapsed))
        record.attempts += 1
        return record, 0
