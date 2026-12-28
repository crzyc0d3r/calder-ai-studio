"""Immutable source revisions, disk-backed exact and multi-probe vector search, online ranking."""
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from functools import lru_cache
from hashlib import blake2s, sha256
import json
import math
from random import Random
import re
from secrets import token_hex
import sqlite3
import struct

from . import evidence, learning, operations
from .evaluation import tokens

OFFLINE = "signed-subword-384-v1"
SCHEMA = """
CREATE TABLE IF NOT EXISTS library_docs(
 owner TEXT,project TEXT,id TEXT,rev INTEGER,epoch INTEGER,digest TEXT,title TEXT,body TEXT,
 model TEXT,chunks INTEGER,created TEXT,PRIMARY KEY(owner,project,id,rev));
CREATE TABLE IF NOT EXISTS library_chunks(
 owner TEXT,project TEXT,id TEXT,rev INTEGER,start INTEGER,stop INTEGER,key TEXT,
 PRIMARY KEY(owner,project,id,rev,start));
CREATE TABLE IF NOT EXISTS library_vectors(
 owner TEXT,project TEXT,model TEXT,key TEXT,vector BLOB,PRIMARY KEY(owner,project,model,key));
CREATE INDEX IF NOT EXISTS library_chunks_vector ON library_chunks(owner,project,key,id,rev,start);
CREATE TABLE IF NOT EXISTS library_lsh(
 owner TEXT,project TEXT,model TEXT,bucket INTEGER,key TEXT,
 PRIMARY KEY(owner,project,model,bucket,key)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS library_lsh_keys ON library_lsh(owner,project,model,key) WHERE bucket<256;
CREATE TABLE IF NOT EXISTS library_lsh_ready(scope TEXT,model TEXT,PRIMARY KEY(scope,model));
CREATE TABLE IF NOT EXISTS library_queries(
 scope TEXT,id TEXT PRIMARY KEY,epoch INTEGER,generation INTEGER,question TEXT,candidates TEXT);
CREATE TABLE IF NOT EXISTS library_model(
 scope TEXT PRIMARY KEY,generation INTEGER,weights TEXT);
CREATE TABLE IF NOT EXISTS library_reviews(
 scope TEXT,generation INTEGER,query TEXT UNIQUE,id TEXT,rating INTEGER,correction TEXT,note TEXT,
 prior_loss REAL,loss REAL,prior_rank INTEGER,rank INTEGER,created TEXT,PRIMARY KEY(scope,generation));
"""


def _now():
    return datetime.now(timezone.utc).isoformat()


def _hash(*parts):
    return sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def _string(value, size, minimum=1):
    if not isinstance(value,str) or "\0" in value or not minimum <= len(value.strip()) <= size:
        raise ValueError(f"Use between {minimum} and {size} characters for each field.")
    return value.strip()


def _blocks(text):
    start = 0
    while start < len(text):
        end = min(len(text), start+1000)
        if end < len(text):
            cut = max(text.rfind(split, start+550, end) for split in ("\n", ". ", " "))
            if cut >= 0:
                end = cut+1
        yield start, end
        start = end


def _vector(text):
    """Signed feature hashing, combining word matches and character trigrams."""
    vector = [0.] * 384
    for word in sorted(tokens(text)):
        padded = "^"+word+"$"
        for i in range(-1,len(padded)-2):
            feature = "w"+word if i == -1 else "t"+padded[i:i+3]
            h = int.from_bytes(blake2s(feature.encode(),digest_size=4).digest(),"little")
            vector[h % 384] += (1 if h < 2**31 else -1) * (1 if i == -1 else .24)
    norm = math.sqrt(sum(x*x for x in vector)) or 1
    return [x/norm for x in vector]


@lru_cache(maxsize=4)
def _planes(dimensions):
    """Fixed sparse random projections. A sign bit partitions the unit sphere."""
    rng = Random("calder-lsh-v1:"+str(dimensions))
    result = []
    for _ in range(64):
        plane = []
        for i in range(dimensions):
            sample = rng.random()
            if sample < 1/6 or sample > 5/6:
                plane.append((i,-1 if sample < .5 else 1))
        result.append(plane)
    return result


def _buckets(vector):
    """Pack eight independent eight-bit signatures into disjoint SQL bucket ranges."""
    keys = [i<<8 for i in range(8)]
    for bit,plane in enumerate(_planes(len(vector))):
        if sum(vector[i]*sign for i,sign in plane)>0:
            keys[bit//8] |= 1 << (bit%8)
    return keys


def _unpack(blob):
    return struct.unpack(f"<{len(blob)//4}f",blob)


def _scope(lab,owner,project):
    if not isinstance(project,str) or project not in lab.projects:
        raise ValueError("Choose a project.")
    operations.guard(owner,dict(action="preview",project=project))
    operations.require(owner,"memory")


class Index:
    def __init__(self,db,owner,project):
        self.db,self.owner,self.project = db,owner,project
        self.scope = (owner,project)
        self.policy = _hash(owner,project,sorted((getattr(owner,"docs",None) or {}).get(project,["*"])))
        db.row_factory = sqlite3.Row
        db.executescript(SCHEMA)

    def heads(self,*,sizes=True):
        length = "length(body)" if sizes else "0"
        rows = self.db.execute(f"""SELECT id,rev,epoch,digest,title,model,chunks,created,{length} AS size
            FROM library_docs AS d WHERE owner=? AND project=? AND rev=(
              SELECT MAX(rev) FROM library_docs WHERE owner=d.owner AND project=d.project AND id=d.id)
            ORDER BY id""",self.scope)
        return operations.documents(self.owner,self.project,[dict(r) for r in rows])

    def model(self):
        row = self.db.execute("SELECT generation,weights FROM library_model WHERE scope=?", (self.policy,)).fetchone()
        return (row[0],json.loads(row[1])) if row else (0,{})

    def status(self):
        heads = self.heads()
        summary = dict(self.db.execute("""SELECT COUNT(*) AS reviews,
            COUNT(CASE WHEN rating=1 THEN 1 END) AS accepted,
            COUNT(CASE WHEN correction<>'' THEN 1 END) AS corrected, AVG(loss) AS loss,
            AVG(prior_loss) AS prior_loss, COUNT(rank) AS labeled,
            AVG(CASE WHEN prior_rank=0 THEN 0 ELSE 1.0/prior_rank END) AS prior_mrr,
            AVG(1.0/rank) AS mrr FROM library_reviews WHERE scope=?""",
            (self.policy,)).fetchone())
        recent = self.db.execute("""SELECT r.id,r.rating,r.correction,r.note,r.created,q.question
            FROM library_reviews r JOIN library_queries q ON q.id=r.query
            WHERE r.scope=? ORDER BY r.generation DESC LIMIT 5""",(self.policy,))
        return dict(docs=heads,chunks=sum(h["chunks"] for h in heads),training=summary,
                    recent=[dict(r) for r in recent],editable=operations.allow(self.owner,"edit"),
                    neural=evidence.capabilities()["neural"] if operations.allow(self.owner,"model") else "")

    def history(self,key):
        if not any(h["id"]==key for h in self.heads()):
            raise ValueError("Source unavailable.")
        rows = self.db.execute("""SELECT rev,epoch,title,created,model,chunks,digest,length(body) AS size
            FROM library_docs WHERE owner=? AND project=? AND id=? ORDER BY rev DESC LIMIT 100""",(*self.scope,key))
        return dict(history=[dict(r) for r in rows])

    def read(self,key,rev):
        if type(rev) is not int or not any(h["id"]==key for h in self.heads()):
            raise ValueError("Source unavailable.")
        row = self.db.execute("""SELECT id,rev,title,body AS text FROM library_docs
            WHERE owner=? AND project=? AND id=? AND rev=?""",(*self.scope,key,rev)).fetchone()
        if not row:
            raise ValueError("Revision unavailable.")
        return dict(row)

    def upsert(self,docs,neural,seed=False):
        if not isinstance(docs,list) or not 1 <= len(docs) <= 128:
            raise ValueError("Add up to 128 documents per batch.")
        heads = {h["id"]:h for h in self.heads()}
        model = evidence.capabilities()["neural"] if neural else ""
        if neural and (not model or model==OFFLINE):
            raise ValueError("A local embedding model is required.")
        seen,changes,pending,legacy = set(),[],{},{}
        total = sum(h["size"] for h in heads.values())
        old_count = 0
        for doc in docs:
            if not isinstance(doc,dict):
                raise ValueError("Each source needs an ID, title and text.")
            key = _string(doc.get("id"),96)
            if not re.fullmatch(r"[\w][\w.:-]*",key) or key=="case:live" or key in seen:
                raise ValueError("Use unique IDs with letters, numbers, underscores, dashes, periods or colons.")
            seen.add(key)
            if not operations.documents(self.owner,self.project,[dict(id=key)]):
                raise ValueError("This document is outside your access policy.")
            title = _string(doc.get("title"),200)
            text = _string(doc.get("text"),100000)
            old = heads.get(key,{})
            digest = _hash(title,text)
            if digest==old.get("digest") and (not neural or model==old.get("model")):
                continue
            if seed and old and digest!=old["digest"]:
                raise ValueError(f"{key} differs from your saved version. Review the document before replacing it.")
            rev = old.get("rev",0)
            if not seed and (type(doc.get("base",0)) is not int or rev!=doc.get("base",0)):
                raise ValueError("Source changed. Open its current version before editing.")
            total += len(text)-old.get("size",0)
            blocks = []
            for start,stop in _blocks(text):
                passage = title+"\n"+text[start:stop]
                code = _hash(passage)
                blocks.append((start,stop,code))
                for engine in [OFFLINE]+([model] if neural else []):
                    params = (*self.scope,engine,code)
                    found = self.db.execute("""SELECT 1 FROM library_lsh
                        WHERE owner=? AND project=? AND model=? AND key=? AND bucket<256""",params).fetchone()
                    if not found:
                        found = self.db.execute("""SELECT vector FROM library_vectors
                            WHERE owner=? AND project=? AND model=? AND key=?""",params).fetchone()
                        if found:
                            legacy[engine,code] = found[0]
                    if found or (engine,code) in pending:
                        old_count += 1
                    else:
                        pending[engine,code] = passage
            changes.append((key,rev+1,digest,title,text,blocks))
        if total > 2_000_000 or len(seen | set(heads)) > 1024:
            raise ValueError("Limit this library to 1,024 documents and two million current characters.")
        if not changes:
            return dict(changed=0,computed=0,reused=0)
        remote = [k for k in pending if k[0]!=OFFLINE]
        if len(remote)>256:
            raise ValueError("Index at most 256 new neural passages per batch.")
        vectors = {k:_vector(passage) for k,passage in pending.items() if k[0]==OFFLINE}
        if remote:
            vectors.update(zip(remote,evidence.embed(["search_document: "+pending[k] for k in remote]),strict=True))
        packed = {k:struct.pack(f"<{len(v)}f",*v) for k,v in vectors.items()}
        signatures = {k:_buckets(_unpack(v)) for k,v in (packed|legacy).items()}
        # Expensive work completes before taking the write lock. Reject competing edits.
        self.db.execute("BEGIN IMMEDIATE")
        if heads != {h["id"]:h for h in self.heads()}:
            raise ValueError("Another edit finished first. Refresh your library.")
        epoch = self.db.execute("SELECT COALESCE(MAX(epoch),0)+1 FROM library_docs WHERE owner=? AND project=?",
                                self.scope).fetchone()[0]
        for (engine,code),blob in packed.items():
            self.db.execute("INSERT OR IGNORE INTO library_vectors VALUES(?,?,?,?,?)",
                            (*self.scope,engine,code,blob))
        for (engine,code),keys in signatures.items():
            self._postings(engine,code,keys)
        for key,rev,digest,title,text,blocks in changes:
            self.db.execute("INSERT INTO library_docs VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                            (*self.scope,key,rev,epoch,digest,title,text,model,len(blocks),_now()))
            self.db.executemany("INSERT INTO library_chunks VALUES(?,?,?,?,?,?,?)",
                                [(*self.scope,key,rev,*block) for block in blocks])
        return dict(changed=len(changes),computed=len(vectors),reused=old_count)

    def _postings(self,engine,code,keys):
        self.db.executemany("INSERT OR IGNORE INTO library_lsh VALUES(?,?,?,?,?)",
                            [(*self.scope,engine,k,code) for k in keys])

    def _backfill(self,engine,heads):
        """Upgrade old libraries once per access policy, without another embedding call."""
        marker = (self.policy,engine)
        if self.db.execute("SELECT 1 FROM library_lsh_ready WHERE scope=? AND model=?",marker).fetchone():
            return
        for h in heads:
            rows = self.db.execute("""SELECT DISTINCT v.key,v.vector FROM library_chunks c
                JOIN library_vectors v USING(owner,project,key)
                WHERE c.owner=? AND c.project=? AND c.id=? AND c.rev=? AND v.model=?
                AND NOT EXISTS (SELECT 1 FROM library_lsh l WHERE l.owner=c.owner AND l.project=c.project
                    AND l.model=v.model AND l.key=c.key AND l.bucket<256)""",
                (*self.scope,h["id"],h["rev"],engine))
            for key,blob in rows.fetchall():
                self._postings(engine,key,_buckets(_unpack(blob)))
        self.db.execute("INSERT OR IGNORE INTO library_lsh_ready VALUES(?,?)",marker)

    def _candidates(self,heads,engine,query,limit):
        self._backfill(engine,heads)
        keys = _buckets(query)
        # Probe each exact signature and all Hamming distance one neighbors.
        probes = [k^delta for k in keys for delta in (0,1,2,4,8,16,32,64,128)]
        active = {h["id"]:h["rev"] for h in heads}
        sql = """SELECT l.bucket,c.id,c.rev,c.start FROM library_lsh l
            JOIN library_chunks c INDEXED BY library_chunks_vector USING(owner,project,key)
            WHERE l.owner=? AND l.project=? AND l.model=? AND l.bucket IN ("""
        votes = defaultdict(int)
        for bucket,key,rev,start in self.db.execute(sql+",".join("?" for _ in probes)+")",
                                                     (*self.scope,engine,*probes)):
            if active.get(key)==rev:
                votes[key,start] += 3 if bucket in keys else 1
        starts = defaultdict(list)
        for key,start in sorted(votes,key=lambda k:(-votes[k],k))[:max(48,8*limit)]:
            starts[key].append(start)
        return starts

    def search(self,question,neural=False,limit=8,record=True,mode="exact"):
        if mode not in ("exact","lsh"):
            raise ValueError("Select exact or lsh search.")
        question = _string(question,320,2)
        heads = self.heads(sizes=False)
        generation,weights = self.model()
        if not heads:
            raise ValueError("Index project documents or add a source first.")
        engine = evidence.capabilities()["neural"] if neural else OFFLINE
        if neural and (not engine or engine==OFFLINE or any(h["model"]!=engine for h in heads)):
            raise ValueError("Index all active documents with the configured embedding model first.")
        query = evidence.embed(["search_query: "+question])[0] if neural else _vector(question)
        candidates = self._candidates(heads,engine,query,limit) if mode=="lsh" else None
        references = evidence.references(question)
        scanned = 0
        words = tokens(question)
        matches = []
        for h in heads:
            params = (*self.scope,h["id"],h["rev"],engine)
            sql = """SELECT c.start,substr(d.body,c.start+1,c.stop-c.start) AS text,v.vector
                FROM library_chunks c JOIN library_docs d USING(owner,project,id,rev)
                JOIN library_vectors v USING(owner,project,key)
                WHERE c.owner=? AND c.project=? AND c.id=? AND c.rev=? AND v.model=?"""
            if candidates is not None and h["id"].upper() not in references:
                starts = candidates.get(h["id"])
                if not starts:
                    continue
                sql += " AND c.start IN ("+",".join("?" for _ in starts)+")"
                params += tuple(starts)
            rows = self.db.execute(sql,params)
            best = None
            for start,text,packed in rows:
                scanned += 1
                if len(packed)!=4*len(query):
                    raise ValueError("The embedding dimension changed. Use a new model ID and reindex.")
                values = _unpack(packed)
                similarity = max(0,min(1,sum(a*b for a,b in zip(query,values))))
                common = words & tokens(h["title"]+" "+text+" "+h["id"])
                if not common and (not neural or similarity<.55):
                    continue
                lexical = len(common)/max(1,len(words))
                title = len(words & tokens(h["title"]))/max(1,len(words))
                prior = .5*similarity+.4*lexical+.1*title
                candidate = dict(id=h["id"],title=h["title"],rev=h["rev"],start=start,text=text,
                                 cosine=similarity,coverage=lexical,heading=title,prior=prior)
                if best is None or prior>best["prior"]:
                    best = candidate
            if best:
                best["score"] = self.score(weights,question,best)
                matches.append(best)
        hits = evidence.guard(question,sorted(matches,key=lambda h:-h["score"]),limit)
        baseline = evidence.guard(question,sorted(matches,key=lambda h:-h["prior"]),limit)
        query_id = None
        epoch = max(h["epoch"] for h in heads)
        if record and hits:
            query_id = token_hex(12)
            ranks = {h["id"]:i for i,h in enumerate(baseline,1)}
            candidates = [{k:h[k] for k in ("id","rev","prior","cosine","coverage","heading")} |
                          dict(rank=ranks.get(h["id"])) for h in hits]
            self.db.execute("INSERT INTO library_queries VALUES(?,?,?,?,?,?)",
                            (self.policy,query_id,epoch,generation,question,json.dumps(candidates)))
        return dict(hits=hits,query=query_id,engine=engine,version=epoch,generation=generation,
                    mode=mode,scanned=scanned,passages=sum(h["chunks"] for h in heads))

    @staticmethod
    def features(question,h):
        shared = {k:h[k] * .4 for k in ("cosine","coverage","heading")}
        return learning.features(question,f'{h["id"]}@{h["rev"]}',shared), 4*(h["prior"]-.4)

    def score(self,weights,question,h):
        return learning.predict(weights,*self.features(question,h))

    def feedback(self,body):
        key = _string(body.get("query"),24,24)
        rating = body.get("rating")
        correction = _string(body.get("correction",""),96,0)
        note = _string(body.get("note",""),500,0)
        if type(rating) is not int or rating not in (-1,1) or (correction and rating!= -1):
            raise ValueError("Accept or reject a result. Optionally nominate a better result on rejection.")
        self.db.execute("BEGIN IMMEDIATE")
        row = self.db.execute("SELECT * FROM library_queries WHERE scope=? AND id=?",(self.policy,key)).fetchone()
        generation,weights = self.model()
        if (not row or row["generation"]!=generation or
                row["epoch"]!=max((h["epoch"] for h in self.heads()),default=0)):
            raise ValueError("Search again to rate the latest results.")
        candidates = json.loads(row["candidates"])
        ids = [c["id"] for c in candidates]
        target = body.get("id")
        if target not in ids or (correction and (correction not in ids or correction==target)):
            raise ValueError("Choose distinct sources returned by this search.")
        positive = target if rating>0 else correction
        examples = [(*self.features(row["question"],c),int(c["id"]==positive))
                    for c in candidates if c["id"] in (target,correction)]
        new,loss = learning.update(weights,examples)
        _,prior_loss = learning.update({},examples)
        rank = ids.index(positive)+1 if positive else None
        baseline = candidates[rank-1]["rank"] if rank else None
        # Outside the baseline cutoff gets zero reciprocal rank.
        self.db.execute("INSERT INTO library_reviews VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (self.policy,generation+1,key,target,rating,correction,note,prior_loss,loss,
             baseline or (0 if rank else None),rank,_now()))
        self.db.execute("""INSERT INTO library_model VALUES(?,?,?) ON CONFLICT(scope)
            DO UPDATE SET generation=excluded.generation,weights=excluded.weights""",
            (self.policy,generation+1,json.dumps(new)))


def handle(lab,owner,body):
    if not isinstance(body,dict):
        raise ValueError("Pass a library request.")
    project,action = body.get("project"),body.get("action")
    _scope(lab,owner,project)
    neural = body.get("neural",False)
    if type(neural) is not bool:
        raise ValueError("Choose true or false for local embeddings.")
    if neural:
        operations.require(owner,"model")
    with closing(sqlite3.connect(lab.database,timeout=6)) as db,db,operations.bind(owner):
        index = Index(db,owner,project)
        if action=="status":
            result = index.status()
        elif action=="history":
            result = index.history(body.get("id"))
        elif action=="read":
            result = index.read(body.get("id"),body.get("rev"))
        elif action=="search":
            operations.guard(owner,dict(action="run",project=project))
            result = index.search(body.get("question"),neural,mode=body.get("mode","exact"))
        elif action in ("upsert","seed","feedback"):
            operations.require(owner,"edit")
            if action=="feedback":
                index.feedback(body)
                result = index.status()
            else:
                operations.guard(owner,dict(action="run",project=project))
                docs = body.get("docs")
                if action=="seed":
                    from .lab import sample
                    source = lab.capture(owner,project,None) if lab.capture else sample(project,None)
                    docs = operations.documents(owner,project,source["docs"])
                change = index.upsert(docs,neural,action=="seed")
                result = dict(index.status(),change=change)
            operations._audit(owner,"library."+action,project)
        else:
            raise ValueError("Choose a library action.")
        return operations.protect(owner,result)


def snapshot(lab,owner,project,question):
    """Designer reserves the run. Freeze retrieved passages, never call a model here."""
    _scope(lab,owner,project)
    with closing(sqlite3.connect(lab.database,timeout=6)) as db:
        index = Index(db,owner,project)
        db.execute("BEGIN")
        result = index.search(question,record=False,limit=12)
        if not result["hits"]:
            raise ValueError("No indexed passages support this question. Check the source IDs.")
        docs = [{k:h[k] for k in ("id","title","text")} for h in result["hits"]]
        return dict(docs=docs,facts="",version=result["version"],checks=[])
