#!/usr/bin/env python3
"""Retrieval eval harness — makes ranking changes measurable.

Seeds a THROWAWAY store with evals/fixtures.json, runs each query
through Engram.recall, and scores recall@k and MRR against the expected
memories. Exits non-zero below the fixture thresholds, so it works as a
CI gate: tune min_score, RRF weights, or swap embedding models and see
whether retrieval actually got better instead of guessing.

Usage:
  python evals/retrieval_eval.py            # real embedding model
  python evals/retrieval_eval.py --k 5 --json
  python evals/retrieval_eval.py --no-hybrid   # ablate keyword fusion

Never points at a live store — always a temp dir.
"""

import argparse
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def run(k: int = 5, hybrid: bool = True, as_json: bool = False,
        embedding_model=None) -> dict:
    from engram import Engram

    fixtures_path = os.path.join(os.path.dirname(__file__), "fixtures.json")
    with open(fixtures_path) as f:
        fixtures = json.load(f)

    results = {"k": k, "hybrid": hybrid, "queries": [], "misses": []}

    with tempfile.TemporaryDirectory() as tmp:
        eng = Engram(persist_dir=tmp, auto_bootstrap=False,
                     enable_consolidation=False,
                     embedding_model=embedding_model)

        # Seed with stable key → memory_id mapping
        key_to_id = {}
        for key, mem in fixtures["memories"].items():
            info = eng.remember_with_info(
                content=mem["content"],
                category=mem.get("category", "general"),
                importance=mem.get("importance", 0.5),
                metadata={"eval_key": key},
            )
            key_to_id[key] = info["memory_id"]
        id_to_key = {v: kk for kk, v in key_to_id.items()}

        hits = 0
        rr_sum = 0.0
        for q in fixtures["queries"]:
            res = eng.recall(q["query"], limit=k, min_score=0.2,
                             hybrid=hybrid)
            got_keys = [id_to_key.get(u["memory_id"], "?")
                        for u in res.unified]
            expected = set(q["expected"])
            found_rank = next(
                (i for i, gk in enumerate(got_keys) if gk in expected), None)
            hit = found_rank is not None
            hits += 1 if hit else 0
            rr_sum += (1.0 / (found_rank + 1)) if hit else 0.0
            entry = {
                "query": q["query"],
                "expected": sorted(expected),
                "got": got_keys,
                "hit": hit,
                "rank": (found_rank + 1) if hit else None,
            }
            results["queries"].append(entry)
            if not hit:
                results["misses"].append(entry)

        n = len(fixtures["queries"])
        results["recall_at_k"] = round(hits / n, 3) if n else 0.0
        results["mrr"] = round(rr_sum / n, 3) if n else 0.0
        results["thresholds"] = fixtures.get("thresholds", {})
        results["passed"] = (
            results["recall_at_k"] >= fixtures["thresholds"].get("recall_at_5", 0.0)
            and results["mrr"] >= fixtures["thresholds"].get("mrr", 0.0)
        )
        eng.close()

    if as_json:
        print(json.dumps(results, indent=2))
    else:
        print(f"recall@{k}: {results['recall_at_k']}   "
              f"MRR: {results['mrr']}   "
              f"hybrid: {hybrid}   "
              f"{'PASS' if results['passed'] else 'FAIL'}")
        for m in results["misses"]:
            print(f"  MISS: {m['query']!r} expected {m['expected']}, "
                  f"got {m['got']}")
    return results


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--no-hybrid", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    out = run(k=args.k, hybrid=not args.no_hybrid, as_json=args.json)
    sys.exit(0 if out["passed"] else 1)
