"""Load and validate the demo's server-side role policies."""

from dataclasses import dataclass
import json
from pathlib import Path
import re

from .schema_registry import COLLECTIONS, WORKPLACE_COLLECTIONS
from .search import Scope


ROLES_FILE = Path(__file__).with_name("roles.json")
IDENTIFIER = re.compile(r"[a-z][a-z0-9-]{0,63}")
FILTER_TYPES = {
    "approvalDepartment": str,
    "approverId": str,
    "materialTransit": bool,
    "postId": str,
    "technicianId": str,
    "type": str,
}
FILTER_LABELS = {
    "approvalDepartment": "approval department",
    "approverId": "approver assignment",
    "materialTransit": "material-transit status",
    "postId": "security post",
    "technicianId": "technician assignment",
    "type": "record type",
}


@dataclass(frozen=True)
class RoleConfiguration:
    default_role: str
    roles: dict[str, tuple[str, Scope]]
    visible_roles: dict[str, tuple[str, Scope]]


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate key {key!r}.")
        result[key] = value
    return result


def require_keys(data, required, optional, context):
    if not isinstance(data, dict) or not required <= data.keys() or data.keys() - (required | optional):
        raise ValueError(f"{context} has missing or unsupported fields.")


def collection_names(value, context):
    if (not isinstance(value, list)
            or any(not isinstance(key, str) or key not in WORKPLACE_COLLECTIONS for key in value)):
        raise ValueError(f"{context} must list valid Workplace collection IDs.")
    return frozenset(value)


def record_filter(data, allowed, context):
    require_keys(data, {"whereAny"}, {"collections"}, context)
    selected = collection_names(data["collections"], context) if "collections" in data else allowed
    if not selected or not selected <= allowed:
        raise ValueError(f"{context} must apply to at least one collection granted to this role.")
    conditions = data["whereAny"]
    if not isinstance(conditions, dict) or not conditions:
        raise ValueError(f"{context}.whereAny must contain at least one condition.")
    for field, values in conditions.items():
        expected = FILTER_TYPES.get(field)
        if (expected is None or not isinstance(values, list) or not values
                or any(type(value) is not expected for value in values)):
            raise ValueError(f"{context}.whereAny has an unsupported field or value for {field!r}.")
    return selected, tuple((field, tuple(values)) for field, values in conditions.items())


def role_scope(data, context):
    require_keys(data, {"label", "collections", "sites", "includeRestricted", "aggregateOnly"},
                 {"excludeCollections", "recordFilters", "visible"}, context)
    if not isinstance(data["label"], str) or not data["label"].strip():
        raise ValueError(f"{context}.label must be non-empty text.")
    for key in ("includeRestricted", "aggregateOnly", "visible"):
        if key in data and type(data[key]) is not bool:
            raise ValueError(f"{context}.{key} must be true or false.")
    allowed = (WORKPLACE_COLLECTIONS if data["collections"] == "all"
               else collection_names(data["collections"], context))
    excluded = collection_names(data.get("excludeCollections", []), context)
    if not excluded <= allowed:
        raise ValueError(f"{context}.excludeCollections must list collections granted to this role.")
    allowed -= excluded
    sites = data["sites"]
    if not isinstance(sites, list) or any(not isinstance(site, str) or not IDENTIFIER.fullmatch(site) for site in sites):
        raise ValueError(f"{context}.sites must list site IDs.")
    sites = frozenset(sites)
    rules = data.get("recordFilters", [])
    if not isinstance(rules, list):
        raise ValueError(f"{context}.recordFilters must be an array.")
    filters = tuple(record_filter(rule, allowed, f"{context}.recordFilters[{i}]") for i, rule in enumerate(rules))
    restricted = data["includeRestricted"]

    def permits_record(collection, row):
        site = row.get("siteId", "main")
        if not isinstance(site, str) or site not in sites or (not restricted and row.get("restricted") is True):
            return False
        return all(any(type(row.get(field)) is type(values[0]) and row[field] in values
                       for field, values in conditions)
                   for selected, conditions in filters if collection in selected)

    sites_text = ", ".join(site.replace("-", " ").title() for site in sorted(sites))
    notes = [f"Site access covers {sites_text}." if sites_text else "This role has no assigned sites."]
    if restricted:
        notes.append("This role can view restricted records that meet its other access rules.")
    else:
        notes.append("Restricted records require additional permissions.")
    for selected, conditions in filters:
        collections = ("Search results" if selected == allowed else
                       ", ".join(sorted(COLLECTIONS[key].label for key in selected)))
        labels = []
        for field, values in conditions:
            label = FILTER_LABELS[field]
            if field == "postId":
                label += f" ({', '.join(value.replace('-', ' ').title() for value in values)})"
            elif field in {"approvalDepartment", "type"}:
                label += f" ({', '.join(values)})"
            elif field == "materialTransit" and values == (True,):
                label += " (required)"
            labels.append(label)
        notes.append(f"{collections} are limited by {' or '.join(labels)}.")

    return Scope(allowed, permits_record, aggregate_only=data["aggregateOnly"], access_notes=tuple(notes))


def load_roles(path=ROLES_FILE):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
        require_keys(data, {"defaultRole", "roles"}, {"aliases"}, "Role configuration")
        if not isinstance(data["roles"], dict):
            raise ValueError("roles must be an object keyed by role ID.")
        roles = {}
        visible = {}
        for key, policy in data["roles"].items():
            if not IDENTIFIER.fullmatch(key):
                raise ValueError(f"Invalid role ID {key!r}.")
            scope = role_scope(policy, f"roles.{key}")
            roles[key] = (policy["label"], scope)
            if policy.get("visible", True):
                visible[key] = roles[key]
        aliases = data.get("aliases", {})
        if not isinstance(aliases, dict):
            raise ValueError("aliases must be an object keyed by alias ID.")
        for alias, target in aliases.items():
            if not IDENTIFIER.fullmatch(alias) or alias in roles or not isinstance(target, str) or target not in data["roles"]:
                raise ValueError(f"Invalid or conflicting role alias {alias!r}.")
            roles[alias] = roles[target]
        default = data["defaultRole"]
        if not isinstance(default, str) or default not in roles or not visible:
            raise ValueError("Configure an existing defaultRole and at least one visible role.")
    except (OSError, ValueError) as error:
        raise ValueError(f"Invalid role configuration at {path}: {error}") from None
    return RoleConfiguration(default, roles, visible)
