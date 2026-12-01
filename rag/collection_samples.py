"""Ten linked synthetic examples for the collections in the demo role menus."""

from collections import defaultdict
from datetime import date, timedelta


SCENARIOS = (
    ("Alder control room", "door intercom", "Alder Relay Services", "Devin Malik", "Robin Dey", "intercom volume dropped"),
    ("Birch receiving dock", "dock leveller", "Birchway Equipment", "Kiran Das", "Taylor Sen", "dock leveller hesitated"),
    ("Cypress utility room", "pressure gauge", "Cypress Gauge Works", "Sonia Pillai", "Avery Shah", "pressure gauge reading drifted"),
    ("Elm staging lane", "trolley brake", "Elmline Handling", "Sahil Bora", "Jordan Nair", "trolley brake stuck"),
    ("Fir records annex", "document scanner", "Fir Office Systems", "Mira Rao", "Casey Paul", "document scanner jammed"),
    ("Hazel mailroom", "label printer", "Hazel Parcel Tech", "Neel Kapoor", "Reese Bose", "label printer skipped labels"),
    ("Juniper pump bay", "flow meter", "Juniper Instrument Lab", "Jaya Dutt", "Morgan Iyer", "flow meter displayed a fault code"),
    ("Maple workshop", "bench light", "Maple Industrial Supply", "Rohan Dey", "Jamie Das", "bench light flickered"),
    ("Oak inspection point", "door closer", "Oakway Access Systems", "Naina Gill", "Riley Thomas", "door closer leaked oil"),
    ("Willow packing area", "weigh scale", "Willow Calibration", "Amar Sen", "Alex Roy", "weigh scale would not zero"),
)


def collection_samples():
    records = defaultdict(list)
    for index, (location, equipment, vendor, contractor, guest, fault) in enumerate(SCENARIOS):
        suffix = f"-BATCH-{index + 1:03}"
        scenario_day = date(2026, 11, 12) + timedelta(days=index)
        day = scenario_day.isoformat()
        leave_day = (scenario_day + timedelta(days=30)).isoformat()

        def at(time):
            return f"{day}T{time}:00+05:30"

        north = index % 2 == 0
        employee = "EMP-DEMO-EMPLOYEE-01" if north else "EMP-DEMO-EMPLOYEE-02"
        host = "Nisha Varma" if north else "Arjun Gill"
        guard = "Morgan Reed" if north else "Asha Roy"
        work_order = "WO-VIEW-901" if north else f"WO{suffix}"
        department = "Facilities" if north else "Operations"
        technician = "DEMO-TECHNICIAN" if north else "DEMO-TECHNICIAN-OTHER"
        open_case = index % 3 == 0
        severity = "medium" if open_case else "low"
        incident_type = "Safety event" if north else "Equipment issue"
        case_status = "open" if open_case else "resolved"
        visitor = "Mila Kapoor" if north else guest
        plate = f"DEMO BATCH {index + 1:03}"
        base = {"siteId": "main", "postId": "north-gate" if north else "south-gate", "synthetic": True}
        rows = {
            "visitors": dict(id=f"VIS{suffix}", name=visitor, company=vendor, host=host, employeeId=employee,
                             visitorIdentityId="DEMO-VISITOR" if north else f"DEMO-VISITOR{suffix}", visitDate=day,
                             meeting=f"{equipment.capitalize()} walkthrough", status="checked-out",
                             registrationPoint="reception", entryRecordedAt=at("08:10"), exitRecordedAt=at("09:55")),
            "gatePasses": dict(id=f"GP{suffix}", name=f"{equipment.capitalize()} parts delivery", type="Vehicle pass",
                               company=vendor, date=day, vehicleNo=plate, status="completed", materialTransit=True,
                               linkedMovementId=f"MAT{suffix}", approvalDepartment=department, entryPurpose="equipment delivery",
                               entryRecordedAt=at("08:15"), exitRecordedAt=at("09:40"), validUntil=at("12:30")),
            "materials": dict(id=f"MAT{suffix}", description=f"Replacement parts for the {equipment} at {location}",
                              vendor=vendor, type="inward", qty=index + 2, status="received", dispatchDate=day,
                              vehiclePassId=f"GP{suffix}", vehicleNo=plate, po=f"PO{suffix}",
                              approvalDepartment=department, technicianId=technician),
            "contractors": dict(id=f"CTR{suffix}", name=contractor, company=vendor, trade=f"{equipment.capitalize()} maintenance",
                                 workOrder=work_order, lastEntryDate=day, inductionExpiry="2027-02-28", status="active"),
            "permits": dict(id=f"WP{suffix}", type="Maintenance inspection", location=location, area=department,
                            contractor=vendor, workOrder=work_order, status="approved", date=day,
                            approvalDepartment=department, technicianId=technician),
            "rooms": dict(id=f"ROOM{suffix}", name=f"{location} meeting room", floor="Ground" if north else "First",
                          capacity=4 + index, bookedBy=host, linkedVisitors=[visitor], status="booked" if north else "available"),
            "couriers": dict(id=f"CR{suffix}", courierPartner=("Demo Parcel Post" if north else "Demo Dispatch Express"),
                             awbNumber=f"AWB{suffix}", type="inbound", department=department, time=at("10:10"),
                             packageDetails=f"Service documents for the {equipment}", status="pending collection" if north else "collected"),
            "employeeLeaves": dict(id=f"LV{suffix}", employeeId=employee, start=leave_day, end=leave_day, days=1,
                                   status="approved" if north else "pending", approvalDepartment=department),
            "attendance": dict(id=f"ATT{suffix}", employeeId=employee, date=day,
                               status="late" if index % 4 == 3 else "present"),
            "facilityPoints": dict(id=f"FP{suffix}", name=f"{location} checkpoint", kind="inspection point", zone=location),
            "routes": dict(id=f"RT{suffix}", name=f"{location} inspection patrol", zone=location, shift="Day", guard=guard,
                            status="completed", checkpointsList=[{"id": f"CP{suffix}", "tagCode": f"FP{suffix}",
                            "name": f"{location} checkpoint", "zone": location, "scheduledStart": at("10:15"),
                            "scheduledEnd": at("10:35"), "scannedAt": at("10:22")}]),
            "incidents": dict(id=f"INC{suffix}", description=f"During the patrol, the {fault}.", type=incident_type,
                              severity=severity, status=case_status, time=at("10:22"), location=location),
            "patrolAlerts": dict(id=f"PA{suffix}", type=f"{equipment.capitalize()} inspection follow-up", routeId=f"RT{suffix}",
                                 checkpointId=f"CP{suffix}", checkpointName=f"{location} checkpoint", severity=severity,
                                 status=case_status, timestamp=at("10:23")),
            "sosAlerts": dict(id=f"SOS{suffix}", reason=("Scheduled radio check requested at the checkpoint" if north else
                            "Assistance requested to move a stalled equipment trolley"), location=location,
                            severity="low", status="resolved", guard=guard, timestamp=at("10:25"), resolvedAt=at("10:40")),
            "shiftHandovers": dict(id=f"SH{suffix}", shift="Day", incomingGuard=guard, timestamp=at("07:00"),
                                   dutyEndsAt=at("15:00"), onDutyGuards=[guard], supervisorStatus="reviewed",
                                   perimeterObservations=f"{location} inspection assigned."),
            "serviceTickets": dict(id=f"ST{suffix}", title=f"{equipment.capitalize()} service at {location}",
                                   faultDescription=f"The {fault} during the checkpoint inspection.", category="Facilities",
                                   vendor=vendor, location=location, created=at("10:45"), assignedAt=at("11:00"),
                                   priority=severity, technicianId=technician, status="assigned" if open_case else "resolved",
                                   lifecycleHistory=[{"stage": "assigned", "time": at("11:00")}]
                                   + ([] if open_case else [{"stage": "resolved", "time": at("13:00")}]))
        }
        for collection, row in rows.items():
            records[collection].append({**base, **row})
    return dict(records)
