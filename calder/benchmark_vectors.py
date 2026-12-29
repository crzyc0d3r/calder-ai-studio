"""Compare exact inner-product search, HNSW and StreamingDiskANN on synthetic data.

Run from the checkout against the local Docker stack. Each run uses a new test
schema. A single client sends one query at a time, including fetching all k IDs.
"""

import argparse
from hashlib import sha256
import json
import math
import random
from time import perf_counter_ns

from psycopg import sql

from . import storage
from .testing import workspace


_SEARCH = """SELECT id FROM bench_embeddings
             ORDER BY embedding <#> %s::vector LIMIT %s"""


def _vectors(centers, seed, size):
    """Blend two topics with independent noise, then normalize for inner product."""
    rng = random.Random(seed)
    for _ in range(size):
        a, b = rng.sample(centers, 2)
        weight = rng.uniform(.15, .75)
        point = [x + weight * y + rng.gauss(0, 1.3) for x, y in zip(a, b)]
        norm = math.hypot(*point)
        yield "[" + ",".join(format(x / norm, ".9g") for x in point) + "]"


def _load(db, rows, dimensions, seed, count):
    rng = random.Random(seed)
    topics = [[rng.gauss(0, 1) for _ in range(dimensions)] for _ in range(32)]
    db.execute(sql.SQL("CREATE TABLE bench_embeddings (id int, embedding vector({}))")
               .format(sql.Literal(dimensions)))
    # Keep all vector payloads in the measured heap, including 768-D embeddings.
    db.execute("ALTER TABLE bench_embeddings ALTER COLUMN embedding SET STORAGE PLAIN")
    digest = sha256()
    with db.cursor() as cursor, cursor.copy("COPY bench_embeddings FROM STDIN") as loader:
        for key, vector in enumerate(_vectors(topics, seed + 1, rows)):
            digest.update(vector.encode())
            loader.write_row((key, vector))
    db.execute("ANALYZE bench_embeddings")
    db.commit()
    return digest.hexdigest(), list(_vectors(topics, seed + 2, count))


def _plan(db, query, k, method):
    plan = db.execute("EXPLAIN (ANALYZE, FORMAT JSON) " + _SEARCH, (query, k)).fetchone()[0][0]["Plan"]
    pending = [plan]
    while pending:
        node = pending.pop()
        if node.get("Relation Name") == "bench_embeddings" and node["Actual Loops"]:
            scan, name = node["Node Type"], node.get("Index Name")
            if method == "exact" and scan == "Seq Scan":
                return scan
            if scan == "Index Scan" and name == "bench_" + method:
                return f"{scan} using {name}"
        pending.extend(node.get("Plans", []))
    raise RuntimeError(f"Unexpected query plan for {method}. Refusing to report a mislabeled result.")


def _sizes(db, relation):
    return db.execute("""SELECT pg_relation_size(%s::regclass),
                         public.calder_benchmark_bytes(%s::regclass)""", (relation, relation)).fetchone()


def _measure(db, method, warmup, queries, repeats, k, ef_search, truth, diskann_search, diskann_rescore):
    # Roll back each index before the other method runs. The base heap is identical.
    with db.transaction(force_rollback=True):
        db.execute("SET LOCAL max_parallel_workers_per_gather = 0")
        db.execute("SET LOCAL max_parallel_maintenance_workers = 0")
        db.execute("SET LOCAL jit = off")
        build_ms = 0
        if method != "exact":
            statement = sql.SQL("CREATE INDEX {} ON bench_embeddings USING {} (embedding vector_ip_ops)").format(
                sql.Identifier("bench_" + method), sql.Identifier(method))
            start = perf_counter_ns()
            db.execute(statement)
            build_ms = (perf_counter_ns() - start) / 1e6
            db.execute("SET LOCAL enable_seqscan = off")
            if method == "hnsw" and ef_search is not None:
                db.execute("SELECT set_config('hnsw.ef_search', %s, true)", (str(ef_search),))
            if method == "diskann":
                if diskann_search is not None:
                    db.execute("SELECT set_config('diskann.query_search_list_size', %s, true)", (str(diskann_search),))
                if diskann_rescore is not None:
                    db.execute("SELECT set_config('diskann.query_rescore', %s, true)", (str(diskann_rescore),))
        plan = _plan(db, warmup[0], k, method)
        for vector in warmup:
            db.execute(_SEARCH, (vector, k)).fetchall()

        timings, answers = [], []
        started = perf_counter_ns()
        for _ in range(repeats):
            for vector in queries:
                start = perf_counter_ns()
                result = db.execute(_SEARCH, (vector, k)).fetchall()
                timings.append(perf_counter_ns() - start)
                answers.append(result)
        elapsed = perf_counter_ns() - started

        heap_size, heap_cache = _sizes(db, "bench_embeddings")
        index_size, index_cache = (0, 0) if method == "exact" else _sizes(db, "bench_" + method)
        if method == "exact":
            truth = [set(answer) for answer in answers[:len(queries)]]
            if any(len(ids) != k for ids in truth):
                raise RuntimeError("The exact scan did not return k distinct IDs.")
        hits = sum(len(truth[i % len(queries)].intersection(answer)) for i, answer in enumerate(answers))
        timings.sort()

        def percentile(p):
            return round(timings[math.ceil(len(timings) * p) - 1] / 1e6, 4)

        settings = {"exact": [], "hnsw": ["hnsw.ef_search"],
                    "diskann": ["diskann.query_search_list_size", "diskann.query_rescore"]}
        return dict(plan=plan, settings={key: db.execute("SELECT current_setting(%s, true)", (key,)).fetchone()[0]
                                         for key in settings[method]},
                    samples=len(timings), p50_ms=percentile(.50), p95_ms=percentile(.95),
                    queries_per_second=round(len(timings) * 1e9 / elapsed, 2),
                    recall_at_k=round(hits / (k * len(timings)), 6),
                    index_build_ms=round(build_ms, 2), heap_bytes=heap_size, index_bytes=index_size,
                    cached_heap_bytes=heap_cache, cached_index_bytes=index_cache), truth


def run(rows=20000, dimensions=384, queries=100, warmup=20, repeats=3, k=10, seed=42, ef_search=None,
        diskann_search=None, diskann_rescore=None):
    if not (100 <= rows <= 500000 and 16 <= dimensions <= 2000 and 1 <= k <= 100):
        raise ValueError("Choose 100–500000 rows, 16–2000 dimensions and k from 1–100.")
    if not (1 <= queries <= 10000 and 1 <= warmup <= 1000 and 1 <= repeats <= 20):
        raise ValueError("Choose 1–10000 queries, 1–1000 warmups and 1–20 repeats.")
    if ef_search is not None and not k <= ef_search <= 1000:
        raise ValueError("Choose an ef-search between k and 1000.")
    if any(n is not None and not k <= n <= 1000 for n in (diskann_search, diskann_rescore)):
        raise ValueError("Choose DiskANN search and rescore sizes between k and 1000.")
    if storage._get("CALDER_DATABASE_URL") or storage._get("CALDER_PG_HOST", "127.0.0.1") not in {
        "127.0.0.1", "localhost", "::1"
    }:
        raise ValueError("Run on a local test instance with a loopback host and CALDER_DATABASE_URL unset.")

    with workspace() as schema, storage.connect(schema) as db:
        server = dict(db.execute("""SELECT name, current_setting(name) FROM pg_settings
                                    WHERE name IN ('server_version','shared_buffers','maintenance_work_mem')"""))
        extensions = dict(db.execute("""SELECT extname, extversion FROM pg_extension
                                        WHERE extname IN ('vector','vectorscale','timescaledb','pg_buffercache')"""))
        if len(extensions) != 4:
            raise RuntimeError("Use the Calder TimescaleDB stack with all four extensions installed.")
        digest, vectors = _load(db, rows, dimensions, seed, queries + warmup)
        results, truth = {}, None
        for method in ("exact", "hnsw", "diskann"):
            results[method], truth = _measure(db, method, vectors[:warmup], vectors[warmup:],
                                              repeats, k, ef_search, truth, diskann_search, diskann_rescore)
    return dict(rows=rows, dimensions=dimensions, queries=queries, warmup=warmup,
                repeats=repeats, k=k, seed=seed, corpus_sha256=digest,
                query_sha256=sha256("".join(vectors[warmup:]).encode()).hexdigest(),
                server=server, extensions=extensions,
                workload="Single-client warm inner product on 32 synthetic topics. ANN scans forced and verified.",
                memory="Post-run PostgreSQL shared buffers for the heap and index. Excludes OS cache and private RAM.",
                results=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key, default in (("rows", 20000), ("dimensions", 384), ("queries", 100),
                         ("warmup", 20), ("repeats", 3), ("k", 10), ("seed", 42)):
        parser.add_argument("--" + key, type=int, default=default)
    parser.add_argument("--diskann-search", type=int, help="Override DiskANN candidate list size.")
    parser.add_argument("--diskann-rescore", type=int, help="Override DiskANN exact rescoring depth.")
    parser.add_argument("--ef-search", type=int, help="Override HNSW search breadth only.")
    try:
        print(json.dumps(run(**vars(parser.parse_args())), indent=2))
    except (RuntimeError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
