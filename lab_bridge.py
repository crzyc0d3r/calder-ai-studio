"""Read-only adapters for the five operational products."""
from calder.lab import Workbench
from research import case_summary, scope
from studio import EXAMPLES

def build(database,products,read):
    catalog={k:dict(name=v.NAME,question=EXAMPLES[k][0]) for k,v in products.items()}
    def capture(owner,project,question):
        case=read(owner,project)
        docs=scope(dict(slug=project,case=case,question=question or "",full=question is None))
        return dict(version=case["version"],docs=docs,facts=case_summary(project,case),
                    checks=case["checks"])
    return Workbench(database,catalog,capture)
