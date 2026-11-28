"""Run Recipe Box with its native search bar connected to the local search API."""

import argparse
import importlib
import json
import math
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from rag.conversation import ConversationBusy, ConversationStore, ConversationUnavailable, Turn, resolve_followup
from rag.recipe_plan import dairy_match


def ranked_ids(origin, query, candidates=None):
    payload = {"query": query, "limit": 20}
    if candidates is not None:
        payload["filters"] = {"record_ids": list(candidates)}
    request = Request(f"{origin}/api/input", data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"}, method="POST")
    with urlopen(request, timeout=28) as response:
        receipt = json.load(response)
    query_string = urlencode({"id": receipt["requestId"]})
    with urlopen(f"{origin}/api/output?{query_string}", timeout=4) as response:
        output = json.load(response)
    return ([row["id"] for row in output["results"] if row.get("collection") == "recipes"
             and type(row.get("id")) is int], output.get("recipe_filter"), output.get("recipe_category"))


def wire_search(recipe_box, origin):
    store = ConversationStore()
    recipe_box.app.config["RECIPE_CONVERSATION_SEARCH"] = True
    native_preview = recipe_box.recipe_match_preview

    def match_preview(recipe, query):
        if recipe_box.g.get("recipe_search_category") != "dairy":
            return native_preview(recipe, query)
        for line in recipe.ingredient_lines:
            ingredient = " ".join(line.name.split())
            if match := dairy_match(ingredient):
                start = max(0, match.start() - 45)
                end = min(len(ingredient), match.end() + 70)
                return {"field": "Ingredient", "before": ("…" if start else "") + ingredient[start:match.start()],
                        "match": match.group(), "after": ingredient[match.end():end] + ("…" if end < len(ingredient) else "")}
        return None

    recipe_box.recipe_match_preview = match_preview

    @recipe_box.app.before_request
    def reset_search_conversation():
        if (recipe_box.request.method == "GET" and recipe_box.request.endpoint in {"home", "api_recipes"}
                and recipe_box.request.args.get("new_conversation") == "1"):
            conversation_id = recipe_box.session.pop("recipe_search_conversation", None)
            owner = recipe_box.session.get("recipe_search_owner")
            if conversation_id and owner:
                store.discard(conversation_id, (owner, origin))

    def paginate(ids, filtered, page):
        per_page = recipe_box.RECIPES_PER_PAGE
        start = (page - 1) * per_page
        page_ids = ids[start:start + per_page]
        recipes = {recipe.id: recipe for recipe in filtered.filter(recipe_box.Recipe.id.in_(page_ids))}
        pages = math.ceil(len(ids) / per_page)
        return SimpleNamespace(items=[recipes[key] for key in page_ids if key in recipes], total=len(ids),
                               page=page, pages=pages, has_prev=page > 1, prev_num=page - 1,
                               has_next=page < pages, next_num=page + 1)

    def search_page(_visible, filtered, literal, search, page):
        if recipe_box.g.get("recipe_user_id"):
            recipe_box.session.pop("recipe_search_conversation", None)
            return literal.order_by(recipe_box.Recipe.id.desc()).paginate(
                page=page, per_page=recipe_box.RECIPES_PER_PAGE, error_out=False)

        owner = (recipe_box.session.setdefault("recipe_search_owner", uuid4().hex), origin)
        conversation_id = recipe_box.session.get("recipe_search_conversation")
        for attempt in range(2):
            try:
                with store.turn(conversation_id, owner) as (conversation_id, history):
                    effective, keys = resolve_followup(search, history[-1] if history else None)
                    recipe_box.session["recipe_search_conversation"] = conversation_id
                    if keys == ():
                        recipe_box.g.recipe_search_notice = "Search for recipes first, then ask about those results."
                        return paginate([], filtered, page)
                    candidates = None
                    if keys is not None:
                        previous_ids = [json.loads(key)[1] for key in keys]
                        candidates = [row.id for row in filtered.with_entities(recipe_box.Recipe.id)
                                      .filter(recipe_box.Recipe.id.in_(previous_ids))]
                        literal = literal.filter(recipe_box.Recipe.id.in_(candidates))
                    literal_ids = [row.id for row in literal.with_entities(recipe_box.Recipe.id)
                                   .order_by(recipe_box.Recipe.id.desc())]
                    try:
                        ranked, recipe_filter, recipe_category = ranked_ids(origin, effective, candidates)
                    except (URLError, TimeoutError, ValueError, KeyError, TypeError):
                        ranked, recipe_filter, recipe_category = [], None, None
                    if recipe_filter:
                        literal_ids = []
                        recipe_box.g.recipe_search_category = recipe_category
                    eligible = {row.id for row in filtered.with_entities(recipe_box.Recipe.id)
                                .filter(recipe_box.Recipe.id.in_(ranked))}
                    if candidates is not None:
                        eligible.intersection_update(candidates)
                    ids = list(dict.fromkeys(literal_ids + [recipe_id for recipe_id in ranked if recipe_id in eligible]))
                    if candidates is None and not recipe_filter:
                        recipe_box.g.semantic_recipe_ids = eligible - set(literal_ids)
                    result = paginate(ids, filtered, page)
                    history.append(Turn.from_result(effective, [{"type": "record", "collection": "recipes", "id": row.id}
                                                               for row in result.items]))
                    if recipe_filter or candidates is not None:
                        notices = [recipe_filter] if recipe_filter else []
                        if candidates is not None:
                            notices.append("Searching within the previous recipe results.")
                        recipe_box.g.recipe_search_notice = " ".join(notices)
                    return result
            except ConversationUnavailable:
                conversation_id = None
            except ConversationBusy:
                break
        recipe_box.g.recipe_search_notice = "Conversation search is busy. Start a new search and try again."
        return paginate([], filtered, page)

    recipe_box.hybrid_recipe_page = search_page
    os.environ["RECIPE_HYBRID_SEARCH"] = "1"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, default=ROOT / "recipe-box")
    parser.add_argument("--database", type=Path, required=True, help="Existing local Recipe Box SQLite database")
    parser.add_argument("--uploads", type=Path, help="Local directory containing the database's photos")
    parser.add_argument("--port", type=int, default=8791)
    parser.add_argument("--search-origin", default="http://127.0.0.1:8776")
    args = parser.parse_args()
    origin = urlsplit(args.search_origin)
    if (origin.scheme != "http" or origin.hostname not in {"localhost", "127.0.0.1"}
            or origin.username is not None or origin.path not in ("", "/") or origin.query or origin.fragment):
        parser.error("The search origin must be a local loopback HTTP origin.")
    if not args.database.is_file() or not (args.checkout / "app.py").is_file():
        parser.error("Supply the existing Recipe Box database and checkout.")
    if args.uploads is not None and not args.uploads.is_dir():
        parser.error("The photo upload directory does not exist.")
    os.environ["DATABASE_URL"] = "sqlite:///" + args.database.resolve().as_posix()
    os.environ["RECIPE_BOX_LOCAL"] = "0"
    os.environ["RENDER"] = "false"
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(args.checkout.resolve()))
    recipe_box = importlib.import_module("app")
    if args.uploads is not None:
        recipe_box.LOCAL_UPLOADS = args.uploads.resolve()
    wire_search(recipe_box, args.search_origin.rstrip("/"))
    recipe_box.app.run(host="127.0.0.1", port=args.port, use_reloader=False)


if __name__ == "__main__":
    main()
