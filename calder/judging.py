"""Offline diagnostics for a finished Team run, independent of its own audit.

Scores are proxies based on cited text, reference labels and observed events.
This module cannot verify real-world facts, reliably recognize paraphrases or
prove entailment. A missing measurement is None. Never infer success from it.
"""
from collections import Counter
from dataclasses import dataclass
import re
from unicodedata import normalize

from .evaluation import COUNT_WORDS, IGNORE, polarity
from .evidence import answer_gaps, subject_mismatch
from .retrieval import concepts

_CITATION = re.compile(r"\[(\d{1,6})\]")
_BOUNDARY = re.compile(r"(?<=[.!?])\s+|[\r\n]+")
_TOKEN = re.compile(r"[\w]+(?:[-.][\w]+)+%?|[+-]?\d+(?:\.\d+)?%?|[^\W_]+")
_NUMERIC = re.compile(r"([+-]?)(\d+)(?:\.(\d+))?(%?)")
_STOP = IGNORE | {"s", "must", "please", "may", "could", "which", "having", "whose", "than",
                  "no", "never", "not", "without", "cannot", "should", "has", "does", "do", "did"}
# A few high-precision polarity pairs. Keep the dictionary deliberately small.
_OPPOSITES = (("approved", "rejected"), ("allowed", "forbidden"), ("before", "after"),
              ("above", "below"), ("increase", "decrease"), ("open", "closed"))
_CONDITION = re.compile(r"\b(?:only if|only when|unless|provided that|conditional on)\b", re.I)
_CLAUSE = re.compile(r"\s*(?:;|\b(?:and|but|while|whereas)\b)\s*", re.I)
_DAYS = set("monday tuesday wednesday thursday friday saturday sunday".split())
_CODE = re.compile(r"\b[A-Za-z]{1,8}-\d[\w-]*\b")
_LOOKUP = re.compile(rf"^({_CODE.pattern})\s+(?:refers to|identifies|corresponds to|is the reference for)"
                     r"\s+(.+?)\s*[.!?]?$", re.I)
# Count each concept once across active and passive restatements. Deliberately
# avoid general suffix stripping on names, codes and direction-sensitive verbs.
_INFLECTIONS = {
    form: base
    for base in ("record", "document", "list", "register", "report", "track", "file", "archive")
    for form in (base + "s", base + ("d" if base.endswith("e") else "ed"))
}
_ACTORS = {"pays","sells","supplies","ships","sends","charges","owes","books","advises",
           "hires","operates","owns","leases","permits","approves","receives","manages"}


def _ratio(numerator, denominator):
    return round(numerator / denominator, 4) if denominator else None


def _word(raw):
    raw = COUNT_WORDS.get(raw, raw)
    digits = _NUMERIC.fullmatch(raw)
    if not digits:
        return _INFLECTIONS.get(raw, raw)
    sign, integer, fraction, unit = digits.groups()
    fraction = (fraction or "").rstrip("0")
    return ("-" if sign == "-" else "") + (integer.lstrip("0") or "0") + (
        "." + fraction if fraction else "") + unit


@dataclass(frozen=True)
class _Text:
    raw: str
    words: tuple
    terms: frozenset
    anchors: frozenset
    quantities: tuple
    negative: bool
    topics: frozenset

    @classmethod
    def read(cls, raw):
        s = normalize("NFKC", raw).casefold().replace("’", "'").replace("n't", " not")
        s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s)
        s = re.sub(r"(?<=\d)\s*percent\b", "%", s)
        words = tuple(_word(w) for w in _TOKEN.findall(s) if w not in _STOP)
        quantities = tuple(w for w in words if _NUMERIC.fullmatch(w))
        # A shared number is not a topic. Keep identifiers whole so unrelated
        # orders do not match merely because they use the same prefix.
        anchors = frozenset(words).difference(quantities)
        codes = frozenset(_CODE.findall(s))
        topics = codes | concepts(" ".join(w for w in words if w in anchors and w not in codes))
        return cls(raw, words, frozenset(words), anchors, quantities, polarity(s), topics)


def _sentences(text):
    return [_Text.read(s.strip()) for s in _BOUNDARY.split(text) if s.strip()]


def _masked_value(question, reference):
    """Use the requested value only when every quoted blank has the same exact solution."""
    match = re.fullmatch(r'Which (?:value completes ["“]([^"”]+)["”]|'
                         r'term links ["“]([^"”]+)["”] and ["“]([^"”]+)["”])\?', question, re.I)
    if not match:
        return None
    prompts = [part for part in match.groups() if part]
    if len(prompts) != len(reference):
        return None
    values = set()
    for prompt, sentence in zip(prompts, reference):
        if prompt.count("___") != 1:
            return None
        left, right = prompt.casefold().split("___")
        text = sentence.raw.casefold().rstrip(".")
        if not text.startswith(left) or not text.endswith(right) or len(text) <= len(left) + len(right):
            return None
        values.add(text[len(left):len(text)-len(right)])
    return values.pop() if len(values) == 1 else None


def _claims(answer):
    # A terminal citation can apply to a multi-sentence record. A citation
    # inside the line ends its own group, so references do not bleed across it.
    for line in answer.splitlines():
        for group in re.split(r"(?<=\])\s+(?=[^\s\[])|(?<=\])\.\s+", line):
            refs = sorted({int(i) for i in _CITATION.findall(group)})
            for claim in _sentences(_CITATION.sub("", group).strip()):
                if claim.words or claim.raw.strip(" .!?"):
                    yield claim, refs


def _nearest(claim, candidates):
    # Match subjects before quantities so a number in another sentence cannot
    # excuse the wrong quantity. Prefer literal quotations on tied subjects.
    def rank(text):
        return (claim.raw == text.raw, len(claim.anchors & text.anchors),
                len(claim.terms & text.terms), claim.words == text.words,
                -len(text.terms - claim.terms))
    return max(candidates, key=rank, default=None)


def _record_lookup(claim, evidence):
    """An identifier can lead a restatement of a record without swapping actors."""
    match = _LOOKUP.fullmatch(claim.raw)
    if not match:
        return False
    code, subject = match.groups()
    # Bind the entire named entry and its unique key within a single clause.
    # Another subject in a neighboring clause may have a different assignment.
    return any(_CODE.findall(clause.casefold()) == [code.casefold()]
               and re.match(re.escape(subject) + r"\s+(?:is|was|are|were)\b", clause, re.I)
               and re.search(r"\b(?:under|against|for|on|assigned to)\s+" + re.escape(code) + r"\b",
                             clause, re.I)
               for clause in _CLAUSE.split(evidence.raw))


def _contradictions(claim, evidence):
    """Find local contradictions. An unfamiliar word alone proves no conflict."""
    if not evidence or claim.raw == evidence.raw:
        return []
    if len(evidence.quantities) > 1 and len(claim.quantities) == 1:
        # Keep amounts with their owners in "A ships 4 and B ships 8".
        clauses = [_Text.read(piece) for piece in _CLAUSE.split(evidence.raw)]
        candidates = [part for part in clauses if part.quantities and part.anchors]
        if len(candidates) > 1:
            evidence = _nearest(claim, candidates)
    reasons = []
    shared = claim.anchors & evidence.anchors
    related = bool(shared) and len(shared) >= .5 * min(len(claim.anchors),len(evidence.anchors))
    if claim.quantities and (related or not claim.anchors):
        if Counter(claim.quantities) - Counter(evidence.quantities):
            reasons.append("Quantity or unit differs from the evidence")
        elif (len(claim.quantities) > 1 and len(claim.quantities) == len(evidence.quantities)
              and claim.quantities != evidence.quantities):
            reasons.append("Quantities appear in a different order")
    if related:
        if (claim.anchors & _DAYS) - evidence.anchors:
            reasons.append("Day differs from the evidence")
        if set(_CODE.findall(claim.raw.casefold())) - set(_CODE.findall(evidence.raw.casefold())):
            reasons.append("Record identifier differs from the evidence")
        if claim.negative != evidence.negative:
            reasons.append("Negation differs from the evidence")
        for a, b in _OPPOSITES:
            if (a in claim.terms and b in evidence.terms or b in claim.terms and a in evidence.terms
                ) and not ({a,b} <= claim.terms or {a,b} <= evidence.terms):
                reasons.append("Opposing terms appear in the evidence")
                break
        # A reversal such as 'B pays A' has the same bag of words as 'A pays B'.
        ordered = [w for w in claim.words if w in shared]
        original = [w for w in evidence.words if w in shared]
        for predicate in _ACTORS & shared:
            # A different named subject can hide behind otherwise identical prose.
            actor = claim.words[:claim.words.index(predicate)]
            source = evidence.words[:evidence.words.index(predicate)]
            if actor and source and not set(actor).intersection(source):
                reasons.append("Possible change of subject")
                break
        if (len(shared) >= 3 and ordered[0] != original[0] and ordered[-1] != original[-1]
                and (ordered[0] == original[-1] or ordered[-1] == original[0]
                     or Counter(ordered) == Counter(original)) and not _record_lookup(claim, evidence)):
            reasons.append("Possible reversal of participants")
    return reasons


def _relevant(claim, question, label):
    """Compare the subject matter separately from support in the cited text."""
    if not question.terms and not label:
        return None
    if not label:
        return bool(claim.topics & question.topics)
    if not claim.topics or not label.topics:
        # A concise answer or a fill-in-the-blank label can be just a quantity.
        return bool(set(claim.quantities).intersection(label.quantities))
    # Longer statements need more than a shared name or a generic noun.
    shared = claim.topics & label.topics
    return len(shared) >= min(2, len(claim.topics), len(label.topics))


def _judge_claim(claim, refs, docs, question, reference, expected, sources):
    issues, conflicts = [], []
    cited = {i:docs[i-1] for i in refs if 1 <= i <= len(docs)}
    if not refs or len(cited) != len(refs):
        issues.append("Missing or invalid citation")
    documents = [item[0] for item in cited.values()]
    evidence = [(doc_id, _nearest(claim, sentences)) for doc_id, sentences in cited.values()]
    evidence = [(key, text) for key, text in evidence if text]
    best = _nearest(claim, [s for _,s in evidence])
    coverage = None
    supporting = []
    for doc_id, passage in evidence:
        problems = _contradictions(claim, passage)
        conflicts.extend(problems)
        ratio = (1.0 if _record_lookup(claim, passage)
                 else _ratio(len(claim.terms & passage.terms), len(claim.terms)))
        if passage is best:
            coverage = ratio
        if ratio is not None and ratio >= .8 and not problems:
            supporting.append(doc_id)
    if best is None:
        if cited:
            issues.append("Cited text is empty")
    else:
        if not supporting:
            issues.append("No single cited sentence supports the claim")
        if _CONDITION.search(best.raw) and not _CONDITION.search(claim.raw):
            issues.append("Check the omitted condition")
    if conflicts:
        issues.extend(dict.fromkeys(conflicts))
    # A true statement about another customer can be a faithful quotation
    # while still answering the wrong question. Keep these scores independent.
    label = _nearest(claim, reference)
    wrong_subject = subject_mismatch(question.raw, claim.raw, sources)
    relevant = False if wrong_subject else _relevant(claim, question, label)
    disagrees = bool(label and wrong_subject)
    if label and expected.intersection(documents):
        common = len(claim.anchors & label.anchors)
        size = max(len(claim.anchors), len(label.anchors))
        if size and common / size >= .75:
            disagrees = disagrees or bool(_contradictions(claim, label))
    return dict(claim=claim.raw,refs=refs,documents=documents,coverage=coverage,
                supporting=supporting if not issues else [], supported=not issues,
                relevant=relevant, conflict=bool(conflicts) if best else None,
                reference_conflict=disagrees, issues=issues)


def _execution(case, state, issues):
    """Measure adherence to the trace contract and coverage of required tools."""
    events = state.get("events") or []
    keys = [e.get("key") for e in events]
    retries = sum(key in ("retry","repair") for key in keys)
    required = set(case.get("required_tools") or [])
    if not keys:
        if required:
            issues.append("No trace to verify required tools")
        return None, None, retries, not required

    config = state.get("config") or {}
    plan = (events[0].get("output") or {}) if keys[0] == "plan" else {}
    planned = set(plan.get("tools") or [])
    selected_method = plan.get("method",config.get("mode"))
    if "recall" in keys and "search" in keys and keys.index("recall") < keys.index("search"):
        selected_method = (events[keys.index("recall")].get("output") or {}).get("method",selected_method)
    if not required:
        required = {"search"} | (planned & {"recall","record"})
        if selected_method == "graph" or any(
                (e.get("output") or {}).get("escalation") for e in events if e.get("key") == "search"):
            required.add("graph")
    # A scheduled name alone is not evidence of a completed tool. For native
    # turns require the real invocation and its return in the declared order.
    observed = {e.get("key") for e in events if e.get("status") != "error" and "batch" not in e}
    paired = set()
    ids = set()
    turns_ok = True
    for i, event in enumerate(events):
        for row in event.get("calls", []):
            if row.get("name") != "model.schedule" or row.get("status") != "ok":
                continue
            commands = row["outputs"].get("tool_calls") or []
            for j, command in enumerate(commands):
                key = command["function"]["name"]
                index = i + 1 + j
                target = events[index] if index < len(events) else {}
                group = i + 2 if len(commands) > 1 else None
                matches = [c for c in target.get("calls", []) if c.get("tool_call_id") == command["id"]]
                valid = (command["id"] not in ids and target.get("key") == key and target.get("batch") == group
                         and len(matches) == 1 and matches[0].get("invocation") == command
                         and matches[0].get("status") == "ok" and matches[0].get("tool_result") is not None)
                ids.add(command["id"])
                if valid:
                    observed.add(key)
                    paired.add(index)
                else:
                    turns_ok = False
                    observed.discard(key)
    missed = required.difference(observed)
    if missed:
        issues.append("Missing required tools " + ", ".join(sorted(missed)))
    tools = _ratio(len(required) - len(missed), len(required))
    checks = []

    def check(passed, message):
        checks.append(bool(passed))
        if not passed:
            issues.append(message)

    check(keys[0] == "plan" and keys.count("plan") == 1, "Planning must start the run exactly once")
    check(keys.count("search") == 1, "Expected one initial search")
    specialists = [k for k in keys if k in ("search","graph","recall","record")]
    check(len(set(specialists)) == len(specialists), "A specialist was run more than once")
    if "search" in keys and selected_method and selected_method != "auto":
        routed = (events[keys.index("search")].get("output") or {}).get("method")
        expected_mode = "hybrid" if selected_method == "graph" else selected_method
        if routed:
            check(routed == expected_mode, "Retrieval method conflicts with the selected plan")
    if config.get("mode") not in (None,"auto"):
        check(selected_method == config["mode"], "Planner ignored the configured retrieval method")
    check(len(keys) <= 14 and keys.count("retry") <= 1 and keys.count("repair") <= 1,
          "Agent exceeded its step or retry budget")
    def successor(i, event):
        # Siblings join at the next turn. They never schedule one another.
        i += 1
        while "batch" in event and i < len(events) and events[i].get("batch") == event["batch"]:
            i += 1
        return keys[i] if i < len(keys) else None

    check(all("next" not in e or e["next"] == successor(i, e) for i,e in enumerate(events)),
          "Trace breaks a scheduled transition")
    if ids or any("batch" in e for e in events):
        check(turns_ok and all(i in paired for i,e in enumerate(events) if "batch" in e),
              "A native tool request is missing its matching result")
    if planned:
        check(not set(specialists) - planned,
              "An unplanned specialist ran")
        if not config.get("model"):
            scheduled = [k for k in plan["tools"] if k in specialists]
            check(specialists == scheduled, "Offline specialist execution deviates from the plan")
    if "order" in config:
        check(not set(specialists) - set(config["order"]), "A disabled specialist ran")
    for name in ("graph","retry","write"):
        if name in keys:
            check("search" in keys[:keys.index(name)], "Search must precede " + name)
    if "retry" in keys:
        i = keys.index("retry")
        check("write" not in keys[:i] and "graph" not in keys[i+1:],
              "Retrieval retry occurred out of sequence")
    if "repair" in keys:
        i = keys.index("repair")
        check(i > 0 and keys[i-1:i+2] == ["audit","repair","audit"] and
              (events[i-1].get("output") or {}).get("passed") is not True,
              "A repair needs a failed review and a second review")
    answered = state.get("status") == "answered"
    if answered or "write" in keys:
        check("write" in keys and "audit" in keys and keys.index("write") < keys.index("audit"),
              "Draft and review are missing or out of order")
    if answered:
        check(keys[-1] == "audit" and (events[-1].get("output") or {}).get("passed") is not False,
              "Answer ended without a successful review")
    elif state.get("status") == "abstained":
        check(keys[-1] == "stop", "Abstention lacks a stop event")
    return _ratio(sum(checks),len(checks)), tools, retries, not missed and all(checks)


def judge(case, state):
    """Evaluate one labeled question against a completed Team.run result.

    Faithfulness is the fraction of individually supported claims. Hallucination
    is the fraction with detectable contradictions among claims with comparable
    evidence. Relevance measures claims addressing the requested subject and
    reference. Completeness takes the lower of coverage of the expected document
    IDs and coverage of reference terms, where available. Empty expected IDs
    denote a request to abstain. The caller controls which labels are reviewed.
    """
    expected = set(case.get("expected") or [])
    reference = _sentences(case.get("reference") or "")
    question = _Text.read(case.get("question") or "")
    status = state.get("status")
    issues = []
    planning, tools, retries, execution_ok = _execution(case, state, issues)
    faithfulness = relevance = completeness = hallucination = None
    claims = []
    completed = False
    if status == "answered":
        sources = state.get("sources", [])
        docs = [(d.get("id",""), _sentences(d.get("text",""))) for d in sources]
        pairs = list(_claims(state.get("answer") or ""))
        claims = [_judge_claim(c, refs, docs, question, reference, expected, sources) for c, refs in pairs]
        faithfulness = _ratio(sum(c["supported"] for c in claims), len(claims))
        relevant = [c["relevant"] for c in claims if c["relevant"] is not None]
        conflicts = [c["conflict"] for c in claims if c["conflict"] is not None]
        relevance = _ratio(sum(relevant),len(relevant))
        hallucination = _ratio(sum(conflicts),len(conflicts))
        if not claims:
            issues.append("Generation produced an empty answer")
        if not expected:
            issues.append("The agent answered a question labeled for abstention")
        for i,c in enumerate(claims,1):
            if c["issues"]:
                issues.append(f"Claim {i} failed because " + ", ".join(c["issues"]).lower())
            if c["reference_conflict"]:
                issues.append(f"Claim {i} conflicts with the reference answer")
            if c["relevant"] is False:
                issues.append(f"Claim {i} does not address the requested subject or reference")
        if expected:
            cited = {doc for c in claims if c["relevant"] for doc in c["supporting"]}
            missing = expected - cited
            retrieved = {h["id"] for h in state.get("hits",[])} if "hits" in state else None
            if missing:
                absent = missing - retrieved if retrieved is not None else set()
                if absent:
                    issues.append("Retrieval missed " + ", ".join(sorted(absent)))
                if missing - absent:
                    issues.append("Generation lacks supported citations for " + ", ".join(sorted(missing - absent)))
            completeness = _ratio(len(expected & cited), len(expected))
            reference_terms = set().union(*(s.terms for s in reference))
            value = _masked_value(question.raw, reference)
            if value:
                # A concise answer needs support from each source containing the
                # missing value. Citing unrelated parts of both records is insufficient.
                token = re.compile(r"(?<![\w-])" + re.escape(value) + r"(?![\w%-]|\.\d)", re.I)
                matched = {key for c in claims if c["relevant"] and token.search(c["claim"]) and not c["reference_conflict"]
                           for key in c["supporting"]}
                completeness = _ratio(len(expected & matched), len(expected))
                if expected - matched:
                    issues.append("The missing value needs support from every expected source")
            elif reference_terms:
                answered = set().union(*(text.terms for (text,_), c in zip(pairs,claims)
                                         if c["supported"] and c["relevant"] and expected.intersection(c["supporting"])
                                         and not c["reference_conflict"]))
                recall = _ratio(len(reference_terms & answered), len(reference_terms))
                completeness = min(completeness, recall)
                if recall < .8:
                    issues.append("Answer omits part of the reference")
            refs = {i for c in claims if c["supported"] and c["relevant"] for i in c["refs"]}
            gaps = answer_gaps(question.raw, state.get("answer") or "", sources, refs)
            if gaps:
                issues.append("Answer does not address " + ", ".join(gaps))
                completeness = 0.0
            completed = bool(execution_ok and not missing and faithfulness == 1 and
                             completeness >= .8 and relevance == 1 and not any(c["reference_conflict"] for c in claims))
    elif status == "abstained":
        if expected:
            completeness = 0.0
            issues.append("The agent abstained despite expected evidence")
        else:
            completed = execution_ok
    else:
        issues.append("Run has no final answer or abstention")
    return dict(faithfulness=faithfulness, relevance=relevance, completeness=completeness,
                hallucination=hallucination, planning=planning, tools=tools, retries=retries,
                completed=completed, issues=issues, claims=claims)
