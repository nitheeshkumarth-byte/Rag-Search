"""Synthetic records for exploring global search without a Workplace deployment."""

from datetime import date, timedelta

from .schema_registry import COLLECTIONS
from .ifms_samples import register_samples


def demo_records(today=None):
    today = today or date.today()
    yesterday = (today - timedelta(days=1)).isoformat()
    two_days_ago = (today - timedelta(days=2)).isoformat()
    last_week = (today - timedelta(days=7)).isoformat()
    collections = {
        "visitors": [
            {"id": "VIS-101", "name": "Alex Morgan", "company": "Tata Steel", "host": "Priya Shah",
             "status": "checked-in", "visitDate": today.isoformat(), "meeting": "Vendor discussion", "isOverstay": True,
             "registrationPoint": "reception", "entryRecordedAt": f"{today}T00:00:00"},
            {"id": "VIS-102", "name": "Jordan Patel", "company": "Northstar Logistics", "status": "checked-in",
             "isOverstay": False, "registrationPoint": "online", "entryRecordedAt": f"{today}T00:00:00"},
            {"id": "VIS-103", "name": "Sam Bell", "company": "Highfield Systems", "status": "checked-out",
             "visitDate": yesterday, "registrationPoint": "reception",
             "entryRecordedAt": f"{yesterday}T16:00:00", "exitRecordedAt": f"{today}T00:00:00"},
            {"id": "VIS-104", "name": "Restricted Visitor", "status": "checked-in", "restricted": True,
             "registrationPoint": "reception", "entryRecordedAt": f"{today}T00:00:00"},
            {"id": "VIS-201", "name": "Other Workplace Visitor", "status": "checked-in",
             "workplaceId": "other-demo", "registrationPoint": "reception",
             "entryRecordedAt": f"{yesterday}T15:00:00", "exitRecordedAt": f"{today}T00:00:00"},
        ],
        "gatePasses": [
            {"id": "GP-1024", "type": "Vehicle pass", "status": "pending", "vehicleNo": "KA 04 AB 1234",
             "linkedMovementId": "MAT-210", "isOverdue": True, "entryPurpose": "unloading"},
            {"id": "GP-1025", "type": "Facility pass", "status": "pending", "linkedMovementId": "MAT-211"},
            {"id": "GP-1026", "type": "Vendor pass", "status": "approved", "vehicleNo": "KA 05 VL 3010",
             "entryPurpose": "loading", "entryRecordedAt": f"{yesterday}T08:00:00"},
            {"id": "GP-1027", "name": "North Gate unloading delivery", "type": "Vehicle pass",
             "status": "approved", "vehicleNo": "KA 02 UN 2741", "postId": "north-gate",
             "materialTransit": True, "entryPurpose": "unloading", "entryRecordedAt": f"{today}T00:00:00"},
            {"id": "GP-1028", "name": "South Gate unloading delivery", "type": "Vehicle pass",
             "status": "approved", "vehicleNo": "KA 02 UN 2742", "postId": "south-gate",
             "materialTransit": True, "entryPurpose": "unloading", "entryRecordedAt": f"{yesterday}T08:00:00"},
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
    collections["visitors"].extend([
        {"id": "VIS-202", "name": "Annex scheduled visitor", "status": "expected", "siteId": "annex"},
        {"id": "VIS-203", "name": "Unassigned site visitor", "status": "expected", "siteId": "remote"},
    ])
    collections["permits"].append(
        {"id": "WP-106", "type": "Confined space", "location": "Pump station", "status": "pending",
         "approvalDepartment": "Facilities", "technicianId": "DEMO-TECHNICIAN"}
    )
    collections["incidents"].append(
        {"id": "INC-109", "description": "A chemical drum was missing its secondary containment tray.",
         "type": "Safety event", "severity": "medium", "location": "Chemical store", "status": "open", "time": last_week}
    )
    collections["incidents"].extend([
        {"id": "INC-110", "description": "A contractor entered the pump station without a work permit.",
         "type": "Safety event", "severity": "high", "location": "Pump station", "time": last_week,
         "entryOutcome": "entered", "workPermitStatus": "missing", "status": "open"},
        {"id": "INC-111", "description": "A work crew entered the boiler room without a work permit.",
         "type": "Safety event", "severity": "high", "location": "Boiler room", "time": two_days_ago,
         "entryOutcome": "entered", "workPermitStatus": "missing", "status": "open"},
        {"id": "INC-112", "description": "A contractor without a work permit was stopped before entering the workshop.",
         "type": "Safety event", "severity": "medium", "location": "Workshop", "time": last_week,
         "entryOutcome": "blocked", "workPermitStatus": "missing", "status": "resolved"},
        {"id": "INC-113", "description": "An entry was recorded while the work permit status was awaiting verification.",
         "type": "Safety event", "severity": "medium", "location": "Utility room", "time": last_week,
         "entryOutcome": "entered", "workPermitStatus": "unknown", "status": "open"},
        {"id": "INC-114", "description": "A restricted report confirmed entry into a service area without a work permit.",
         "type": "Safety event", "severity": "high", "location": "Service area", "time": last_week,
         "entryOutcome": "entered", "workPermitStatus": "missing", "status": "open", "restricted": True},
        {"id": "INC-115", "description": "Permit and exit reconciliation for a North Gate entrant.",
         "type": "Safety event", "severity": "medium", "location": "North Gate", "time": two_days_ago,
         "personName": "Mira Shah", "postId": "north-gate", "status": "open",
         "entryRecordedAt": f"{two_days_ago}T08:00:00", "permitExpiresAt": f"{two_days_ago}T17:00:00",
         "exitRecordedAt": None},
        {"id": "INC-116", "description": "Permit and exit reconciliation for a South Gate entrant.",
         "type": "Safety event", "severity": "medium", "location": "South Gate", "time": two_days_ago,
         "personName": "Rohan Mehta", "postId": "south-gate", "status": "open",
         "entryRecordedAt": f"{two_days_ago}T08:30:00", "permitExpiresAt": f"{two_days_ago}T17:00:00",
         "exitRecordedAt": None},
        {"id": "INC-117", "description": "A North Gate entrant has a recorded exit after permit expiry.",
         "type": "Safety event", "severity": "low", "location": "North Gate", "time": two_days_ago,
         "personName": "Nila Das", "postId": "north-gate", "status": "resolved",
         "entryRecordedAt": f"{two_days_ago}T09:00:00", "permitExpiresAt": f"{two_days_ago}T17:00:00",
         "exitRecordedAt": f"{two_days_ago}T17:20:00"},
    ])
    collections["patrolAlerts"].append(
        {"id": "PA-101", "type": "South fence inspection", "severity": "low", "status": "open", "postId": "south-gate"}
    )
    collections["serviceTickets"].append(
        {"id": "ST-1046", "title": "Workshop eyewash inspection", "faultDescription": "Replace the expired inspection tag.",
         "status": "open", "created": last_week, "technicianId": "DEMO-TECHNICIAN"}
    )
    access_samples = {
        "VIS-101": {"postId": "north-gate"}, "VIS-102": {"postId": "south-gate"},
        "GP-1024": {"postId": "north-gate", "materialTransit": True, "approvalDepartment": "Facilities"},
        "GP-1025": {"postId": "south-gate", "materialTransit": True, "approvalDepartment": "Logistics"},
        "GP-1026": {"postId": "north-gate"},
        "MAT-210": {"technicianId": "DEMO-TECHNICIAN", "approvalDepartment": "Facilities"},
        "WP-104": {"technicianId": "DEMO-TECHNICIAN", "approverId": "DEMO-APPROVER"},
        "WP-105": {"technicianId": "OTHER-TECHNICIAN", "approvalDepartment": "Utilities"},
        "RT-102": {"postId": "north-gate"}, "FP-58": {"postId": "north-gate"},
        "PA-100": {"postId": "north-gate"}, "INC-105": {"postId": "north-gate"},
        "INC-107": {"postId": "south-gate"}, "SH-101": {"postId": "north-gate"},
        "ST-1042": {"technicianId": "OTHER-TECHNICIAN", "assignedAt": today.isoformat()},
        "ST-1038": {"technicianId": "DEMO-TECHNICIAN", "assignedAt": yesterday},
        "ST-1043": {"technicianId": "DEMO-TECHNICIAN", "assignedAt": today.isoformat()},
        "ST-1045": {"technicianId": "DEMO-TECHNICIAN",
                    "lifecycleHistory": [{"stage": "resolved", "time": f"{yesterday}T15:30:00",
                                          "by": "Demo Technician", "notes": "Replaced the sign battery."}]},
        "ST-1046": {"assignedAt": last_week},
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
        "serviceTickets": {"assetName": "Loading bay roller door", "assetId": "AST-DEMO-001", "category": "Mechanical", "location": "North loading bay",
                           "priority": "high", "vendor": "Northstar Facilities"},
        "auditLogs": {"severity": "info", "status": 200},
    }
    for key, values in examples.items():
        collections[key][0].update(values)
    collections.update(register_samples())
    for key, rows in collections.items():
        for row in rows:
            row.setdefault("workplaceId", "demo")
            row.setdefault("siteId", "main")
            row.update(access_samples.get(row["id"], {}))
            if dates := COLLECTIONS[key].dates:
                row.setdefault(dates[0], today.isoformat())
    return collections
