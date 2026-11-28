"""Compare embeddings and validate query planning against a Recipe Box snapshot."""

import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import perf_counter

import chromadb

from rag.minilm_l12 import BGESmall, MiniLML12
from rag.recipe_box import RECIPE_ROLES, RecipeBoxSearch
from rag.search import MiniLM, WorkplaceSearch


SEMANTIC_CASES = {
    "spiced rice with goat meat": {"Mutton Biryani"},
    "frozen dessert between two biscuits": {"Ice-cream Sanwich"},
    "crispy Indian street snacks with hollow shells": {"Panipuri"},
    "shellfish cooked in butter and garlic": {"butter garlic loabster"},
    "rice dish made sour with tamarind": {"Pulihora"},
    "crunchy peanut candy": {"Peanut Chikki"},
    "potato and spinach curry": {"Aloo Palak"},
    "green pea curry": {"Nimona Curry"},
}
PLAN_CASES = {
    "which recipie has cow meat": {"chilli"},
    "what are sweet options": {"Idly Ice Cream", "IceCream Dosa", "Cashew Chikki", "Peanut Chikki",
                               "Ice-cream Sanwich", "Cheese Cake"},
    "what are vegan options": set(),
    "what are vegetarian options": {"Gobi Manchuria", "Aloo Palak", "Nimona Curry"},
    "what are non vegetarian options": {"Fried Rice", "Mutton Biryani", "Paya", "Murgh Mussalam", "Qwill curry",
                                        "chilli", "butter garlic loabster"},
    "recipes made with milk products": {"Bread omlet", "Omlet", "Mutton Biryani", "Chole Kulcha", "miryala rasam",
                                       "Idly Ice Cream", "IceCream Dosa", "Pulihora", "Cashew Chikki",
                                       "Peanut Chikki", "Murgh Mussalam", "Ice-cream Sanwich", "Cheese Cake"},
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="Existing catalog.sqlite3 for the imported 24-recipe fixture")
    parser.add_argument("--models", type=Path, default=Path("data/models"))
    parser.add_argument("--origin", default="http://127.0.0.1:8791")
    args = parser.parse_args()
    scope = RECIPE_ROLES["operator"][1]
    plans_pass = True
    with TemporaryDirectory() as temp:
        root = Path(temp)
        source = root / "catalog.sqlite3"
        with closing(sqlite3.connect(args.snapshot.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            with closing(sqlite3.connect(source)) as copy:
                db.backup(copy)
        for label, embedder in (("L6", MiniLM), ("L12", MiniLML12), ("BGE", BGESmall)):
            engine = RecipeBoxSearch(args.origin, source, root / f"{label}.sqlite3",
                                     embedder=embedder(args.models), vector_client=chromadb.EphemeralClient())
            WorkplaceSearch.refresh(engine)
            scores = []
            started = perf_counter()
            for query, expected in SEMANTIC_CASES.items():
                titles = [row["title"] for row in WorkplaceSearch.search(engine, query, scope, limit=10)["results"]]
                rank = next((index for index, title in enumerate(titles, 1) if title in expected), 0)
                scores.append(1 / rank if rank else 0)
                print(f"{label} rank={rank or 'miss'} | {query}")
            elapsed = (perf_counter() - started) / len(scores)
            print(f"{label} hybrid MRR@10={sum(scores) / len(scores):.3f}, mean retrieval={elapsed:.3f}s")
            for query, expected in PLAN_CASES.items():
                titles = {row["title"] for row in engine.search(query, scope, limit=20)["results"]}
                passed = titles == expected
                plans_pass &= passed
                print(f"{label} {'PASS' if passed else 'FAIL'} | {query}: {sorted(titles)}")
    return 0 if plans_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
