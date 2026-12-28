"""Fit a small contrastive linear head over joint Nomic BERT encodings.

The labels are intentionally weak. Each title describes its own passage, and
another document's passage is a negative. No reference answers are consulted.
"""
from math import exp, sqrt
from statistics import mean


def _pair(q, text):
    return f"classification: Question: {q[:240]}\nPassage: {text[:700]}"


def rerank(question, hits, embed):
    if not hits:
        return []
    if len(hits) == 1:
        return [.5]
    texts = [h["text"] for h in hits]
    train = []
    for i, h in enumerate(hits[:10]):
        title = h["title"] or h["id"]
        train.extend((_pair(title, texts[i]), _pair(title, texts[(i+1) % len(texts)])))
    # Encoding the pair jointly lets both segments attend to one another.
    joint = embed(train + [_pair(question, t) for t in texts])
    diffs = [[a-b for a,b in zip(x,y,strict=True)] for x,y in
             zip(joint[:len(train):2], joint[1:len(train):2], strict=True)]
    center = [mean(col) for col in zip(*joint[:len(train)], strict=True)]
    scale = max(.000001, sqrt(mean(sum(x*x for x in row) for row in diffs)))
    w = [0.0]*len(center)

    def score(row):
        return sum(x*y for x,y in zip(row,w,strict=True)) / scale

    def probability(value):
        return 1/(1+exp(-min(30,max(-30,value))))

    # Regularized pairwise logistic regression.
    for _ in range(12):
        gradients = [1-probability(score(row)) for row in diffs]
        for i, column in enumerate(zip(*diffs,strict=True)):
            w[i] = .96*w[i]+sum(x*y for x,y in zip(gradients,column,strict=True))/(len(diffs)*scale)
    raw = [score([x-y for x,y in zip(row,center,strict=True)]) for row in joint[len(train):]]
    return [round(probability(value-mean(raw)),6) for value in raw]
