"""Offline question proposals from the current collection.

These English patterns create drafts for an independent reviewer. They do not
query a retrieval method to choose its own answer key or infer approval.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from random import Random
import re

from .knowledge import KnowledgeGraph
from .retrieval import concepts


_SENTENCE = re.compile(r"[^\n]*?(?:[.!?](?=\s|$)|(?=\n|$))")
_CODE = re.compile(r"\b(?:[A-Z]{1,6}-\d+(?:-\d+)*[A-Z]?|[A-Z]{2,6} \d{2,}(?:-\d+)*)\b")
_RANGE = re.compile(r"\b([A-Z]{1,6}[- ])(\d{1,16})\s*(?:through|to|[-–])\s*(?:\1)?(\d{1,16})\b",re.I)
_VALUE = re.compile(
    r"[$£€]\d[\d,.]*\d|[$£€]\d|(?<![-\w])\d+(?::\d\d|\.\d+)?%?(?![\w-])"
    r"|\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|noon|midnight)\b")
_GENERIC = re.compile(r"^(?:it|they|we|these|this|that|its|their|both|there|he|she)\b", re.I)


def review_notes(cases, docs):
    """Flag draft labels for inspection, independently of predictions or method ranks."""
    from .evidence import missing

    terms = {d["id"]: concepts(d["text"]) for d in docs}
    sources = {d["id"]: d for d in docs}
    notes = {}
    for row in cases:
        if row.get("review"):
            continue
        expected = row["expected"]
        issues = []
        if not expected:
            issues.append("Check the full collection for an answer, including alternate wording and IDs.")
        elif not row["reference"]:
            issues.append("Supply a source-backed reference answer before approval.")
        else:
            reference = concepts(row["reference"])
            if reference.difference(*(terms[key] for key in expected)):
                issues.append("Some reference terms are absent from the expected sources. Check the wording and values.")
            absent = missing(row["question"], [sources[key] for key in expected])
            if absent:
                issues.append("Verify the requested detail in the selected sources. No match for " + ", ".join(absent) + ".")
            if len(expected) > 1:
                issues.append("Confirm that every selected source is necessary and the reference answers each part.")
            if row["kind"] == "ambiguous":
                quoted = re.search(r'["“]([^"”]+)["”]', row["question"])
                topic = concepts(quoted[1]) if quoted else set()
                others = [key for key, words in terms.items() if key not in expected and topic and topic <= words]
                if others:
                    issues.append("Check other possible interpretations in " + ", ".join(others[:5]) + ".")
        if issues:
            notes[row["id"]] = issues
    return notes


_STATUS = re.compile(
    r"(?P<subject>.{2,100}?) (?:is|was) (?P<status>[^,.]{1,36}?) with "
    r"[$£€]\d[\d,.]* (?P<action>\w+ed) (?:under|against|for|on) (?P<ref>[\w-]+)\.?")
_ARRIVAL = re.compile(
    r"(?P<subject>.{2,80}?) costs [$£€]\d[\d,.]* and arrives at \d{1,2}:\d{2}, "
    r".{1,36}? (?P<deadline>\d{1,2}:\d{2}) (?:\w+ )?deadline\.?")
_WEAK_LINK = frozenset("""
    about after again against all also among and any are around arrive arrives at
    be before below between billed book both but can commercial could during each else every
    for from had has have inside into loop may might more must near next one only out
    outside over per proposed run same should some than that the then they this through
    till toward towards unbilled under until use using was were when where which
    while will with within without would
""".split())
_BLOCK = re.compile(r"^(?:#{1,6}(?:\s|$)|[>|]|\.{3}\s|(?:[-=*_]\s*){3,}$|"
                    r"(?:import|from|def|class|return|function|const|let|var)\s|"
                    r"[\w.]+\s*=(?!=)|[\[{\"']|</?\w+[^>]*>)")
_SYNTAX = re.compile(r"[{}\x60|]|=>|==|::|\]\(|\w+\.\w+\(|^[$%]\s|[;=]$")


def _prose(docs):
    """Exclude code and Markdown structure while keeping verbatim evidence.

    An uploaded file can span several numbered pages. Carry an open fence
    only across consecutive pages of that same file. No text is rewritten
    inside an evidence sentence.
    """
    previous=None
    fence=None
    for doc in docs:
        if not isinstance(doc,Mapping) or not all(isinstance(doc.get(k),str) for k in ("id","title","text")):
            raise ValueError("Each document needs a string id, title and text.")
        page=re.fullmatch(r"(.+) · (\d{1,6})",doc["title"])
        if not page or previous!=(page[1],int(page[2])-1):
            fence=None
        previous=(page[1],int(page[2])) if page else None
        lines=doc["text"].splitlines()
        kept=[]
        for i,raw in enumerate(lines):
            line=raw.strip()
            marker=re.match(r"^(\x60{3,}|~{3,})",line)
            if marker:
                if not fence:
                    fence=marker[0]
                elif line.startswith(fence) and not line.strip(fence[0]):
                    fence=None
                continue
            if fence or not line or _BLOCK.match(line):
                continue
            if i+1<len(lines) and re.fullmatch(r"(?:={3,}|-{3,})",lines[i+1].strip()):
                continue
            line=re.sub(r"^(?:[-+*]|\d+[.)])\s+","",line)
            if _SYNTAX.search(line):
                kept.extend(s for s in _sentences(line) if not _SYNTAX.search(s))
            else:
                kept.append(line)
        yield dict(doc,text="\n".join(kept))

# Phrase rewrites are deliberately narrow. Keep proper names, qualifiers,
# polarity, amounts and identifiers intact.
_REWORD = {
    "purchase order":"buyer's order", "installation fee":"setup charge",
    "price variance":"difference in price", "unit price":"price per unit",
    "delivery deadline":"delivery cutoff", "approval":"authorization",
    "approved":"authorized", "invoice":"bill",
    "invoices":"bills", "supplier":"vendor", "vendor":"supplier",
    "remaining balance":"outstanding amount", "partial settlement":"partial payment",
    "replacement":"substitute", "dispatch":"scheduling", "freight":"shipping",
    "shipment":"consignment", "delivery":"drop-off", "confirmation":"verification",
    "agreement":"contract", "revised":"updated", "deadline":"cutoff",
    "stock":"inventory",
    "cost":"expense", "delay":"hold-up", "booking":"reservation",
    "sign-off":"final approval", "charges":"fees", "requested":"asked for",
    "prevent":"avoid", "required":"needed", "waived":"forgiven",
}
_REWORD_PATTERN = re.compile(r"\b(?:" + "|".join(_REWORD) + r")\b")


def _rephrase(value):
    value=_REWORD_PATTERN.sub(lambda m:_REWORD[m[0]], value)
    value=re.sub(r"\ba (?=(?:[aeio]|updated))","an ",value)
    return re.sub(r"\ban (?=(?:bill|setup|supplier|vendor)\b)","a ",value)


def _lower(value):
    # Lower the initial article while retaining the case of names and codes.
    if re.match(r"(?:A|An|The|Each|All|Both|Every|Any|No|This|These|For|Only|After|Before|"
                r"Within|During|Releasing|Technician|Payment|Subcontracted|Standard|Prices|Service|"
                r"On-site|Supply order|Planner|Replacement|If|Partial|Equipment|One|Two|Three|"
                r"Four|Five|Six|Seven|Eight|Nine|Ten|Eleven|Twelve)\b",value):
        return value[0].lower()+value[1:]
    return value


def _topic(doc):
    # Remove page/section metadata from headings used as context.
    title=re.split(r"\s*[·•§|]|\s*,?\s+p(?:age)?\.?\s*\d",doc["title"],1,flags=re.I)[0].strip(" ,.-")
    return title[:80].strip() or doc["title"][:80].strip()


def _sentences(text):
    for match in _SENTENCE.finditer(text):
        sentence=match.group().strip()
        if 3<=len(sentence)<=440 and re.search(r"\w",sentence):
            yield sentence


def _questions(sentence,topic):
    """Yield pairs of literal and reworded prompts backed by one span."""
    clause=sentence.rstrip(".!?").strip()
    if not clause or sentence.endswith("?"):
        return
    clause=re.sub(r"^For this \w+[,]? (?=(?:each|all|every|any)\b)","",clause)

    # Transaction rows expose different attributes. Ask for one at a time
    # without quoting the target amount, status, reference or arrival time.
    status=_STATUS.fullmatch(clause)
    if status:
        name,action,ref=status["subject"],status["action"],status["ref"]
        yield f"How much is {action} for {name}?", f"What amount is listed under {ref}?"
        yield f"Which reference identifies {name}?", f"Which entry does {ref} refer to?"
        yield f"What is the current status of {name}?", f"What status is recorded under {ref}?"
        return
    arrival=_ARRIVAL.fullmatch(clause)
    if arrival:
        name,deadline=arrival["subject"],arrival["deadline"]
        if re.search(r"\b(?:run|line|route|loop|express|train|shuttle|flight|service)$",name) and not name.lower().startswith("the "):
            name="the "+name
        yield f"When does {name} arrive?",f"What arrival time is quoted for {name}?"
        yield f"Does {name} meet the {deadline} deadline?",f"Would {name} get there on time?"
        yield f"How much does {name} cost?",f"What would we pay for {name}?"
        return

    # Conditions and restrictions are useful targets because omitting them
    # changes the meaning of an otherwise plausible answer.
    match=re.fullmatch(r"(.{2,76}?) (is|are|must|may|can|will) (.{2,85}?) (?:only )?(when|if|before|after|until|unless|within|by) (.+)",clause)
    if match and not _GENERIC.match(match[1]):
        subject,aux,action,link,condition=match.groups()
        stem=f"{aux} {_lower(subject)} {action}"
        if link in ("when","if"):
            yield f"When {stem}?", f"Under what circumstances {_rephrase(stem)}?"
        elif link in ("within","by"):
            yield f"By when {stem}?", f"What time limit applies to {_lower(subject)} in “{topic}”?"
        elif link in ("before","after","until"):
            condition=condition.split(" and ",1)[0]
            yield (f"What {aux} {_lower(subject)} do {link} {condition}?"
                   if aux in ("must","can","will","may") and " " in action else
                   f"When {stem}?"), f"What timing rule applies to {_lower(subject)} in “{topic}”?"

    match=re.fullmatch(r"(.{2,85}?) (costs|totals|authorizes|is|are) ([$£€]\d[\d,.]*)(.*)",clause)
    if match and not _GENERIC.match(match[1]):
        subject=_lower(match[1])
        if match[2]=="costs":
            yield f"How much does {subject} cost?", f"What would we pay for {_rephrase(subject)}?"
        elif match[2]=="authorizes":
            yield f"How much does {subject} authorize?", f"What spending limit is set by {subject}?"
        else:
            yield f"What amount is listed for {subject}?", f"What figure does “{topic}” give for {_rephrase(subject)}?"

    match=re.fullmatch(r"(.{2,72}?) (arrives|leaves|ships|starts|ends|expires|opens|closes|is due|are due)(?: (.{1,65}?))? (on|before|after|by|at) (.+)",clause)
    if match and not _GENERIC.match(match[1]):
        subject=_lower(match[1])
        verb=match[2]
        location=f" {match[3]}" if match[3] else ""
        if verb.endswith("due"):
            stem=verb.split()[0]+" "+subject+" due"+location
        else:
            stem=f"does {subject} {verb[:-1]}{location}"
        yield f"When {stem}?", f"What timing does “{topic}” specify for {_rephrase(subject)}?"

    match=re.fullmatch(r"(.{2,80}?) (requires?|needs?|includes?|covers?|allows?|uses?|supplies|provides?|voids?|flags|lists|owns?|operates?|ordered|has|have|guarantees|issues|invalidates|cancels|returns|supersedes|approves|accepts|contains|reads) (.+)",clause)
    if (match and not _GENERIC.match(match[1]) and not re.search(r",(?!\d)",match[1]) and
            not re.search(r"\b(?:when|if|where|unless|which|that|while|whose|until)\b",match[1],re.I) and
            not re.search(r"\b(?:and|or|will|may|should|must|can|cannot|to|does|is|are)$",match[1])):
        subject,verb,rest=_lower(match[1]),match[2],match[3]
        aux="did" if verb=="ordered" else "does" if verb.endswith("s") and not subject.endswith("operations") else "do"
        base={"ordered":"order","has":"have","supplies":"supply"}.get(verb,verb.removesuffix("s"))
        stem=f"What {aux} {subject} {base}?"
        variant={
            "require":f"What requirements apply to {_rephrase(subject)}?",
            "need":f"What is needed for {_rephrase(subject)}?",
            "cover":f"What falls within the scope of {_rephrase(subject)}?",
            "allow":f"What is permitted under {_rephrase(subject)}?",
            "include":f"What is part of {_rephrase(subject)}?",
            "void":f"What loses validity after {_rephrase(subject)}?",
            "cancel":f"What no longer applies after {_rephrase(subject)}?",
            "order":f"What did {subject} request?",
            "supply":f"Which goods or services come from {subject}?",
            "provide":f"What can we obtain from {subject}?",
            "flag":f"What problem does {subject} indicate?",
            "use":f"What is used by {_rephrase(subject)}?",
            "own":f"What belongs to {subject}?",
            "operate":f"What is operated by {subject}?",
            "list":f"What appears in {_rephrase(subject)}?",
            "contain":f"What can we find in {_rephrase(subject)}?",
            "accept":f"What can {_rephrase(subject)} accept?",
            "read":f"What is read by {_rephrase(subject)}?",
        }.get(base)
        if not variant and _rephrase(stem)!=stem:
            variant=_rephrase(stem)
        if verb=="covers" and re.match(r"[A-Z][a-z]+ [A-Z][a-z]+$",subject):
            stem=f"Who covers {rest}?"
            variant=f"Who is assigned to {_rephrase(rest)}?"
            if rest.startswith("both and owns "):
                assignment=rest.removeprefix("both and owns ")
                stem=f"Who owns {assignment}?"
                variant=f"Who is responsible for {assignment}?"
        if base=="have" and rest.startswith(("a separate","zero ","a different")):
            stem=f"What does “{topic}” say about {subject}?"
            variant=f"How does “{topic}” handle {_rephrase(subject)}?"
        if base=="have" and rest.endswith(" records"):
            stem=f"What records {aux} {subject} have?"
            variant=f"Which documents support {_rephrase(subject)}?"
        if base=="have" and rest.endswith(" ready"):
            stem=f"What is ready at {subject}?"
            variant=f"What can {subject} provide right now?"
        yield stem,variant

    match=re.fullmatch(r"(.{2,70}?) (must|shall|will|may|can|cannot|should) (.{1,124})",clause)
    if match and not _GENERIC.match(match[1]):
        subject,verb,action=_lower(match[1]),match[2],match[3]
        if verb=="cannot" and action.startswith("exceed "):
            yield f"What is the upper limit for {subject}?", f"How large can {_rephrase(subject)} be?"
        elif verb=="cannot":
            yield f"What can’t {subject} {action.split()[0]}?", f"What restriction applies to {_rephrase(subject)}?"
        elif re.match(r"[A-Z][a-z]+ [A-Z][a-z]+",subject) and not action.startswith("be "):
            yield f"Who {verb} {action}?", f"Which party {verb} {_rephrase(action)}?"
        elif verb in ("must","shall") and re.search(
                r"\b(?:supplier|vendor|employee|reviewer|inspector|customer|manager|user|agent|owner|"
                r"auditor|supervisor|contractor|technician|operator|buyer|staff|team)s?$",subject,re.I):
            yield f"Who must {action}?", f"Which party is required to {_rephrase(action)}?"
        elif verb in ("must","shall","should") and action.startswith(("provide ","include ","report ","submit ","separate ")):
            action_word=action.split()[0]
            yield f"What must {subject} {action_word}?", f"What does {_rephrase(subject)} need to {action_word}?"
        elif verb in ("must","should","shall"):
            yield f"What {verb} {subject} do?", f"Which obligation applies to {_rephrase(subject)}?"

    match=re.fullmatch(r"(.{2,67}?) (is|are) (allowed|permitted|prohibited|forbidden|mandatory|optional|required|excluded)",clause)
    if match:
        subject,verb=_lower(match[1]),match[2]
        yield f"{verb.capitalize()} {subject} {match[3]}?", f"How does “{topic}” treat {_rephrase(subject)}?"

    match=re.fullmatch(r"(.{2,72}?) (ships|comes|arrives) from (.+)",clause)
    if match:
        stem=_lower(match[1])
        yield f"Where does {stem} {match[2][:-1]} from?", f"What is the origin of {_rephrase(stem)}?"

    match=re.fullmatch(r"(.{2,72}?) (is|are) (?:the (?:original|new) )?(revision [A-Z])(?: (.*))?",clause)
    if match:
        subject=_lower(match[1])
        yield f"Which revision applies to {subject}?", f"What version is listed for {subject}?"

    match=re.fullmatch(r"(.{3,80}?) (?:to prevent|to avoid) (.{3,89})",clause)
    if match:
        yield f"How can we prevent {match[2]}?", f"What step helps us avoid {_rephrase(match[2])}?"

    match=re.fullmatch(r"(?:([^,]{1,56}), )?((?:[A-Z]|[a-z])\w+) (.{3,125})",clause)
    if match and match[2].lower() in {
            "apply","book","check","choose","compare","confirm","count","dispatch","escalate","exclude",
            "hold","include","match","preserve","reconcile","record","reject","reserve","review","route",
            "schedule","select","send","subtract","test","track","transfer","use","verify"}:
        verb=match[2].lower()
        parts=re.split(r" (against|before|after|from|to|with|for|under|until|when|instead of|in) ",match[3],1)
        when=f" {_lower(match[1])}" if match[1] else ""
        if len(parts)==3 and " and " in parts[2] and when:
            yield f"What should we {verb}{when} under “{topic}”?",None
        elif len(parts)==3 and parts[1] in ("against","before","after","from","to","with","for","under","until","when"):
            tail=parts[1]+" "+parts[2]+when
            yield f"What should we {verb} {tail}?", f"What do we need to {verb} {_rephrase(tail)}?"
        elif len(parts)==1:
            yield f"Under “{topic}”, what should we {verb}{when}?", None


def _blank(sentence,match):
    return sentence[:match.start()]+"___"+sentence[match.end():]


def _item(question,expected,kind,reference,rationale):
    return dict(question=question,expected=expected,kind=kind,reference=reference,rationale=rationale)


def _single(doc):
    """Single-source literal, restated, and masked evidence questions."""
    topic=_topic(doc)
    matched=False
    for sentence in _sentences(doc["text"]):
        for prompt,alternative in _questions(sentence,topic):
            matched=True
            yield _item(prompt,[doc["id"]],"direct",sentence,
                        "Derived from a sentence in the record. Check that its qualifiers and scope survive the question.")
            if alternative and alternative.casefold()!=prompt.casefold():
                yield _item(alternative,[doc["id"]],"paraphrase",sentence,
                            "Reworded with English rules. Confirm the new phrasing still asks for the same fact.")
        if len(sentence)>32 and not sentence.endswith("?") and not _STATUS.fullmatch(sentence):
            match=_CODE.search(sentence) or _VALUE.search(sentence)
            if match and match[0] not in _blank(sentence,match):
                yield _item(f"Which value completes “{_blank(sentence,match).rstrip('.')}”?",
                            [doc["id"]],"cloze",sentence,
                            "A value was hidden in a source sentence. Check units and whether the surrounding context is sufficient.")
    if not matched:
        value=next(_sentences(doc["text"]),None)
        if not value:
            # Long exports may contain no sentence punctuation. Preserve one
            # exact excerpt for review, clipping at a word boundary if possible.
            line=next((line.strip() for line in doc["text"].splitlines() if line.strip()),"")
            value=line if len(line)<=440 else line[:440].rsplit(" ",1)[0]
        if value:
            subject=re.fullmatch(r"(.{2,75}?) (is|are|was|were) (.{1,175})[.!]?",value)
            if subject and not _GENERIC.match(subject[1]):
                topic_phrase=_lower(subject[1])
                yield _item(f"What {subject[2]} stated about {topic_phrase}?",[doc["id"]],"direct",value,
                            "The prompt uses the grammatical subject. Check whether additional context is needed.")
                yield _item(f"How does “{topic}” describe {_rephrase(topic_phrase)}?",[doc["id"]],"paraphrase",value,
                            "The prompt rephrases the subject of a statement. Confirm its meaning before approval.")
            else:
                yield _item(f"What detail is recorded under “{topic}”?",[doc["id"]],"direct",value,
                            "The text did not match a precise question pattern. Refine this broad starter or remove it.")


def _bridge(left,right,term):
    """Substitute a hidden named bridge in a question about its next hop."""
    if not (term[:1].isupper() and right.startswith(term+" ")):
        return
    link=re.fullmatch(r"(.{2,64}?) (supplies|owns|operates|serves|manages|uses|works for|ships from) "+
                      re.escape(term)+r"[.!]?",left)
    if not link:
        return
    relative={"supplies":"organization supplied by","owns":"entity owned by",
              "operates":"operation run by","serves":"customer served by",
              "manages":"entity managed by","uses":"entity used by",
              "works for":"employer of","ships from":"shipping origin of"}[link[2]]
    phrase=f"the {relative} {_lower(link[1])}"
    for prompt,_ in _questions(right,""):
        if term in prompt and "“" not in prompt:
            return prompt.replace(term,phrase)


def _combined(spans,topics,labels):
    a,b=spans
    first=_bridge(a,b,labels[0]) or _bridge(b,a,labels[1])
    if first:
        return first
    pair=[next((q for q,_ in _questions(s,topic) if len(q)>20),None)
          for s,topic in zip(spans,topics)]
    if all(pair) and pair[0]!=pair[1]:
        words=[set(re.findall(r"\w+",q.casefold())) for q in pair]
        if len(words[0] & words[1])>0.75*min(map(len,words)):
            return
        # A downstream clause must not disclose the first answer.
        if pair[0].startswith("Which revision") and re.fullmatch(r"revision [\w-]+",labels[1],re.I):
            if pair[1].startswith("What does ") and pair[1].endswith(labels[1]+" require?"):
                pair[1]="What does that revision require?"
            else:
                pair[1]=pair[1].replace(labels[1],"that revision")
        return pair[0].rstrip("?")+", and "+pair[1][0].lower()+pair[1][1:]
    hidden=[]
    for name,s in zip(labels,spans):
        masked=re.sub(r"(?<!\w)"+re.escape(name)+r"(?!\w)","___",s,flags=re.I)
        if masked!=s and len(masked)>15:
            hidden.append(masked.rstrip("."))
    if len(hidden)==2 and hidden[0]!=hidden[1]:
        return f"Which term links “{hidden[0]}” and “{hidden[1]}”?"


def _links(docs):
    """Join two exact text spans without using any retrieval rankings."""
    net=KnowledgeGraph(docs).network()
    by_id={doc["id"]:doc for doc in docs}
    seen=set()
    for edge in net["edges"]:
        if edge["kind"]!="shared":
            continue
        proofs=edge["provenance"]
        for a,b in zip(proofs[::2],proofs[1::2]):
            if any(len(p["quote"])<3 or not any(c.isalpha() for c in p["quote"])
                   or p["quote"].casefold() in _WEAK_LINK for p in (a,b)):
                continue
            ids=[a["document"],b["document"]]
            spans=[]
            for proof in (a,b):
                value=by_id[proof["document"]]["text"]
                # A named entity can first occur in a heading. Require an
                # independent body mention before using it as a bridge.
                start,end=proof["start"],proof["end"]
                if proof["field"]!="text":
                    hit=re.search(r"(?<!\w)"+re.escape(proof["quote"])+r"(?!\w)",value,re.I)
                    if not hit:
                        continue
                    start,end=hit.span()
                sentence=next((m for m in _SENTENCE.finditer(value)
                               if m.start()<=start and end<=m.end()),None)
                if sentence:
                    spans.append(sentence[0].strip())
            if len(spans)!=2 or spans[0]==spans[1] or max(map(len,spans))>435:
                continue
            if any(all(pattern.fullmatch(s) for s in spans) for pattern in (_STATUS,_ARRIVAL)):
                continue
            reference="\n".join(spans)
            term=a["quote"]
            if term.casefold().removesuffix("s") not in seen and not _CODE.fullmatch(term):
                seen.add(term.casefold().removesuffix("s"))
                yield _item(f"A colleague asks about “{term}”. What different situations could they mean?",
                            ids,"ambiguous",reference,
                            "Two records share a term. Check both interpretations and add any other valid sources before approval.")
            question=_combined(spans,[_topic(by_id[i]) for i in ids],[a["quote"],b["quote"]])
            if question:
                yield _item(question,ids,"multi-hop",reference,
                            f"The passages share “{term}”. Check whether both are needed and refer to the same concept.")
            break


# These are missing attributes to probe, never an assertion that a source
# supports or contradicts a policy. Skip a probe if its terms already occur.
_MISSING = (
    (r"credit|billing|invoice|price|cash|pay|fee|charge|cost",r"interest|overdue|late fee",
     "What interest rate applies to overdue payments under “{}”?"),
    (r"stock|ship|freight|deliver|transfer",r"insurance|insurer|insur(ed|ance)",
     "How much insurance coverage is included for “{}”?"),
    (r"suppl|invoic|purchase|credit|payment|PO ",r"discount|rebate",
     "Which early payment discount applies under “{}”?"),
    (r"service|machine|equipment|maintenance|repair|install|support",r"warrant|guarantee",
     "How long does the warranty run for “{}”?"),
    (r"dispatch|appointment|visit|delivery|freight|schedule|booking",r"cancel|refund",
     "Which cancellation fee applies to “{}”?"),
    (r"report|audit|review|receipt|record|check|register",r"retention|retain|archive|delet",
     "How long must we retain the records for “{}”?"),
    (r".",r"phone|telephone|contact number|hotline",
     "What phone number should I call about “{}”?"),
    (r".",r"revis(ed|ion)|last (changed|updated)|effective (on|date)",
     "On what date was “{}” last revised?"),
    (r".",r"appeal|dispute|arbitration",
     "What is the deadline for disputing a decision under “{}”?"),
)
_TECHNICAL = re.compile(r"\b(?:Python|JavaScript|JSON|runtime|API|source code|command line)\b",re.I)
_TECH_QUESTIONS = (
    (r"Linux|Windows|macOS|operating system|platform","Which operating systems does “{}” explicitly support?"),
    (r"memory|RAM|GB|GiB","What is the minimum RAM specified in “{}”?"),
    (r"release date|maintenance|end of life","What is the end-of-support date given in “{}”?"),
)


def _negatives(docs,rng,raw_docs):
    library="\n".join(doc["id"]+"\n"+doc["title"]+"\n"+doc["text"] for doc in raw_docs)
    vocabulary=library.casefold()
    ranges=[(p.casefold(),min(int(a),int(b)),max(int(a),int(b))) for p,a,b in _RANGE.findall(library)]
    used=defaultdict(int)
    revision_probe=not re.search(r"amend|revis|appendix|supplement|addendum",vocabulary)
    available=[(re.compile(r"\b(?:"+context+")",re.I),prompt,context==".")
               for context,absent,prompt in _MISSING if not re.search(absent,vocabulary)]
    for doc in docs:
        if not doc["text"].strip():
            continue
        subject=_topic(doc)
        raw=doc["title"]+"\n"+doc["text"]
        status=_STATUS.fullmatch(doc["text"].strip())
        choices=[(used[prompt]*3+(2 if generic else int(not context.search(subject))),
                  rng.random(),prompt) for context,prompt,generic in available if context.search(raw)]
        technical=_TECHNICAL.search(raw)
        if technical:
            options=[p for pattern,p in _TECH_QUESTIONS if not used[p] and not re.search(pattern,vocabulary,re.I)]
            if options:
                probe=rng.choice(options)
                used[probe]+=1
                yield _item(probe.format(subject),[],"missing","",
                            "No explicit system requirement was detected for this question. Verify the full text.")
        elif status:
            if not re.search(r"\bdue\b|deadline|payment terms",vocabulary):
                yield _item(f"When is payment due for {status['ref']}?",[],"missing","",
                            "No payment deadline was detected. Check other records for common payment terms.")
        elif choices:
            prompt=min(choices)[-1]
            used[prompt]+=1
            yield _item(prompt.format(subject),[],"missing","",
                        "This attribute was not detected in the collection. Check for equivalent wording or an implicit answer.")
        # Mutate a real identifier to preserve the format without reusing an
        # existing code. An implicit range or alias can still imply a match.
        match=_CODE.search(raw) or _CODE.search(doc["id"])
        if match:
            code=match[0]
            digits=list(re.finditer(r"\d+",code))[-1]
            for _ in range(16):
                index=rng.randrange(*digits.span())
                changed=code[:index]+rng.choice("0123456789")+code[index+1:]
                if changed.casefold() not in vocabulary and not any(
                    changed[:digits.start()].casefold()==prefix
                    and len(digits[0])<=16 and lo<=int(changed[slice(*digits.span())])<=hi
                    for prefix,lo,hi in ranges):
                    if status:
                        question=f"How much is {status['action']} under {changed}?"
                    elif code in subject:
                        question=f"What does the record for {changed} require?"
                    else:
                        question=f"Which instructions in “{subject}” apply to {changed}?"
                    yield _item(question,[],"adversarial","",
                                "A real identifier was changed by one digit. Confirm the new code is absent from aliases and ranges.")
                    break
        elif technical:
            if "cloud" not in vocabulary and "subscription" not in vocabulary:
                yield _item(f"What cloud subscription does “{subject}” require?",[],"adversarial","",
                            "The question assumes a paid service is required. Check that assumption against the complete instructions.")
        elif revision_probe:
            revision_probe=False
            yield _item(f"Which requirement changed in the second amendment to “{subject}”?",[],
                        "adversarial","","The question assumes a second amendment. Check for any other form of revision history.")


def _family(row):
    """Group repeated field questions even when the site, date or code differs."""
    question=row["question"]
    if row["kind"] in ("missing","adversarial"):
        question=_CODE.sub("#",re.sub(r"“[^”]+”","…",question))
    for sentence in row["reference"].splitlines():
        status=_STATUS.fullmatch(sentence)
        if status:
            question=question.replace(status["subject"],"…").replace(status["ref"],"#")
        arrival=_ARRIVAL.fullmatch(sentence)
        if arrival:
            question=question.replace(arrival["subject"],"…").replace(arrival["deadline"],"#")
            question=_VALUE.sub("#",question)
    return question.casefold()


def generate(docs, *, count=20, seed=0):
    """Propose up to count unique cases. Small collections may yield fewer.

    Questions have one to two supporting excerpts or an empty expected list
    for abstentions. Candidates must be independently checked before scoring.
    """
    if type(count) is not int or not 1<=count<=80 or type(seed) is not int or not 0<=seed<2**31:
        raise ValueError("Choose a count from 1 to 80 and a nonnegative 31-bit seed.")
    if not isinstance(docs,(list,tuple)) or not docs:
        raise ValueError("Supply a nonempty document collection.")
    raw_docs=docs
    docs=list(_prose(raw_docs))
    rng=Random(seed)
    pools=defaultdict(list)

    def add(item):
        question=" ".join(item["question"].split())
        if 2<=len(question)<=320:
            pools[item["kind"]].append(dict(item,question=question))

    for item in _links(docs):
        add(item)
    for doc in docs:
        for item in _single(doc):
            add(item)
    for item in _negatives(docs,rng,raw_docs):
        add(item)
    for values in pools.values():
        rng.shuffle(values)
    # Present specific questions first. Keep generic title-only starters as
    # low-priority options for records with little extractable evidence.
    for key in ("direct","paraphrase"):
        pools[key].sort(key=lambda row: (
            not row["question"].startswith(("What detail","Under “")),
            32<=len(row["question"])<=100,
            "“" not in row["question"]))
    pools["adversarial"].sort(key=lambda row:bool(_CODE.search(row["question"])))
    # Favor linked questions over masked terms, particularly when a
    # transaction can be connected to an independent rule.
    pools["multi-hop"].sort(key=lambda row: (
        "___" not in row["question"],
        any(_STATUS.fullmatch(s) for s in row["reference"].splitlines())))
    # Interleave families. Give each record a chance to supply a question
    # before choosing another single-source question on the same document.
    rotation=("direct","paraphrase","multi-hop","missing","ambiguous","adversarial",
              "direct","paraphrase","cloze","direct","multi-hop","missing")
    result=[]
    seen=set()
    families=set()
    covered=set()
    while len(result)<count:
        prior=len(result)
        for kind in rotation:
            pool=pools[kind]
            if kind in ("direct","paraphrase","cloze"):
                for pos in range(len(pool)-1,-1,-1):
                    if pool[pos]["expected"][0] not in covered and pool[pos]["question"].casefold() not in seen:
                        pool.append(pool.pop(pos))
                        break
            while pool:
                item=pool.pop()
                key=item["question"].casefold()
                family=_family(item)
                if key not in seen and family not in families:
                    result.append(item)
                    seen.add(key)
                    families.add(family)
                    if len(item["expected"])==1:
                        covered.update(item["expected"])
                    break
            if len(result)==count:
                break
        if len(result)==prior:
            break
    return result
