"""Manage the stored Workplace schema and synthetic examples."""

import argparse
from copy import deepcopy
import json
from pathlib import Path

from .collection_samples import access_workflow_samples, automation_samples, collection_samples, module_samples, operations_samples
from .config import Settings
from .ifms_samples import register_samples
from .postgres import open_store
from .schema_registry import WORKPLACE_COLLECTIONS
from .site_sample import WORK_DATE, WORK_ORDER, additional_incidents, lounge_visitors, perspective_records, security_records, site_sample


SCHEMA_FILE = Path(__file__).with_name("workplace_schema.json")
SCHEMA_COLLECTION = "workplace-field-dictionary"
RELATIONSHIP_COLLECTION = "workplace-relationship-dictionary"


def load_workplace_schema():
    return json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))


def fill_missing(record, sample):
    for field, value in sample.items():
        if field not in record:
            record[field] = deepcopy(value)
        elif isinstance(record[field], dict) and isinstance(value, dict):
            fill_missing(record[field], value)
        elif isinstance(record[field], list) and record[field] and isinstance(value, list) and value:
            if isinstance(record[field][0], dict) and isinstance(value[0], dict):
                fill_missing(record[field][0], value[0])


def add_schema_samples(collections, schema):
    result = deepcopy(collections)
    for name, model in schema["models"].items():
        sample = model["sample"]
        if name not in WORKPLACE_COLLECTIONS:
            result.setdefault(name, [deepcopy(sample)])
            continue
        # Keep the existing records and fill missing fields on a representative demo record.
        record = next((row for row in result.get(name, []) if row.get("workplaceId") == "demo"), None)
        if record is None:
            result.setdefault(name, []).append({**deepcopy(sample), "workplaceId": "demo", "siteId": "main"})
        else:
            fill_missing(record, sample)
    return result


def initialize_site_sample(search, schema):
    sample = site_sample(schema["models"])
    sample["visitors"].extend(lounge_visitors(search.now()))
    for examples in (perspective_records(), security_records(schema["models"]), collection_samples(), register_samples(),
                     module_samples(), automation_samples(), access_workflow_samples(), operations_samples()):
        for name, rows in examples.items():
            sample.setdefault(name, []).extend({"workplaceId": "demo", "siteId": "main", **row} for row in rows)
    collections = search.load_records()
    changed = False
    for name, rows in sample.items():
        stored = collections.setdefault(name, [])
        existing = {row.get("id") for row in stored}
        additions = [row for row in rows if row["id"] not in existing]
        if additions:
            stored.extend(additions)
            changed = True
    incidents = collections["incidents"]
    added_incidents = additional_incidents(incidents, schema["models"]["incidents"]["sample"])
    incidents.extend(added_incidents)
    for row in collections["serviceTickets"]:
        if row.get("workplaceId") == "demo" and str(row["id"]).startswith("ST-BATCH-") and not row.get("assetId"):
            row["assetId"] = row["id"].replace("ST-BATCH-", "AST-BATCH-", 1)
            changed = True
    if changed or added_incidents:
        search.replace_records(collections)

    catalog = search.client.get_collection(RELATIONSHIP_COLLECTION)
    document = json.dumps({
        "source": "Workplace Project Schema.html and its site.pdf printout",
        "relationships": schema["relationships"],
        "sample": {
            "workDate": WORK_DATE,
            "workOrder": WORK_ORDER,
            "site": "main",
            "records": {name: [row["id"] for row in rows] for name, rows in sample.items()},
        },
    }, ensure_ascii=False, sort_keys=True)
    if catalog.get(ids=["join-keys"], include=["documents"])["documents"] != [document]:
        catalog.upsert(ids=["join-keys"], documents=[document])


def initialize_demo_schema(search, load_records):
    schema = load_workplace_schema()
    encoded = {name: json.dumps({"source": schema["source"], **model}, ensure_ascii=False, sort_keys=True)
               for name, model in schema["models"].items()}
    catalog = search.client.get_collection(SCHEMA_COLLECTION)
    stored = catalog.get(include=["documents"])
    current = dict(zip(stored["ids"], stored["documents"], strict=True))
    search.initialize(lambda: add_schema_samples(load_records(), schema))
    records = search.load_records()
    if current != encoded or schema["models"].keys() - records.keys():
        search.replace_records(add_schema_samples(records, schema))
    initialize_site_sample(search, schema)
    if current == encoded:
        return
    changed = [name for name, document in encoded.items() if current.get(name) != document]
    if changed:
        catalog.upsert(ids=changed, documents=[encoded[name] for name in changed])
    obsolete = sorted(current.keys() - encoded.keys())
    if obsolete:
        catalog.delete(ids=obsolete)


def main():
    parser = argparse.ArgumentParser(description="View the Workplace field dictionary and samples stored in PostgreSQL.")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("model", nargs="?", help="Model name, such as visitors or permits")
    target.add_argument("--relationships", action="store_true", help="Show join rules and linked sample record IDs")
    args = parser.parse_args()
    try:
        settings = Settings.from_environment()
        with open_store(settings) as client:
            collection = RELATIONSHIP_COLLECTION if args.relationships else SCHEMA_COLLECTION
            catalog = client.get_collection(collection)
            record_id = "join-keys" if args.relationships else args.model
            if not record_id:
                for name in sorted(catalog.get(include=[])["ids"]):
                    print(name)
                return
            documents = catalog.get(ids=[record_id], include=["documents"])["documents"]
    except ValueError as error:
        parser.error(str(error))
    documents = catalog.get(ids=[record_id], include=["documents"])["documents"]
    if not documents:
        parser.error(f"No dictionary entry for {record_id!r}. Run without arguments to list the stored models.")
    print(json.dumps(json.loads(documents[0]), indent=2))


if __name__ == "__main__":
    main()
