"""Shared evidence retrieval and source selection for agents, chains and experiments."""
from collections import defaultdict
from copy import deepcopy
import os
import re

from . import neural
from .evaluation import numbers, tokens
from .retrieval import HybridIndex, concepts


DEFAULTS = dict(advanced=False, neural=False, hyde=False, cross_encoder=False, budget=6400)
CODE = re.compile(r"\b[A-Za-z]{1,8}-\d[\w-]*\b")
_NAMED = re.compile(
    r"\b(hotel|site|property|work order|purchase order|po|wo|invoice|ticket|case|order)"
    r"\s*#?\s*(\d{1,12})\b", re.I)
_CLAUSES = re.compile(
    r"\s*(?:[;?]+|,\s*(?:and\s+)?(?=what|how|why|who|where|which|when|does|can)|"
    r"\band\s+(?=what|how|why|who|where|which|when|does|can))\s*", re.I)
_BOUNDARY = re.compile(r"(?<=[.!?])\s+|[\r\n]+")
_QUALIFIER = re.compile(r"\b(?:only if|only when|unless|provided that|subject to|conditional on)\b", re.I)
_FIELD = re.compile(
    r"\b(?:what is|what's|which is|provide|show|give)(?: me)? (?:the )?"
    r"((?:[\w-]+ ){1,3})(number|id|identifier|code)\b(?=\s*(?:[?.!]|$|for\b|on\b|of\b|assigned\b))",re.I)
_VALUE = re.compile(r"\d|\b(?!ID\b|NA\b|N/A\b)[A-Z]{2,16}\b")


def options_checked(options):
    if options is None:
        options = {}
    if not isinstance(options, dict) or set(options) - set(DEFAULTS):
        raise ValueError("Unknown evidence option.")
    result = DEFAULTS | options
    if any(type(result[k]) is not bool for k in DEFAULTS if k != "budget"):
        raise ValueError("Evidence switches must be true or false.")
    if type(result["budget"]) is not int or not 256 <= result["budget"] <= 8000:
        raise ValueError("Use an evidence budget of 256 to 8,000 characters.")
    if not result["advanced"] and any(result[k] for k in ("neural", "hyde", "cross_encoder")):
        raise ValueError("Enable advanced retrieval before choosing a model for retrieval.")
    return result


def capabilities():
    return neural.capabilities()


def embed(texts):
    if not isinstance(texts, list) or any(not isinstance(t, str) for t in texts):
        raise ValueError("Provide a list of strings to embed.")
    return neural.vectors(texts, capabilities()["neural"])


def references(text):
    """Normalize codes and numbered entities, keeping e.g. machine revisions intact."""
    refs = {code.upper() for code in CODE.findall(text)}
    aliases = {"work order": "WO", "purchase order": "PO", "hotel": "Hotel", "site": "Site"}
    for label, number in _NAMED.findall(text):
        label = aliases.get(label.lower(), label.title() if len(label) > 2 else label.upper())
        refs.add(label + ("-" if label in ("PO", "WO") else " ") + str(int(number)))
    return refs


def _refs(doc):
    return references("\n".join(doc.get(k, "") for k in ("id", "title", "text")))


_TYPED = re.compile(
    r"\b(?:what(?: is|'s)|which is|provide|show|give|tell)(?: me)? (?:the )?"
    r"((?:[\w-]+\s+){0,3}(?:address|e-?mail|deadline|date|time|duration|turnaround|window))"
    r"(?=\s*(?:[?.!]|$|for\b|on\b|of\b|to\b|under\b))",re.I)
_WHEN = re.compile(
    r"\b(?:\d{1,4}[./:-]\d{1,2}|\d+\s*(?:am|pm)|(?:mon|tues|wednes|thurs|fri|satur|sun)day|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* \d{1,2}|"
    r"(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|next|same|each|every|several)"
    r"[- ](?:(?:business|calendar|working)[- ])?(?:seconds?|minutes?|hours?|days?|weeks?|months?|years?)|"
    r"noon|midnight|tomorrow|immediately|instant(?:ly)?|overnight)\b",re.I)
_STREET = re.compile(r"\b(?:p\.?\s*o\.?\s+box\s+\d+|\d+\s+(?:[\w.-]+\s+){1,5}"
                     r"(?:street|st|road|rd|lane|ln|way|avenue|ave|drive|dr|blvd|boulevard|plaza|court|ct))\b",re.I)

# A matching subject (e.g. an order number) does not establish a requested
# attribute. Require both its meaning and a value in one statement. Dates,
# charges and phone numbers from other sentences are not interchangeable.
_DURATION = (r"\b(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|twelve|"
             r"fifteen|twenty|thirty|sixty|ninety|a|an)[ -](?:(?:business|calendar|working)[ -])?"
             r"(?:minutes?|hours?|days?|weeks?|months?|years?)\b|\b(?:lifetime|indefinitely|forever)\b")
_DATE = (r"\b(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|"
         r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* \d{1,2}|"
         r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|tomorrow|immediately|noon|midnight|"
         r"\d{1,2}:\d{2}|net[- ]?\d+|on receipt|upon (?:receipt|delivery|acceptance))\b")
_RATE = r"\d\s*(?:%|percent\b|basis points?\b|bps\b)"
_COST = r"(?:[$€£]|\b(?:USD|EUR|GBP)\s*)\d|\d\s*(?:dollars?|cents?|euros?|USD|EUR|GBP)\b"
_DETAILS = {
    # Question cue, evidence cue, value or explicit negative policy
    "payment due": (r"\b(?:pay(?:ments?|able)?|invoice\w*|paid)\b.{0,35}\b(?:due|deadline)\b|"
                    r"\b(?:when|due date)\b.{0,30}\b(?:pay|paid|payable)\b",
                    r"\b(?:due|payable|pay by|must (?:be paid|pay)|payment terms|net[- ]?\d+)\b",
                    _DATE+"|"+_DURATION+r"|\b(?:due|payable|paid|pay) (?:on|upon|at|after|before) \w+"),
    "interest rate": (r"\b(?:interest rate|rate of interest|APR)\b",
                      r"\b(?:interest|APR|overdue|late payments?)\b",
                      _RATE+r"|\b(?:interest.free|no interest|interest (?:is )?(?:waived|does not apply))\b"),
    "discount": (r"\b(?:which|what|how much|is there|do we|does)\b.{0,38}\b(?:discount|rebate)s?\b",
                 r"\b(?:discount|rebate)s?\b", _RATE+"|"+_COST+r"|\bno (?:early payment )?(?:discount|rebate)s?\b"),
    "warranty duration": (r"\b(?:how long|duration|length|term)\b.{0,42}\bwarrant\w*|\bwarranty (?:duration|period|term)\b",
                          r"\b(?:warrant\w*|guarantee\w*|coverage)\b", _DURATION+"|"+_DATE+r"|\bno warranty\b"),
    "retention period": (r"\bhow long\b.{0,45}\b(?:keep|retain\w*|archiv\w*|stor\w*)\b|\bretention period\b",
                         r"\b(?:keep|kept|retain\w*|retention|archiv\w*|stor\w*|purg\w*|delet\w*)\b",
                         _DURATION+"|"+_DATE+r"|\bno retention\b"),
    "dispute deadline": (r"\b(?:deadline|how long|time limit|when)\b.{0,50}\b(?:disput\w*|appeal\w*|contest\w*)\b",
                         r"\b(?:disput\w*|appeal\w*|contest\w*)\b",_DATE+"|"+_DURATION+r"|\bno (?:deadline|time limit)\b"),
    "phone number": (r"\b(?:phone|telephone|contact|hotline|mobile) (?:number|no\.?)\b",
                     r"\b(?:call|phone|telephone|tel|contact|hotline|mobile)\b",
                     r"(?<![\w-])(?:\+?\d[\s().-]*){6,14}\d\b|\b(?:ext(?:ension)?\.?|dial|call)[: ]+\d{3,6}\b"),
    "insurance coverage": (r"\bhow much\b.{0,30}\binsurance\b|\binsurance (?:limit|amount)\b",
                           r"\b(?:insurance|insur[ea]\w*|coverage)\b", _COST+r"|\b(?:uninsured|no coverage|not insured)\b"),
    "cancellation fee": (r"\b(?:cancellation|cancelation) (?:charge|fee|cost)\b",
                         r"\bcancel\w*\b", _COST+"|"+_RATE+r"|\b(?:no (?:cancellation )?(?:charge|fee)|free|waived)\b"),
}


_AMOUNT = re.compile(r"(?:[$€£]|\b(?:USD|EUR|GBP)\b)\s*\d+(?:,\d{3})*(?:\.\d+)?"
                     r"|\b\d+(?:,\d{3})*(?:\.\d+)?\s*(?:dollars?|euros?|USD|EUR|GBP)\b", re.I)
_PRICE = re.compile(r"\b(?:fees?|charges?|pricing|prices?|costs?|how much)\b", re.I)
_REPORTED = re.compile(r"\b(?:told|heard|thought|quoted|believe|claims?|supposedly|allegedly)\b", re.I)
_TERMS = re.compile(r"\b(?:if|after|before|when|unless|requires?|subject to|upon|once|provided that)\b", re.I)
_GENERIC = set(("actual recorded current correct compare both verify confirm file reported "
                "told heard thought quoted believe claim claims supposedly allegedly "
                "cost costs fee fees price prices charge charges condition conditions "
                "installation installations payment delivery service order invoice contract "
                "customer company work refund refunds terms usd eur gbp").split())


def verification_question(question):
    """Keep the original question for display and scoring. Don't prime the writer with hearsay."""
    cue = _REPORTED.search(question)
    if not cue or not _PRICE.search(question):
        return question
    amount = _AMOUNT.search(question, cue.end())
    # Preserve yes/no checks, comparisons, and monetary filters. Those requests
    # need the supplied number to remain answerable.
    if (not amount or not re.search(r"\b(?:what|how much|which)\b", question[amount.end():], re.I)
            or re.search(r"\b(?:under|over|below|above|between|than|least|most|up to)\s*$",
                         question[:amount.start()], re.I)):
        return question
    return question[:amount.start()] + "an unverified amount" + question[amount.end():]


def _names(text):
    return {word.casefold() for word in re.findall(r"\b[A-Z][\w-]*\b", text)}


def _record_names(doc):
    """A capitalized subject repeated in the heading and body is stronger than a title alone."""
    return _names(CODE.sub("", doc["text"])) & _names(doc.get("title", "")) - _GENERIC


def _subject_names(question, sources):
    """Identify subjects independently of suggested numbers and retrieval rank."""
    text = _NAMED.sub("", CODE.sub("", question))
    words = tokens(text) - _GENERIC
    if _PRICE.search(question):
        explicit = words & _names(text)
        if explicit:
            return explicit
    return {name for doc in sources for name in _record_names(doc) if name in words}


def _named(doc, names):
    return bool(names & tokens(doc.get("title", "") + " " + doc["text"]))


def _price_bounds(question, doc, names):
    """Separate neighboring priced records without changing parent offsets or citation IDs."""
    text = doc["text"]
    full = (0, len(text))
    if not names or not _PRICE.search(question):
        return full
    prices = [(a, b) for a, b in _sentences(text) if _AMOUNT.search(text[a:b])]
    matching = [(a, b) for a, b in prices if names & tokens(text[a:b])]
    if not matching or len(matching) == len(prices):
        return full
    # A separate sentence may give a deposit, exception or prerequisite for
    # the same job. Split only at another record with an ID or parallel topic.
    topic = concepts(question) - concepts(" ".join(names))
    lo, hi = full
    for a, b in prices:
        line = text[a:b]
        if (a, b) in matching or not (references(line) or (_names(line) and topic & concepts(line))):
            continue
        if b <= matching[0][0]:
            lo = matching[0][0]
        if a >= matching[-1][1]:
            hi = len(text[:a].rstrip())
            break
    return lo, hi


def subject_mismatch(question, claim, sources):
    """Reject a different priced record, even in an otherwise exact quote."""
    if not _PRICE.search(question):
        return False
    names = _subject_names(question, sources)
    if not names:
        return False
    eligible = relevant_sources(question, sources)
    other = [doc for doc in sources if doc not in eligible]
    matched = []
    for doc in eligible:
        if not _named(doc, names):
            continue
        lo, hi = _price_bounds(question, doc, names)
        text = doc["text"]
        matched.append(dict(doc, text=text[lo:hi]))
        if lo or hi < len(text):
            other.append(dict(text=text[:lo] + "\n" + text[hi:]))
    other_refs = {ref for doc in other for ref in _refs(doc)}
    target_refs = {ref for doc in matched for ref in _refs(doc)}
    if references(claim) & (other_refs - target_refs):
        return True
    amounts = set(_AMOUNT.findall(claim))
    if not amounts:
        return False
    competing = {a for doc in other for a in _AMOUNT.findall(doc["text"])}
    supported = {a for doc in matched for a in _AMOUNT.findall(doc["text"])}
    if amounts & (competing - supported):
        return True
    if not names & tokens(claim):
        if any(doc["text"].strip() in claim for doc in other):
            return True
        # An answer can omit the name, but cannot replace the named subject
        # of the same quoted sentence with a different one.
        lead = re.match(r"^([A-Z][\w-]*)\s+(\w+)", claim)
        if lead and lead[1].casefold() in tokens(claim):
            for doc in matched:
                for line in _BOUNDARY.split(doc["text"]):
                    words = line.casefold().split()
                    if (len(words) > 1 and words[0] in names and words[1] == lead[2].casefold()
                            and lead[1].casefold() not in tokens(line)):
                        return True
    return False


def _fields(question):
    fields = [m[1]+m[2] for m in _FIELD.finditer(question)]+[m[1] for m in _TYPED.finditer(question)]
    details = [key for key, (cue, _, _) in _DETAILS.items() if re.search(cue, question, re.I)]
    # A specific deadline can be expressed as "net 30" or a relative period.
    if "payment due" in details or "dispute deadline" in details:
        fields = [f for f in fields if not f.lower().endswith(("deadline", "due date"))]
    return list(dict.fromkeys([*details, *fields]))


def _field_supported(label,doc):
    """Require the requested identifier or an explicitly labeled value in the same passage."""
    words = label.casefold().split()
    # A topical match alone cannot substantiate a specific contact detail or time.
    body=doc.get("text","")
    if label.lower() in _DETAILS:
        _, subject, value = _DETAILS[label.lower()]
        return any(re.search(subject, piece, re.I) and re.search(value, piece, re.I)
                   for piece in _BOUNDARY.split(body))
    if words[-1] in ("date","deadline","time","duration","turnaround","window"):
        return bool(_WHEN.search(re.sub(r"(?:[$€£]|USD\s*)[\d.,]+", "", body)) or re.search(r"\b(?:no|without|unlimited|not subject to a) "
            r"(?:time limit|deadline|cutoff|waiting period)\b",body,re.I))
    if words[-1] in ("email","e-mail","address"):
        email=bool(re.search(r"[^\s@]+@[^\s@]+\.[\w-]+",body))
        if "email" in words or "e-mail" in words:
            return email
        if "ip" in words:
            return bool(re.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b",body))
        if "web" in words:
            return bool(re.search(r"https?://\S+",body))
        return bool(_STREET.search(body) or (len(words)==1 and email) or
                    re.search(r"\baddress\s*(?:is|[:=])\s*\d+\s+\w+", body,re.I))
    modifier = words[-2]
    variants = {modifier}
    if modifier in ("phone","telephone","contact"):
        variants.update(("phone","telephone","tel"))
    if words[-3:-1] in (["purchase","order"],["work","order"]):
        variants = {words[-3],"po" if words[-3]=="purchase" else "wo"}
    if modifier=="invoice":
        variants.add("inv")
    heading = doc.get("title","")
    for piece in _BOUNDARY.split(doc.get("text","")):
        terms = re.findall(r"[^\W\d_]+",(heading+" "+piece).casefold())
        if variants.intersection(terms) and (_VALUE.search(piece) or
                re.search(r"\bcode\s*(?:is|[:=])\s*[a-zA-Z]{2,32}\b",piece,re.I)):
            return True
    return False


def missing(question, docs):
    requested = references(question)
    for doc in docs:
        if not requested:
            break
        requested -= _refs(doc)
    for label in _fields(question):
        if not any(_field_supported(label,doc) for doc in docs):
            requested.add(label)
    return sorted(requested)


def decompose(question):
    """Unique questions from explicit clauses, preserving the original as query zero."""
    original = question.strip()
    parts = [q.strip(" ,?") for q in _CLAUSES.split(original) if len(tokens(q)) >= 1]
    if len(parts) < 2:
        # Also support short compound searches like "freight costs and delivery dates".
        parts = [q.strip(" ,?") for q in re.split(r"\s+and\s+", original, flags=re.I)
                 if len(tokens(q)) >= 2]
    return list(dict.fromkeys([original, *parts[:5]])) if len(parts) >= 2 else [original]


def guard(question, hits, limit=3):
    """Require exact anchors before expansion, after filtering and before answering."""
    requested = references(question)
    verified = verification_question(question)
    parts = decompose(verified)[1:]
    fields = _fields(question)
    if verified != question:
        # Do this before truncation, even with a one-passage budget. Keep the
        # other candidates in the retrieval trace when space permits.
        names = _subject_names(question, hits)
        if names:
            hits = sorted(hits, key=lambda doc: (not _named(doc, names), not _AMOUNT.search(doc["text"])))
    if not requested and not parts and not fields:
        return hits[:limit]
    if missing(question, hits):
        return []
    if fields and not parts:
        hits = [h for h in hits if all(_field_supported(label,h) for label in fields)]
        if missing(question,hits):
            return []
    # Citations to a specific work order should lead with its actual record. A
    # general price policy cannot replace a requested work order.
    codes = {k for k in requested if CODE.fullmatch(k)}
    anchors, rest = [], []
    remaining = set(requested)
    for hit in sorted(hits, key=lambda h: h["id"].upper() not in codes):
        match = remaining & _refs(hit)
        if match:
            remaining -= match
            anchors.append(hit)
        else:
            rest.append(hit)
    if len(anchors) > limit:
        return []
    if codes and not parts:
        rest = [d for d in rest if codes & _refs(d)]
    # Multiple high-scoring near-duplicates can crowd out a whole clause.
    # Reserve a slot for the strongest literal support for each independent part.
    active = {d["id"] for d in anchors}
    if parts and hits:
        docs = [(d["id"],tokens(d["text"])) for d in hits]
        for part in parts:
            terms = tokens(part)
            tag, words = max(docs,key=lambda row:len(row[1] & terms))
            if len(terms & words) >= 2:
                active.add(tag)
        rest.sort(key=lambda d:d["id"] not in active)
    return (anchors + rest)[:limit]


def _sentences(text):
    start = 0
    for boundary in _BOUNDARY.finditer(text):
        end = boundary.start()
        if text[start:end].strip():
            yield start, end
        start = boundary.end()
    if text[start:].strip():
        yield start, len(text)


def _parts(docs):
    """Small indexable children with exact offsets into the immutable parent."""
    children, locations = [], {}
    for doc in docs:
        text = doc["text"]
        for start, end in _sentences(text):
            while start < end:
                stop = min(start + 550, end)
                if stop < end:
                    stop = max(text.rfind(" ", start + 350, stop), start + 350)
                if len(children) >= 512:
                    raise ValueError("Advanced search supports up to 512 passages. Use a smaller collection.")
                key = str(len(children))
                children.append(dict(id=key, title=doc["title"], text=text[start:stop]))
                locations[key] = doc["id"], start, stop
                start = stop
    return children, locations


def _passage(question, doc, *, budget, compress):
    text = doc["text"]
    lo, hi = _price_bounds(question, doc, _subject_names(question, [doc]))
    if hi - lo <= budget and not compress:
        return dict(doc, text=text[lo:hi], start=lo, end=hi)
    spans = [(a, b) for a, b in _sentences(text) if lo <= a and b <= hi]
    q = tokens(question)
    wanted = references(question)
    child = doc.get("child", {})
    if not spans:
        return None

    def affinity(span):
        a, b = span
        passage = text[a:b]
        return (len(wanted & references(passage)), a <= child.get("start", -1) < b,
                len(q & tokens(passage)), bool(_QUALIFIER.search(passage)))

    best = max(range(len(spans)), key=lambda i: affinity(spans[i]))
    start, end = spans[best]
    # Never clip a condition off the end of a sentence to fit a prompt.
    if end - start > budget:
        return None
    for neighbor in (best+1, best-1):
        if not 0 <= neighbor < len(spans):
            continue
        a, b = spans[neighbor]
        adjacent = text[a:b]
        if (_QUALIFIER.search(adjacent) or q & tokens(adjacent)) and max(b, end) - min(a, start) <= budget:
            start, end = min(a, start), max(b, end)
    return dict(doc, text=text[start:end], start=start, end=end)


def relevant_sources(question, sources):
    """Keep original objects so repairs can retain the writer's citation numbers."""
    names = _subject_names(question, sources)
    if not names:
        return sources
    verified = verification_question(question)
    disputed = verified != question
    pricing = _PRICE.search(question)
    topics = concepts(verified) - concepts(" ".join(names))
    # Compare like records. Shared headings with different subjects are
    # especially common for contracts, invoices and policy authorizations.
    headings = {frozenset(tokens(doc.get("title", "")) - names)
                for doc in sources if _named(doc, names)}
    def competitor(doc):
        title = tokens(doc.get("title", ""))
        return any(key and key < title for key in headings)

    def on_topic(doc):
        return bool(topics & concepts(doc["text"]) or (pricing and _AMOUNT.search(doc["text"])))

    focused = any(_named(doc, names) and on_topic(doc) for doc in sources)
    selected = []
    for doc in sources:
        named = _named(doc, names)
        competing_price = pricing and _AMOUNT.search(doc["text"]) and (disputed or _record_names(doc))
        if not named and (competitor(doc) or competing_price):
            continue
        if focused and named and _refs(doc) and not pricing and _AMOUNT.search(doc["text"]):
            # A priced order and a policy can both mention approval. Only
            # keep the order when the question also addresses its subject.
            if not (topics & concepts(doc.get("title", "")) or references(question) & _refs(doc)):
                continue
        needs_topic = disputed or (focused and named and _refs(doc))
        if needs_topic and not on_topic(doc) and not (pricing and _TERMS.search(doc["text"])):
            continue
        selected.append(doc)
    return selected


def select(question, hits, *, options=None, facts=""):
    """Budget source text by characters, keeping complete statements and numbering stable."""
    settings = options_checked(options)
    remaining = settings["budget"]
    chosen = []
    hits = relevant_sources(question, hits)
    # Always reserve room for actual sources. Facts alone cannot clear the evidence gate.
    if facts and hits and len(facts) <= min(2400, remaining // 2) and verification_question(question) == question:
        chosen.append(dict(id="case:live", title="Current case", text=facts, kind="record"))
        remaining -= len(facts)
    for i, doc in enumerate(hits):
        if not remaining:
            break
        allowance = min(2400, remaining)
        fair = min(allowance, max(120, remaining // (len(hits)-i)))
        portion = _passage(question, doc, budget=fair, compress=settings["advanced"])
        if portion is None and fair < allowance:
            portion = _passage(question, doc, budget=allowance, compress=True)
        if portion:
            chosen.append(portion)
            remaining -= len(portion["text"])
    docs = [d for d in chosen if d["id"] != "case:live"]
    return chosen if docs and not missing(question, docs) else []


def cited_ids(sources, refs):
    return [d["id"] for i, d in enumerate(sources, 1) if i in refs]


def uncovered(question, docs, refs):
    """Identify independently requested clauses for which evidence was available but uncited."""
    sources = [(i, d) for i, d in enumerate(docs, 1) if d["id"] != "case:live"]
    cited = [d for i, d in sources if i in refs]
    gaps = missing(question, cited)
    for part in decompose(verification_question(question))[1:]:
        terms = tokens(part)
        overlap = [(i, len(terms & tokens(d["text"]))) for i, d in sources]
        peak = max((n for _, n in overlap), default=0)
        if peak >= 2 and not any(i in refs and n == peak for i, n in overlap):
            gaps.append(part)
    return gaps


def answer_gaps(question, answer, sources, refs):
    """Check the actual response, including repaired excerpts, independently of any answer key."""
    gaps = uncovered(question, sources, refs)
    plain = re.sub(r"\[\d{1,6}\]", "", answer).strip()
    if _PRICE.search(question):
        eligible = relevant_sources(question, sources)
        if (any(subject_mismatch(question, line, sources) for line in _BOUNDARY.split(plain))
                or any(i in refs and doc not in eligible for i, doc in enumerate(sources, 1))):
            gaps.append("requested customer or record")
        if verification_question(question) != question:
            if not _AMOUNT.search(plain) and not re.search(r"\b(?:free|no charge|waived)\b", plain, re.I):
                gaps.append("recorded amount")
            if re.search(r"\bconditions?\b", question, re.I) and not _TERMS.search(plain):
                gaps.append("payment condition")
    for label in _fields(question):
        if label in gaps or _field_supported(label, {"text": plain}):
            continue
        # A concise value can omit the field name, but must occur in the
        # same cited statement as its subject. Do not borrow a nearby date.
        short = plain.strip(" .").casefold()
        if label in _DETAILS and short and re.fullmatch(_DETAILS[label][2], short, re.I):
            exact = re.compile(r"(?<![\w-])" + re.escape(short) + r"(?![\w%-]|\.\d)", re.I)
            if any(exact.search(piece) and _field_supported(label, {"text": piece})
                   for i, doc in enumerate(sources, 1) if i in refs and doc["id"] != "case:live"
                   for piece in _BOUNDARY.split(doc["text"])):
                continue
        gaps.append(label)
    # Check explicitly requested clauses separately. Source selection and a
    # correct quotation alone do not show that the writer used the relevant line.
    parts = [q.strip() for q in _CLAUSES.split(question) if q.strip()]
    response = concepts(plain)
    for part in parts:
        if not re.match(r"^(?:who|what|when|which|how|where|why)\b", part, re.I):
            continue
        topic = concepts(part)
        # Short answers can be just a value or a name. In that case require
        # a cited sentence connecting the answer to the actual question.
        asks_condition = re.search(r"\b(?:conditions?|prerequisites?|circumstances?)\b", part, re.I)
        condition = re.search(r"\b(?:if|after|before|when|unless|requires?|subject to)\b",plain,re.I)
        if (re.match(r"^when\b", part, re.I) and not _fields(part) and not condition
                and not re.search(_DATE+"|"+_DURATION+r"|\b(?:at|on|upon|during|until|once|every|never)\s+\w+"
                                  r"|\b\d{1,2}\s*(?:am|pm)\b", plain, re.I)):
            gaps.append("time or condition")
        if topic and not topic & response and not _fields(part) and not (asks_condition and condition):
            connected = any(
                topic & (terms | concepts(doc.get("id", "")+" "+doc.get("title", ""))) and response & terms
                for i, doc in enumerate(sources, 1) if i in refs
                for sentence in _BOUNDARY.split(doc["text"])
                for terms in [concepts(sentence)]
            )
            if not connected:
                gaps.append(part)
        if (re.match(r"^(?:how (?:much|many)|what amount)\b", part, re.I)
                or re.match(r"^what (?:does .+ cost|(?:is|was) (?:the )?(?:price|cost|fee|charge))\b", part, re.I)):
            # An order number is not a quantity. Match the amount to its subject
            # rather than accepting a number from a different claim.
            values = [line for line in plain.splitlines() if not topic or topic & concepts(line)]
            values = values or [plain]
            if re.match(r"^how many times\b", part, re.I):
                frequency = r"\b(?:only once|once (?:per|a|each)|once(?=\s*[.!?]?$)|twice|thrice|never)\b"
                if not any(re.search(frequency, line, re.I)
                           or any(numbers(count) for count in re.findall(r"\b(\w+) times?\b", line, re.I))
                           or re.fullmatch(r"\s*\d+\s*\.?\s*", line) for line in values):
                    gaps.append("frequency")
            elif not any(numbers(_NAMED.sub("", CODE.sub("", line)))
                       or re.search(r"\b(?:none|free|no charge|waived|zero)\b",line,re.I)
                       for line in values):
                gaps.append("quantity or amount")
    return list(dict.fromkeys(gaps))


def receipt(hits, offered, refs, options, trace):
    return dict(retrieved=[h["id"] for h in hits], offered=[d["id"] for d in offered],
                cited=cited_ids(offered, refs), used=sum(len(d["text"]) for d in offered),
                budget=options_checked(options)["budget"], trace=trace)


def _neural_queries(queries, chunks, hypothetical):
    inputs = ["search_query: " + q for q in queries]
    if hypothetical:
        inputs.append("search_document: " + hypothetical)
    encodings = embed(inputs + ["search_document: " + d["title"] + "\n" + d["text"] for d in chunks])
    docs = encodings[len(inputs):]
    for q in encodings[:len(inputs)]:
        ranked = [(d["id"], sum(a*b for a, b in zip(q, vector, strict=True)))
                  for d, vector in zip(chunks, docs, strict=True)]
        yield sorted(ranked, key=lambda item: -item[1])


def _rerank(question, hits, name):
    pairs = [dict(h, text=h["text"][h["child"]["start"]:h["child"]["end"]]) for h in hits]
    weak = name == "nomic-pairs" and not os.environ.get("CALDER_RERANK_URL", "").strip()
    if weak:
        from .pairwise import rerank
        scores = rerank(question, pairs, embed)
    else:
        scores = neural.rerank(question, [h["title"]+"\n"+h["text"] for h in pairs], name)
    for hit, score in zip(hits, scores, strict=True):
        hit["rerank_score"] = score
        if weak:
            # Title/passage training pairs are weak labels. Preserve the independent
            # retrieval signal instead of interpreting the learned score as truth.
            hit["retrieval_score"] = hit["score"]
            hit["score"] = round(.75*hit["score"] + 25*score, 4)
    if weak:
        return sorted(hits, key=lambda h: -h["score"])
    return sorted(hits, key=lambda h: -h["rerank_score"])


def hypothesis(question, docs, options, model_call):
    """Invoke HyDE as a separate, metered step before the search timer starts."""
    if options.get("hyde") and docs and not missing(question, docs):
        return neural.hypothesis(question, model_call)
    return ""


def _advanced(question, docs, mode, options, trace, hypothetical, parent_index):
    chunks, locations = _parts(docs)
    trace["children"] = len(chunks)
    if not chunks:
        return []
    queries = trace["queries"] = decompose(question)
    trace["hypothetical"] = hypothetical
    seeds = queries + ([hypothetical] if hypothetical else [])
    index = HybridIndex(chunks)
    trace["channels"] = [mode]
    # One vote per parent, per query and channel. Long parents should never win
    # merely by having more children in the candidate set.
    weights = defaultdict(float)
    child_scores = defaultdict(float)
    best = defaultdict(float)
    limits = min(len(chunks), 32)

    def vote(i, ranking, channel):
        seen = set()
        influence = .35 if i >= len(queries) else 1
        for key, score in ranking[:limits]:
            parent = locations[key][0]
            if parent in seen or score <= 0:
                continue
            seen.add(parent)
            contribution = influence * channel * score * 8 / (7 + len(seen))
            weights[parent] += contribution
            child_scores[key] += contribution
            best[parent] = max(best[parent], score*influence)

    anchored = False
    for i, q in enumerate(seeds):
        vote(i, [(r["id"], r["score"]) for r in index.search(q, mode=mode, limit=limits)], 1)
        if i < len(queries) and weights:
            anchored = True
    if options["neural"]:
        trace["channels"].append(capabilities()["neural"])
        for i, ranked in enumerate(_neural_queries(queries, chunks, hypothetical)):
            if i < len(queries) and ranked and ranked[0][1] >= .62:
                anchored = True
            vote(i, [(key, 100*max(0, similarity-.45)/.55) for key, similarity in ranked], .95)
    if not anchored:
        return []

    winners = {}
    for key, value in sorted(child_scores.items(), key=lambda p: -p[1]):
        parent, start, end = locations[key]
        winners.setdefault(parent, dict(id=key, start=start, end=end, contribution=round(value, 4)))
    # A parent can connect terms across sentences. Blend its original-query
    # evidence with the best child so a shared title alone cannot dominate.
    parents = parent_index if parent_index is not None else HybridIndex(docs)
    parent_scores = {h["id"]: h["score"] for h in parents.search(question,mode=mode,limit=len(docs))}
    rows = []
    peak = max(weights.values(), default=1)
    for doc in docs:
        key = doc["id"]
        if key not in winners:
            continue
        child = round(.65*best[key] + 35*weights[key]/peak, 4)
        parent = parent_scores.get(key)
        score = round(.6*parent + .4*child, 4) if parent is not None else child
        rows.append(dict(doc, score=score, child=winners[key], parent_score=parent, child_score=child,
                         explanation="Parent relevance and combined query ranks over child passages"))
    rows.sort(key=lambda row: -row["score"])
    if rows and options["cross_encoder"]:
        model = capabilities()["cross_encoder"]
        rows = _rerank(question, rows[:24], model)
        trace["channels"].append(model)
    return rows


def expand_graph(question, docs, seeds, hops, limit, graph=None):
    """Extend prioritized parent hits, retaining their matched child and source offsets."""
    from .knowledge import KnowledgeGraph
    if not seeds:
        return []
    anchors = {h["id"]: h for h in seeds}
    hits = (graph or KnowledgeGraph(docs)).search(question, seeds=list(anchors), hops=hops,
                                                   limit=min(100, max(8, 4*limit)))
    for hit in hits:
        seed = anchors[hit["path"][0]]
        prior = seed["score"] * (.8 ** (len(hit["path"])-1))
        hit["score"] = round(.65*hit["score"] + .35*prior, 4)
        if len(hit["path"]) == 1:
            for key in ("semantic_terms", "coverage", "query_coverage", "child", "rerank_score"):
                if key in seed:
                    hit[key] = seed[key]
    ordered = sorted(hits, key=lambda h: -h["score"])
    if len(decompose(question)) > 1:
        ordered.sort(key=lambda h: h["id"] not in anchors)
    return guard(question, ordered, limit)


def retrieve(question, docs, *, options=None, limit=3, minimum=0, mode="hybrid", index=None, hypothetical=None):
    """Return parent documents in relevance order and a JSON-safe retrieval trace."""
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 10000:
        raise ValueError("Supply a search question.")
    if type(limit) is not int or not 1 <= limit <= 512 or type(minimum) not in (int, float) or not 0 <= minimum <= 100:
        raise ValueError("Choose a valid search limit and minimum.")
    if mode not in ("lexical", "dense", "hybrid", "graph"):
        raise ValueError("Select lexical, dense, hybrid or graph retrieval.")
    settings = options_checked(options)
    graph = mode == "graph"
    if graph:
        mode = "hybrid"
    trace = dict(queries=[question], channels=[mode], missing=missing(question, docs),
                 parents=len(docs), candidates=0, hypothetical="")
    if not docs or trace["missing"]:
        return dict(hits=[], trace=trace)
    if settings["advanced"]:
        if hypothetical is None:
            hypothetical = hypothesis(question, docs, settings, None)
        ranked = _advanced(question, docs, mode, settings, trace, hypothetical, index)
    else:
        engine = index if index is not None else HybridIndex(docs)
        wider = references(question) or len(decompose(question)) > 1 or verification_question(question) != question
        ranked = engine.search(question, mode=mode, limit=len(docs) if wider else limit)
    # A document ID may only appear in metadata and have no matching body terms.
    codes = references(question)
    if codes:
        exact = [dict(d, score=100.0, explanation="Exact document ID") for d in docs if d["id"].upper() in codes]
        ranked = exact + [h for h in ranked if h["id"].upper() not in codes]
    trace["candidates"] = len(ranked)
    hits = guard(question, [r for r in ranked if r["score"] >= minimum], limit)
    if graph:
        trace["channels"].append("graph")
        anchors = hits if len(decompose(question)) > 1 else hits[:2]
        expanded = expand_graph(question, docs, anchors, 2, limit)
        hits = guard(question, [h for h in expanded if h["score"] >= minimum], limit)
    return dict(hits=deepcopy(hits), trace=trace)
