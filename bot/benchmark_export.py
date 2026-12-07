"""Opt-in regression fixtures from direct, athlete-corrected submissions."""

import hashlib
import hmac
import os
import re


def settings(db, uid):
    pref = db.execute(
        "SELECT mode,revision FROM benchmark_preferences WHERE uid=%s", (uid,)
    ).fetchone()
    clips = db.execute(
        """SELECT c.mid AS id,c.sent,c.exercise,c.count, g.mid IS NOT NULL AS selected
           FROM benchmark_candidates c LEFT JOIN benchmark_selections g USING(mid)
           WHERE c.uid=%s ORDER BY c.corrected_at DESC,c.mid DESC""",
        (uid,),
    ).fetchall()
    return {**(pref or {"mode": "off", "revision": 0}), "clips": clips}


class StaleConsent(ValueError):
    pass


def save(db, uid, payload):
    if not isinstance(payload, dict) or payload.keys() != {"mode", "ids", "revision"}:
        raise ValueError("Invalid preference")
    mode, ids, revision = payload["mode"], payload["ids"], payload["revision"]
    if (
        mode not in ("all", "off", "selected")
        or type(revision) is not int
        or revision < 0
        or not isinstance(ids, list)
        or any(type(i) is not int or not 0 < i < 2**52 for i in ids)
        or len(set(ids)) != len(ids)
        or (ids and mode != "selected")
    ):
        raise ValueError("Invalid preference")
    with db.transaction():
        db.execute(
            "INSERT INTO benchmark_preferences(uid) VALUES (%s) ON CONFLICT DO NOTHING",
            (uid,),
        )
        pref = db.execute(
            "SELECT revision FROM benchmark_preferences WHERE uid=%s FOR UPDATE", (uid,)
        ).fetchone()
        if pref["revision"] != revision:
            raise StaleConsent()
        db.execute(
            """DELETE FROM benchmark_selections g USING sets s
                      WHERE s.mid=g.mid AND s.uid=%s""",
            (uid,),
        )
        if ids:
            inserted = db.execute(
                """INSERT INTO benchmark_selections(mid)
                      SELECT mid FROM benchmark_candidates WHERE uid=%s AND mid=ANY(%s)""",
                (uid, ids),
            )
            if inserted.rowcount != len(ids):
                raise ValueError("Unavailable selection")
        db.execute(
            "UPDATE benchmark_preferences SET mode=%s,revision=revision+1 WHERE uid=%s",
            (mode, uid),
        )


def authorized(headers):
    expected = os.getenv("BENCHMARK_READER_SHA256", "")
    if not re.fullmatch(r"[a-f0-9]{64}", expected) or len(headers) != 1:
        return False
    token = re.fullmatch(r"Bearer ([a-f0-9]{64})", headers[0])
    return bool(
        token
        and hmac.compare_digest(hashlib.sha256(token[1].encode()).hexdigest(), expected)
    )


def eligible(db, digest=None):
    fields = "c.file_id," if digest is not None else ""
    query = f"""SELECT {fields} c.sha256,c.exercise,c.count
        FROM benchmark_candidates c JOIN benchmark_preferences p USING(uid)
        LEFT JOIN benchmark_selections g USING(mid)
        WHERE (p.mode='all' OR (p.mode='selected' AND g.mid IS NOT NULL))"""
    if digest is not None:
        return db.execute(query + " AND c.sha256=%s", (digest,)).fetchone()
    return db.execute(query + " ORDER BY c.corrected_at DESC,c.mid DESC").fetchall()
