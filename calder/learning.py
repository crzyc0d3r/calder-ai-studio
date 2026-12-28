"""Small online relevance model. Feedback is evaluated before each SGD update."""
from hashlib import blake2s
from math import exp, log, sqrt
from .evaluation import tokens


def features(question, identity, shared=None):
    """Signed interactions share a fixed feature space, independently of vocabulary size."""
    vector = dict(shared or {})
    words = sorted(tokens(question))[:64]
    for word in ["*", *words]:
        h = int.from_bytes(blake2s((identity + "\0" + word).encode(), digest_size=4).digest(), "little")
        key = str(h % 8192)
        value = .45 if word == "*" else 1 / sqrt(len(words))
        vector[key] = vector.get(key, 0.) + (value if h & 8192 else -value)
    return vector


def predict(weights, vector, offset=0.):
    logit = offset + sum(weights.get(k, 0.)*v for k,v in vector.items())
    return 1 / (1 + exp(-max(-16, min(16, logit))))


def update(weights, examples, rate=.7):
    """Fit binary cross entropy with L2 decay. Copy weights so pre-update state survives."""
    result = {k:v*.999 for k,v in weights.items() if abs(v) > 1e-6}
    loss = 0.
    for vector, offset, target in examples:
        p = predict(weights, vector, offset)
        loss -= log(p if target else 1-p)
        for k,v in vector.items():
            result[k] = result.get(k, 0.) + rate * (target-p) * v
    return result, loss / len(examples)


def route(query, examples):
    """Replay the current votes in time order, including replacements and negative votes."""
    weights = {}
    methods = set()
    baseline = learned = 0.
    for question, method, vote in examples:
        x = features(question, method)
        weights, loss = update(weights, [(x, 0., int(vote>0))])
        methods.add(method)
        learned += loss
        baseline += log(2.)
    scores = {m:round(predict(weights, features(query, m)), 5) for m in sorted(methods)}
    best = max(scores, key=scores.get, default="")
    n = len(examples)
    stats = dict(scores=scores, samples=n, prior_loss=round(baseline/n, 5) if n else None,
                 online_loss=round(learned/n, 5) if n else None)
    return (best if scores.get(best, 0.) > .52 else ""), stats
