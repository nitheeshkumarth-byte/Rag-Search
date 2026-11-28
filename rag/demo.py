"""Synthetic records for exploring global search without a Workplace deployment."""

from contextlib import closing
from datetime import date, timedelta
import json
import sqlite3

from .schema_registry import COLLECTIONS, WORKPLACE_COLLECTIONS
from .search import Scope


DEMO_SCOPE = Scope(WORKPLACE_COLLECTIONS - {"auditLogs", "customRoles"}, lambda _collection, row: row.get("restricted") is not True)
DEMO_ROLES = {
    "operator": ("Demo operator", DEMO_SCOPE),
    "reception": ("Reception", Scope(frozenset({"visitors", "rooms", "couriers"}), DEMO_SCOPE.permits_record)),
    "maintenance": ("Maintenance", Scope(frozenset({"serviceTickets", "materials", "permits"}), DEMO_SCOPE.permits_record)),
    "security": ("Security", Scope(frozenset({"visitors", "gatePasses", "routes", "facilityPoints", "zoneTimings",
                                              "incidents", "patrolAlerts", "sosAlerts", "shiftHandovers"}), DEMO_SCOPE.permits_record)),
    "site-admin": ("Site admin", Scope(WORKPLACE_COLLECTIONS, lambda _collection, _row: True)),
}


def seed_global_demo(path, today=None):
    today = today or date.today()
    yesterday = (today - timedelta(days=1)).isoformat()
    two_days_ago = (today - timedelta(days=2)).isoformat()
    last_week = (today - timedelta(days=7)).isoformat()
    collections = {
        "visitors": [
            {"id": "VIS-101", "name": "Alex Morgan", "company": "Tata Steel", "host": "Priya Shah",
             "status": "checked-in", "visitDate": today.isoformat(), "meeting": "Vendor discussion", "isOverstay": True},
            {"id": "VIS-102", "name": "Jordan Patel", "company": "Northstar Logistics", "status": "checked-in", "isOverstay": False},
            {"id": "VIS-103", "name": "Sam Bell", "company": "Highfield Systems", "status": "checked-out", "visitDate": yesterday},
            {"id": "VIS-104", "name": "Restricted Visitor", "status": "checked-in", "restricted": True},
            {"id": "VIS-201", "name": "Other Workplace Visitor", "status": "checked-in", "workplaceId": "other-demo"},
        ],
        "gatePasses": [
            {"id": "GP-1024", "type": "Vehicle pass", "status": "pending", "vehicleNo": "KA 04 AB 1234",
             "linkedMovementId": "MAT-210", "isOverdue": True},
            {"id": "GP-1025", "type": "Facility pass", "status": "pending", "linkedMovementId": "MAT-211"},
            {"id": "GP-1026", "type": "Vendor pass", "status": "approved"},
        ],
        "materials": [
            {"id": "MAT-210", "description": "Stainless steel fittings", "qty": 24, "vehiclePassId": "GP-1024", "status": "pending"},
            {"id": "MAT-211", "description": "Equipment casing", "qty": 4, "facilityPassId": "GP-1025", "restricted": True},
        ],
        "rooms": [{"id": "ROOM-1", "name": "Cedar meeting room", "floor": "Level 2", "capacity": 8, "status": "available"}],
        "couriers": [{"id": "CR-101", "courierPartner": "Northstar Logistics", "awbNumber": "NS-819", "status": "pending-collection"}],
        "employeeLeaves": [{"id": "LV-101", "days": 2, "status": "approved"}],
        "attendance": [{"id": "ATT-101", "status": "present"}],
        "contractorCompanies": [{"id": "CO-11", "name": "Tata Steel"}],
        "contractors": [{"id": "CTR-108", "name": "Jamie Singh", "company": "Tata Steel", "inductionExpiry": yesterday}],
        "contractorTools": [{"id": "TOOL-15", "description": "Hydraulic torque wrench", "contractor": "Tata Steel"}],
        "permits": [{"id": "WP-104", "type": "Hot work", "location": "Boiler room", "status": "pending", "contractor": "Tata Steel",
                     "conflictsDetected": [{"conflictPermitId": "WP-105"}]},
                    {"id": "WP-105", "type": "Electrical work", "location": "Boiler room", "status": "active"}],
        "workerAttendance": [{"id": "WA-113", "workerId": "CTR-108", "status": "present"}],
        "routes": [{"id": "RT-102", "name": "North perimeter route", "zone": "North perimeter",
                    "checkpointsList": [{"id": "CP-101", "tagCode": "FP-58"}]}],
        "facilityPoints": [{"id": "FP-58", "name": "North loading checkpoint", "zone": "North warehouse"}],
        "zoneTimings": [{"id": "ZT-101", "name": "North warehouse", "minutes": 15}],
        "incidents": [
            {"id": "INC-105", "description": "Unauthorized badge attempt", "type": "Access control", "severity": "low",
             "location": "North entrance", "time": today.isoformat(), "status": "open"},
            {"id": "INC-106", "description": "Visitor badge was left at the reception desk and recovered by the guard.",
             "type": "Access control", "severity": "low", "location": "Reception", "time": yesterday, "status": "resolved"},
            {"id": "INC-107", "description": "Truck entered the loading area before the pedestrian crossing was clear.",
             "type": "Near miss", "severity": "high", "location": "Loading bay", "time": two_days_ago, "status": "open"},
            {"id": "INC-108", "description": "A perimeter camera lost its video feed during routine patrol.",
             "type": "Equipment issue", "severity": "medium", "location": "West fence", "time": last_week, "status": "resolved"},
        ],
        "patrolAlerts": [{"id": "PA-100", "type": "Missed checkpoint", "routeId": "RT-102", "checkpointId": "CP-101"}],
        "sosAlerts": [{"id": "SOS-109", "reason": "Drill", "location": "Assembly area", "status": "resolved"}],
        "shiftHandovers": [{"id": "SH-101", "shift": "Night", "timestamp": yesterday}],
        "serviceTickets": [
            {"id": "ST-1042", "title": "Loading bay door latch", "faultDescription": "The loading bay door latch is broken. The roller door stays open after unloading.", "status": "open"},
            {"id": "ST-1038", "title": "Compressor refrigerant leak", "faultDescription": "Refrigerant is leaking from the air conditioning compressor in the main electrical room.", "status": "open"},
            {"id": "ST-1043", "title": "Water on warehouse floor", "faultDescription": "A pipe above aisle three is dripping onto the walking surface.",
             "created": yesterday, "status": "open", "location": "Warehouse aisle 3", "priority": "high", "category": "Plumbing"},
            {"id": "ST-1044", "title": "Forklift charging fault", "faultDescription": "The battery charger displays an overload warning and stops after ten minutes.",
             "created": two_days_ago, "status": "open", "location": "Charging station", "priority": "medium", "category": "Electrical"},
            {"id": "ST-1045", "title": "Emergency exit sign repaired", "faultDescription": "The exit sign above the stairwell flickered until the battery was replaced.",
             "created": last_week, "status": "resolved", "location": "East stairwell", "priority": "low", "category": "Electrical"},
        ],
        "notifications": [{"id": "NT-102", "message": "Loading bay maintenance", "type": "Maintenance"}],
        "customRoles": [{"id": "ROLE-901", "name": "Demo supervisor"}],
        "auditLogs": [{"id": "AUD-814", "action": "Update", "module": "gatePasses"}],
    }
    examples = {
        "visitors": {"vehicleNo": "KA 03 EF 1200", "workOrder": "WO-901"},
        "gatePasses": {"company": "Northstar Logistics", "createdAt": today.isoformat(),
                       "issueDate": today.isoformat(), "name": "North gate delivery", "passType": "Material transit"},
        "couriers": {"department": "Facilities", "type": "inbound"},
        "materials": {"challanNo": "DC-310", "ewayBillNo": "EWB-881", "grnNumber": "GRN-124", "invoiceNo": "INV-601",
                      "po": "PO-207", "type": "outward", "vehicleNo": "KA 04 AB 1235", "vendor": "Tata Steel"},
        "contractorCompanies": {"vendorCode": "VND-041"},
        "contractors": {"medicalExpiry": (today + timedelta(days=60)).isoformat(), "status": "active", "trade": "Electrician", "workOrder": "WO-314"},
        "contractorTools": {"rgpNumber": "RGP-110", "status": "inside", "workOrder": "WO-314"},
        "permits": {"area": "Utilities", "stage": "area review", "validFrom": today.isoformat(), "workOrder": "WO-314"},
        "routes": {"shift": "Night", "status": "active"},
        "facilityPoints": {"kind": "checkpoint"},
        "patrolAlerts": {"checkpointName": "North loading checkpoint", "severity": "medium", "status": "open"},
        "sosAlerts": {"severity": "low"},
        "shiftHandovers": {"supervisorStatus": "reviewed"},
        "serviceTickets": {"assetName": "Loading bay roller door", "category": "Mechanical", "location": "North loading bay",
                           "priority": "high", "vendor": "Northstar Facilities"},
        "auditLogs": {"severity": "info", "status": 200},
    }
    for key, values in examples.items():
        collections[key][0].update(values)
    for key, rows in collections.items():
        for row in rows:
            row.setdefault("workplaceId", "demo")
            if dates := COLLECTIONS[key].dates:
                row.setdefault(dates[0], today.isoformat())
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, occurred_at TEXT, collection TEXT, changes TEXT)")
        db.execute("INSERT OR REPLACE INTO state VALUES (1, ?)", (json.dumps({"collections": collections}),))
        db.execute("INSERT INTO events (occurred_at, collection, changes) VALUES (?, ?, ?)", (today.isoformat(), "visitors", "[]"))
