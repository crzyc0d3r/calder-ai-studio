"""Local hybrid retrieval over small document collections. Python standard library only."""

from collections import Counter, defaultdict
from heapq import heappop, heappush, heapreplace
import json
from math import hypot, isfinite, log, log1p
from operator import mul
from random import Random
import re
from unicodedata import normalize
from zlib import crc32

__all__ = ["HybridIndex", "HNSW", "concepts"]

_MAX_DOCUMENTS = 512
_MAX_TERMS = 20_000
_MAX_DIMENSIONS = 24
_MAGIC = b"CALDER-INDEX-2\n"
_STOP = frozenset("a an and are as at be by can do does for from how i in is it of on or should that "
                  "the this to was we what when where which who why will with would".split())


def _terms(text):
    return [t for t in re.findall(r"[^\W_]+", normalize("NFKC", text).casefold()) if t not in _STOP]


# English word families shared by all collections. The index also learns
# abbreviations from its sources and can be given a project vocabulary.
# A phrase is a single feature. "Interest rate" must not match any "rate".
_FAMILIES = (
    "approve|approval|authorize|authorise|authorization|authorisation|sign off|consent",
    "pay|payment|remit|remittance|settle|settlement|paid",
    "partial|partially|in part|part payment|only part|instalment|installment",
    "owe|owed|outstanding|balance|amount due|amount owed",
    "invoice|bill|billing", "fee|charge|surcharge", "waiver|waive|exempt|exemption",
    "interest rate|annual percentage rate|apr", "overdue|past due|delinquent",
    "refund|reimburse|reimbursement", "reduce|deduct|subtract|reduction|deduction",
    "increase|raise|rise|growth", "expense|expenditure|outlay",
    "vendor|supplier|provider", "client|customer|buyer|purchaser",
    "quantity|qty|count", "unit price|price per unit", "price|pricing|cost",
    "agreement|contract", "offer|proposal|bid", "purchase order|po",
    "accept|acceptance|confirm|confirmation", "retract|withdraw|withdrawal|revoke|revocation",
    "cancel|cancellation|void|annul", "reject|decline|refuse|rejection|refusal",
    "review|assess|assessment|evaluate|evaluation", "require|requirement|mandatory|obligatory",
    "inventory|stock", "reserve|reservation|book|booking",
    "depot|warehouse|distribution center", "shipment|freight|shipping|consignment|cargo",
    "dispatch|send|sent", "delivery|deliver", "arrive|arrival|reach",
    "departure|depart|leave|left", "due date|deadline|cutoff", "delay|late|lateness",
    "expedite|express|rush|priority", "fast|quick|rapid|speedy",
    "minimum|lowest|least|smallest", "maximum|highest|largest|greatest",
    "repair|fix|mend", "fault|failure|defect|malfunction|breakdown",
    "replacement|substitute|substitution|replace", "inspect|inspection|examine|examination",
    "machine|equipment|device", "install|installation|setup|set up",
    "compatible|compatibility|fit", "qualified|certified|accredited",
    "issue|problem|trouble", "damage|damaged|broken", "guide|manual|handbook",
    "revision|version|edition", "modify|modification|change|amend|amendment",
    "contact|reach out", "appointment|visit", "schedule|timetable|calendar",
    "site|location|property|premises", "employee|worker|staff|personnel",
    "training|workshop|instruction", "manager|supervisor", "wage|salary|paycheck",
    "start|begin|commence", "finish|complete|completion|end",
    "car|automobile|vehicle", "bicycle|bike", "flight|air travel",
    "laptop|notebook computer", "password|passcode", "sign in|log in|login",
    "backup|back up", "restore|recover|recovery", "disable|deactivate|turn off",
    "enable|activate|turn on", "remove|delete|erase", "electricity|electrical power",
    "annual|yearly", "monthly|every month", "weekly|every week", "daily|every day",
)
_NUMBERS = {word:str(i) for i,word in enumerate((
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen twenty").split())}
_FILLERS = frozenset("has had have did must could might may need needs should us me you your our s "
                     "they their his her its them my there if any please about much many".split())
# These expressions are related in questions but can mean different things
# in the source. Preserve the original document vectors and exact spellings.
_QUERY_FAMILIES = (
    "maximum|upper limit|upper bound|exceed|at most",
    "minimum|lower limit|lower bound|at least",
    "cancel|invalidate|invalidation|lose validity|no longer valid|become invalid",
    "revision|revise|update",
    "go|went|gone",
)
_QUOTED = re.compile(r"""(?<!\w)["“‘']([^"“”‘’'\n]{1,100})["”’'](?!\w)""")
_MEANING = frozenset("mean means meaning meanings define definition definitions sense senses "
                     "interpret interpretations interpretation refer refers stand".split())
_CONTEXT = frozenset("term word phrase expression someone colleague user asked asks asking "
                     "different possible common various situations contexts here explain".split())


def _quoted_topic(question):
    """Focus requests for the meaning of a single expression, not ordinary quoted filters."""
    phrases = list(_QUOTED.finditer(question))
    if len(phrases) != 1:
        return None
    match = phrases[0]
    frame = set(_terms(question[:match.start()] + " " + question[match.end():])) - _FILLERS
    # A qualifier such as 'for satellite routing' is part of the question.
    # Only strip framing that is entirely conversational.
    if frame & _MEANING and not (frame - _MEANING - _CONTEXT):
        return match[1].strip() or None
    return None


def _stem(term):
    """Conservative English inflection folding. Leave identifiers intact."""
    if term in _NUMBERS:
        return _NUMBERS[term]
    if not term.isascii() or not term.isalpha() or len(term) < 4:
        return term
    if term.endswith("ies") and len(term) > 4:
        return term[:-3] + "y"
    if term.endswith(("ches", "shes", "sses", "xes", "zes")):
        term = term[:-2]
    elif term.endswith("s") and not term.endswith(("ss", "us", "is")):
        term = term[:-1]
    if term.endswith("ied") and len(term) > 4:
        return term[:-3] + "y"
    if term.endswith("ing") and len(term) > 5 or term.endswith("ed") and len(term) > 4:
        term = term[:-3] if term.endswith("ing") else term[:-2]
        if term[-2] == term[-1] and term[-1] in "bdgmnprt":
            term = term[:-1]
    if term.endswith("e") and len(term) >= 5 and not term.endswith("ee"):
        term = term[:-1]
    return term


def _words(text):
    return re.findall(r"[^\W_]+", normalize("NFKC", text).casefold())


def _abbreviations(docs):
    """Learn explicit long form (ABC) definitions, ignoring ambiguous initials."""
    candidates = defaultdict(set)
    for d in docs:
        for field in ("title", "text"):
            text = d[field]
            for found in re.finditer(r"\(([A-Z]{2,6})\)", text):
                code = found[1].casefold()
                prefix = text[max(0, found.start() - 160) : found.start()]
                words = _words(re.split(r"[.!?;\n]", prefix)[-1])[-len(code) :]
                if "".join(w[0] for w in words) == code:
                    candidates[code].add(" ".join(words))
    return {code: next(iter(names)) for code, names in candidates.items() if len(names) == 1}


class _Vocabulary:
    """A longest-match phrase dictionary local to one index."""

    def __init__(self, docs, aliases):
        self.forms = {}
        self.widths = {}
        for line in _FAMILIES:
            names = line.split("|")
            for name in names:
                self._register(name, _stem(names[0]))
        self.learned = _abbreviations(docs)
        for code, name in self.learned.items():
            key = self.forms.get(tuple(map(_stem, _words(name))), name)
            self._register(code, key)
            self._register(name, key)
        if not isinstance(aliases, dict) or len(aliases) > 200:
            raise ValueError("Supply at most 200 alias groups.")
        self.aliases = {}
        declared = {}
        for label, variants in aliases.items():
            if not isinstance(variants, (tuple, list)) or not 1 <= len(variants) <= 16:
                raise ValueError("Supply 1 to 16 spellings per alias group.")
            for item in [label, *variants]:
                if not isinstance(item, str) or len(item) > 100 or not 1 <= len(_words(item)) <= 8:
                    raise ValueError("An alias must have 1 to 8 words and at most 100 characters.")
                key = tuple(map(_stem, _words(item)))
                if declared.setdefault(key, label) != label:
                    raise ValueError("An alias must refer to a single concept.")
                self._register(item, "@" + label)
            self.aliases[label] = list(variants)

    def _register(self, phrase, key):
        words = tuple(map(_stem, _words(phrase)))
        self.forms[words] = key
        self.widths[words[0]] = max(len(words), self.widths.get(words[0], 0))

    def add_query_forms(self, known=None):
        """Only expand absent spellings. Never replace a project alias."""
        self.expanded = set()
        for group in _QUERY_FAMILIES:
            options = {}
            for name in group.split("|"):
                words = tuple(map(_stem, _words(name)))
                key = self.forms.get(words, words[0] if len(words) == 1 else None)
                if known is not None and key is None and all(
                    self.forms.get((w,), w) in known for w in words
                ):
                    # Prefer literal constituents when already present, even
                    # if another document contains a related expression.
                    continue
                if key is None or not key.startswith("@"):
                    options[name] = key
            target = next((k for k in options.values() if k and (known is None or k in known)), None)
            if target:
                for name, key in options.items():
                    if known is None or key not in known:
                        self._register(name, target)
                        self.expanded.add(tuple(map(_stem, _words(name))))

    def encode(self, text):
        words = _words(text)
        stems = list(map(_stem, words))
        i = 0
        while i < len(words):
            width = min(len(words) - i, self.widths.get(stems[i], 1))
            while width > 1 and tuple(stems[i : i + width]) not in self.forms:
                width -= 1
            if width > 1 or words[i] not in _STOP or (stems[i],) in self.forms:
                yield self.forms.get(tuple(stems[i : i + width]), stems[i]), " ".join(words[i : i + width])
            i += width


_ENGLISH = _Vocabulary([], {})
_ENGLISH.add_query_forms()


def concepts(text):
    """Return English concept keys without project-specific aliases or filler words."""
    return {key for key, word in _ENGLISH.encode(text) if word not in _FILLERS}


def _dot(left, right):
    return sum(map(mul, left, right))


def _unit(values):
    magnitude = hypot(*values)
    if not magnitude or not isfinite(magnitude):
        raise ValueError("Expected a nonzero finite vector.")
    return [v / magnitude for v in values]


def _number(n):
    return type(n) in (float, int) and abs(n) <= 1e100


def _positive(value, name):
    if type(value) is not int or value <= 0:
        raise ValueError(f"{name} must be a positive integer.")


class HNSW:
    """Incremental cosine index. Keys are zero-based insertion positions."""

    _M = 8
    _BUILD_EF = 40
    _TOP = 15

    def __init__(self, dimensions):
        _positive(dimensions, "dimensions")
        self.dimensions = dimensions
        self._vectors = []
        self._links = []
        self._entry = None
        self._rng = Random(7)

    def __len__(self):
        return len(self._vectors)

    @property
    def layers(self):
        return len(self._links[self._entry]) if self._entry is not None else 0

    def _vector(self, values):
        if (not isinstance(values, (list, tuple)) or len(values) != self.dimensions
                or not all(_number(v) for v in values)):
            raise ValueError(f"Expected {self.dimensions} finite coordinates.")
        return _unit(values)

    def _level(self):
        level = 0
        while level < self._TOP and self._rng.random() < 1 / self._M:
            level += 1
        return level

    def _layer(self, query, entry, level, ef):
        """Best-first traversal. Frontier nearest first, retained set worst first."""
        distance = 1 - _dot(query, self._vectors[entry])
        frontier, kept = [(distance, entry)], [(-distance, -entry)]
        visited = {entry}
        while frontier:
            distance, current = heappop(frontier)
            if len(kept) == ef and distance > -kept[0][0]:
                break
            for neighbor in self._links[current][level]:
                if neighbor in visited:
                    continue
                visited.add(neighbor)
                d = 1 - _dot(query, self._vectors[neighbor])
                item = (-d, -neighbor)
                if len(kept) < ef:
                    heappush(kept, item)
                elif item > kept[0]:
                    heapreplace(kept, item)
                else:
                    continue
                heappush(frontier, (d, neighbor))
        return sorted((-d, -i) for d, i in kept)

    def _prune(self, row, links, level):
        cap = self._M if level else 2 * self._M
        if len(links) > cap:
            # Retain immediate insertion neighbors at the base. Even identical
            # embeddings remain reachable after many rounds of edge pruning.
            point = self._vectors[row]
            links.sort(key=lambda i: (level == 0 and abs(row-i) != 1, -_dot(point, self._vectors[i]), i))
            del links[cap:]

    def add(self, vector):
        """Insert one vector and return its ordinal."""
        point = self._vector(vector)
        level = self._level()
        key, top, entry = len(self), self.layers - 1, self._entry
        self._vectors.append(point)
        self._links.append([[] for _ in range(level + 1)])
        if key:
            for layer in range(top, level, -1):
                entry = self._layer(point, entry, layer, 1)[0][1]
            for layer in range(min(top, level), -1, -1):
                nearby = self._layer(point, entry, layer, self._BUILD_EF)
                entry = nearby[0][1]
                links = [i for _, i in nearby[:self._M]]
                if layer == 0 and key - 1 not in links:
                    links.append(key - 1)
                self._links[key][layer] = links
                for neighbor in links:
                    reverse = self._links[neighbor][layer]
                    reverse.append(key)
                    self._prune(neighbor, reverse, layer)
        if level > top:
            self._entry = key
        return key

    def search(self, vector, limit=5, *, ef=32):
        """Return (ordinal, cosine) pairs. Increasing ef widens the base-layer search."""
        _positive(limit, "limit")
        _positive(ef, "ef")
        point = self._vector(vector)
        if not self:
            return []
        entry = self._entry
        for layer in range(self.layers - 1, 0, -1):
            entry = self._layer(point, entry, layer, 1)[0][1]
        hits = self._layer(point, entry, 0, max(ef, limit))
        return [(i, max(-1.0, min(1.0, 1 - d))) for d, i in hits[:limit]]

    def _restore(self, vectors, links):
        count = len(vectors)
        if not isinstance(links, list) or len(links) != count:
            raise ValueError("Invalid graph size.")
        for key, levels in enumerate(links):
            if not isinstance(levels, list) or len(levels) != self._level() + 1:
                raise ValueError("Invalid graph levels.")
            for level, neighbors in enumerate(levels):
                if (not isinstance(neighbors, list) or len(neighbors) > (self._M if level else self._M*2)
                        or any(type(i) is not int or i == key or not 0 <= i < count for i in neighbors)
                        or len(neighbors) != len(set(neighbors))):
                    raise ValueError("Invalid graph neighbors.")
                if level == 0 and key and (key-1 not in neighbors or key not in links[key-1][0]):
                    raise ValueError("Disconnected graph backbone.")
        for levels in links:
            for level, neighbors in enumerate(levels):
                if any(len(links[i]) <= level for i in neighbors):
                    raise ValueError("Graph edge points to an absent level.")
        self._vectors = [self._vector(row) for row in vectors]
        self._links = links
        self._entry = max(range(count), key=lambda i: len(links[i]), default=None)


def _orthogonalize(columns):
    """Modified Gram-Schmidt with rank truncation for repeated documents."""
    basis = []
    for column in columns:
        for direction in basis:
            scale = _dot(column, direction)
            column = [x - scale*y for x, y in zip(column, direction)]
        length = hypot(*column)
        if length > 1e-10:
            basis.append([v / length for v in column])
    return basis


def _fit(rows):
    """Learn a low-rank term projection with block power iteration on X Xᵀ.

    Rows of X are normalized TF-IDF documents. If X ≈ U Σ Vᵀ, the term
    basis Xᵀ U ≈ V Σ gives stronger shared concepts more weight at query time.
    """
    n = len(rows)
    rank = min(n, _MAX_DIMENSIONS, max(4, (3*n + 3)//4))
    gram = [[0.0]*n for _ in range(n)]
    for i, row in enumerate(rows):
        for j in range(i + 1):
            left, right = row, rows[j]
            if len(left) > len(right):
                left, right = right, left
            gram[i][j] = gram[j][i] = sum(x*right.get(t, 0.0) for t, x in left.items())

    rng = Random(37)
    directions = [[rng.uniform(-1, 1) for _ in range(n)] for _ in range(rank)]
    for _ in range(6):
        directions = _orthogonalize([[_dot(row, v) for row in gram] for v in directions])
    projection = defaultdict(lambda: [0.0]*len(directions))
    for i, row in enumerate(rows):
        for term, value in row.items():
            projected = projection[term]
            for k, direction in enumerate(directions):
                projected[k] += value * direction[i]
    return dict(projection)


class HybridIndex:
    """Immutable document index. Search results are independent JSON records."""

    def __init__(self, docs, *, aliases=None):
        self._corpus(docs, {} if aliases is None else aliases)
        self._basis = _fit(self._rows)
        self._index = HNSW(len(next(iter(self._basis.values()))))
        for row in self._rows:
            self._index.add(self._project(row))

    def _corpus(self, docs, aliases):
        if not isinstance(docs, (list, tuple)) or not 1 <= len(docs) <= _MAX_DOCUMENTS:
            raise ValueError(f"Provide 1 to {_MAX_DOCUMENTS} documents.")
        self._docs, self._titles, self._tokens, self._postings = [], [], [], defaultdict(list)
        self._surface_terms = []
        seen, lengths, total = set(), [], 0
        for i, doc in enumerate(docs):
            if not isinstance(doc, dict) or any(
                not isinstance(doc.get(k), str) for k in ("id", "title", "text")
            ):
                raise ValueError("Each document needs string id, title and text fields.")
            key, title, text = doc["id"], doc["title"], doc["text"]
            if not key.strip() or key in seen:
                raise ValueError("Document IDs must be nonempty and unique.")
            seen.add(key)
            total += len(key) + len(title) + len(text)
            if total > 1_000_000:
                raise ValueError("Corpus exceeds one million characters.")
            self._docs.append({"id": key, "title": title, "text": text})
            heading, body = _terms(title), _terms(text)
            self._titles.append(set(heading))
            self._tokens.append((heading, body))
            tf = Counter(heading + heading + body)
            self._surface_terms.append(set(tf))
            if not tf:
                raise ValueError(f"Document {i + 1} has no indexable tokens.")
            lengths.append(sum(tf.values()))
            for term, freq in tf.items():
                self._postings[term].append((i, freq))
            if len(self._postings) > _MAX_TERMS:
                raise ValueError(f"Corpus exceeds {_MAX_TERMS} distinct terms.")
        n = len(docs)
        avg = sum(lengths) / n
        self._norm = [1.2 * (0.25 + 0.75 * size / avg) for size in lengths]
        self._idf = {t: log1p((n - len(p) + 0.5) / (len(p) + 0.5)) for t, p in self._postings.items()}
        self._forms = defaultdict(list)
        for token in self._postings:
            self._forms[_stem(token)].append(token)
        # Keep literal postings separate. Fit the latent subspace on concept
        # frequencies so different spellings share contextual neighborhoods.
        self._vocabulary = _Vocabulary(self._docs, aliases)
        counts, df = [], Counter()
        self._surfaces = []
        self._pairs = []
        for doc in self._docs:
            surface, tf, pairs = {}, Counter(), set()
            for field, weight in (("title", 2), ("text", 1)):
                for sentence in re.split(r"(?<=[.!?])\s+|\n+", doc[field]):
                    previous = None
                    for concept, word in self._vocabulary.encode(sentence):
                        tf[concept] += weight
                        surface.setdefault(concept, word)
                        # Keep the constituents of a phrase searchable too.
                        # For example, the query "order" should still find a
                        # document whose only mention is "purchase order".
                        if " " in word:
                            for token in _terms(word):
                                stem = _stem(token)
                                part = self._vocabulary.forms.get((stem,), stem)
                                if part != concept:
                                    tf[part] += weight
                                    surface.setdefault(part, token)
                        if previous is not None and previous != concept:
                            pairs.add((previous, concept))
                        previous = concept
            self._surfaces.append(surface)
            self._pairs.append(pairs)
            counts.append(tf)
            df.update(tf.keys())
        if len(df) > _MAX_TERMS:
            raise ValueError(f"Corpus exceeds {_MAX_TERMS} distinct concepts.")
        self._semantic_idf = {t: log1p((n - freq + 0.5) / (freq + 0.5)) for t, freq in df.items()}
        self._rows = [self._weight(tf) for tf in counts]
        self._vocabulary.add_query_forms(self._semantic_idf)

    def _weight(self, counts):
        weights = {word: (1 + log(freq)) * (1 + self._semantic_idf[word]) for word, freq in counts.items()}
        length = hypot(*weights.values())
        return {word: value / length for word, value in weights.items()}

    def _project(self, row):
        embedding = [0.0] * len(next(iter(self._basis.values())))
        for term, value in row.items():
            for k, coordinate in enumerate(self._basis[term]):
                embedding[k] += value * coordinate
        return embedding

    def _bm25(self, query):
        scores = defaultdict(float)
        for term in query:
            for doc, freq in self._postings[term]:
                scores[doc] += self._idf[term] * freq * 2.2 / (freq + self._norm[doc])
        return scores

    def search(self, question, mode="hybrid", limit=5, *, minimum=0):
        """Search by BM25, latent cosine, or reranked reciprocal rank fusion."""
        if not isinstance(question, str) or not question.strip() or len(question) > 10_000:
            raise ValueError("Provide a question with 1 to 10,000 characters.")
        if mode not in ("lexical", "dense", "hybrid"):
            raise ValueError("Choose lexical, dense or hybrid retrieval.")
        _positive(limit, "limit")
        if not _number(minimum) or not 0 <= minimum <= 100:
            raise ValueError("minimum must be a score from 0 to 100.")
        # A definition request can contain many conversational words and
        # just one real concept. Keep the usual unknown-topic guard intact.
        topic = _quoted_topic(question)
        focus = topic or question
        tokens = _terms(focus)
        known = Counter(t for t in tokens if t in self._postings)
        if topic and mode == "lexical":
            for token in tokens:
                for form in self._forms.get(_stem(token), ()):
                    known.setdefault(form, 1)
        units = [(key, word) for key, word in self._vocabulary.encode(focus) if word not in _FILLERS]
        if not units:
            units = list(self._vocabulary.encode(focus))
        mapped = {key: word for key, word in units if key in self._basis}
        unique = len({key for key, _ in units})
        query_coverage = len(mapped) / max(1, unique)
        if (not known and mode == "lexical") or (not mapped and mode != "lexical"):
            return []
        # An inferred limit or validity expression on its own cannot support
        # a different, unknown subject ("upper bound for snowfall").
        if mode != "lexical" and len(mapped) == 1 and unique > 1:
            matched, = mapped.values()
            if tuple(map(_stem, matched.split())) in self._vocabulary.expanded:
                return []

        lexical = self._bm25(known)
        ordered = sorted(lexical, key=lambda i: (-lexical[i], i))
        lr = {row: rank for rank, row in enumerate(ordered, 1)}
        vector = self._project(self._weight(Counter(key for key, _ in units if key in mapped)))
        pool = max(16, 4 * limit)
        hits = self._index.search(vector, pool) if mode != "lexical" and any(vector) else []
        dr = {row: rank for rank, (row, cosine) in enumerate(hits, 1) if cosine >= 0.20}
        point = _unit(vector) if any(vector) else None
        candidates = set(ordered[:pool]) if mode != "dense" else set()
        if mode != "lexical":
            candidates.update(dr)
        # Unfamiliar questions sometimes hit just one incidental word in
        # otherwise unrelated passages. Require corroborating concepts in at
        # least one candidate for longer questions with missing vocabulary.
        if (
            mode != "lexical"
            and unique >= 3
            and query_coverage <= 0.5
            and not any(sum(t in self._rows[i] for t in mapped) >= 2 for i in candidates)
        ):
            return []
        # Compact noun phrases are often reordered in a question, or split by
        # one modifier. Compare adjacent concepts within a sentence to short
        # windows in the query. Scoring these separately preserves word order
        # in the literal channel and avoids training a huge bigram vocabulary.
        keys = [key for key, _ in units]
        pairs = {
            (left, right)
            for pos, left in enumerate(keys)
            for right in keys[pos + 1 : pos + 3]
            if left != right and left in mapped and right in mapped
        }
        pairs |= {(right, left) for left, right in pairs}
        importance = {key: 1 + self._semantic_idf[key] for key in mapped}
        mass = sum(importance.values())
        # Conventional rank fusion over-rewards one incidental literal match
        # when most of the useful query came through aliases or inflections.
        literal_share = sum(word in known for word in mapped.values()) / max(1, len(mapped))
        lexical_weight = 0.55 * literal_share
        results = []
        for i in candidates:
            doc = self._docs[i]
            bm25 = lexical.get(i, 0.0)
            cosine = max(-1.0, min(1.0, _dot(point, self._index._vectors[i]))) if point else 0.0
            matches = [t for t in known if t in self._surface_terms[i]]
            concepts = {
                word: self._surfaces[i][key] for key, word in mapped.items() if key in self._rows[i]
            }
            if mode == "hybrid" and not concepts and i not in dr:
                continue
            coverage = len(concepts) / max(1, unique)
            related = sum(importance[key] for key in mapped if key in self._rows[i]) / max(1, mass)
            proximity = bool(pairs & self._pairs[i])
            headline = sum(t in self._titles[i] for t in known) / max(1, len(known))
            phrase = 1 < len(tokens) <= 12 and any(
                " " + " ".join(tokens) + " " in " " + " ".join(words) + " " for words in self._tokens[i]
            )
            # Bounded reciprocal ranks allow both signals to contribute even
            # when the units of the raw scores are incomparable.
            lexical_vote = 11 / (10 + lr[i]) if i in lr else 0.0
            dense_vote = 11 / (10 + dr[i]) if i in dr else 0.0
            fusion = lexical_weight * lexical_vote + (1 - lexical_weight) * dense_vote
            saturation = bm25 / (bm25 + 1.5)
            if mode == "lexical":
                strength = saturation
            elif mode == "dense":
                strength = 0.62 * cosine + 0.23 * related + 0.15 * proximity
                if topic and tokens and all(t in self._surface_terms[i] for t in tokens):
                    # Favor the quoted spelling over words in the same concept family.
                    strength += 0.15
            else:
                strength = (
                    0.28 * fusion
                    + 0.07 * literal_share * saturation
                    + 0.22 * max(0, cosine)
                    + 0.18 * related
                    + 0.15 * proximity
                    + 0.04 * headline
                    + 0.06 * phrase
                )
            score = round(100 * min(1, strength), 4)
            if score >= minimum:
                hit = dict(
                    doc,
                    score=score,
                    lexical=round(bm25, 6),
                    dense=round(cosine, 6),
                    lexical_rank=lr.get(i),
                    dense_rank=dr.get(i),
                    fusion=round(fusion, 6),
                    terms=matches,
                    phrase=phrase,
                    semantic_terms=concepts,
                    coverage=round(coverage, 6),
                    query_coverage=round(query_coverage, 6),
                )
                results.append((strength, i, hit))
        results.sort(key=lambda row: (-row[0], row[1]))
        return [hit for _, _, hit in results[:limit]]

    def stats(self):
        return {
            "documents": len(self._docs),
            "dimensions": self._index.dimensions,
            "layers": self._index.layers,
            "terms": len(self._postings),
            "concepts": len(self._basis),
            "abbreviations": len(self._vocabulary.learned),
            "alias_groups": len(self._vocabulary.aliases),
            "edges": sum(len(level) for levels in self._index._links for level in levels),
        }

    def dumps(self):
        """Save documents, fitted projection and all graph levels as checksummed JSON."""
        payload = json.dumps(
            {
                "documents": self._docs,
                "basis": self._basis,
                "links": self._index._links,
                "aliases": self._vocabulary.aliases,
            },
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
        return _MAGIC + crc32(payload).to_bytes(4, "big") + payload

    @classmethod
    def loads(cls, blob):
        """Restore the fitted index without training the embedding model or reinserting rows."""
        if not isinstance(blob, bytes) or len(blob) > 32_000_000 or not blob.startswith(_MAGIC):
            raise ValueError("Expected a Calder v2 index of at most 32 MB.")
        prefix = len(_MAGIC)
        payload = blob[prefix + 4 :]
        if not payload or crc32(payload).to_bytes(4, "big") != blob[prefix : prefix + 4]:
            raise ValueError("Index checksum mismatch.")
        try:
            fields = json.loads(payload.decode("utf-8"))
        except (ValueError, RecursionError) as exc:
            raise ValueError("Unreadable index payload.") from exc
        if not isinstance(fields, dict) or set(fields) != {"documents", "basis", "links", "aliases"}:
            raise ValueError("Invalid index fields.")
        index = cls.__new__(cls)
        index._corpus(fields["documents"], fields["aliases"])
        basis = fields["basis"]
        if not isinstance(basis, dict) or basis.keys() != index._semantic_idf.keys():
            raise ValueError("Projection vocabulary differs from indexed terms.")
        first = next(iter(basis.values()))
        if not isinstance(first, list) or not 1 <= len(first) <= min(_MAX_DIMENSIONS, len(index._docs)):
            raise ValueError("Invalid latent dimension count.")
        for vector in basis.values():
            if (
                not isinstance(vector, list)
                or len(vector) != len(first)
                or not all(_number(v) and abs(v) <= len(index._docs) for v in vector)
            ):
                raise ValueError("Invalid projection coordinates.")
        index._basis = basis
        index._index = HNSW(len(first))
        index._index._restore([index._project(row) for row in index._rows], fields["links"])
        return index
