"""Local, version-aware working memory. Notes influence routing, never answer labels."""
from collections import defaultdict
from . import learning
from datetime import datetime, timezone
from math import exp
import json
import os
import re

from .evaluation import tokens, polarity, numbers
from . import operations
from .memory import Memory


ENTITY = re.compile(r"\b(?:[A-Z]{1,7}(?:-\w+)*-\d[\w-]*|(?:Hotel|Order|PO|Invoice|Site) +\d+|[A-Z][a-z]+(?: [A-Z][a-z]+){1,3})\b")
NEGATORS = {"never","cannot","not","no","denied","without","forbidden","prohibited"}
DIM = 100


def now():
    return datetime.now(timezone.utc).isoformat()


def _age(date):
    return max(0, (datetime.now(timezone.utc)-datetime.fromisoformat(date)).total_seconds()/86400)


def related(a,b):
    x, y = tokens(a),tokens(b)
    return len(x & y)/max(1,len(x | y))


def entities(s):
    return {re.sub(r"\s+", " ", m[0]) for m in ENTITY.finditer(s)}


def conflict(a,b):
    # Only flag a potential disagreement, never silently resolve or replace a fact.
    x,y = a["text"],b["text"]
    changed = (numbers(x) and numbers(y) and numbers(x)!=numbers(y)) or polarity(x)!=polarity(y)
    if not changed:
        return False
    common = bool(entities(x)&entities(y)) or bool(a["source"] and a["source"]==b["source"])
    left,right = [tokens(t)-numbers(t)-NEGATORS for t in (x,y)]
    return common and len(left & right)/max(1,min(len(left),len(right)))>=.6


def _vectors(db,owner,project,notes,query):
    from .evidence import embed
    model=os.getenv("CALDER_EMBED_MODEL")
    if not model:
        raise ValueError("Configure CALDER_EMBED_MODEL to use semantic memory.")
    scope = (owner, project, model, [note["id"] for note in notes])
    cached = {row[0] for row in db.execute("""
        SELECT id FROM designer_vectors
        WHERE owner=%s AND project=%s AND model=%s AND id=ANY(%s::text[])""", scope)}
    new = [note for note in notes if note["id"] not in cached]
    query_vector,*vectors = embed(["search_query: "+query]+["search_document: "+n["text"][:1200] for n in new])
    if new:
        with db.cursor() as cursor:
            cursor.executemany("""INSERT INTO designer_vectors VALUES (%s,%s,%s,%s,%s::vector)
                               ON CONFLICT DO NOTHING""",
                               [(owner,project,n["id"],model,json.dumps(v,allow_nan=False))
                                for n,v in zip(new,vectors,strict=True)])
    result = {}
    # Notes are immutable. Search only the exact versions visible at this checkpoint.
    for key,score in db.execute("""
        SELECT id,CASE WHEN vector_dims(vector)=%s
                       THEN -(vector <#> %s::vector) END AS similarity
        FROM designer_vectors WHERE owner=%s AND project=%s AND model=%s AND id=ANY(%s::text[])
        ORDER BY similarity DESC""", (len(query_vector), json.dumps(query_vector,allow_nan=False), *scope)):
        if score is None:
            raise ValueError("The embedding dimension changed. Use a new model ID and reindex.")
        result[key] = round(score,5)
    return result


def rating(db,owner,project,run,value):
    if type(value) is not int or value not in (-1,1):
        raise ValueError("Choose helpful or unhelpful.")
    if run["status"]!="answered":
        raise ValueError("Rate a finished answer.")
    db.execute("""INSERT INTO designer_feedback VALUES(%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT(owner,project,run) DO UPDATE SET rating=excluded.rating,created=excluded.created""",
        (owner,project,run["id"],now(),value,run["question"],run["method"],json.dumps(run["cited"])))


def inspect(db,owner,project,query="",*,semantic=False,as_of=None):
    Memory(db,owner,project)
    if not isinstance(query,str) or len(query)>320:
        raise ValueError("Use up to 320 characters for memory search.")
    if semantic:
        operations.require(owner,"model")
    if as_of is not None and (type(as_of) is not int or as_of<1):
        raise ValueError("Invalid memory checkpoint.")
    rows=db.execute("""SELECT seq,id,kind,item_key,version,created,operation,body,source
        FROM calder_memory_journal WHERE owner=%s AND project=%s AND (%s::bigint IS NULL OR seq<=%s)
        ORDER BY seq DESC LIMIT 500""",(owner,project,as_of,as_of))
    keys=set()
    active=[]
    history=[]
    for seq,uid,kind,key,version,created,op,body,source in rows:
        history.append(dict(seq=seq,id=uid,kind=kind,key=key,version=version,created=created,
                            operation=op,text=(body or "")[:300],source=source))
        if (kind,key) in keys:
            continue
        keys.add((kind,key))
        if op=="forget" or len(active)>=DIM:
            continue
        age=_age(created)
        active.append(dict(history[-1],text=body,entities=sorted(entities(body))[:10],
                           freshness=round(exp(-age/45),3),conflicts=[]))
    if semantic and active and query.strip():
        similarity=_vectors(db,owner,project,active,query)
    else:
        similarity={}
    graph=defaultdict(list)
    conflicts=[]
    for i,n in enumerate(active):
        for entity in n["entities"]:
            graph[entity].append(n["id"])
        if n["kind"]=="episodic" or n["source"].startswith("digest:"):
            continue
        for m in active[:i]:
            if m["kind"]!=n["kind"] or m["source"].startswith("digest:"):
                continue
            if conflict(n,m):
                conflicts.append([n["id"],m["id"]])
                n["conflicts"].append(m["id"])
                m["conflicts"].append(n["id"])
    for n in active:
        n["similarity"]=similarity.get(n["id"])
        lexical=related(query,n["text"]) if query else 1
        match=max(lexical,.8*max(0,n["similarity"] or 0))
        # A routing heuristic, not a calibrated probability of truth.
        n["confidence"]=round((.55+.2*bool(n["source"])+.25*n["freshness"])*(.4 if n["conflicts"] else 1),3)
        n["score"]=round(match*(.82+.18*n["confidence"]),4)
    active.sort(key=lambda n:-n["score"])
    patterns=[]
    if not as_of:
        for when,vote,q,method,sources in db.execute("""SELECT created,rating,question,method,sources
              FROM designer_feedback WHERE owner=%s AND project=%s ORDER BY created DESC LIMIT 100""",(owner,project)):
            overlap=related(q,query) if query else 1
            if overlap<.25:
                continue
            weight=vote*overlap*exp(-_age(when)/45)
            patterns.append(dict(question=q,rating=vote,method=method,sources=json.loads(sources),weight=round(weight,3)))
    best,training=learning.route(query,[(p["question"],p["method"],p["rating"]) for p in reversed(patterns)])
    directive=next((re.search(r"\bsearch=(lexical|hybrid|dense|graph)\b",n["text"])[1] for n in active
                    if n["kind"]=="procedural" and not n["conflicts"] and n["score"]>.04
                    and re.search(r"\bsearch=(lexical|hybrid|dense|graph)\b",n["text"])),None)
    return dict(active=active,history=history,entities=graph,conflicts=conflicts,
                preferred=directive or best,patterns=patterns[:10],training=training)


def consolidate(db,owner,project,ids):
    if not isinstance(ids,list) or not 2<=len(ids)<=12 or any(not isinstance(s,str) for s in ids):
        raise ValueError("Select two to twelve related notes.")
    rows=[n for n in inspect(db,owner,project)["active"] if n["id"] in ids]
    if len(rows)!=len(ids) or any(n["conflicts"] for n in rows):
        raise ValueError("Resolve conflicting or outdated notes first.")
    sentences=[]
    for n in rows:
        for sentence in re.split(r"(?<=[.?!])\s+|\n+",n["text"]):
            if sentence.strip() and all(related(t,sentence)<.82 for t in sentences):
                sentences.append(sentence.strip()[:330])
                break
    if not sentences:
        raise ValueError("No statements to consolidate.")
    return Memory(db,owner,project).remember("semantic","\n".join(sentences),"digest:"+",".join(ids))
