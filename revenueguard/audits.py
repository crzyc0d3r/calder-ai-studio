"""Versioned, per-owner RevenueGuard investigations and controller decisions."""
from base64 import b64decode, b64encode
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import re
from urllib.parse import parse_qs
from uuid import uuid4

from psycopg.types.json import Jsonb

from calder import operations, providers, storage, usage
from .analyst import Analyst, catalog
from .investigation import decide, investigate


def sample(with_document=False):
    folder = Path(__file__).with_name("sample")
    names = ["agreement.txt" if with_document else "agreement.csv", "orders.csv", "activity.csv"]
    return [dict(name=name, content=b64encode((folder / name).read_bytes()).decode("ascii"))
            for name in names]


def _text(value, label, minimum, maximum):
    if not isinstance(value, str) or not minimum <= len(value.strip()) <= maximum or re.search(
            r"[\x00-\x08\x0b-\x1f\ud800-\udfff]", value.strip()):
        raise ValueError(f"Enter a {label} of {minimum}–{maximum} characters.")
    return value.strip()


def _read(db, owner, key, revision=None):
    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{32}", key):
        raise ValueError("Choose a saved investigation.")
    row = db.execute("""SELECT payload FROM revenue_investigations
        WHERE owner=%s AND id=%s AND (%s::integer IS NULL OR revision=%s)
        ORDER BY revision DESC LIMIT 1""", (owner, key, revision, revision)).fetchone()
    if not row:
        raise ValueError("Investigation or revision unavailable.")
    return row[0]


def _history(db, owner, case):
    history = db.execute("""SELECT payload->'event' FROM revenue_investigations
        WHERE owner=%s AND id=%s AND revision<=%s ORDER BY revision""",
                         (owner, case["id"], case["revision"]))
    return dict(case, history=[row[0] for row in history])


def get(database, owner, query):
    operations.require_product(owner, "revenueguard")
    operations.require(owner, "product")
    params = parse_qs(query, keep_blank_values=True)
    with storage.connect(database, owner=owner) as db:
        if "id" in params:
            version = params.get("revision", [None])[0]
            if version is not None and not re.fullmatch("[1-9][0-9]{0,8}", version):
                raise ValueError("Choose a valid revision.")
            return _history(db, owner, _read(db, owner, params["id"][0], int(version) if version else None))
        rows = db.execute("""SELECT id, revision, recorded_at, payload->>'title',
            payload->>'status', payload->'total' FROM (
                SELECT DISTINCT ON (id) id, revision, recorded_at, payload
                FROM revenue_investigations WHERE owner=%s ORDER BY id, revision DESC
            ) recent ORDER BY recorded_at DESC""", (owner,))
        cases = [dict(id=key, revision=rev, updated=at.isoformat(), title=title,
                      status=status, total=total) for key, rev, at, title, status, total in rows]
    return dict(cases=cases, sample=sample(), document_sample=sample(True),
                models=catalog(owner), profile_revision=providers.revision())


def _check_revision(case, body):
    if type(body.get("revision")) is not int or case["revision"] != body["revision"]:
        raise ValueError("Another tab changed this investigation. Reopen it to see the latest evidence.")


def _run(database, owner, body):
    title = _text(body.get("title"), "title", 1, 100)
    model = body.get("model")
    if not isinstance(model, str):
        raise ValueError("Choose rules only or a model before starting.")
    analyst = None
    if model:
        analyst = Analyst(owner, model, body.get("confirm_remote"))
        if body.get("watching") and not analyst.profile["local"]:
            raise ValueError("Folder monitoring requires rules only or a local model.")
        providers.check_selection(dict(config=dict(model=True), profile_revision=body.get("profile_revision")))
    operations.guard(owner, dict(action="run", project="revenueguard"))
    started = datetime.now(timezone.utc)
    try:
        report = investigate(body.get("files"), analyst)
    except (TimeoutError, ConnectionError) as exc:
        raise ValueError("The selected model did not respond. Check model availability and try again.") from exc
    finally:
        # Include paid calls on invalid responses and stale evidence races. Never hold a DB
        # connection or lock open during inference.
        if analyst and analyst.calls:
            with storage.connect(database, owner=owner) as db:
                usage.save(db, owner, "revenueguard", "investigation", uuid4().hex, started, analyst.calls)
    fingerprints = {f["name"]: sha256(b64decode(f["content"])).hexdigest() for f in body["files"]}
    return dict(report, title=title, files=list(fingerprints), fingerprints=fingerprints,
                model=analyst.profile["model"] if analyst else "",
                usage=analyst.usage if analyst else usage.report([]))


def _changes(old, new):
    def lines(snapshot):
        return {r["order"]: (r["status"], r["amount"]) for r in snapshot["rows"]}
    before, after = lines(old), lines(new)
    added = len(after.keys() - before.keys())
    removed = len(before.keys() - after.keys())
    changed = sum(before[k] != after[k] for k in before.keys() & after.keys())
    return (f"Orders added {added} · removed {removed} · changed findings {changed}. "
            "Previous decisions apply only to earlier revisions.")


def post(database, owner, body):
    operations.require_product(owner, "revenueguard")
    operations.require(owner, "product")
    action = body.get("action")
    if action not in ("investigate", "dismiss", "restore", "approve"):
        raise ValueError("Unknown investigation action.")
    operations.require(owner, "approve" if action == "approve" else "edit")
    new = "id" not in body
    key = uuid4().hex if new else body["id"]
    case = None
    order = ""
    if action == "investigate":
        if not new:
            with storage.connect(database, owner=owner) as db:
                _check_revision(_read(db, owner, key), body)
        case = _run(database, owner, body)
        note = "Initial evidence"
    else:
        if new:
            raise ValueError("Select an investigation to review.")
        note = _text(body.get("note", ""), "review note", 0 if action == "restore" else 5, 500)
        if action != "approve":
            order = _text(body.get("order"), "work order", 1, 180)
    with storage.connect(database, owner=owner) as db:
        storage.lock(db, "revenue_investigations", str(owner), key)
        revision = 1
        if not new:
            previous = _read(db, owner, key)
            _check_revision(previous, body)
            revision = previous["revision"] + 1
            if case is None:
                case = decide(previous, action, order, note)
            else:
                note = ("Folder updated. " if body.get("watching") else "Evidence replaced. ") + _changes(previous, case)
        now = datetime.now(timezone.utc)
        event = dict(revision=revision, at=now.isoformat(), action=action, order=order,
                     note=note, total=case["total"], actor=getattr(owner, "name", "Local operator"))
        case.update(id=key, revision=revision, updated=event["at"], event=event)
        db.execute("""INSERT INTO revenue_investigations(owner,id,revision,recorded_at,payload)
            VALUES(%s,%s,%s,%s,%s)""", (owner, key, revision, now, Jsonb(case)))
        return _history(db, owner, case)
