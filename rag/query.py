"""Deterministic query plans for exact Workplace Operations queries."""

from dataclasses import dataclass
from datetime import date, timedelta
import re

from .schema_registry import COLLECTIONS


def words(text):
    return re.findall(r"[^\W_]+", text.casefold())


def normalize(text):
    return " ".join(words(str(text)))


ALIASES = sorted(
    ((normalize(alias), key) for key, spec in COLLECTIONS.items() for alias in (spec.label, *spec.aliases)),
    key=lambda pair: -len(pair[0]),
)
MAX_GRAPH_HOPS = 5

STATUS_PHRASES = {
    "pending collection": "pending collection", "awaiting approval": "pending", "pending": "pending", "checked in": "checked in",
    "checked out": "checked out", "approved": "approved", "available": "available",
    "unresolved": "unresolved", "resolved": "resolved", "open": "open", "closed": "closed",
    "cancelled": "cancelled", "rejected": "rejected", "low stock": "low stock", "in stock": "in stock", "in repair": "in repair",
    "active": "active",
}
FLAGS = {
    "visitors": ("isOverstay", r"\b(?:overstay\w*|stayed longer|exceeded (?:their |the )?expected)\b"),
    "gatePasses": ("isOverdue", r"\boverdue\b"),
    "contractors": ("documentsExpired", r"\bexpired documents\b"),
}
ASSIGNED = re.compile(r"\bassigned\b")
PRIORITY = re.compile(r"\b(?:(low|medium|high|critical|urgent) (?:priority|proiority)|"
                      r"(?:priority|proiority) (?:is )?(low|medium|high|critical|urgent))\b")
SEVERITY = re.compile(r"\b(?:(low|medium|high|critical) severity|severity (?:is )?(low|medium|high|critical))\b")
IT_TICKETS = re.compile(r"\b(?:it|i t|information technology)(?: (?:service|support))? tickets?\b"
                        r"|\btickets? (?:in|from|for) (?:it|i t|information technology)\b")
PENDING_TICKET_STATUSES = frozenset({"pending", "open", "assigned", "in progress", "on hold"})
RECEPTION_REGISTRATION = re.compile(
    r"\b(?:registered|registrations?) (?:at|through|via) (?:the )?(?:reception(?: desk)?|front desk)\b"
)
LOUNGE_PRESENCE = re.compile(
    r"\bwaiting (?:in|at|inside) (?:the )?(?:(?:visitor|reception) )?(?:lounge|waiting room|waiting area)\b"
    r"|\b(?:lounge|waiting room|waiting area) occupancy\b"
)
MISSING_WORK_PERMIT = re.compile(
    r"\b(?:without |no |missing |(?:do not|don t|dont|does not|doesn t|did not|didn t|didnt) have )"
    r"(?:(?:a|an|the) )?work permits?\b"
)
CONFIRMED_ENTRY = re.compile(r"\b(?:(?:but )?(?:still )?entered|entries)\b")
NO_RECORDED_EXIT = re.compile(
    r"\b(?:(?:haven t|havent|hasn t|hasnt|have not|has not|not) (?:left|checked out|exited)"
    r"|still (?:inside|on ?site)|no (?:recorded )?exit)\b"
)
PERMIT_EXPIRY = re.compile(
    r"\b(?:after (?:(?:the|their) )?(?:work )?permits? (?:ended|expired)"
    r"|(?:after|past) (?:(?:the|their) )?(?:work )?permit (?:expiry|expiration)"
    r"|with (?:an? )?expired (?:work )?permits?)\b"
)
COUNT_DATE_SUFFIX = r"(?: (?:on )?(?P<day>today|yesterday|\d{4} \d{2} \d{2}))?$"
ENTRY_QR_ISSUANCES = re.compile(
    r"^(?=.*\b(?:entry|visitor)\b)(?:how many|count(?: of)?|number of|total) (?:entry |visitor )?qr(?: codes?)?"
    r"(?: (?:were|was|have been))? (?:generated|issued|created)(?: for (?:visitor )?entry)?"
    + COUNT_DATE_SUFFIX
)
ENTRY_PASS_ISSUANCES = re.compile(
    r"^(?:how many|count(?: of)?|number of|total) (?:visitor )?entry passes?"
    r"(?: (?:were|was|have been))? (?:issued|generated|created)"
    + COUNT_DATE_SUFFIX
)
VISITOR_MOVEMENTS = re.compile(
    r"^(?:how many|count(?: of)?|total) (?:(?:visitors|visits) )?"
    r"(?:entered|came in|checked in|entries)(?: visitors)? "
    r"(?:and|versus|vs) (?:how many )?(?:(?:visitors|visits) )?"
    r"(?:out|went out|exited|left|checked out|exits)(?: visitors)?"
    + COUNT_DATE_SUFFIX
)
UNLOADING_VEHICLES = re.compile(
    r"^(?:how many|count(?: of)?|total) (?:vehicles? (?:that )?)?(?:entered|came in|checked in|went in(?:to)?) "
    r"(?:for unloading|to unload|(?:(?:in(?:to)?|at) )?(?:the )?unloading (?:area|zone|bay))"
    + COUNT_DATE_SUFFIX
)
UNLOADING_VEHICLE_EXITS = re.compile(
    r"^(?:how many|count(?: of)?|total) vehicles?(?: that)?(?: has| have| had| did)? "
    r"(?:exited|exit|left|leave|checked out)(?: the (?:site|gate))? "
    r"after (?:unloading(?: (?:the )?materials?)?|(?:the )?materials? (?:were )?unloaded)"
    + COUNT_DATE_SUFFIX
)
EXPIRED_GATE_PASS_EXITS = re.compile(
    r"^(?:how many|count(?: of)?|total) "
    r"(?:(?:people|visitors|persons) (?:who )?)?"
    r"(?:(?:did not|didn t|didnt|haven t|havent|have not|not) (?:left|leave|checked out|check out|exited|exit)"
    r"(?: the(?: site)?)?|still (?:inside|on ?site)|no (?:recorded )?exit) "
    r"after (?:(?:the|their|a) )?(?:gate )?pass(?:es)? (?:expired|ended)"
    + COUNT_DATE_SUFFIX
)
GUARDS_ON_DUTY = re.compile(
    r"^(?:how many|count(?: of)?|total) (?:security )?(?:guards?|gaurds?) (?:are |were )?(?:currently )?on duty(?: now)?"
    + COUNT_DATE_SUFFIX
)
LEAVE_THRESHOLD = re.compile(
    r"^(?:(?P<count>how many|count(?: of)?|number of) |(?:which|list|show(?: me)?) )?"
    r"employees? (?:who |that )?(?:have |has )?(?:take|taken|took|had|with) (?:more than|over) "
    r"(?P<threshold>[0-9]{1,5}|zero|one|two|three|four|five|six|seven|eight|nine|ten) "
    r"(?:leaves?|leave requests?)$"
)
LEAVE_NUMBERS = {word: index for index, word in enumerate("zero one two three four five six seven eight nine ten".split())}


@dataclass(frozen=True)
class Plan:
    intent: str
    collection: str | None
    filters: tuple[tuple[str, str], ...] = ()
    grouped: bool = False
    count_mode: str | None = None
    leave_threshold: int | None = None
    graph_via: tuple[str, ...] = ()
    graph_subject: str | None = None


def plan_query(query, today):
    text = normalize(query)
    if re.fullmatch(r"(?:which|what) (?:vendors|suppliers) (?:delivered|supplied) (?:parts|materials) "
                    r"for assets with (?:open|unresolved) (?:service )?tickets", text):
        return Plan("graph", "materials", graph_via=("assets",), graph_subject="delivery_vendors")
    if leave := LEAVE_THRESHOLD.fullmatch(text):
        threshold = leave["threshold"]
        return Plan("count" if leave["count"] else "leave_threshold", "employeeLeaves",
                    leave_threshold=int(threshold) if threshold.isdecimal() else LEAVE_NUMBERS[threshold])
    if movement := (ENTRY_QR_ISSUANCES.fullmatch(text) or ENTRY_PASS_ISSUANCES.fullmatch(text)
                    or VISITOR_MOVEMENTS.fullmatch(text) or UNLOADING_VEHICLES.fullmatch(text)
                    or UNLOADING_VEHICLE_EXITS.fullmatch(text)
                    or EXPIRED_GATE_PASS_EXITS.fullmatch(text) or GUARDS_ON_DUTY.fullmatch(text)):
        day = movement["day"]
        if day == "today":
            event_date = today
        elif day == "yesterday":
            event_date = today - timedelta(days=1)
        else:
            event_date = date.fromisoformat(day.replace(" ", "-")) if day else None
        filters = (("date", event_date.isoformat()),) if event_date else ()
        if movement.re in {ENTRY_QR_ISSUANCES, ENTRY_PASS_ISSUANCES}:
            subject = "entry_passes_issued" if movement.re is ENTRY_PASS_ISSUANCES else "entry_qr_issued"
            return Plan("count", "auditLogs", (*filters, ("eventType", "entry qr issued")), count_mode=subject)
        if movement.re is UNLOADING_VEHICLES:
            return Plan("count", "gatePasses", filters, count_mode="unloading_vehicles")
        if movement.re is UNLOADING_VEHICLE_EXITS:
            return Plan("count", "gatePasses", filters, count_mode="unloading_vehicle_exits")
        if movement.re is EXPIRED_GATE_PASS_EXITS:
            return Plan("count", "gatePasses", filters, count_mode="expired_gate_pass_exits")
        if movement.re is GUARDS_ON_DUTY:
            return Plan("count", "shiftHandovers", filters, count_mode="guards_on_duty")
        return Plan("count", "visitors", filters, count_mode="visitor_movements")
    phrase = f" {text} "
    collection = next((key for alias, key in ALIASES if f" {alias} " in phrase), None)
    package_collection = collection is None and bool(re.search(r"\bpackages? pending collection\b", text))
    if package_collection:
        collection = "couriers"
    if (collection or text in {"help", "guide"}) and re.search(r"^(how (?:do|can|should|to)\b|help\b|guide\b)", text):
        return Plan("help", collection)
    missing_permit_entry = (
        MISSING_WORK_PERMIT.search(text) and CONFIRMED_ENTRY.search(text)
        and not re.search(r"\b(?:not entered|never entered|denied entry|blocked entry)\b", text)
    )
    overdue_exit = NO_RECORDED_EXIT.search(text) and PERMIT_EXPIRY.search(text)
    if missing_permit_entry or overdue_exit:
        collection = "incidents"
    relationship = re.search(r"\b(?:linked|related|associated|connected)\s+(?:to|with)\b", text)
    if relationship:
        target = f" {text[:relationship.start()].strip()} "
        related_collection = next((key for alias, key in ALIASES if f" {alias} " in target), None)
        if related_collection and (via := re.search(r"\b(?:via|through)\s+(.+)$", query.strip(), re.IGNORECASE)):
            if re.search(r"\b\w+[-/]\w*\d\w*\b", query[:via.start()]):
                parts = re.split(r"\s*(?:,|→|->)\s*(?:(?:then|and)\s+)?|\s+(?:then|and)\s+",
                                 via[1], flags=re.IGNORECASE)
                names = [name.removeprefix("the ") for name in map(normalize, parts) if name]
                aliases = dict(ALIASES)
                if not 1 <= len(names) < MAX_GRAPH_HOPS or any(name not in aliases for name in names):
                    raise ValueError("Use up to four known intermediate collections after ‘via’.")
                path = tuple(aliases[name] for name in names)
                if len(set((*path, related_collection))) != len(path) + 1:
                    raise ValueError("Use a different collection at each step after the starting record.")
                return Plan("graph", related_collection, graph_via=path)
        if related_collection or re.search(r"\b\w+[-/]\w*\d\w*\b", query):
            return Plan("relationship", related_collection)
    navigation = r"^(?:open|go to|navigate to|create|register|new|where (?:can|do) i (?:find|see|open|view))\b"
    it_tickets = collection == "serviceTickets" and IT_TICKETS.search(text)
    open_it = it_tickets and text.startswith("open ")
    if collection and not open_it and re.match(navigation, text):
        return Plan("navigation", collection)
    complaint = collection == "serviceTickets" and re.search(r"\bcomplaints?\b", text)
    if collection and not complaint and any(text == alias and key == collection for alias, key in ALIASES):
        return Plan("collection_search", collection)
    lounge_presence = collection in {None, "visitors"} and not text.startswith("why ") and LOUNGE_PRESENCE.search(text)
    if lounge_presence:
        collection = "visitors"

    filters = []
    if missing_permit_entry:
        filters.append(("enteredWithoutWorkPermit", "1"))
    if overdue_exit:
        filters.append(("noExitAfterPermitExpiry", "1"))
    if it_tickets:
        filters.append(("category", "it"))
    if complaint:
        filters.append(("ticketType", "complaint"))
    for phrase_text, status in STATUS_PHRASES.items():
        if f" {phrase_text} " in phrase:
            if collection == "couriers" and status == "pending":
                status = "pending collection"
            if collection == "serviceTickets" and status == "pending":
                filters.append(("ticketPending", "1"))
            else:
                filters.append(("status", status))
            break
    if flag := FLAGS.get(collection):
        if re.search(flag[1], text):
            filters.append((flag[0], "1"))
    level = {"serviceTickets": ("priority", PRIORITY), "incidents": ("severity", SEVERITY)}.get(collection)
    level_match = level[1].search(text) if level else None
    if level_match:
        filters.append((level[0], level_match[1] or level_match[2]))
    reception_registration = (RECEPTION_REGISTRATION.search(text) if collection == "visitors" else None)
    if reception_registration:
        if re.search(r"\b(?:not|never) $", text[:reception_registration.start()]):
            raise ValueError("Ask for visitors registered at reception, with an optional date or status.")
        filters.append(("registrationPoint", "reception"))
    assignment = collection == "serviceTickets" and ASSIGNED.search(text) is not None
    if assignment and re.search(r"\b(?:not assigned|never assigned|assigned to)\b", text):
        raise ValueError("Ticket assignment searches support dates within the selected role’s scope.")
    resolution = collection == "serviceTickets" and ("status", "resolved") in filters
    date_field = "assignedDate" if assignment else "resolvedDate" if resolution else "date"
    if re.search(r"\btoday\b", text):
        filters.append((date_field, today.isoformat()))
    elif re.search(r"\byesterday\b", text):
        filters.append((date_field, (today - timedelta(days=1)).isoformat()))
    elif match := re.search(r"\b\d{4}-\d{2}-\d{2}\b", query):
        filters.append((date_field, date.fromisoformat(match[0]).isoformat()))
    elif assignment:
        filters.append(("hasAssignmentDate", "1"))
    if any(field == "resolvedDate" for field, _ in filters):
        filters.remove(("status", "resolved"))

    count_requested = re.match(r"^(?:how many|count|number of|total)\b", text)
    if lounge_presence:
        return Plan("count" if count_requested else "lounge_presence", collection, tuple(filters), count_mode="lounge_presence")
    if count_requested:
        remainder = text
        if it_tickets:
            remainder = IT_TICKETS.sub(" ", remainder)
        recognized = [alias for alias, key in ALIASES if key == collection]
        if package_collection:
            recognized.extend(("package", "packages"))
        recognized += [phrase for phrase in STATUS_PHRASES if f" {phrase} " in f" {text} "]
        for phrase_text in sorted(recognized, key=len, reverse=True):
            remainder = re.sub(rf"\b{re.escape(phrase_text)}\b", " ", remainder)
        if flag := FLAGS.get(collection):
            remainder = re.sub(flag[1], " ", remainder)
        if level_match:
            remainder = level[1].sub(" ", remainder)
        if assignment:
            remainder = ASSIGNED.sub(" ", remainder)
        if collection == "serviceTickets":
            remainder = re.sub(r"\b(?:registered|logged|filed)\b", " ", remainder)
        if reception_registration:
            remainder = RECEPTION_REGISTRATION.sub(" ", remainder)
        if missing_permit_entry:
            remainder = CONFIRMED_ENTRY.sub(" ", MISSING_WORK_PERMIT.sub(" ", remainder))
        if overdue_exit:
            remainder = NO_RECORDED_EXIT.sub(" ", PERMIT_EXPIRY.sub(" ", remainder))
        remainder = re.sub(r"\b\d{4} \d{2} \d{2}\b", " ", remainder)
        supported = {"how", "many", "count", "number", "of", "total", "the", "are", "is", "were", "was",
                     "currently", "today", "yesterday", "came", "arrived", "by", "status", "there", "who",
                     "on", "for", "have", "has", "records", "that", "s"}
        if level_match:
            supported.add("with")
        if set(words(remainder)) - supported:
            if collection is None:
                return Plan("hybrid", None, tuple(filters))
            raise ValueError("Counts support collection, status, date, reception registration, ticket assignment and resolution, "
                             "visitor entries and exits, unloading vehicle entries and exits, confirmed entries without work permits, "
                             "overstay, and status grouping.")
        return Plan("count", collection, tuple(filters), " by status " in phrase)
    if re.match(r"^(?:summ[ae]rr?i[sz]e|summary of)\b", text):
        return Plan("summary", collection, tuple(filters))
    if filters and collection:
        return Plan("filtered_search", collection, tuple(filters))
    return Plan("hybrid", collection)
