"""Retrieval evaluation and a conservative, inspectable proxy for claim support."""
import math
import re
from statistics import mean
from time import perf_counter_ns

IGNORE = set(("a an the this those that when if it by is are of with at be how does do on in for to or and "
              "what can will could where which has been was we about please i you my us show tell me any "
              "our here who why should from did many all would explain help find between during").split())


def tokens(text):
    return {x for x in re.findall(r"[^\W_]+(?:[.-][^\W_]+)*", text.lower()) if x not in IGNORE}


COUNT_WORDS = {word:str(i) for i,word in enumerate((
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen twenty").split())}


def numbers(text):
    figures=set(re.findall(r"(?<!\w)-?\d+(?:\.\d+)?%?", text.replace(",", "")))
    return figures | {COUNT_WORDS[word] for word in tokens(text) if word in COUNT_WORDS}


def polarity(text):
    return bool(re.search(r"\b(no|not|never|cannot|without|prohibited|forbidden|denied)\b|n't\b", text, re.I))


_CONDITION = re.compile(r"\b(only if|only when|unless|provided that|conditional on|subject to|"
                        r"except when|as long as|if|after|before)\b", re.I)


def _qualifies(claim, sentence):
    """Do not turn a conditional entitlement into an unconditional one."""
    for match in _CONDITION.finditer(sentence):
        marker = match[1].lower()
        tail = re.split(r"[,;.]", sentence[match.end():], 1)[0]
        required = tokens(tail)
        # A paraphrase still has to preserve both the condition and its direction.
        direction = {m[1].lower() for m in _CONDITION.finditer(claim)}
        equivalents = {"only if", "only when", "provided that", "conditional on", "subject to", "as long as"}
        equivalent = equivalents if marker in equivalents else {marker}
        if not equivalent & direction or (required and len(required & tokens(claim)) / len(required) < .75):
            return False
    return True


def audit(claim, sources):
    """Measure overlap with cited passages. No guarantee of entailment."""
    if not isinstance(claim, str) or len(claim) > 10000:
        raise ValueError("Provide a claim of at most 10,000 characters.")
    rows = []
    for line in claim.splitlines():
        if not line.strip():
            continue
        refs = sorted(set(int(x) for x in re.findall(r"\[(\d{1,6})\]", line)))
        plain = re.sub(r"\[\d{1,6}\]", "", line).strip()
        invalid = not refs or any(r < 1 or r > len(sources) for r in refs)
        passages = [] if invalid else [sources[i-1]["text"] for i in refs]
        covered = set().union(*(tokens(s) for s in passages))
        terms = tokens(plain)
        ratio = len(terms & covered) / max(1,len(terms))
        missing = sorted(numbers(plain) - numbers(" ".join(passages)))
        reasons = []
        if invalid:
            reasons.append("Missing or invalid citation")
        if ratio < .75:
            reasons.append("Low word overlap")
        def normalize(s):
            return re.sub(r"[\W_]+"," ",s.lower()).strip()
        sentences=[sentence for text in passages for sentence in re.split(r"(?<=[.!?])\s+|\n+",text) if sentence.strip()]
        clean=normalize(plain)
        if sentences and clean and not any(clean==normalize(s) for s in passages+sentences):
            # Match the subject before testing its quantity. A number elsewhere
            # in the same passage might refer to an entirely different event.
            subject={word for word in terms if word not in COUNT_WORDS and not word.isnumeric()}
            nearest=max(sentences,key=lambda s:(len(subject & tokens(s)),len(terms & tokens(s))))
            if len(passages)==1 and len(re.split(r"(?<=[.!?])\s+",plain))==1:
                missing=sorted(numbers(plain)-numbers(nearest))
            if polarity(plain) != polarity(nearest):
                reasons.append("Possible change in negation")
            if not _qualifies(plain,nearest):
                reasons.append("Missing or changed condition on the cited statement")
        if missing:
            reasons.append("Unsupported numbers: " + ", ".join(missing))
        rows.append(dict(claim=plain, refs=refs, coverage=round(ratio,4), issues=reasons,
                         supported=not reasons))
    return dict(passed=bool(rows) and all(r["supported"] for r in rows),
                support=round(sum(r["supported"] for r in rows)/max(1,len(rows)),4),
                claims=rows)


def benchmark(engine, examples, limit=3):
    """Compare methods over one frozen corpus, with predefined relevance judgments."""
    if type(limit) is not int or not 1 <= limit <= 8:
        raise ValueError("Select a cutoff from 1 to 8.")
    if not isinstance(examples,list) or not 1 <= len(examples) <= 30:
        raise ValueError("Supply 1 to 30 labeled questions.")
    results = []
    for mode in ("lexical","dense","hybrid","graph"):
        rows = []
        for ex in examples:
            if (not isinstance(ex,dict) or not isinstance(ex.get("question"),str)
                    or not 1 <= len(ex["question"].strip()) <= 320 or not isinstance(ex.get("expected"),list)
                    or any(not isinstance(i,str) or i not in engine.ids for i in ex["expected"])):
                raise ValueError("Use a question and a list of known document IDs for each example.")
            target = set(ex["expected"])
            start = perf_counter_ns()
            found = engine.search(ex["question"],mode,limit)
            elapsed = round((perf_counter_ns()-start)/1e6,4)
            ids = [d["id"] for d in found]
            positions = [i for i,key in enumerate(ids,1) if key in target]
            rows.append(dict(question=ex["question"],expected=sorted(target),actual=ids,
                recall=len(positions)/len(target) if target else None,
                precision=len(positions)/limit if target else None,
                reciprocal=1/positions[0] if positions else 0,
                correct=bool(positions) if target else not ids, ms=elapsed))
        positives = [r for r in rows if r["expected"]]
        negatives = [r for r in rows if not r["expected"]]
        def avg(items,field):
            return round(mean(r[field] for r in items),4) if items else None
        durations = sorted(r["ms"] for r in rows)
        results.append(dict(mode=mode,recall=avg(positives,"recall"),precision=avg(positives,"precision"),
            mrr=avg(positives,"reciprocal"),abstention=avg(negatives,"correct"),
            p95=durations[math.ceil(.95*len(durations))-1],mean_ms=avg(rows,"ms"),rows=rows))
    return dict(limit=limit,questions=len(examples),methods=results)
