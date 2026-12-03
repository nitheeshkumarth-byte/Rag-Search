"""Search field allowlists from the Workplace Project Schema (27 November 2026)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Collection:
    label: str
    aliases: tuple[str, ...]
    fields: tuple[str, ...]
    dates: tuple[str, ...] = ()


COLLECTIONS = {
    "visitors": Collection("Visitors", ("visitor",), ("name", "company", "host", "meeting", "isOverstay", "vehicleNo", "workOrder"), ("visitDate",)),
    "gatePasses": Collection("Gate passes", ("gate pass", "vehicle pass", "vehicle passes"),
                             ("name", "type", "passType", "company", "vehicleNo", "linkedMovementId", "isOverdue"), ("date", "issueDate", "createdAt")),
    "rooms": Collection("Meeting rooms", ("room", "rooms", "meeting room"), ("name", "floor", "capacity")),
    "couriers": Collection("Couriers", ("courier",), ("courierPartner", "awbNumber", "type", "department"), ("time",)),
    "employeeLeaves": Collection("Employee leaves", ("employee leave", "employees on leave"), ("days",), ("start",)),
    "attendance": Collection("Employee attendance", ("attendance",), (), ("date",)),
    "employees": Collection("Employees", ("employee", "staff directory", "employee directory"), ("name", "department", "jobTitle")),
    "assets": Collection("Assets", ("asset", "enterprise assets", "equipment register"), ("name", "category", "department", "location")),
    "inventory": Collection("Inventory", ("inventory item", "inventory items", "stock", "stock items"),
                            ("name", "sku", "category", "location", "quantityOnHand", "reorderLevel", "unit", "materialId")),
    "materials": Collection("Materials", ("material", "material dispatch", "material dispatches"),
                            ("description", "vendor", "type", "qty", "facilityPassId", "vehiclePassId", "challanNo", "ewayBillNo", "grnNumber", "invoiceNo", "po", "vehicleNo"), ("dispatchDate",)),
    "contractorCompanies": Collection("Contractor companies", ("contractor company",), ("name", "vendorCode")),
    "contractors": Collection("Contractors", ("contractor",), ("name", "company", "trade", "workOrder", "inductionExpiry", "medicalExpiry"), ("lastEntryDate",)),
    "contractorTools": Collection("Contractor tools", ("contractor tool",), ("description", "contractor", "rgpNumber", "workOrder"), ("entryDate",)),
    "permits": Collection("Work permits", ("permit", "permits", "work permit"),
                          ("type", "location", "area", "contractor", "stage", "workOrder", "conflictsDetected"), ("date", "validFrom")),
    "workerAttendance": Collection("Worker attendance", ("contractor attendance",), ("workerId",), ("date",)),
    "routes": Collection("Patrol routes", ("patrol route", "routes"), ("name", "zone", "shift", "checkpointsList")),
    "facilityPoints": Collection("Facility points", ("patrol checkpoint", "patrol checkpoints", "checkpoint"),
                                 ("name", "kind", "zone")),
    "zoneTimings": Collection("Zone timings", ("zone timing",), ("name", "minutes")),
    "incidents": Collection("Security incidents", ("incident", "incidents", "security incident"),
                            ("description", "type", "severity", "location"), ("time",)),
    "patrolAlerts": Collection("Patrol alerts", ("patrol alert",), ("type", "routeId", "checkpointName", "severity"), ("timestamp",)),
    "sosAlerts": Collection("SOS alerts", ("sos alert",), ("reason", "location", "severity"), ("timestamp",)),
    "shiftHandovers": Collection("Shift handovers", ("shift handover",), ("shift",), ("timestamp",)),
    "serviceTickets": Collection("Service tickets", ("service ticket", "tickets", "ticket", "complaint", "complaints"),
                                 ("title", "faultDescription", "location", "priority", "assetName", "assetId", "category", "vendor"), ("created",)),
    "customRoles": Collection("Custom roles", ("custom role", "role permissions"), ("name",)),
    "notifications": Collection("Notifications", ("notification",), ("message", "type"), ("time",)),
    "auditLogs": Collection("Audit logs", ("audit log", "audit activity"), ("action", "module", "severity"), ("timestamp",)),
}

WORKPLACE_COLLECTIONS = frozenset(COLLECTIONS)
FILTER_ONLY_FIELDS = {
    "auditLogs": frozenset({"eventType"}),
    "gatePasses": frozenset({"entryPurpose", "entryRecordedAt", "unloadingCompletedAt", "exitRecordedAt", "validUntil"}),
    "materials": frozenset({"assetId"}),
    "employeeLeaves": frozenset({"employeeId", "end"}),
    "incidents": frozenset({"entryOutcome", "workPermitStatus", "entryRecordedAt", "exitRecordedAt",
                            "permitExpiresAt", "personName"}),
    "serviceTickets": frozenset({"assignedAt", "lifecycleHistory", "ticketType"}),
    "shiftHandovers": frozenset({"onDutyGuards", "dutyEndsAt"}),
    "visitors": frozenset({"registrationPoint", "entryRecordedAt", "exitRecordedAt", "loungeStatus", "loungeUpdatedAt"}),
}

IDENTIFIERS = frozenset({"vehicleNo", "awbNumber", "vendorCode", "rgpNumber", "workOrder", "challanNo", "ewayBillNo", "grnNumber", "invoiceNo", "po", "sku"})

STATUS_FIELDS = {key: "status" for key in WORKPLACE_COLLECTIONS if key not in {
    "contractorCompanies", "facilityPoints", "zoneTimings", "shiftHandovers", "customRoles", "notifications",
}}
STATUS_FIELDS["shiftHandovers"] = "supervisorStatus"

# Each edge is usable in both directions.
RELATIONSHIPS = (
    ("serviceTickets", "assetId", "assets", "id"),
    ("materials", "assetId", "assets", "id"),
    ("materials", "vendor", "contractorCompanies", "name"),
    ("inventory", "materialId", "materials", "id"),
    ("workerAttendance", "workerId", "contractors", "id"),
    ("materials", "facilityPassId", "gatePasses", "id"),
    ("materials", "vehiclePassId", "gatePasses", "id"),
    ("gatePasses", "linkedMovementId", "materials", "id"),
    ("patrolAlerts", "routeId", "routes", "id"),
    ("routes", "checkpointsList", "facilityPoints", "id"),
    ("facilityPoints", "zone", "zoneTimings", "name"),
    ("permits", "conflictsDetected", "permits", "id"),
    ("contractors", "company", "contractorCompanies", "name"),
    ("permits", "contractor", "contractorCompanies", "name"),
    ("contractorTools", "contractor", "contractorCompanies", "name"),
)

MODULE_ROUTES = {
    "visitors": "/visitors", "gatePasses": "/gate-pass", "materials": "/materials",
    "rooms": "/reception", "couriers": "/reception", "contractorCompanies": "/contractors",
    "contractors": "/contractors", "contractorTools": "/contractors", "permits": "/contractors",
    "workerAttendance": "/contractors", "routes": "/patrolling", "facilityPoints": "/patrolling",
    "zoneTimings": "/patrolling", "incidents": "/patrolling", "patrolAlerts": "/patrolling",
    "sosAlerts": "/patrolling", "shiftHandovers": "/patrolling", "serviceTickets": "/assets",
    "assets": "/assets", "inventory": "/inventory", "employees": "/employees",
    "customRoles": "/rbac", "auditLogs": "/audit-logs",
}

# These guides accompany the synthetic demo records.
DEMO_GUIDES = {
    "permits": ("Guide: Approve a work permit", "Open the permit register and review the work details, dates, and any recorded conflicts. Use the approval action if your role has permission."),
    "gatePasses": ("Guide: Create a gate pass", "Open Gate passes, choose the pass type, complete the required details, and submit the pass for review."),
    "visitors": ("Guide: Register a visitor", "Open Visitors, enter the visitor and host details, choose the visit date, and save the registration."),
}
