"""Immutable source revisions, exact and indexed vector search, online ranking."""
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from hashlib import blake2s, sha256
import json
import math
from random import Random
import re
from secrets import token_hex
from struct import pack, unpack

from psycopg import sql
from psycopg.rows import dict_row

from . import evidence, learning, lmstudio, operations, storage
from .evaluation import tokens

OFFLINE = "signed-subword-384-v1"
SEARCH_MODES = ("exact", "lsh", "hnsw", "diskann")
INDEX_DIMS = (384, 768)


def default_mode():
    mode = storage._get("CALDER_LIBRARY_SEARCH", "exact")
    if mode not in SEARCH_MODES:
        raise ValueError("Set CALDER_LIBRARY_SEARCH to exact, lsh, hnsw or diskann.")
    return mode


def _ann_query(mode, dimensions):
    """Use the expression indexed by the requested access method, in ascending distance order."""
    if dimensions not in INDEX_DIMS:
        raise ValueError("Indexed search supports 384 or 768 dimensions. Choose Exact or LSH for this model.")
    size = sql.Literal(dimensions)
    if mode == "hnsw":
        field = sql.SQL("v.vector::vector({})").format(size)
    elif mode == "diskann":
        field = sql.Identifier("v", f"disk_{dimensions}")
    else:
        raise ValueError("Select HNSW or DiskANN.")
    # Test membership before LIMIT. Revisions and access policies may select
    # only a handful of the vectors sharing an index with other workspaces.
    return sql.SQL("""
        SELECT v.key FROM library_vectors v
        WHERE v.owner=%s AND v.project=%s AND v.model=%s AND vector_dims(v.vector)={}
          AND (v.key IN (
              SELECT c.key FROM library_chunks c
              JOIN unnest(%s::text[], %s::bigint[]) AS active(id,rev) USING(id,rev)
              WHERE c.owner=%s AND c.project=%s
          )) IS TRUE
        ORDER BY {} <#> %s::vector LIMIT %s
    """).format(size, field)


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


def _float32(values):
    """Use pgvector's single precision for repeatable projection signatures."""
    spec = f"<{len(values)}f"
    return unpack(spec, pack(spec, *values))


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
        # Bind this exact document allowlist only for the current transaction.
        db.execute("""SELECT set_config('calder.library_owner', %s, true),
                             set_config('calder.library_scope', %s, true)""", (str(owner), self.policy))

    def _records(self, sql, params):
        with self.db.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(sql, params).fetchall()

    def _latest(self, *, sizes=True):
        length = "length(d.body)" if sizes else "0"
        rows = self._records(f"""SELECT DISTINCT ON (d.id)
            d.id,d.rev,greatest(d.epoch,s.epoch) AS epoch,d.digest,d.title,
            coalesce(s.model,d.model,'') AS model,d.chunks,d.created,{length} AS size,
            s.managed,coalesce(s.active,true) AS active
            FROM library_docs d LEFT JOIN library_sources s USING(owner,project,id)
            WHERE d.owner=%s AND d.project=%s ORDER BY d.id, d.rev DESC""", self.scope)
        return operations.documents(self.owner,self.project,rows)

    def heads(self,*,sizes=True):
        return [h for h in self._latest(sizes=sizes) if h["active"]]

    def _epoch(self):
        # Withdrawn sources also invalidate feedback on a previous result set.
        return max((h["epoch"] for h in self._latest(sizes=False)), default=0)

    def model(self):
        row = self.db.execute("SELECT generation,weights FROM library_model WHERE scope=%s", (self.policy,)).fetchone()
        return (row[0],json.loads(row[1])) if row else (0,{})

    def status(self):
        heads = self.heads()
        summary, = self._records("""SELECT COUNT(*) AS reviews,
            COUNT(CASE WHEN rating=1 THEN 1 END) AS accepted,
            COUNT(CASE WHEN correction<>'' THEN 1 END) AS corrected, AVG(loss) AS loss,
            AVG(prior_loss) AS prior_loss, COUNT(rank) AS labeled,
            AVG(CASE WHEN prior_rank=0 THEN 0 ELSE 1::float8/prior_rank END) AS prior_mrr,
            AVG(1::float8/rank) AS mrr FROM library_reviews WHERE scope=%s""",
            (self.policy,))
        recent = self._records("""SELECT r.id,r.rating,r.correction,r.note,r.created,q.question
            FROM library_reviews r JOIN library_queries q ON q.id=r.query
            WHERE r.scope=%s ORDER BY r.generation DESC LIMIT 5""",(self.policy,))
        return dict(docs=heads,default_mode=default_mode(),chunks=sum(h["chunks"] for h in heads),training=summary,
                    recent=recent,editable=operations.allow(self.owner,"edit"),
                    network_embeddings=lmstudio.current().network_embeddings,
                    neural=evidence.capabilities()["neural"] if operations.allow(self.owner,"model") else "")

    def history(self,key):
        if not any(h["id"]==key for h in self.heads()):
            raise ValueError("Source unavailable.")
        rows = self._records("""SELECT rev,epoch,title,created,model,chunks,digest,length(body) AS size
            FROM library_docs WHERE owner=%s AND project=%s AND id=%s ORDER BY rev DESC LIMIT 100""",(*self.scope,key))
        return dict(history=rows)

    def read(self,key,rev):
        if type(rev) is not int or not any(h["id"]==key for h in self.heads()):
            raise ValueError("Source unavailable.")
        rows = self._records("""SELECT id,rev,title,body AS text FROM library_docs
            WHERE owner=%s AND project=%s AND id=%s AND rev=%s""",(*self.scope,key,rev))
        if not rows:
            raise ValueError("Revision unavailable.")
        return rows[0]

    def _source(self, key, managed, active, epoch, model):
        self.db.execute("""INSERT INTO library_sources(owner,project,id,managed,active,epoch,model)
            VALUES (%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (owner,project,id) DO UPDATE SET managed=excluded.managed,
                active=excluded.active,epoch=excluded.epoch,model=excluded.model""",
            (*self.scope,key,managed,active,epoch,model))

    def upsert(self,docs,neural,seed=False):
        if not isinstance(docs,list) or (not seed and not 1 <= len(docs) <= 128):
            raise ValueError("Add up to 128 documents per batch.")
        if neural:
            operations.require(self.owner,"model")
        storage.lock(self.db, "library", *self.scope)
        heads = {h["id"]:h for h in self._latest()}
        seen,changes,states = set(),[],{}
        sizes = {k:h["size"] for k,h in heads.items() if h["active"]}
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
            same = digest == old.get("digest")
            if seed and old:
                # Only adopt pre-upgrade text when it exactly matches the project.
                # Explicit user edits always take precedence, even after a reset.
                if old["managed"] is None:
                    self._source(key,same,True,old["epoch"],old["model"])
                    continue
                if not old["managed"] or (same and old["active"]):
                    continue
                if same:
                    states[key] = (True, True, old["model"])
                    sizes[key] = old["size"]
                    continue
            if same and old["active"]:
                continue
            rev = old.get("rev",0)
            if not seed and (type(doc.get("base",0)) is not int or rev!=doc.get("base",0)):
                raise ValueError("Source changed. Open its current version before editing.")
            changes.append((key,rev+1,digest,title,text))
            states[key] = (seed, True, "")
            sizes[key] = len(text)
        if seed:
            for key,h in heads.items():
                if h["managed"] and h["active"] and key not in seen:
                    states[key] = (True, False, h["model"])
                    sizes.pop(key)
        if sum(sizes.values())>2_000_000 or len(sizes)>1024:
            raise ValueError("Limit this library to 1,024 documents and two million current characters.")

        computed = reused = 0
        if states:
            epoch = self.db.execute("""SELECT greatest(
                (SELECT max(epoch) FROM library_docs WHERE owner=%s AND project=%s),
                (SELECT max(epoch) FROM library_sources WHERE owner=%s AND project=%s),0)+1""",
                (*self.scope,*self.scope)).fetchone()[0]
            for key,rev,digest,title,text in changes:
                blocks = []
                for start,stop in _blocks(text):
                    passage = title+"\n"+text[start:stop]
                    code = _hash(passage)
                    blocks.append((start,stop,code))
                    exists = self.db.execute("""SELECT 1 FROM library_vectors
                        WHERE owner=%s AND project=%s AND model=%s AND key=%s""",
                        (*self.scope,OFFLINE,code)).fetchone()
                    if exists:
                        reused += 1
                    else:
                        self._store_vector(OFFLINE,code,_vector(passage))
                        computed += 1
                self.db.execute("INSERT INTO library_docs VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                                (*self.scope,key,rev,epoch,digest,title,text,"",len(blocks),_now()))
                with self.db.cursor() as cursor:
                    cursor.executemany("INSERT INTO library_chunks VALUES(%s,%s,%s,%s,%s,%s,%s)",
                                       [(*self.scope,key,rev,*block) for block in blocks])
            for key,(managed,active,model) in states.items():
                self._source(key,managed,active,epoch,model)
        if neural:
            selected = [h for h in self.heads(sizes=False) if h["id"] in seen]
            added, cached = self._prepare_neural(selected, evidence.capabilities()["neural"])
            computed += added
            reused += cached
        return dict(changed=len(changes),computed=computed,reused=reused)

    def _store_vector(self, engine, code, vector):
        packed = _float32(vector)
        self.db.execute("""INSERT INTO library_vectors(owner,project,model,key,vector)
            VALUES(%s,%s,%s,%s,%s::vector)""",
            (*self.scope,engine,code,json.dumps(packed,allow_nan=False)))
        self._postings(engine,code,_buckets(packed))

    def _prepare_neural(self, heads, engine):
        """Fill missing vectors without minting new versions of unchanged text."""
        if not engine or engine==OFFLINE:
            raise ValueError("Configure an embedding model in Settings → Models.")
        missing = [h for h in heads if h["model"]!=engine]
        if not missing:
            return 0,0
        operations.require(self.owner, "edit")
        rows = self.db.execute("""SELECT DISTINCT ON (c.key) c.key, d.title,
                substr(d.body,(c.start+1)::int,(c.stop-c.start)::int)
            FROM library_chunks c JOIN library_docs d USING(owner,project,id,rev)
            JOIN unnest(%s::text[],%s::bigint[]) AS active(id,rev) USING(id,rev)
            WHERE c.owner=%s AND c.project=%s AND NOT EXISTS (
                SELECT 1 FROM library_vectors v WHERE v.owner=c.owner AND v.project=c.project
                AND v.model=%s AND v.key=c.key) ORDER BY c.key""",
            ([h["id"] for h in missing],[h["rev"] for h in missing],*self.scope,engine)).fetchall()
        for start in range(0,len(rows),256):
            batch = rows[start:start+256]
            vectors = evidence.embed(["search_document: "+title+"\n"+text for _,title,text in batch])
            for (code,_,_),vector in zip(batch,vectors,strict=True):
                self._store_vector(engine,code,vector)
        for h in missing:
            self._source(h["id"],bool(h["managed"]),True,h["epoch"],engine)
        return len(rows),sum(h["chunks"] for h in missing)-len(rows)

    def _postings(self,engine,code,keys):
        self.db.execute("""INSERT INTO library_lsh
            SELECT %s,%s,%s,bucket,%s FROM unnest(%s::integer[]) AS b(bucket)
            ON CONFLICT DO NOTHING""", (*self.scope,engine,code,keys))

    def _backfill(self,engine,heads):
        """Upgrade old libraries once per access policy, without another embedding call."""
        marker = (self.policy,engine)
        if self.db.execute("SELECT 1 FROM library_lsh_ready WHERE scope=%s AND model=%s",marker).fetchone():
            return
        rows = self.db.execute("""SELECT DISTINCT v.key,v.vector::real[] FROM library_chunks c
            JOIN library_vectors v USING(owner,project,key)
            JOIN unnest(%s::text[], %s::bigint[]) AS active(id,rev) USING(id,rev)
            WHERE c.owner=%s AND c.project=%s AND v.model=%s
            AND NOT EXISTS (SELECT 1 FROM library_lsh l WHERE l.owner=c.owner AND l.project=c.project
                AND l.model=v.model AND l.key=c.key AND l.bucket<256)""",
            ([h["id"] for h in heads], [h["rev"] for h in heads], *self.scope, engine))
        for key,values in rows:
            self._postings(engine,key,_buckets(values))
        self.db.execute("INSERT INTO library_lsh_ready VALUES(%s,%s) ON CONFLICT DO NOTHING",marker)

    def _candidates(self,heads,engine,query,limit):
        self._backfill(engine,heads)
        keys = _buckets(query)
        # Probe each exact signature and all Hamming distance one neighbors.
        probes = [k^delta for k in keys for delta in (0,1,2,4,8,16,32,64,128)]
        active = {h["id"]:h["rev"] for h in heads}
        sql = """SELECT l.bucket,c.id,c.rev,c.start FROM library_lsh l
            JOIN library_chunks c USING(owner,project,key)
            WHERE l.owner=%s AND l.project=%s AND l.model=%s AND l.bucket = ANY(%s::integer[])"""
        votes = defaultdict(int)
        for bucket,key,rev,start in self.db.execute(sql,(*self.scope,engine,probes)):
            if active.get(key)==rev:
                votes[key,start] += 3 if bucket in keys else 1
        starts = defaultdict(list)
        for key,start in sorted(votes,key=lambda k:(-votes[k],k))[:max(48,8*limit)]:
            starts[key].append(start)
        return starts

    def _nearest(self, heads, engine, query, limit, mode):
        query_sql = _ann_query(mode, len(query))
        active = ([h["id"] for h in heads], [h["rev"] for h in heads])
        if engine != OFFLINE:
            mismatch = self.db.execute("""SELECT 1 FROM library_vectors v
                JOIN library_chunks c USING(owner,project,key)
                JOIN unnest(%s::text[],%s::bigint[]) AS active(id,rev) USING(id,rev)
                WHERE v.owner=%s AND v.project=%s AND v.model=%s
                AND vector_dims(v.vector)<>%s LIMIT 1""", (*active,*self.scope,engine,len(query))).fetchone()
            if mismatch:
                raise ValueError("The embedding dimension changed. Use a new model ID, restart Calder and search again.")
        params = (*self.scope, engine, *active, *self.scope, json.dumps(query,allow_nan=False), max(48,8*limit))
        # Limit planner and search settings to this read-only candidate lookup.
        # The normal SQL reranker and any caller transactions retain their settings.
        with self.db.transaction(force_rollback=True):
            self.db.execute("SET LOCAL enable_sort=off")
            self.db.execute("SET LOCAL jit=off")
            if mode == "hnsw":
                self.db.execute("SET LOCAL hnsw.iterative_scan = 'strict_order'")
                self.db.execute("SET LOCAL hnsw.ef_search = 100")
            else:
                self.db.execute("SET LOCAL diskann.query_search_list_size = 250")
                self.db.execute("SET LOCAL diskann.query_rescore = 250")
            selected = [row[0] for row in self.db.execute(query_sql, params)]
        starts = defaultdict(list)
        for key,offset in self.db.execute("""SELECT id,start FROM library_chunks
            JOIN unnest(%s::text[], %s::bigint[]) AS active(id,rev) USING(id,rev)
            WHERE owner=%s AND project=%s AND key=ANY(%s::text[])""", (*active,*self.scope,selected)):
            starts[key].append(offset)
        return starts

    def search(self,question,neural=False,limit=8,record=True,mode=None):
        if mode is None:
            mode = default_mode()
        if mode not in SEARCH_MODES:
            raise ValueError("Select exact, lsh, hnsw or diskann search.")
        question = _string(question,320,2)
        if neural:
            operations.require(self.owner,"model")
            storage.lock(self.db, "library", *self.scope)
        latest = self._latest(sizes=False)
        heads = [h for h in latest if h["active"]]
        generation,weights = self.model()
        if not heads:
            raise ValueError("No documents are available for this project.")
        engine = evidence.capabilities()["neural"] if neural else OFFLINE
        if neural:
            self._prepare_neural(heads,engine)
        query = evidence.embed(["search_query: "+question])[0] if neural else _vector(question)
        candidates = None
        if mode == "lsh":
            candidates = self._candidates(heads,engine,query,limit)
        elif mode in ("hnsw", "diskann"):
            candidates = self._nearest(heads,engine,query,limit,mode)
        references = evidence.references(question)
        scanned = 0
        words = tokens(question)
        # Send only authorized, current revisions and shortlisted offsets to SQL.
        # Exact identifier hits retain every offset. Both embedding engines emit
        # normalized vectors. A negative inner product also handles zero vectors.
        targets = []
        headers = {h["id"]:h for h in heads}
        for h in heads:
            starts = None
            if candidates is not None and h["id"].upper() not in references:
                starts = candidates.get(h["id"])
                if not starts:
                    continue
            targets.append(dict(id=h["id"], rev=h["rev"], starts=starts))
        rows = self.db.execute("""
            WITH allowed AS (
                SELECT * FROM jsonb_to_recordset(%s::jsonb)
                    AS a(id text, rev bigint, starts bigint[])
            )
            SELECT c.id,c.start,substr(d.body,(c.start+1)::int,(c.stop-c.start)::int),
                CASE WHEN vector_dims(v.vector)=%s
                     THEN -(v.vector <#> %s::vector) END AS similarity
            FROM allowed a
            JOIN library_chunks c USING(id,rev)
            JOIN library_docs d USING(owner,project,id,rev)
            JOIN library_vectors v USING(owner,project,key)
            WHERE c.owner=%s AND c.project=%s AND v.model=%s
                AND (a.starts IS NULL OR c.start=ANY(a.starts))
            ORDER BY c.id, c.start""",
            (json.dumps(targets), len(query), json.dumps(query,allow_nan=False), *self.scope, engine))
        winners = {}
        for key,start,text,similarity in rows:
            scanned += 1
            if similarity is None:
                raise ValueError("The embedding dimension changed. Use a new model ID, restart Calder and search again.")
            h = headers[key]
            similarity = max(0,min(1,similarity))
            common = words & tokens(h["title"]+" "+text+" "+key)
            if not common and (not neural or similarity<.55):
                continue
            lexical = len(common)/max(1,len(words))
            title = len(words & tokens(h["title"]))/max(1,len(words))
            prior = .5*similarity+.4*lexical+.1*title
            if key not in winners or prior>winners[key]["prior"]:
                winners[key] = dict(id=key,title=h["title"],rev=h["rev"],start=start,text=text,
                                    cosine=similarity,coverage=lexical,heading=title,prior=prior)
        matches = list(winners.values())
        for best in matches:
            best["score"] = self.score(weights,question,best)
        hits = evidence.guard(question,sorted(matches,key=lambda h:-h["score"]),limit)
        baseline = evidence.guard(question,sorted(matches,key=lambda h:-h["prior"]),limit)
        query_id = None
        epoch = max(h["epoch"] for h in latest)
        if record and hits:
            query_id = token_hex(12)
            ranks = {h["id"]:i for i,h in enumerate(baseline,1)}
            candidates = [{k:h[k] for k in ("id","rev","prior","cosine","coverage","heading")} |
                          dict(rank=ranks.get(h["id"])) for h in hits]
            self.db.execute("INSERT INTO library_queries VALUES(%s,%s,%s,%s,%s,%s)",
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
        storage.lock(self.db, "library", *self.scope)
        rows = self._records("SELECT * FROM library_queries WHERE scope=%s AND id=%s",(self.policy,key))
        row = rows[0] if rows else None
        generation,weights = self.model()
        if (not row or row["generation"]!=generation or
                row["epoch"]!=self._epoch()):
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
        self.db.execute("INSERT INTO library_reviews VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (self.policy,generation+1,key,target,rating,correction,note,prior_loss,loss,
             baseline or (0 if rank else None),rank,_now()))
        self.db.execute("""INSERT INTO library_model VALUES(%s,%s,%s) ON CONFLICT(scope)
            DO UPDATE SET generation=excluded.generation,weights=excluded.weights""",
            (self.policy,generation+1,json.dumps(new)))


@contextmanager
def _library(lab, owner, project, *, refresh, neural=False):
    """Read project data before checking out a library connection from the same pool."""
    from .lab import sample
    sync = refresh and operations.allow(owner,"edit")
    for _ in range(3):
        if sync:
            source = lab.capture(owner,project,None) if lab.capture else sample(project,None)
            docs = operations.documents(owner,project,source["docs"])
        with storage.connect(lab.database, owner=owner) as db, operations.bind(owner):
            index = Index(db,owner,project)
            change = None
            if sync:
                storage.lock(db, "library", owner, project)
                if lab.capture:
                    # Don't let a slow capture roll back a newer application's records.
                    row = db.execute('SELECT revision FROM cases WHERE "user"=%s AND product=%s',
                                     (owner,project)).fetchone()
                    if row and row[0] > source["version"]:
                        continue
                change = index.upsert(docs,neural,seed=True)
            yield index,change
            return
    raise ValueError("Project records are changing. Try the search again.")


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
    if action in ("upsert","seed","feedback"):
        operations.require(owner,"edit")
    if action in ("search","upsert","seed"):
        operations.guard(owner,dict(action="run",project=project))
    with _library(lab,owner,project,refresh=action in ("status","search","seed"),
                  neural=action=="seed" and neural) as (index,change):
        if action=="status":
            result = index.status()
        elif action=="history":
            result = index.history(body.get("id"))
        elif action=="read":
            result = index.read(body.get("id"),body.get("rev"))
        elif action=="search":
            result = index.search(body.get("question"),neural,mode=body.get("mode",default_mode()))
            result["library"] = index.status()
        elif action in ("upsert","seed","feedback"):
            if action=="feedback":
                index.feedback(body)
                result = index.status()
            else:
                if action=="upsert":
                    change = index.upsert(body.get("docs"),neural)
                result = dict(index.status(),change=change)
            operations._audit(owner,"library."+action,project)
        else:
            raise ValueError("Choose a library action.")
        return operations.protect(owner,result)


def snapshot(lab,owner,project,question):
    """Designer reserves the run. Freeze retrieved passages, never call a model here."""
    _scope(lab,owner,project)
    with _library(lab,owner,project,refresh=True) as (index,_):
        result = index.search(question,record=False,limit=12)
        if not result["hits"]:
            raise ValueError("No indexed passages support this question. Check the source IDs.")
        docs = [{k:h[k] for k in ("id","title","text")} for h in result["hits"]]
        return dict(docs=docs,facts="",version=result["version"],checks=[])
