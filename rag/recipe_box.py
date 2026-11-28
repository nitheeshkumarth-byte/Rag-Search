"""Refresh an isolated search index from Recipe Box's public recipe API."""

from contextlib import closing
import json
import sqlite3
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .schema_registry import RECIPE_FIELDS
from .search import Scope, WorkplaceSearch


RECIPE_ROLES = {"operator": ("Public recipes", Scope(frozenset({"recipes"}), lambda _collection, _row: True))}
MAX_RESPONSE = 2 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


class RecipeBoxSearch(WorkplaceSearch):
    def __init__(self, origin, source, index, *, embedder, vector_client=None):
        parsed = urlsplit(origin)
        if (not parsed.hostname or parsed.username is not None or parsed.path not in ("", "/")
                or parsed.query or parsed.fragment or (parsed.scheme != "https" and
                not (parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}))):
            raise ValueError("Use an HTTPS Recipe Box origin or a local loopback HTTP origin.")
        self.origin = origin.rstrip("/")
        self.opener = build_opener(NoRedirect())
        if source.resolve() == index.resolve():
            raise ValueError("Recipe Box needs separate source and search databases.")
        super().__init__(source, index, workplace_field="workspace", workplace_id=self.origin,
                         embedder=embedder, projection={"recipes": RECIPE_FIELDS},
                         vector_client=vector_client)

    def read_json(self, path):
        request = Request(self.origin + path, headers={"Accept": "application/json", "User-Agent": "WorkplaceSearch/1.0"})
        with self.opener.open(request, timeout=12) as response:
            if response.headers.get_content_type() != "application/json":
                raise ValueError("Recipe Box did not return JSON.")
            body = response.read(MAX_RESPONSE + 1)
        if len(body) > MAX_RESPONSE:
            raise ValueError("Recipe Box returned an oversized response.")
        return json.loads(body)

    def fetch_recipes(self):
        first = self.read_json("/api/recipes?page=1")
        pages, total = first["pages"], first["total"]
        if type(pages) is not int or not 0 <= pages <= 500 or type(total) is not int or total < 0:
            raise ValueError("Recipe Box returned invalid pagination.")
        ids = set()
        for number in range(1, max(1, pages) + 1):
            page = first if number == 1 else self.read_json(f"/api/recipes?page={number}")
            if (page["page"], page["pages"], page["total"]) != (number, pages, total):
                raise ValueError("Recipe Box changed during refresh.")
            for recipe in page["recipes"]:
                recipe_id = recipe["id"]
                if type(recipe_id) is not int or recipe_id <= 0 or recipe_id in ids:
                    raise ValueError("Recipe Box returned an invalid or duplicate ID.")
                ids.add(recipe_id)
        if len(ids) != total:
            raise ValueError("Recipe Box returned an incomplete catalog.")

        recipes = []
        for recipe_id in sorted(ids):
            recipe = self.read_json(f"/api/recipes/{recipe_id}")
            if recipe["id"] != recipe_id:
                raise ValueError("Recipe Box detail did not match its catalog.")
            recipes.append({"id": recipe_id, "workspace": self.origin, "title": recipe["title"],
                            "ingredients": ", ".join(item["name"] for item in recipe["ingredients"]),
                            "servings": recipe.get("servings"), "tags": ", ".join(recipe.get("tags", [])),
                            "origin": recipe.get("origin"), "instructions": recipe.get("instructions")})
        return recipes

    def refresh(self):
        try:
            recipes = self.fetch_recipes()
        except Exception as error:
            if self.source.is_file():
                print(f"Recipe Box refresh failed, using cached catalog: {error}", flush=True)
                return super().refresh()
            raise
        payload = json.dumps({"collections": {"recipes": recipes}}, ensure_ascii=False)
        with closing(sqlite3.connect(self.source)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
            db.execute("INSERT OR REPLACE INTO state VALUES (1, ?)", (payload,))
        return super().refresh()

    def search(self, query, scope, **options):
        result = super().search(query, scope, **options)
        for row in result["results"]:
            if row["type"] == "record":
                row["url"] = f"{self.origin}/recipe/{row['id']}"
        return result
