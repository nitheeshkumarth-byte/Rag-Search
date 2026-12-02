"""Linked synthetic records for a single workplace operations scenario."""

from copy import deepcopy
from datetime import date, timedelta
from itertools import count


WORK_DATE = "2026-11-26"
EMPLOYEE = "EMP-SITE-901"
COMPANY = "Blue Cedar Services"
WORK_ORDER = "WO-SITE-901"
ASSET = "AST-SITE-901"
ZONE = "Cedar service yard"
INCIDENT_TARGET = 112
PERSPECTIVE_DATE = "2026-11-24"
SAMPLE_VISITOR_NAME = "Mila Kapoor"
SAMPLE_ROLES = {
    "super-admin": ("Super Admin", "Administration", ("Anika Patel", "Rohan Mehta", "Maya Sen")),
    "site-admin": ("Site Admin", "Site Operations", ("Dev Sharma", "Leena Das", "Omar Khan")),
    "security-supervisor": ("Security Supervisor", "Security", ("Ravi Menon", "Sara Ali", "Kiran Bose")),
    "security-guard": ("Security Guard", "Security", ("Morgan Reed", "Asha Roy", "Manoj Pillai")),
    "receptionist": ("Receptionist", "Reception", ("Swetha", "Kavya Rao", "Neil Thomas")),
    "employee": ("Employee / Host", "Operations", ("Nisha Varma", "Arjun Gill", "Meera Iyer")),
    "department-approver": ("Department Approver", "Facilities", ("Isha Nair", "Vikram Shah", "Farah Mir")),
    "store-officer": ("Store Officer", "Stores", ("Nikhil Joseph", "Anjali Paul", "Sanjay Pal")),
    "ehs-officer": ("EHS Officer", "EHS", ("Priya Nandan", "Aman Gupta", "Tara Dutta")),
    "contractor-supervisor": ("Contractor Supervisor", "Contractor Services", ("Dinesh Rao", "Rina Malik", "Vijay Arun")),
    "technician": ("Technician", "Facilities", ("Aditya Rao", "Pooja Kulkarni", "Samir Das")),
    "management": ("Management", "Management", ("Neha Sinha", "Karan Joshi", "Lina George")),
}
SAMPLE_ROLE_USERS = {role: names for role, (_, _, names) in SAMPLE_ROLES.items()}
SAMPLE_ROLE_USERS.update({
    "visitor": (SAMPLE_VISITOR_NAME,),
    "employee": SAMPLE_ROLE_USERS["employee"][:1],
    "contractor-supervisor": SAMPLE_ROLE_USERS["contractor-supervisor"][:1],
})

SAMPLE_ROLE_MODULES = {
    "super-admin": ["dashboard", "visitors", "gate-pass", "materials", "contractors", "reception", "patrolling", "assets", "audit-logs", "settings"],
    "site-admin": ["dashboard", "visitors", "gate-pass", "materials", "contractors", "reception", "patrolling", "assets", "audit-logs", "settings"],
    "security-supervisor": ["dashboard", "visitors", "gate-pass", "materials", "contractors", "patrolling", "audit-logs"],
    "security-guard": ["dashboard", "visitors", "gate-pass", "materials", "patrolling"],
    "receptionist": ["dashboard", "visitors", "reception", "assets"],
    "employee": ["dashboard", "visitors", "gate-pass", "reception", "assets", "settings"],
    "department-approver": ["dashboard", "visitors", "gate-pass", "materials", "contractors", "assets"],
    "store-officer": ["dashboard", "gate-pass", "materials", "assets"],
    "ehs-officer": ["dashboard", "contractors", "gate-pass", "patrolling", "audit-logs"],
    "contractor-supervisor": ["dashboard", "contractors", "gate-pass"],
    "technician": ["dashboard", "assets", "reception"],
    "management": ["dashboard", "visitors", "gate-pass", "materials", "contractors", "reception", "patrolling", "assets", "audit-logs"],
}


def sample_users():
    return [
        dict(id=EMPLOYEE if name == "Morgan Reed" else f"EMP-DEMO-{role_id.upper()}-{index:02}",
             name=name, roleId=role_id, role=label, dept=department,
             email=f"{name.lower().replace(' ', '.')}@example.invalid", status="active")
        for role_id, (label, department, names) in SAMPLE_ROLES.items()
        for index, name in enumerate(names, start=1)
    ]


INCIDENT_EXAMPLES = (
    ("Near miss", "medium", "loading bay", "A pedestrian entered the marked forklift lane during unloading.",
     "Paused unloading and redirected foot traffic to the pedestrian route."),
    ("Access control", "low", "visitor gate", "A visitor presented an expired temporary pass.",
     "Held entry and asked reception to verify the booking."),
    ("Equipment issue", "medium", "perimeter road", "A patrol light failed during the shift check.",
     "Marked the affected stretch and logged a maintenance ticket."),
    ("Safety event", "high", "service yard", "A damaged drum leaked onto the marked storage floor.",
     "Isolated the area and notified the spill response team."),
    ("Near miss", "low", "warehouse corridor", "A loose cable crossed the pedestrian walkway.",
     "Moved the cable and checked the walkway for other obstructions."),
    ("Access control", "medium", "vehicle gate", "A delivery vehicle arrived outside its scheduled entry window.",
     "Redirected the driver to the holding area for booking confirmation."),
    ("Equipment issue", "low", "inspection bay", "A bay radio lost power during the routine equipment check.",
     "Issued a replacement radio and logged the fault."),
    ("Safety event", "high", "maintenance stairwell", "Stored boxes blocked access to an emergency exit.",
     "Cleared the stairwell and confirmed the exit route was usable."),
)


def additional_incidents(records, template):
    needed = INCIDENT_TARGET - sum(row.get("workplaceId") == "demo" for row in records)
    if needed <= 0:
        return []

    existing = {row.get("id") for row in records}
    start = date.fromisoformat(WORK_DATE)
    additions = []
    for index in count():
        incident_id = f"INC-DEMO-{index + 1:03}"
        if incident_id in existing:
            continue
        kind, severity, location, description, action = INCIDENT_EXAMPLES[index % len(INCIDENT_EXAMPLES)]
        day = start - timedelta(days=1 + index // 4)
        hour = 8 + 2 * (index % 4)
        side = "North" if (index + index // len(INCIDENT_EXAMPLES)) % 2 == 0 else "South"
        status = "open" if index % 3 == 0 else "resolved"
        additions.append({
            **template, "id": incident_id, "type": kind, "severity": severity, "status": status,
            "location": f"{side} {location}", "postId": f"{side.lower()}-gate",
            "time": f"{day}T{hour:02}:15:00+05:30", "description": description,
            "actionTaken": action if status == "resolved" else "Logged for follow-up by the shift supervisor.",
            "workplaceId": "demo", "siteId": "main",
        })
        if len(additions) == needed:
            return additions


def lounge_visitors(now):
    day, stamp = now.date().isoformat(), now.isoformat(timespec="seconds")
    return [
        dict(id=f"VIS-LOUNGE-{index:03}", name=name, company=company, host="Morgan Reed", meeting=meeting,
             visitDate=day, source="reception", registrationPoint="reception", entryRecordedAt=stamp,
             exitRecordedAt=stamp if state == "left" else None,
             status="checked-out" if state == "left" else "checked-in", loungeStatus=state,
             loungeUpdatedAt=stamp, workplaceId="demo", siteId="main")
        for index, (name, company, meeting, state) in enumerate((
            ("Ira Nair", "Blue Cedar Services", "Vendor briefing", "waiting"),
            ("Samir Sen", "Harborline Electrical", "Facilities walkthrough", "waiting"),
            ("Nila Joseph", "Maple Field Supplies", "Delivery review", "escorted"),
            ("Ravi Bose", "Linden Office Services", "Service review", "left"),
        ), start=1)
    ]


def perspective_records():
    day = PERSPECTIVE_DATE
    nisha, arjun, meera = (f"EMP-DEMO-EMPLOYEE-{index:02}" for index in range(1, 4))
    work_order = "WO-VIEW-901"
    return {
        "visitors": [
            dict(id="VIS-VIEW-901", name=SAMPLE_VISITOR_NAME, visitorIdentityId="DEMO-VISITOR", host="Nisha Varma",
                 employeeId=nisha, company="Cypress Controls", meeting="Vendor onboarding", status="expected",
                 visitDate=day, registrationPoint="reception", postId="north-gate"),
            dict(id="VIS-VIEW-902", name=SAMPLE_VISITOR_NAME, visitorIdentityId="DEMO-VISITOR", host="Nisha Varma",
                 employeeId=nisha, company="Cypress Controls", meeting="Supplier orientation", status="checked-out",
                 visitDate="2026-11-20", registrationPoint="reception", postId="north-gate",
                 entryRecordedAt="2026-11-20T10:00:00+05:30", exitRecordedAt="2026-11-20T11:00:00+05:30"),
            dict(id="VIS-VIEW-903", name="Veda Thomas", visitorIdentityId="DEMO-VISITOR-OTHER", host="Arjun Gill",
                 employeeId=arjun, company="Willow Surveying", meeting="Loading bay inspection", status="checked-in",
                 visitDate=day, registrationPoint="reception", postId="south-gate",
                 entryRecordedAt=f"{day}T09:30:00+05:30"),
            dict(id="VIS-VIEW-904", name="Esha Bose", host="Meera Iyer", employeeId=meera,
                 company="Riverside Instruments", meeting="Annex instrument inspection", status="expected",
                 visitDate=day, siteId="annex"),
            dict(id="VIS-VIEW-905", name="Tara Lal", host="Meera Iyer", employeeId=meera,
                 company="Pinecrest Advisory", meeting="Restricted compliance visit", status="expected",
                 visitDate=day, restricted=True, postId="north-gate"),
        ],
        "attendance": [
            dict(id=f"ATT-VIEW-{index:03}", employeeId=employee, date=day, status=status)
            for index, (employee, status) in enumerate(((nisha, "present"), (arjun, "present"), (meera, "on-leave")), 1)
        ],
        "employeeLeaves": [
            dict(id="LV-VIEW-901", employeeId=nisha, start=day, end=day, days=1, status="approved",
                 approvalDepartment="Facilities", approverId="DEMO-APPROVER"),
            dict(id="LV-VIEW-902", employeeId=arjun, start=day, end=day, days=1, status="pending",
                 approvalDepartment="Finance"),
            dict(id="LV-VIEW-903", employeeId=meera, start=day, end=day, days=1, status="approved",
                 approvalDepartment="Site Operations"),
        ],
        "contractors": [
            dict(id="CTR-VIEW-901", name="Pranav Shah", company="Sunward Engineering", trade="Electrical testing",
                 workOrder=work_order, lastEntryDate=day, status="active"),
        ],
        "permits": [
            dict(id="WP-VIEW-901", type="Electrical isolation", location="Distribution panel D2", area="Main plant",
                 contractor="Sunward Engineering", workOrder=work_order, date=day, status="approved"),
        ],
        "materials": [
            dict(id="MAT-VIEW-901", description="Replacement switchgear fuses for panel D2", vendor="Cypress Controls",
                 type="inward", qty=6, vehiclePassId="GP-VIEW-901", dispatchDate=day, status="received"),
        ],
        "gatePasses": [
            dict(id="GP-VIEW-901", name="Switchgear fuse delivery", company="Cypress Controls", passType="Vehicle pass",
                 date=day, status="approved", materialTransit=True, postId="north-gate"),
            dict(id="GP-VIEW-902", name="South gate calibration visit", company="Willow Surveying", passType="Visitor pass",
                 date=day, status="approved", materialTransit=False, postId="south-gate"),
        ],
        "incidents": [
            dict(id="INC-VIEW-901", type="Safety event", description="A barrier was missing at distribution panel D2 before isolation work.",
                 location="Main plant", severity="high", time=f"{day}T09:00:00+05:30", status="resolved", postId="north-gate"),
        ],
        "serviceTickets": [
            dict(id="ST-VIEW-901", title="Distribution panel D2 thermal alarm", faultDescription="A heat sensor tripped after a load increase.",
                 category="Electrical", priority="high", location="Main plant", created=day, status="assigned",
                 technicianId="DEMO-TECHNICIAN"),
            dict(id="ST-VIEW-902", title="South gate intercom failure", faultDescription="The outdoor speaker has intermittent audio.",
                 category="Electrical", priority="medium", location="South gate", created=day, status="assigned",
                 technicianId="DEMO-TECHNICIAN-OTHER"),
        ],
    }


def security_records(models):
    day = "2026-12-01"
    def at(time):
        return f"{day}T{time}:00+05:30"

    north = {"siteId": "main", "postId": "north-gate", "synthetic": True}
    south = {**north, "postId": "south-gate"}
    checkpoint = models["routes"]["sample"]["checkpointsList"][0]
    return {
        "visitors": [
            dict(**north, id="VIS-SEC-901", name="Avery D'Souza", company="Juniper Controls", host="Nisha Varma",
                 meeting="Badge reader commissioning", status="checked-in", visitDate=day,
                 registrationPoint="reception", entryRecordedAt=at("07:40")),
            dict(**south, id="VIS-SEC-902", name="Rowan Jacob", company="Meadowline Freight", host="Arjun Gill",
                 meeting="Dispatch paperwork review", status="checked-out", visitDate=day,
                 registrationPoint="reception", entryRecordedAt=at("08:10"), exitRecordedAt=at("09:05")),
        ],
        "gatePasses": [
            dict(**north, id="GP-SEC-901", name="Juniper Controls tool delivery", type="Vehicle pass", status="approved",
                 company="Juniper Controls", date=day, vehicleNo="DEMO NORTH 901", materialTransit=True,
                 entryPurpose="unloading", entryRecordedAt=at("07:45"), exitRecordedAt=at("08:25"), validUntil=at("12:00")),
            dict(**south, id="GP-SEC-902", name="Meadowline Freight dispatch pickup", type="Vehicle pass", status="completed",
                 company="Meadowline Freight", date=day, vehicleNo="DEMO SOUTH 902", materialTransit=True,
                 entryPurpose="loading", entryRecordedAt=at("08:10"), exitRecordedAt=at("09:05"), validUntil=at("12:00")),
        ],
        "routes": [
            dict(**north, id="RT-SEC-901", name="North canopy inspection patrol", zone="North canopy", shift="Day",
                 guard="Morgan Reed", status="completed", checkpointsList=[
                     {**checkpoint, "id": "CP-SEC-901", "tagCode": "FP-SEC-901", "name": "North canopy reader",
                      "zone": "North canopy", "scheduledStart": at("08:00"), "scheduledEnd": at("08:15"),
                      "scannedAt": at("08:11"), "checkedOutAt": at("08:13")}]),
            dict(**south, id="RT-SEC-902", name="South dispatch apron patrol", zone="South dispatch apron", shift="Day",
                 guard="Asha Roy", status="completed", checkpointsList=[
                     {**checkpoint, "id": "CP-SEC-902", "tagCode": "FP-SEC-902", "name": "South apron radio point",
                      "zone": "South dispatch apron", "scheduledStart": at("09:00"), "scheduledEnd": at("09:20"),
                      "scannedAt": at("09:07"), "checkedOutAt": at("09:12")}]),
        ],
        "facilityPoints": [
            dict(**north, id="FP-SEC-901", name="North canopy reader", kind="access checkpoint", zone="North canopy"),
            dict(**south, id="FP-SEC-902", name="South apron radio point", kind="communications checkpoint", zone="South dispatch apron"),
        ],
        "zoneTimings": [
            dict(**north, id="ZT-SEC-901", name="North canopy", minutes=15),
            dict(**south, id="ZT-SEC-902", name="South dispatch apron", minutes=20),
        ],
        "incidents": [
            dict(**north, id="INC-SEC-901", type="Access control", severity="medium", status="open", time=at("08:11"),
                 location="North canopy reader", description="The canopy badge reader stopped responding during patrol.",
                 actionTaken="Used the staffed gate desk for checks and requested a technician."),
            dict(**south, id="INC-SEC-902", type="Safety event", severity="low", status="resolved", time=at("09:07"),
                 location="South dispatch apron", description="A damaged bollard marker was found at the apron checkpoint.",
                 actionTaken="Replaced the marker and cleared the walkway."),
        ],
        "patrolAlerts": [
            dict(**north, id="PA-SEC-901", routeId="RT-SEC-901", checkpointId="CP-SEC-901", checkpointName="North canopy reader",
                 guard="Morgan Reed", type="Badge reader offline", severity="medium", status="open", timestamp=at("08:11")),
            dict(**south, id="PA-SEC-902", routeId="RT-SEC-902", checkpointId="CP-SEC-902", checkpointName="South apron radio point",
                 guard="Asha Roy", type="Checkpoint inspection follow-up", severity="low", status="resolved", timestamp=at("09:07")),
        ],
        "sosAlerts": [
            dict(**north, id="SOS-SEC-901", reason="Visitor fainted near the gate canopy", location="North canopy",
                 severity="high", status="resolved", guard="Morgan Reed", timestamp=at("09:30"), resolvedAt=at("09:43"),
                 responders=["Demo first-aid team"], actionTaken="First aid attended and escorted the visitor to reception."),
            dict(**south, id="SOS-SEC-902", reason="Worker requested first aid for a twisted ankle", location="South dispatch apron",
                 severity="medium", status="resolved", guard="Asha Roy", timestamp=at("10:05"), resolvedAt=at("10:20"),
                 responders=["Demo first-aid team"], actionTaken="First aid assessed the worker at the dispatch desk."),
        ],
        "shiftHandovers": [
            dict(**north, id="SH-SEC-901", shift="Day", timestamp=at("14:00"), dutyEndsAt=at("22:00"),
                 incomingGuard="Morgan Reed", outgoingGuard="Manoj Pillai", onDutyGuards=["EMP-SITE-901"],
                 supervisor="Ravi Menon", supervisorStatus="reviewed", perimeterObservations="Badge reader repair is pending."),
            dict(**south, id="SH-SEC-902", shift="Day", timestamp=at("14:00"), dutyEndsAt=at("22:00"),
                 incomingGuard="Asha Roy", outgoingGuard="Manoj Pillai", onDutyGuards=["EMP-DEMO-SECURITY-GUARD-02"],
                 supervisor="Ravi Menon", supervisorStatus="reviewed", perimeterObservations="Apron inspection is complete."),
        ],
    }


def site_sample(models):
    def at(time):
        return f"{WORK_DATE}T{time}:00+05:30"

    # Each record starts from the full field dictionary example.
    overrides = {
        "INITIAL_USERS": sample_users(),
        "ALL_ROLES": [
            dict(id=role_id, name=label, allowedModules=SAMPLE_ROLE_MODULES[role_id])
            for role_id, (label, _, _) in SAMPLE_ROLES.items()
        ],
        "visitors": [
            dict(id="VIS-SITE-901", name="Casey Vale", company=COMPANY, host="Morgan Reed",
                 meeting="Cedar yard work-order briefing", workOrder=WORK_ORDER, employeeId=EMPLOYEE,
                 badge="DEMO-CEDAR-901", source="reception", registrationPoint="reception",
                 visitDate=WORK_DATE, issueDate=WORK_DATE, validUntilDate=WORK_DATE,
                 arrivedAt=at("08:30"), createdAt=at("08:15"), checkIn=at("08:30"), entryRecordedAt=at("08:30"),
                 expectedOut=WORK_DATE, checkedOutAt=at("09:00"), exitRecordedAt=at("09:00"), status="checked-out"),
        ],
        "rooms": [
            dict(id="ROOM-SITE-901", name="Cedar yard briefing room", floor="Ground",
                 linkedVisitors=["Casey Vale"], bookedBy="Morgan Reed", current="Cedar work-order briefing"),
        ],
        "gatePasses": [
            dict(id="GP-SITE-901", name="Cedar yard valve delivery", company=COMPANY, employeeId=EMPLOYEE,
                 passType="Material transit", type="Vehicle pass", materialTransit=True, postId="north-gate",
                 linkedMovementId="MAT-SITE-901", vehicleNo="DEMO VEH 901", status="completed",
                 date=WORK_DATE, issueDate=WORK_DATE, createdAt=at("09:00"), item="Replacement valve",
                 items=[dict(name="Replacement valve", qty=1, unit="pcs", serialNo="DEMO-VALVE-901", approxValue=2400)],
                 purpose="Maintenance delivery", entryPurpose="maintenance delivery"),
        ],
        "materials": [
            dict(id="MAT-SITE-901", description="Replacement isolation valve for the Cedar pump",
                 facilityPassId="GP-SITE-901", vehiclePassId="GP-SITE-901", vendor=COMPANY,
                 status="received", qty="1", type="inward", vehicleNo="DEMO VEH 901", dispatchDate=WORK_DATE,
                 challanNo="DC-SITE-901", ewayBillNo="EWB-SITE-901", grnNumber="GRN-SITE-901",
                 invoiceNo="INV-SITE-901", po="PO-SITE-901", items=[dict(id="ITEM-SITE-901", name="Replacement valve", qtySent=1,
                     qtyReceived=1, batchNo="DEMO-BATCH-901", lotNo="DEMO-LOT-901", serialNo="DEMO-VALVE-901",
                     returnedDate="", status="received", unit="pcs", approxValue=2400)]),
            dict(id="MAT-SEM-901", description="Acoustic ear defenders for turbine personnel. Noise-attenuating earmuffs "
                 "were received for staff operating compressors.", vendor=COMPANY, qty="12", type="inward",
                 status="received", dispatchDate=WORK_DATE, facilityPassId="", vehiclePassId="", vehicleNo="",
                 challanNo="DC-SEM-901", ewayBillNo="", grnNumber="GRN-SEM-901",
                 invoiceNo="INV-SEM-901", po="PO-SEM-901",
                 items=[dict(id="ITEM-SEM-901", name="Acoustic ear defenders", qtySent=12, qtyReceived=12,
                             batchNo="DEMO-EAR-901", lotNo="LOT-SEM-901", serialNo="", returnedDate="",
                             status="received", unit="pairs", approxValue=0)]),
        ],
        "contractorCompanies": [
            dict(id="CO-SITE-901", name=COMPANY, vendorCode="VND-SITE-901", activeWorkOrders=[WORK_ORDER]),
        ],
        "contractors": [
            dict(id="CTR-SITE-901", name="Taylor Finch", company=COMPANY, workOrder=WORK_ORDER,
                 trade="Pump technician", status="active", lastEntryDate=WORK_DATE,
                 inductionExpiry="2027-01-31", medicalExpiry="2027-01-31", inTime=at("09:05"), outTime=at("17:15")),
        ],
        "workerAttendance": [
            dict(id=f"{WORK_DATE}-CTR-SITE-901", workerId="CTR-SITE-901", date=WORK_DATE,
                 inTime=at("09:05"), outTime=at("17:15"), status="present"),
        ],
        "permits": [
            dict(id="WP-SITE-901", contractor=COMPANY, workOrder=WORK_ORDER, assignedWorkers=["Taylor Finch"],
                 area=ZONE, location="Cedar pump enclosure", type="Mechanical maintenance", stage="closed",
                 date=WORK_DATE, validFrom=WORK_DATE, validTo=WORK_DATE, status="closed",
                 conflictsDetected=[dict(conflictPermitId="WP-SITE-902", conflictLocation=ZONE,
                     conflictType="Overlapping isolation window", severity="low", resolution="Work windows separated")]),
            dict(id="WP-SITE-902", contractor=COMPANY, workOrder=WORK_ORDER, assignedWorkers=["Taylor Finch"],
                 area=ZONE, location="Cedar pump distribution panel", type="Electrical isolation", stage="closed",
                 date=WORK_DATE, validFrom=WORK_DATE, validTo=WORK_DATE, status="closed", conflictsDetected=[]),
        ],
        "contractorTools": [
            dict(id="TOOL-SITE-901", contractor=COMPANY, workOrder=WORK_ORDER, personName="Taylor Finch",
                 description="Torque wrench for valve installation", rgpNumber="RGP-SITE-901",
                 serialNumber="DEMO-WRENCH-901", entryDate=WORK_DATE, expectedExitDate=WORK_DATE, status="returned"),
            dict(id="TOOL-SEM-901", contractor=COMPANY, workOrder=WORK_ORDER, personName="Taylor Finch",
                 description="Contactless voltage tester. An inductive probe indicates energized conductors "
                             "without direct contact with exposed copper.",
                 rgpNumber="RGP-SEM-901", serialNumber="DEMO-TESTER-901", entryDate=WORK_DATE,
                 expectedExitDate=WORK_DATE, status="returned"),
        ],
        "zoneTimings": [dict(id="ZT-SITE-901", name=ZONE, minutes=20)],
        "facilityPoints": [dict(id="FP-SITE-901", name="Cedar pump checkpoint", kind="equipment", zone=ZONE)],
        "routes": [
            dict(id="RT-SITE-901", name="Cedar service yard patrol", guard="Morgan Reed", assignedGuardId=EMPLOYEE,
                 zone=ZONE, shift="Day", status="completed", checkpointsList=[
                     {**models["routes"]["sample"]["checkpointsList"][0], "id": "CP-SITE-901", "tagCode": "FP-SITE-901",
                      "name": "Cedar pump checkpoint", "zone": ZONE, "scheduledStart": at("16:00"),
                      "scheduledEnd": at("16:20"), "scannedAt": at("16:10"), "checkedOutAt": at("16:15")}]),
        ],
        "patrolAlerts": [
            dict(id="PA-SITE-901", routeId="RT-SITE-901", checkpointId="CP-SITE-901", checkpointName="Cedar pump checkpoint",
                 routeName="Cedar service yard patrol", guard="Morgan Reed", postId="north-gate",
                 type="Follow-up inspection", severity="low", status="resolved", timestamp=at("16:10")),
        ],
        "incidents": [
            dict(id="INC-SITE-901", type="Near miss", severity="medium", status="resolved",
                 time=at("09:40"), location="Cedar pump enclosure", postId="north-gate",
                 description="A valve delivery trolley rolled toward the work area before it was stopped.",
                 actionTaken="Chocked the trolley and moved deliveries to the marked bay."),
            dict(id="INC-SITE-902", type="Equipment issue", severity="medium", status="resolved",
                 time=at("16:10"), location="Cedar pump checkpoint", postId="north-gate",
                 description="The patrol found a loose cover on the pump inspection panel.",
                 actionTaken="The technician secured the cover and confirmed it was safe."),
            dict(id="INC-SITE-903", type="Access control", severity="low", status="resolved",
                 time="2026-11-27T08:15:00+05:30", location="North Gate", postId="north-gate",
                 description="A visitor arrived with a pass for a different date.",
                 actionTaken="Reception confirmed the booking and issued a new pass."),
            dict(id="INC-SITE-904", type="Safety event", severity="high", status="open",
                 time="2026-11-27T14:20:00+05:30", location="Waste sorting bay", postId="south-gate",
                 description="A damaged container leaked onto the bay floor.",
                 actionTaken="Isolated the bay and logged the spill for EHS follow-up."),
            dict(id="INC-SITE-905", type="Near miss", severity="medium", status="open",
                 time="2026-11-29T08:35:00+05:30", location="North loading bay", postId="north-gate",
                 description="A reversing forklift and a pedestrian entered the same marked lane.",
                 actionTaken="Stopped forklift movement and referred the lane layout to EHS."),
            dict(id="INC-SITE-906", type="Access control", severity="low", status="resolved",
                 time="2026-11-29T11:25:00+05:30", location="South Gate", postId="south-gate",
                 description="The vehicle barrier did not close after a scheduled delivery.",
                 actionTaken="The gate officer reset the controller and tested the barrier."),
            dict(id="INC-SITE-907", type="Safety event", severity="high", status="resolved",
                 time="2026-11-29T17:15:00+05:30", location="West stairwell", postId="south-gate",
                 description="Stored cartons obstructed the emergency exit route.",
                 actionTaken="Cleared the stairwell and confirmed the exit was accessible."),
            dict(id="INC-SITE-908", type="Equipment issue", severity="medium", status="open",
                 time="2026-11-30T06:10:00+05:30", location="North perimeter", postId="north-gate",
                 description="A perimeter light failed during the morning patrol.",
                 actionTaken="Increased patrol frequency and reported the light for repair."),
            dict(id="INC-SITE-909", type="Near miss", severity="low", status="resolved",
                 time="2026-11-30T07:25:00+05:30", location="Warehouse corridor", postId="south-gate",
                 description="A worker slipped on a wet floor and recovered without injury.",
                 actionTaken="Dried the floor and placed a warning sign by the corridor."),
            dict(id="INC-SITE-910", type="Access control", severity="high", status="open",
                 time="2026-11-30T08:40:00+05:30", location="Restricted stores", postId="north-gate",
                 description="An access attempt at the restricted stores door triggered an alert.",
                 actionTaken="Secured the area and referred the incident for administrative review.",
                 restricted=True),
        ],
        "assets": [
            dict(id=ASSET, name="Cedar circulation pump", department="Facilities", location=ZONE,
                 custodian="Morgan Reed", status="active", movementHistory=[]),
            dict(id="AST-IT-901", name="Reception badge printer", department="IT", location="Reception",
                 status="in repair", movementHistory=[]),
            dict(id="AST-IT-902", name="Warehouse access point", department="IT", location="Warehouse aisle 2",
                 status="in repair", movementHistory=[]),
            dict(id="AST-IT-903", name="Conference room display", department="IT", location="Cedar meeting room",
                 status="in repair", movementHistory=[]),
            dict(id="AST-IT-904", name="Finance workstation", department="IT", location="Finance office",
                 status="active", movementHistory=[]),
            dict(id="AST-SEM-901", name="East passenger elevator", department="Facilities", location="East tower",
                 status="out of service", movementHistory=[]),
            dict(id="AST-SEM-902", name="Restroom floor drain", department="Facilities", location="Ground-floor restroom",
                 status="in repair", movementHistory=[]),
        ],
        "serviceTickets": [
            dict(id="ST-SITE-901", title="Cedar pump isolation valve replacement", assetId=ASSET,
                 assetName="Cedar circulation pump", employeeId=EMPLOYEE, technicianId="DEMO-TECHNICIAN",
                 createdBy="Morgan Reed", created=at("07:45"), location=ZONE, priority="medium", vendor=COMPANY,
                 faultDescription="The pump isolation valve leaked and was replaced before the pump returned to service.",
                 status="resolved", lifecycleHistory=[
                     dict(stage="assigned", time=at("09:15"), by="Demo Technician", notes="Replacement valve received."),
                     dict(stage="resolved", time=at("15:40"), by="Demo Technician", notes="Pressure check passed.")]),
            dict(id="ST-IT-901", title="Reception badge printer offline", category="IT", status="open",
                 assetId="AST-IT-901", assetName="Reception badge printer", priority="medium",
                 created=at("09:35"), location="Reception", vendor="Cedar IT Support",
                 technicianId="DEMO-TECHNICIAN", assignee="Demo Technician",
                 faultDescription="The badge printer drops its network connection and cannot print visitor badges.",
                 lifecycleHistory=[dict(stage="open", time=at("09:35"), by="Reception", notes="Reported to IT.")]),
            dict(id="ST-IT-902", title="Warehouse Wi-Fi drops during scans", category="Information Technology", status="assigned",
                 assetId="AST-IT-902", assetName="Warehouse access point", priority="medium",
                 created=at("11:05"), location="Warehouse aisle 2", vendor="Cedar IT Support",
                 technicianId="DEMO-TECHNICIAN", assignee="Demo Technician", assignedAt=at("11:20"),
                 faultDescription="Handheld scanners disconnect from Wi-Fi in warehouse aisle two.",
                 lifecycleHistory=[dict(stage="assigned", time=at("11:20"), by="Demo Technician", notes="Checking the access point.")]),
            dict(id="ST-IT-903", title="Conference room display fails to connect", category="IT support", status="on-hold",
                 assetId="AST-IT-903", assetName="Conference room display", priority="low",
                 created=at("14:00"), location="Cedar meeting room", vendor="Cedar IT Support",
                 technicianId="OTHER-TECHNICIAN", assignee="Other Technician",
                 faultDescription="The conference room display cannot pair with staff laptops. IT is waiting for a replacement adapter.",
                 lifecycleHistory=[dict(stage="on-hold", time=at("15:00"), by="Other Technician", notes="Replacement part ordered.")]),
            dict(id="ST-IT-904", title="Finance workstation login restored", category="IT", status="resolved",
                 assetId="AST-IT-904", assetName="Finance workstation", priority="medium",
                 created="2026-11-25T08:00:00+05:30", location="Finance office", vendor="Cedar IT Support",
                 technicianId="OTHER-TECHNICIAN", assignee="Other Technician",
                 faultDescription="The finance workstation rejected valid sign-ins until the account sync was repaired.",
                 lifecycleHistory=[dict(stage="resolved", time="2026-11-25T16:15:00+05:30", by="Other Technician",
                                        notes="Account sync restored and sign-in verified.")]),
            dict(id="ST-SEM-901", title="Passenger elevator immobilized mid-travel", category="Mechanical",
                 assetId="AST-SEM-901", assetName="East passenger elevator", employeeId=EMPLOYEE,
                 technicianId="DEMO-TECHNICIAN", assignee="Demo Technician", createdBy="Morgan Reed", created=at("10:15"),
                 location="East tower", priority="medium", status="in-progress", vendor=COMPANY,
                 faultDescription="The elevator car halted midshaft. A traction controller fault prevents the car "
                                  "from returning to a landing.",
                 lifecycleHistory=[dict(stage="in-progress", time=at("10:30"), by="Demo Technician",
                                        notes="Elevator service team notified.")]),
            dict(id="ST-SEM-902", title="Sulfur odor from a dry floor drain", category="Plumbing",
                 assetId="AST-SEM-902", assetName="Restroom floor drain", employeeId=EMPLOYEE,
                 technicianId="DEMO-TECHNICIAN", assignee="Demo Technician", createdBy="Morgan Reed", created=at("12:15"),
                 location="Ground-floor restroom", priority="low", status="open", vendor=COMPANY,
                 faultDescription="Sewer gas is escaping through the restroom drain because its trap has dried out.",
                 lifecycleHistory=[dict(stage="open", time=at("12:15"), by="Morgan Reed",
                                        notes="Reported for a plumbing inspection.")]),
        ],
        "preventiveMaintenance": [
            dict(id="PM-SITE-901", assetId=ASSET, assetName="Cedar circulation pump",
                 scheduleName="Cedar pump seal and pressure inspection", frequency="Monthly",
                 lastService=WORK_DATE, nextDue="2026-12-26T10:00:00+05:30", status="scheduled"),
        ],
        "attendance": [
            dict(id="ATT-SITE-901", employeeId=EMPLOYEE, date=WORK_DATE, status="present"),
        ],
    }
    sample = {
        name: [{**deepcopy(models[name]["sample"]), **fields, "workplaceId": "demo", "siteId": "main"}
               for fields in rows]
        for name, rows in overrides.items()
    }
    unloading_passes = [
        dict(id="GP-UNLOAD-901", name="North Gate cable tray delivery", type="Vehicle pass",
             vehicleNo="DEMO UNLOAD 901", postId="north-gate", materialTransit=True, status="completed",
             date=WORK_DATE, entryPurpose="unloading", entryRecordedAt=at("08:00"),
             unloadingCompletedAt=at("08:40"), exitRecordedAt=at("08:55")),
        dict(id="GP-UNLOAD-902", name="South Gate pipe fittings delivery", type="Vehicle pass",
             vehicleNo="DEMO UNLOAD 902", postId="south-gate", materialTransit=True, status="completed",
             date=WORK_DATE, entryPurpose="unloading", entryRecordedAt=at("09:15"),
             unloadingCompletedAt=at("10:00"), exitRecordedAt=at("10:20")),
        dict(id="GP-UNLOAD-903", name="North Gate pallet delivery awaiting exit", type="Vehicle pass",
             vehicleNo="DEMO UNLOAD 903", postId="north-gate", materialTransit=True, status="approved",
             date=WORK_DATE, entryPurpose="unloading", entryRecordedAt=at("10:20"),
             unloadingCompletedAt=at("11:05"), exitRecordedAt=None),
        dict(id="GP-UNLOAD-904", name="North Gate delivery with no unloading confirmation", type="Vehicle pass",
             vehicleNo="DEMO UNLOAD 904", postId="north-gate", materialTransit=True, status="completed",
             date=WORK_DATE, entryPurpose="unloading", entryRecordedAt=at("11:00"), exitRecordedAt=at("11:35")),
    ]
    sample["gatePasses"].extend({"workplaceId": "demo", "siteId": "main", **row} for row in unloading_passes)
    return sample
