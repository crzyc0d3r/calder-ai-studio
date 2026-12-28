"""Corpus-derived entities, evidence links and bounded graph retrieval.

Only supplied documents are indexed. Mentions retain exact character offsets.
Studio traverses the authorized snapshot in PostgreSQL. Standalone SDK calls
and disconnected workers evaluate the same edge weights in process.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Mapping
from copy import deepcopy
from itertools import combinations
from math import log
import re
from unicodedata import normalize


_WORD = re.compile(r"[^\W_]+(?:[-/][^\W_]+)*")
_STOP = set("""
a about after against all also an and any are as at be before both by can could
do each every for from had has have how i if in into is it its may must no not
of on one only or original other our out per should than that the their these
they this those through to under until up was we were what when where which
who why will with within would you your new use using more first next need
will does did there two three four five six seven eight nine ten eleven twelve
thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty page p item
over own exactly original more other any must until every then after again
""".split())
# These recognize a class of reference, never a particular customer or record.
_REF = re.compile(
    r"(?i)\b(purchase order|work order|order|po|wo|site|hotel|ticket|invoice|case|kit|"
    r"part|section|article|contract|phase|revision|rev|version|project|clause|policy)"
    r"[\s#-]+([A-Z]|\d+(?:\.\d+)?|[A-Z]{1,8}-?\d+(?:-\d+)*[A-Z]?)\b")
_AKA = re.compile(
    r"\b((?:[A-Z][\w&-]*[ \t]+){1,5}[A-Z][\w&-]*)[ \t]*\(([A-Z][A-Z0-9]{1,9})\)")
_PREDICATE = re.compile(
    r"\b(is owned by|is operated by|is part of|is located in|is based in|assigned to|"
    r"depends? on|belongs? to|reports? to|works? for|provides?|requires?|supplies|supply|"
    r"is|owns?|operates?|supports?|includes?|uses?|needs?|manages?|employs?|serves?|"
    r"delivers? to|ships? from|ships? to|ordered|installs?|produces?|replaces?|covers?|"
    r"costs?|approves?|manufactures?)\b", re.I)
_DENY = re.compile(r"\b(no|not|never|cannot|neither|without|except|unless|if|may|might|could|would)\b|n't|\?", re.I)
_SENTENCE = re.compile(r"(?:[^!?\n.]|\.(?=\w))+[.!?]?")
_HOST = re.compile(r"\b(?:[a-z0-9-]+\.)+[a-z]{2,24}\b",re.I)
_MONEY = re.compile(r"[$€£¥]\d+(?:,\d{3})*(?:\.\d+)?")
_PREFIX = {"po": "purchase order", "wo": "work order", "rev": "revision"}


def _key(text):
    return " ".join(normalize("NFKC", text).casefold().split())


def _term(token):
    token = _key(token)
    if token.endswith("ies") and len(token) > 4:
        token = token[:-3] + "y"
    elif token.endswith("s") and not token.endswith(("us", "ss", "is")) and len(token) > 4:
        token = token[:-1]
    return token


def _proof(doc, field, start, end):
    return dict(document=doc["id"], field=field, start=start, end=end, quote=doc[field][start:end])


def _tokens(text):
    for m in _WORD.finditer(text):
        term = _term(m.group())
        if term not in _STOP and len(term) > 1:
            yield term, m


def _strings(values):
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, (list, tuple)) or any(not isinstance(v, str) or not v.strip() for v in values):
        raise ValueError("Expected a list of nonempty names.")
    return values


class KnowledgeGraph:
    """Read-only snapshot. Aliases map canonical names to spellings, domains map types to names."""

    def __init__(self, docs, *, aliases=None, domains=None):
        self._docs = {}
        self._names, self._domains = {}, {}
        self._labels, self._types = {}, {}
        self._spellings = defaultdict(set)
        self._terms, self._terms_at, self._df = {}, {}, Counter()
        self._mentions = defaultdict(dict)
        self._relations = {}
        self._neighbors = defaultdict(dict)
        self._bridges = []
        total = 0
        for raw in docs:
            if not isinstance(raw, Mapping) or not all(isinstance(raw.get(k), str) for k in ("id","title","text")):
                raise ValueError("Each document needs a string id, title and text.")
            key = raw["id"]
            if not key.strip() or key in self._docs or not raw["title"].strip():
                raise ValueError("Use a unique nonempty document id and a nonempty title.")
            total += len(raw["title"]) + len(raw["text"])
            if len(self._docs) >= 500 or total > 2_000_000:
                raise ValueError("Split the library into collections of at most 500 documents and 2 million characters.")
            self._docs[key] = {k: raw[k] for k in ("id","title","text")}
        self._vocabulary(aliases, domains)
        for doc in self._docs.values():
            self._index(doc)
        self._connect()

    def _vocabulary(self, aliases, domains):
        def register(name, canonical):
            token, key = _key(name), _key(canonical)
            if token in self._names and self._names[token] != key:
                raise ValueError("Conflicting entity spelling: " + name)
            self._names[token] = key
            self._labels.setdefault(key, canonical.strip())
            self._spellings[key].add(name.strip())

        for table in (aliases, domains):
            if table is not None and not isinstance(table, Mapping):
                raise ValueError("Vocabulary settings must be mappings.")
        for name, variants in (aliases or {}).items():
            _strings([name])
            register(name, name)
            for variant in _strings(variants):
                register(variant, name)
        for category, names in (domains or {}).items():
            _strings([category])
            for name in _strings(names):
                key = self._names.get(_key(name), _key(name))
                register(name, self._labels.get(key, name))
                self._domains[key] = category
        # Adopt a parenthesized acronym only if initials agree and the library
        # has exactly one expansion. Explicit vocabulary takes precedence.
        expansions = defaultdict(set)
        for doc in self._docs.values():
            for full, short in _AKA.findall(doc["title"]+"\n"+doc["text"]):
                words = full.split()[-len(short):]
                if "".join(w[0] for w in words)==short:
                    expansions[short].add(" ".join(words))
        for short, names in expansions.items():
            if len(names)==1 and _key(short) not in self._names:
                full = next(iter(names))
                canonical = self._labels.get(self._names.get(_key(full)), full)
                register(full, canonical)
                register(short, canonical)
        names = sorted(self._names, key=lambda x:(-len(x),x))
        self._lexicon = re.compile(r"(?<!\w)(?:"+"|".join(map(re.escape,names))+r")(?!\w)",re.I) if names else None

    def _candidates(self, text):
        # Highest priority spans win overlaps. Reference and quantity patterns
        # precede the looser name and keyword rules.
        if self._lexicon:
            for m in self._lexicon.finditer(text):
                key = self._names.get(_key(m.group()))
                if key:
                    yield m.start(),m.end(),key,self._domains.get(key,"name"),10
        for m in _REF.finditer(text):
            prefix = _key(m[1])
            if prefix not in ("kit","rev","revision","version","phase") and m[2] in ("a","i"):
                continue
            if any(c.isalpha() for c in m[2]) and any(c.isdigit() for c in m[2]):
                yield m.start(2),m.end(2),_key(m[2]),"identifier",9
                continue
            key = _PREFIX.get(prefix,prefix)+" "+_key(m[2])
            yield m.start(),m.end(),key,"reference",9
        for m in _MONEY.finditer(text):
            yield m.start(),m.end(),m.group().replace(",",""),"amount",7
        for m in _HOST.finditer(text):
            yield m.start(),m.end(),_key(m.group()).removeprefix("www."),"domain",8
        words = list(_WORD.finditer(text))
        for i,m in enumerate(words):
            word = m.group()
            if len(word)>90 or _key(word) in _STOP:
                continue
            if word[0].isalpha() and any(c.isdigit() for c in word):
                yield m.start(),m.end(),_key(word),"identifier",8
            elif word.isupper() and len(word)>=2:
                yield m.start(),m.end(),_key(word),"identifier",7
            elif word[0].isupper():
                end=m.end()
                for w in words[i+1:i+5]:
                    if not text[end:w.start()].isspace() or not w.group()[0].isupper() or _key(w.group()) in _STOP:
                        break
                    end=w.end()
                if i+1<len(words) and words[i+1].group().isdigit():
                    end=words[i+1].end()
                    if text[m.end():words[i+1].start()].isspace():
                        yield m.start(),end,_key(text[m.start():end]),"name",8
                elif end!=m.end():
                    # A terminal model name plus number takes its own span.
                    if re.match(r"\s+\d",text[end:]):
                        end=text.rfind(" ",m.start(),end)
                    if end>m.end():
                        yield m.start(),end,_key(text[m.start():end]),"name",7
                elif i and words[i-1].group()[0].islower() and len(word)>2:
                    yield m.start(),m.end(),_key(word),"name",5
            if word.isalpha() and len(word)>2 and not _PREDICATE.fullmatch(word):
                yield m.start(),m.end(),_term(word),"term",1

    def _index(self, doc):
        key=doc["id"]
        terms, locations, found = Counter(), {}, {}
        for field in ("title","text"):
            text=doc[field]
            for term,m in _tokens(text):
                terms[term]+=2 if field=="title" else 1
                locations.setdefault(term,(field,m.start(),m.end()))
            for sentence in _SENTENCE.finditer(text):
                value=sentence.group()
                # Most specific term at each position. Keep offsets into the
                # unchanged record, including when it contains non-ASCII text.
                spans=[]
                busy=set()
                for start,end,name,category,weight in sorted(self._candidates(value),
                        key=lambda item:(-item[4],item[0],-item[1])):
                    if any(i in busy for i in range(start,end)):
                        continue
                    busy.update(range(start,end))
                    spans.append((start,end,name))
                    a,b=sentence.start()+start,sentence.start()+end
                    self._labels.setdefault(name,text[a:b])
                    self._types.setdefault(name,category)
                    self._spellings[name].add(text[a:b])
                    if name not in found or found[name][0]<weight:
                        found[name]=(weight,_proof(doc,field,a,b))
                if field!="text" or len(value)>1500 or _DENY.search(value):
                    continue
                spans.sort()
                positions=[s[0] for s in spans]
                for verb in _PREDICATE.finditer(value):
                    at=bisect_left(positions,verb.start())
                    if not at or spans[at-1][1]>verb.start():
                        continue
                    before=spans[at-1]
                    i=bisect_left(positions,verb.end())
                    candidates=spans[i:i+2]
                    if not candidates:
                        continue
                    after=candidates[0]
                    # Prefer a named object over a short preceding modifier.
                    if len(candidates)>1 and self._types[after[2]]=="term" and self._types[candidates[1][2]]!="term":
                        following=candidates[1]
                        if value[after[1]:following[0]].isspace():
                            after=following
                    if before[2]==after[2]:
                        continue
                    left,right=before[2],after[2]
                    if self._types[left]==self._types[right]=="term" and not (
                            value[before[0]].isupper() and value[after[0]].isupper()):
                        continue
                    gap=value[before[1]:verb.start()]+" "+value[verb.end():after[0]]
                    if len(gap)>45 or re.search(r"[,;:]|\b(and|or|but)\b",gap,re.I):
                        continue
                    if _key(verb.group())=="is" and (self._types[right]=="term" or
                            re.search(r"\b(?:at|for|in|from)\s+$",value[:before[0]],re.I)):
                        continue
                    proof=_proof(doc,field,sentence.start(),sentence.end())
                    self._relations.setdefault((left,right,_key(verb.group())),[]).append(proof)
        self._terms[key], self._terms_at[key] = terms, locations
        self._df.update(terms.keys())
        for name,entry in found.items():
            self._mentions[name][key]=entry

    def _connect(self):
        # Retain distinct named concepts first, then informative repeated terms.
        # Very broad terms are poor bridges, even when they occur in many titles.
        n=len(self._docs)
        endpoints={v for a,b,_ in self._relations for v in (a,b)}
        ranked=[]
        for name,entries in self._mentions.items():
            strength=max(weight for weight,_ in entries.values())
            df=len(entries)
            if strength==1 and name not in endpoints and (df<2 or df>max(3,n*.6)):
                continue
            ranked.append((name,strength + 3*(name in endpoints) + 2*(df>1)))
        ranked.sort(key=lambda item:(-item[1],item[0]))
        self._selected={}
        counts,topics=Counter(),Counter()
        remaining=2250
        links=defaultdict(list)
        for name,_ in ranked:
            if len(self._selected)>=1000-n or not remaining:
                break
            locations=self._mentions[name]
            topic=self._types[name]=="term" and name not in endpoints
            retained={}
            for doc,v in locations.items():
                if counts[doc]<8 and (not topic or topics[doc]<2):
                    retained[doc]=v
                    if len(retained)==remaining:
                        break
            if not retained:
                continue
            self._selected[name]=retained
            counts.update(retained.keys())
            if topic:
                topics.update(retained.keys())
            remaining-=len(retained)
            # Prevent one boilerplate word from connecting the entire library.
            if (self._types[name]=="term" and len(retained)>=max(3,n*.5)) or len(retained)>max(12,min(40,n*.3)):
                continue
            for a,b in combinations(retained,2):
                specificity=log(1+(n+.5)/len(locations))
                strength=1 if self._types[name]=="term" else 2.5
                links[(a,b)].append((specificity*strength,name))

        self._facts=[]
        self._support=defaultdict(list)
        for (a,b,predicate),proofs in self._relations.items():
            valid=[p for p in proofs if p["document"] in self._selected.get(a,{})
                   and p["document"] in self._selected.get(b,{})]
            if valid and len(self._facts)<650:
                fact=dict(source="entity:"+a,target="entity:"+b,label=predicate,
                          kind="relation",directed=True,provenance=valid[:4])
                self._facts.append(fact)
                for proof in fact["provenance"]:
                    for entity in (a,b):
                        self._support[proof["document"],entity].append(fact)
        # Strongest shared entities first. Both endpoints receive the same
        # undirected semantic link, drawn once in original document order.
        candidates=[]
        for (a,b),scores in links.items():
            strongest=sorted(scores,reverse=True)[:3]
            # A named bridge backed by a local predicate is more informative
            # than two incidental mentions in unrelated document headings.
            weight=sum(v*(1+.2*sum((doc,key) in self._support for doc in (a,b)))
                       for v,key in strongest)
            candidates.append((a,b,weight,[key for _,key in strongest]))
        for a,b,weight,keys in sorted(candidates,key=lambda v:-v[2]):
            if len(self._bridges)>=1000:
                break
            if len(self._neighbors[a])>=5 or len(self._neighbors[b])>=5:
                continue
            self._neighbors[a][b]=self._neighbors[b][a]=(weight,keys)
            proofs=[self._selected[key][doc][1] for key in keys for doc in (a,b)]
            self._bridges.append(dict(source="doc:"+a,target="doc:"+b,label="shares "+self._labels[keys[0]],
                                      kind="shared",directed=False,entities=keys,provenance=proofs))

    def stats(self):
        mentions=sum(len(entries) for entries in self._selected.values())
        return dict(documents=len(self._docs), entities=len(self._selected), mentions=mentions,
                    relationships=len(self._facts)+len(self._bridges), predicates=len(self._facts),
                    shared_links=len(self._bridges),nodes=len(self._docs)+len(self._selected),
                    edges=mentions+len(self._facts)+len(self._bridges))

    def network(self):
        nodes=[dict(id="doc:"+key,label=doc["title"],kind="document",document=key,
                    summary=doc["text"][:180]) for key,doc in self._docs.items()]
        edges=[]
        for name,entries in self._selected.items():
            entity="entity:"+name
            nodes.append(dict(id=entity,label=self._labels[name],kind="entity",domain=self._types[name],
                              aliases=sorted(self._spellings[name]),documents=list(entries),
                              summary=f"{self._types[name]} · {len(entries)} records"))
            for doc,(_,proof) in entries.items():
                edges.append(dict(source="doc:"+doc,target=entity,label="mentions",kind="mention",directed=True,
                                  provenance=[proof]))
        return deepcopy(dict(nodes=nodes,edges=edges+self._facts+self._bridges))

    def search(self,question,seeds=(),hops=2,limit=5):
        """Rank seed/lexical anchors and their shared-entity neighborhoods."""
        if not isinstance(question,str) or len(question)>4000:
            raise ValueError("Supply a query of at most 4,000 characters.")
        if type(hops) is not int or not 0<=hops<=6 or type(limit) is not int or not 1<=limit<=100:
            raise ValueError("Choose 0–6 hops and 1–100 results.")
        if not isinstance(seeds,(list,tuple)) or any(not isinstance(s,str) or s not in self._docs for s in seeds):
            raise ValueError("Use known document ids as seeds.")
        seeds=list(dict.fromkeys(seeds))
        terms={t for t,m in _tokens(question) if not _PREDICATE.fullmatch(m.group())}
        entities={name for _,_,name,_,_ in self._candidates(question) if name in self._selected}
        n=len(self._docs)
        direct={}
        for key,doc in self._docs.items():
            matched=sorted(terms.intersection(self._terms[key]))
            names=sorted(name for name in entities if key in self._selected[name])
            evidence=[_proof(doc,*self._terms_at[key][t]) for t in matched]
            for name in names:
                proof=self._selected[name][key][1]
                if proof not in evidence:
                    evidence.append(proof)
            lexical=sum(log(1+(n+.5)/self._df[t])*min(2,self._terms[key][t])**.5 for t in matched)
            affinity=sum((1 if self._types[t]=="term" else 3)*log(1+n/len(self._selected[t])) for t in names)
            raw=lexical+affinity
            direct[key]=dict(matched_terms=matched, matched_entities=[self._labels[t] for t in names],
                             evidence=evidence, relevance=raw/(raw+3))
        if seeds:
            frontier={key:(.9/(1+.09*i),[key]) for i,key in enumerate(seeds)}
        else:
            frontier={key:(v["relevance"],[key]) for key,v in direct.items() if v["relevance"]}
        best = self._walk(frontier, hops)

        hits=[]
        for key,(strength,path) in best.items():
            steps=[]
            expanded=[]
            for a,b in zip(path,path[1:]):
                keys=self._neighbors[a][b][1]
                names=[self._labels[t] for t in keys]
                expanded.extend(names)
                supporting=[fact for doc in (a,b) for fact in self._support.get((doc,keys[0]),())[:1]]
                steps.append(dict(source=a,target=b,via=names,relations=supporting,
                    provenance=[self._selected[t][doc][1] for t in keys for doc in (a,b)]))
            info=direct[key]
            # An exact match two hops away can outrank a weak supplied seed.
            score=100*(.40*strength+.60*info["relevance"])
            explanation=" → ".join(path)
            if steps:
                explanation+=" via "+", ".join(dict.fromkeys(expanded))
            hits.append(dict(**self._docs[key],**info,score=round(score,2),path=path,steps=steps,
                             expanded_terms=list(dict.fromkeys(expanded)),explanation=explanation))
        return deepcopy(sorted(hits,key=lambda h:-h["score"])[:limit])

    def _walk(self, frontier, hops):
        if not hops or not frontier or not self._bridges:
            return frontier
        from . import operations, storage
        db = storage.current()
        if db is not None:
            return self._walk_sql(db, frontier, hops)
        owner = operations.current_owner()
        if getattr(owner, "database", None):
            with storage.connect(owner.database, owner=owner) as db:
                return self._walk_sql(db, frontier, hops)

        # An unbound SDK call or remote worker has no workspace credentials.
        best=dict(frontier)
        for _ in range(hops):
            future={}
            for origin,(weight,path) in frontier.items():
                for target,(strength,_) in self._neighbors.get(origin,{}).items():
                    if target in path:
                        continue
                    candidate=weight*(.42+.38*strength/(strength+2))
                    if candidate>best.get(target,(0,))[0]:
                        best[target]=future[target]=(candidate,path+[target])
            frontier=future
            if not frontier:
                break

        return best

    def _walk_sql(self, db, frontier, hops):
        """Walk this frozen graph without mixing in newer or unauthorized links.

        Relation evidence stays with its snapshot. Only IDs and weights travel to
        PostgreSQL. Keep one strongest path per node at each depth, then choose
        the best of those paths across depths. Cycles cannot improve a path
        because every edge attenuates its score. Preserve first discovery
        order for tied scores even if a later path improves the weight.
        """
        from psycopg.rows import tuple_row

        edges = [(a, b, .42+.38*value/(value+2))
                 for a, neighbors in self._neighbors.items()
                 for b, (value, _) in neighbors.items()]
        sources, targets, weights = map(list, zip(*edges))
        with db.cursor(row_factory=tuple_row) as cursor:
            cursor.execute("""
                WITH RECURSIVE links AS (
                    SELECT * FROM unnest(%s::text[], %s::text[], %s::float8[])
                    WITH ORDINALITY AS e(src, dst, factor, ord)
                ), walk(node, score, path, ord) AS (
                    SELECT anchor, weight, ARRAY[anchor], ARRAY[position]
                    FROM unnest(%s::text[], %s::float8[])
                    WITH ORDINALITY AS seeds(anchor, weight, position)
                    UNION ALL
                    (SELECT DISTINCT ON (e.dst)
                        e.dst, w.score*e.factor, w.path||e.dst,
                        first_value(w.ord||e.ord) OVER (PARTITION BY e.dst ORDER BY w.ord,e.ord)
                    FROM walk w JOIN links e ON e.src=w.node
                    WHERE cardinality(w.path)<=%s AND NOT e.dst=ANY(w.path)
                    ORDER BY e.dst, w.score*e.factor DESC, w.ord, e.ord)
                ), best AS (
                    SELECT DISTINCT ON (node) node, score, path,
                        first_value(ord) OVER (PARTITION BY node ORDER BY cardinality(path),ord) AS seen
                    FROM walk ORDER BY node, score DESC, cardinality(path), ord
                )
                SELECT node, score, path FROM best ORDER BY cardinality(seen), seen
            """, (sources, targets, weights, list(frontier),
                  [v[0] for v in frontier.values()], hops))
            return {key:(score,path) for key,score,path in cursor}
