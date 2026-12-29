"""Session-scoped PostgreSQL journal for immutable label versions and experiment reports."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from secrets import token_hex
import psycopg
import zlib

from .datasets import generate, review_notes
from .experiments import run_experiment, compare
from . import challenges, evaluation, operations, usage
from .runtime import ROLES, Team


def now():
    return datetime.now(timezone.utc).isoformat()


def encode(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()


def fingerprint(obj):
    return sha256(encode(obj)).hexdigest()


def text(value,label,limit,minimum=0):
    if (not isinstance(value,str) or not minimum<=len(value.strip())<=limit
            or "\0" in value):
        raise ValueError(f"Use {minimum} to {limit} characters for {label}.")
    return value.strip()


def checked_cases(rows, docs):
    if not isinstance(rows,list) or not 1<=len(rows)<=challenges.LIMIT:
        raise ValueError(f"Use 1 to {challenges.LIMIT} questions.")
    ids={doc["id"] for doc in docs}
    seen=set()
    result=[]
    for data in rows:
        if not isinstance(data,dict):
            raise ValueError("Each test needs a question and expected source IDs.")
        question=text(data.get("question"),"a question",320,2)
        unique=" ".join(question.casefold().split())
        if unique in seen:
            raise ValueError("Remove duplicate questions before saving.")
        seen.add(unique)
        expected=data.get("expected")
        tools=data.get("required_tools",[])
        for values,allowed in ((expected,ids),(tools,ROLES)):
            if (not isinstance(values,list) or any(not isinstance(k,str) or k not in allowed for k in values)
                    or len(set(values))!=len(values)):
                raise ValueError("Check the expected source IDs and required tools for "+question[:80])
        case=dict(question=question,kind=text(data.get("kind","custom"),"a category",48,1),
                  reference=text(data.get("reference",""),"a reference answer",2400),
                  rationale=text(data.get("rationale",""),"the reason for this label",600),
                  required_tools=sorted(tools),expected=sorted(expected))
        if not expected and case["reference"]:
            raise ValueError("Leave the reference answer empty for an abstention test.")
        case["id"]=fingerprint({k:v for k,v in case.items() if k!="rationale"})
        result.append(case)
    return result


def files_to_docs(files):
    if not isinstance(files,list) or len(files)>12:
        raise ValueError("Use up to 12 files.")
    docs=[]
    total=0
    for i,item in enumerate(files,1):
        if not isinstance(item,dict):
            raise ValueError("Provide a file title and its text.")
        title=text(item.get("title"),"a file name",160,1)
        rest=text(item.get("text"),"source text",100000,1)
        total+=len(rest)
        if total>100000:
            raise ValueError("Use up to 100,000 characters of uploaded text.")
        page=0
        while rest:
            page+=1
            end=min(len(rest),2200)
            if end<len(rest):
                end=max(rest.rfind(". ",1100,end)+1,rest.rfind("\n",1100,end))
                if end<=0:
                    end=rest.rfind(" ",1100,2200)
                if end<=0:
                    end=2200
            docs.append(dict(id=f"file-{i}-{page}",title=f"{title} · {page}",text=rest[:end].strip()))
            rest=rest[end:].strip()
    return docs


class SuiteStore:
    def __init__(self,db,owner,project,capture,*,on_event=None):
        self.db=db
        self.scope=(owner,project)
        self.capture=capture
        self.on_event=on_event

    def history(self,kind):
        rows=self.db.execute("""SELECT meta FROM calder_evaluations WHERE owner=%s AND project=%s
                               AND type=%s ORDER BY created DESC""",(*self.scope,kind))
        return [json.loads(row[0]) for row in rows]

    def read(self,kind,key):
        if not isinstance(key,str) or len(key)!=24:
            raise ValueError("Choose a saved version or result.")
        row=self.db.execute("""SELECT data FROM calder_evaluations WHERE owner=%s AND project=%s
                                AND type=%s AND id=%s""",(*self.scope,kind,key)).fetchone()
        if not row:
            raise ValueError("This item is unavailable in this project and session.")
        item=json.loads(zlib.decompress(row[0]))
        if operations.restricted(*self.scope):
            if kind=="run":
                self.read("suite",item["suite"])
            else:
                docs=item["snapshot"]["docs"]
                if len(operations.documents(*self.scope,docs))!=len(docs):
                    raise ValueError("The saved suite contains sources outside the current access policy.")
        return item

    def record(self,kind,meta,value):
        value.update(meta)
        try:
            self.db.execute("INSERT INTO calder_evaluations VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (*self.scope,kind,meta["id"],meta.get("series",meta["id"]),meta.get("version",1),
                 meta["created"],json.dumps(meta,allow_nan=False),zlib.compress(encode(value))))
        except psycopg.IntegrityError as exc:
            raise ValueError("A newer version exists. Reopen the latest version or save a copy.") from exc
        return value

    def prepare(self,source):
        if not isinstance(source,dict):
            raise ValueError("Choose project or file sources.")
        if any(type(source.get(k,False)) is not bool for k in ("include","full")):
            raise ValueError("Select project sources with true or false.")
        seed=source.get("seed",0)
        count=source.get("count",20)
        if type(seed) is not int or not 0<=seed<=2147483647 or type(count) is not int or not 1<=count<=80:
            raise ValueError("Choose 1 to 80 questions and a nonnegative 31-bit seed.")
        base={"docs":[],"version":None,"facts":"","checks":[]}
        if source.get("include",True):
            base=self.capture(source)
        snapshot=dict(version=base["version"],facts=base.get("facts",""),checks=base.get("checks",[]),
                      docs=base["docs"]+files_to_docs(source.get("files",[])))
        if not snapshot["docs"]:
            raise ValueError("Add a document or include the project's records.")
        Team(snapshot["docs"])
        generated=generate(snapshot["docs"],count=count,seed=seed)
        cases=checked_cases(generated,snapshot["docs"]) if generated else []
        for case in cases:
            case["author"]="Calder"
        return dict(snapshot=snapshot,fingerprint=fingerprint(snapshot),seed=seed,
                    source_count=len(snapshot["docs"]),cases=cases,version=0,id=None,reviewed=0,
                    name=text(source.get("name","Case evaluation"),"a suite name",90,1))

    def save(self,b):
        if any(type(b.get(k,False)) is not bool for k in ("copy","imported")):
            raise ValueError("Choose a valid version operation.")
        base=self.read("suite",b["base"]) if b.get("base") else self.prepare(b.get("source",{}))
        if b.get("fingerprint")!=base["fingerprint"]:
            raise ValueError("The evidence changed. Load a fresh draft before labeling it.")
        name=text(b.get("name",base["name"]),"a suite name",90,1)
        rows=checked_cases(b.get("cases"),base["snapshot"]["docs"])
        imported=b.get("imported",False)
        older={} if imported else {row["id"]:row for row in base["cases"]}
        approving=b.get("approve")
        matched=False
        for row in rows:
            prior=older.get(row["id"])
            if prior and prior["rationale"]==row["rationale"]:
                row["author"]=prior["author"]
                if prior.get("review"):
                    row["review"]=prior["review"]
            else:
                row["author"]=text(b.get("author"),"the label author's name",80,1)
            if row["id"]==approving:
                if not base["id"] or not prior or prior["rationale"]!=row["rationale"]:
                    raise ValueError("Save this label before reviewing it.")
                if row.get("review"):
                    raise ValueError("This label has already been reviewed.")
                reviewer=text(b.get("reviewer"),"a reviewer name",80,1)
                if challenges.identity(reviewer)==challenges.identity(row["author"]):
                    raise ValueError("The reviewer must be a different person from the label author.")
                if row["expected"] and not row["reference"]:
                    raise ValueError("Save a reference answer before approving a positive example.")
                row["review"]=dict(reviewer=reviewer,at=now())
                matched=True
        if approving is not None and not matched:
            raise ValueError("Select an unchanged, saved question to approve.")
        new=not base["id"] or b.get("copy")
        meta=dict(id=token_hex(12),series=token_hex(12) if new else base["series"],
                  version=1 if new else base["version"]+1,parent=base["id"],
                  name=name,created=now(),total=len(rows),reviewed=sum("review" in c for c in rows),
                  seed=base["seed"],fingerprint=base["fingerprint"],source_count=base["source_count"])
        if "origin" in base:
            meta["origin"]=base["origin"]
        return self.record("suite",meta,dict(snapshot=base["snapshot"],cases=rows))

    def challenges(self,b):
        owner,project=self.scope
        action=b["action"]
        operations.require(owner,"evaluation")
        operations.require(owner,"approve" if action=="eval_import_reviewed" else "edit")
        parent=None
        if action=="eval_import_reviewed":
            if b.get("attested") is not True:
                raise ValueError("Confirm independent review before importing approved labels.")
            data=challenges.import_reviewed(b.get("dataset"),owner,project,checked_cases,text)
            origin="External review · declared by importer"
        elif action=="eval_perturb":
            base=self.read("suite",b.get("suite"))
            parent=base["id"]
            data=challenges.perturb(base)
            origin="Adversarial variants · synthetic"
        else:
            data=challenges.fixture()
            origin="Synthetic contract fixtures"
        snapshot=base["snapshot"] if parent else dict(docs=data["docs"],facts="",checks=[],version=None)
        docs=snapshot["docs"]
        if len(operations.documents(owner,project,docs))!=len(docs):
            raise ValueError("This suite contains sources outside your access policy.")
        if action=="eval_import_reviewed":
            rows=data["cases"]
        else:
            rows=checked_cases(data["cases"],docs)
            for row,raw in zip(rows,data["cases"]):
                row["author"]=raw["author"]
        Team(docs)
        meta=dict(id=token_hex(12),series=token_hex(12),version=1,parent=parent,
                  name=data["name"],origin=origin,created=now(),total=len(rows),
                  reviewed=sum("review" in c for c in rows),seed=0,fingerprint=fingerprint(snapshot),
                  source_count=len(docs))
        operations._audit(owner,"suite."+action,project)
        return self.record("suite",meta,dict(snapshot=snapshot,cases=rows))

    def run(self,b):
        suite=self.read("suite",b.get("suite"))
        saved=None
        if b.get("target","")!="":
            from . import target_eval
            saved=target_eval.prepare(self.db,*self.scope,suite["snapshot"],b)
        out=run_experiment(suite["snapshot"],suite["cases"],b,saved=saved,on_event=self.on_event)
        meta=dict(id=token_hex(12),suite=suite["id"],name=suite["name"],version=suite["version"],
                  created=now(),scope=out["scope"],questions=out["questions"],fingerprint=suite["fingerprint"],
                  modes=[m["mode"] for m in out["methods"]],limit=out["methods"][0]["config"]["limit"],
                  scores=[m["summary"]["completed"] for m in out["methods"]])
        meta.update({key:out[key] for key in ("status","planned","execution","model","usage","target","provisional") if key in out})
        usage.save(self.db,*self.scope,"evaluation",meta["id"],meta["created"],out.pop("usage_rows"))
        return self.record("run",meta,out)

    def audit(self,b):
        """Resolve citation numbers against this result's frozen writer context."""
        report=self.read("run",b.get("id"))
        method=next((m for m in report["methods"] if m["mode"]==b.get("mode")),None)
        if method is None:
            raise ValueError("Unknown method for this run.")
        row=next((r for r in method["rows"] if r["case"]==b.get("case")),None)
        if row is None:
            raise ValueError("Choose a case evaluated by this method.")
        suite=self.read("suite",report["suite"])
        if suite["fingerprint"]!=report["fingerprint"]:
            raise ValueError("The saved sources do not match this result.")
        snapshot=suite["snapshot"]
        docs={doc["id"]:doc for doc in snapshot["docs"]}
        if snapshot["facts"]:
            docs["case:live"]=dict(id="case:live",title="Current case",text=snapshot["facts"])
        # Never renumber later citations by silently skipping an unavailable source.
        if any(key not in docs for key in row["offered"]):
            raise ValueError("This result references an unavailable source.")
        return evaluation.audit(b.get("claim"),[docs[key] for key in row["offered"]])

    def comparison(self,b):
        selected=[]
        for name in ("before","after"):
            selection=b.get(name)
            if not isinstance(selection,dict):
                raise ValueError("Choose a baseline and candidate.")
            run=self.read("run",selection.get("id"))
            method=next((m for m in run["methods"] if m["mode"]==selection.get("mode")),None)
            if not method:
                raise ValueError("Unknown method for this run.")
            selected.append((run,method))
        (old,baseline),(new,candidate)=selected
        if old["scope"]!=new["scope"] or old["fingerprint"]!=new["fingerprint"]:
            raise ValueError("Compare runs using the same source snapshot and label group.")
        if old["id"]==new["id"] and baseline["mode"]==candidate["mode"]:
            raise ValueError("Choose two different runs or methods.")
        return dict(compare(baseline,candidate),provisional=old["scope"]=="draft")

    @staticmethod
    def _for_review(suite):
        # Compute on read so earlier versions get the same checks without
        # changing stored snapshots, label identity or reviewer attestations.
        return dict(suite,review_notes=review_notes(suite["cases"],suite["snapshot"]["docs"]))

    def dispatch(self,b):
        action=b["action"]
        if action in ("eval_fixture","eval_perturb","eval_import_reviewed"):
            return self._for_review(self.challenges(b))
        if action=="eval_index":
            from . import target_eval
            return dict(suites=self.history("suite"),runs=self.history("run"),
                        targets=target_eval.targets(self.db,*self.scope))
        if action=="eval_prepare":
            return self._for_review(self.prepare(b.get("source",{})))
        if action=="eval_save":
            return self._for_review(self.save(b))
        if action=="eval_open":
            return self._for_review(self.read("suite",b.get("suite")))
        if action=="eval_run":
            return self.run(b)
        if action=="eval_report":
            return self.read("run",b.get("id"))
        if action=="eval_audit":
            return self.audit(b)
        if action=="eval_compare":
            return self.comparison(b)
        raise ValueError("Unknown evaluation operation.")
