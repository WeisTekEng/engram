#!/usr/bin/env python3
"""Re-embed every memory with the current embedding model.

Run this after changing the embedding model — mixed-model vectors make
similarity scores meaningless, and /health will report
embedding_model: mismatch until the store is migrated.

Safe procedure:
  1. Writes a snapshot first (refuses to run if that fails).
  2. Reads all docs+metadata, re-embeds with the CURRENT model.
  3. Rebuilds the collection in place and updates the model marker
     plus each memory's embedding_model metadata.
  4. Rebuilds the keyword index (unchanged content, kept consistent).

Usage:
  python scripts/reembed.py [--data-dir ~/.hermes/engram_data] [--yes]
"""

import argparse
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=os.environ.get(
        "ENGRAM_DATA_DIR", "~/.hermes/engram_data"))
    ap.add_argument("--yes", action="store_true",
                    help="skip the confirmation prompt")
    ap.add_argument("--batch-size", type=int, default=64)
    args = ap.parse_args()

    from engram import Engram

    eng = Engram(persist_dir=args.data_dir, auto_bootstrap=False,
                 enable_consolidation=False)
    idx = eng._semantic
    total = idx.count()
    current_model = idx.embedding_model.model_name
    stored_model = idx.embedding_model_mismatch or current_model

    print(f"Store:          {os.path.expanduser(args.data_dir)}")
    print(f"Memories:       {total}")
    print(f"Index model:    {stored_model}")
    print(f"Current model:  {current_model}")

    if total == 0:
        print("Nothing to re-embed.")
        return

    if not args.yes:
        resp = input(f"Re-embed all {total} memories with "
                     f"'{current_model}'? [y/N] ")
        if resp.strip().lower() != "y":
            print("Aborted.")
            return

    snap = eng.snapshot()
    if not snap:
        print("ERROR: snapshot failed — refusing to mutate the store "
              "without a backup.")
        sys.exit(1)
    print(f"Snapshot: {snap}")

    data = idx.collection.get(include=["documents", "metadatas"])
    ids = data.get("ids", [])
    docs = data.get("documents") or []
    metas = data.get("metadatas") or []

    done = 0
    for start in range(0, len(ids), args.batch_size):
        b_ids = ids[start:start + args.batch_size]
        b_docs = docs[start:start + args.batch_size]
        b_metas = metas[start:start + args.batch_size]
        embeddings = [
            idx.embedding_model.embed_single(d or "").vector.tolist()
            for d in b_docs
        ]
        for m in b_metas:
            (m or {}).update({
                "embedding_model": current_model,
                "reembedded_at": datetime.now().isoformat(),
            })
        idx.collection.update(
            ids=b_ids, embeddings=embeddings, metadatas=b_metas)
        done += len(b_ids)
        print(f"  re-embedded {done}/{len(ids)}", end="\r")
    print()

    # Update the model marker
    marker_path = os.path.join(idx.persist_dir, "embedding_model.json")
    with open(marker_path, "w") as f:
        json.dump({
            "model_name": current_model,
            "dimensions": idx.embedding_model.dimensions,
            "recorded_at": datetime.now().isoformat(),
        }, f)
    idx.embedding_model_mismatch = None

    # Keyword index content is unchanged but rebuild for consistency
    n = idx.keyword_index.rebuild(idx.collection)
    print(f"Keyword index rebuilt: {n} entries")
    print("Done. /health should now report embedding_model: ok")


if __name__ == "__main__":
    main()
