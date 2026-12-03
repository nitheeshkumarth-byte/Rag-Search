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


def automation_samples():
    """Searchable audit history for simulated IFMS verification and automations."""
    events = (
        ("visitors", "Dynamic QR code signature verified online for VIS-MODULE-001.", "2026-11-25T08:30:00+05:30"),
        ("visitors", "Dynamic QR code signature verified offline at the North Gate using a cached public key.", "2026-11-25T08:32:00+05:30"),
        ("visitors", "Six-digit OTP PIN verified within its five-minute expiry after simulated SMS delivery.", "2026-11-25T08:34:00+05:30"),
        ("visitors", "OTP PIN rejected after expiry following simulated email delivery.", "2026-11-25T08:40:00+05:30"),
        ("visitors", "OTP PIN delivery recorded for the simulated WhatsApp channel.", "2026-11-25T08:42:00+05:30"),
        ("visitors", "Single-use magic link completed guest registration without an account before expiry.", "2026-11-26T08:15:00+05:30"),
        ("couriers", "OCR matched the courier label recipient to Swetha on parcel CR-MODULE-001.", "2026-11-25T09:21:00+05:30"),
        ("materials", "OCR extracted the invoice number from the uploaded delivery bill for MAT-MODULE-001.", "2026-11-25T09:24:00+05:30"),
        ("gatePasses", "ANPR matched the recognized plate to the delivery gate pass GP-MODULE-001.", "2026-11-25T08:45:00+05:30"),
        ("serviceTickets", "Smart ticket routing assigned the visitor badge printer complaint ST-MODULE-002 to IT maintenance.", "2026-11-26T09:45:00+05:30"),
        ("routes", "GPS geofencing confirmed the guard was inside the receiving dock checkpoint boundary. NFC and QR scans corroborated the patrol log.", "2026-11-25T09:30:00+05:30"),
        ("visitors", "Transit watchdog flagged a visitor who had not reached reception 15 minutes after gate entry.", "2026-11-26T08:55:00+05:30"),
        ("assets", "Compliance watchdog flagged equipment warranty expiry and outdated antivirus definitions on a shared workstation.", "2026-11-26T10:00:00+05:30"),
        ("gatePasses", "Automated shift pass issued a daily contractor pass at 5 AM for CTR-MODULE-001.", "2026-11-25T05:00:00+05:30"),
        ("permits", "Emergency kill-switch revoked contractor access immediately after a safety violation and suspended WP-MODULE-002.", "2026-11-26T10:20:00+05:30"),
        ("serviceTickets", "Automatic ticket closure closed ST-MODULE-001 after 72 hours without a dispute.", "2026-11-28T11:35:00+05:30"),
        ("visitors", "Automated data purging deleted a synthetic visitor photo after the 90-day retention period and kept the visit audit record.", "2026-11-29T01:00:00+05:30"),
        ("materials", "Line-item return tracking recorded two of five returnable equipment cases. Three units remain outstanding.", "2026-11-26T14:30:00+05:30"),
        ("gatePasses", "Unified digital gate register logged the delivery and linked the material movement to its gate pass.", "2026-11-25T09:15:00+05:30"),
    )
    rows = [dict(id=f"AUD-AUTO-{index:03}", module=module, action=action, timestamp=stamp,
                 severity="info", synthetic=True)
            for index, (module, action, stamp) in enumerate(events, 1)]
    issuances = (
        ("VIS-MODULE-001", "2026-11-25T08:00:00+05:30"),
        ("VIS-MODULE-002", "2026-11-26T08:16:00+05:30"),
        ("VIS-101", "2026-11-26T09:00:00+05:30"),
    )
    rows.extend(dict(id=f"AUD-QR-ISSUED-{index:03}", module="visitors", eventType="entry_qr_issued",
                     action=f"Dynamic QR code issued for visitor entry on {visit_id}.",
                     timestamp=stamp, severity="info", synthetic=True)
                for index, (visit_id, stamp) in enumerate(issuances, 1))
    rows.append(dict(id="AUD-AUTO-OTHER-001", workplaceId="other-demo", module="visitors", severity="info",
                     action="Separate tenant digital registration event.", timestamp="2026-11-26T10:00:00+05:30",
                     synthetic=True))
    rows.append(dict(id="AUD-QR-ISSUED-OTHER-001", workplaceId="other-demo", module="visitors", severity="info",
                     eventType="entry_qr_issued", action="Dynamic entry QR code issued in a separate tenant.",
                     timestamp="2026-11-26T10:05:00+05:30",
                     synthetic=True))
    return {"auditLogs": rows}


def access_workflow_samples():
    """Synthetic records and audit events for a visitor, delivery and contractor day."""
    day = "2026-11-24"

    def at(time):
        return f"{day}T{time}:00+05:30"

    visitors = [
        dict(id="VIS-FLOW-001", name="Tara Venkataraman", company="Demo Harbor Instruments", host="Swetha",
             visitType="pre-invited", meeting="Interview at Orchard reception", status="checked-out", visitDate=day,
             badge="BADGE-FLOW-001", parkingBay="Guest B12", permittedZones=["Reception", "Interview suite"],
             entryRecordedAt=at("08:30"), exitRecordedAt=at("10:15")),
        dict(id="VIS-FLOW-002", name="Kabir Kulkarni", company="Demo Valley Supplies", host="Swetha",
             visitType="walk-in", meeting="Delivery paperwork at Orchard reception", status="checked-in", visitDate=day,
             badge="BADGE-FLOW-002", isPhotoMasked=True, entryRecordedAt=at("09:05")),
    ]
    passes = [
        dict(id="GP-FLOW-001", name="Orchard interview pass", type="Interview pass", date=day, status="completed",
             vehicleNo="DEMO FLOW 001", purpose="Interview", entryRecordedAt=at("08:30"), exitRecordedAt=at("10:15")),
        dict(id="GP-FLOW-002", name="Orchard daily worker pass", type="Daily worker pass", date=day, status="revoked",
             purpose="Electrical inspection", entryRecordedAt=at("07:30"), exitRecordedAt=at("12:20")),
        dict(id="GP-FLOW-003", name="Returnable transit case pass", type="Returnable material pass", date=day,
             status="overdue", isOverdue=True, materialTransit=True, linkedMovementId="MAT-FLOW-001"),
        dict(id="GP-FLOW-004", name="Non-returnable packing supplies pass", type="Non-returnable material pass",
             date=day, status="completed", materialTransit=True, linkedMovementId="MAT-FLOW-002"),
    ]
    materials = [
        dict(id="MAT-FLOW-001", description="Returnable instrument cases with a partial return of 2 out of 5 units",
             type="outward", outwardSubType="returnable", qty=5, status="overdue", dispatchDate="2026-11-18",
             returnDate="2026-11-23", facilityPassId="GP-FLOW-003", invoiceNo="INV-FLOW-001",
             partialReturnSummary={"returned": 2, "outstanding": 3}),
        dict(id="MAT-FLOW-002", description="Non-returnable packing supplies dispatched with an uploaded invoice",
             type="outward", outwardSubType="non-returnable", qty=12, status="dispatched", dispatchDate=day,
             facilityPassId="GP-FLOW-004", invoiceNo="INV-FLOW-002"),
    ]
    events = (
        ("visitors", "Pre-invitation sent for VIS-FLOW-001 and host approval recorded before arrival.", "08:00"),
        ("gatePasses", "Dynamic entry QR code issued with interview pass GP-FLOW-001.", "08:05"),
        ("gatePasses", "Number plate recognition (ANPR) matched DEMO FLOW 001 to interview pass GP-FLOW-001. Guest parking bay B12 was allocated.", "08:30"),
        ("visitors", "Arrival tracking recorded visitor VIS-FLOW-001 at the North Gate and reception issued a digital badge.", "08:36"),
        ("visitors", "Walk-in registration and host approval completed for VIS-FLOW-002. Photo capture was simulated with a masked placeholder and a digital badge was issued.", "09:05"),
        ("gatePasses", "Daily worker pass GP-FLOW-002 and its dynamic entry QR code issued for electrical inspection after safety training verification.", "05:00"),
        ("materials", "Invoice uploads recorded for the returnable and non-returnable material passes GP-FLOW-003 and GP-FLOW-004.", "09:25"),
        ("materials", "Partial return recorded for MAT-FLOW-001. Two of five cases were returned and an overdue reminder was sent for the three outstanding cases.", "11:00"),
        ("permits", "Safety training verified for CTR-FLOW-001 before work permit WP-FLOW-001 was issued. The switchgear room remained a restricted zone.", "07:25"),
        ("permits", "Emergency work suspension recorded for WP-FLOW-001 after a restricted zone safety violation. Daily worker pass GP-FLOW-002 was revoked.", "12:15"),
    )
    rows = {
        "visitors": visitors,
        "gatePasses": passes,
        "materials": materials,
        "contractors": [dict(id="CTR-FLOW-001", name="Rehan Iyer", company="Demo Orchard Electrical", trade="Electrician",
                             induction="verified", trainingHours=4, inductionExpiry="2027-04-24",
                             workOrder="WO-FLOW-001", status="suspended", lastEntryDate=day)],
        "permits": [dict(id="WP-FLOW-001", type="Electrical inspection", location="Orchard electrical corridor",
                         area="Facilities", contractor="Demo Orchard Electrical", workOrder="WO-FLOW-001",
                         assignedWorkers=["CTR-FLOW-001"], date=day, status="suspended",
                         suspendedReason="Restricted zone safety violation")],
        "auditLogs": [dict(id=f"AUD-FLOW-{index:03}", module=module, action=action, timestamp=at(time), severity="info",
                          eventType="entry_qr_issued" if module == "gatePasses" and "entry QR code" in action else "workflow")
                      for index, (module, action, time) in enumerate(events, 1)],
    }
    return {collection: [{"synthetic": True, "postId": "north-gate", **row} for row in records]
            for collection, records in rows.items()}


def operations_samples():
    """Linked reception, security patrol, asset and service ticket examples."""
    day = "2026-11-24"

    def at(time):
        return f"{day}T{time}:00+05:30"

    audit_events = (
        ("couriers", "Courier OCR scanning matched parcel AWB-OPS-001 to employee Mina Prakash. Parcel tracking recorded delivery and collection.", at("09:30")),
        ("visitors", "Guest Wi-Fi access was provisioned for the Orchard briefing and expired at checkout.", at("10:20")),
        ("routes", "GPS verification accepted the guard location at the Orchard NFC checkpoint. The patrol log also recorded a QR scan.", at("09:15")),
        ("incidents", "Hazard reporting flagged standing water beside the electrical cabinet at Orchard annex.", at("09:17")),
        ("sosAlerts", "Emergency SOS dispatched the response team to the Orchard annex. The guard confirmed the area was secured.", at("09:22")),
        ("assets", "Asset allocation assigned the Orchard inspection laptop to Mina Prakash and applied an inventory QR tag.", at("10:30")),
        ("assets", "Warranty tracking flagged the inspection laptop for a warranty review. Antivirus monitoring recorded stale signatures.", at("10:45")),
        ("assets", "Disposal tracking recorded approved recycling of the Orchard legacy scanner after a documented data wipe.", at("11:00")),
        ("serviceTickets", "Automatic ticket routing sent the inspection laptop complaint to IT and technician assignment was recorded.", at("11:15")),
        ("serviceTickets", "SLA tracking confirmed resolution before the four-hour target. Requester feedback confirmed the laptop was usable.", at("12:00")),
        ("serviceTickets", "Automatic closure closed ST-OPS-001 after 72 hours without a dispute.", "2026-11-27T12:00:00+05:30"),
    )
    rows = {
        "employees": [dict(id="EMP-OPS-001", name="Mina Prakash", department="IT", jobTitle="IT support coordinator", status="active")],
        "couriers": [dict(id="CR-OPS-001", courierPartner="Demo Orchard Courier", awbNumber="AWB-OPS-001",
                          department="IT", recipient="Mina Prakash", type="inbound", time=at("09:00"),
                          packageDetails="Inspection laptop warranty documents", status="collected", collectedAt=at("09:30"))],
        "rooms": [dict(id="ROOM-OPS-001", name="Orchard annex briefing room", floor="Ground", capacity=8,
                       bookedBy="Mina Prakash", current="09:00–10:00 contractor safety briefing",
                       next="11:00–12:00 IT equipment handover", status="booked")],
        "facilityPoints": [dict(id="FP-OPS-001", name="Orchard annex NFC checkpoint", kind="NFC", zone="Orchard annex")],
        "routes": [dict(id="RT-OPS-001", name="Orchard annex GPS patrol", zone="Orchard annex", shift="Day",
                        guard="Morgan Reed", status="completed", checkpointsList=[
                            dict(id="FP-OPS-001", name="Orchard annex NFC checkpoint", scannedAt=at("09:15"))])],
        "incidents": [dict(id="INC-OPS-001", type="Safety hazard", description="Standing water beside the electrical cabinet",
                           severity="high", location="Orchard annex", status="resolved", time=at("09:17"))],
        "sosAlerts": [dict(id="SOS-OPS-001", reason="Electrical safety hazard near the annex checkpoint",
                           location="Orchard annex", guard="Morgan Reed", severity="high", status="resolved",
                           timestamp=at("09:18"), resolvedAt=at("09:22"))],
        "assets": [
            dict(id="AST-OPS-001", name="Orchard inspection laptop", category="IT", department="IT",
                 location="Orchard annex", custodian="Mina Prakash", qrTag="QR-AST-OPS-001",
                 warrantyExpiry="2026-12-10", technicianId="DEMO-TECHNICIAN", status="active"),
            dict(id="AST-OPS-002", name="Orchard legacy scanner", category="IT", department="IT",
                 location="Orchard annex", status="disposed", technicianId="DEMO-TECHNICIAN"),
        ],
        "materials": [
            dict(id="MAT-OPS-001", description="Replacement print head delivered for the training wing visitor badge printer",
                 vendor="Quartz Office Systems", type="inward", qty=2, status="received", dispatchDate="2026-11-26",
                 assetId="AST-MODULE-002", technicianId="DEMO-TECHNICIAN-OTHER"),
            dict(id="MAT-OPS-002", description="Roller kit delivered for the training wing visitor badge printer",
                 vendor="Demo Orchard Supplies", type="inward", qty=1, status="received", dispatchDate="2026-11-26",
                 assetId="AST-MODULE-002", technicianId="DEMO-TECHNICIAN-OTHER"),
        ],
        "workerAttendance": [dict(id="ATT-OPS-WORKER-001", workerId="CTR-MODULE-002", date="2026-11-26", status="present")],
        "serviceTickets": [dict(id="ST-OPS-001", title="Inspection laptop antivirus update failure", category="IT",
                                faultDescription="The laptop failed to install current antivirus definitions.",
                                location="Orchard annex", assetId="AST-OPS-001", assetName="Orchard inspection laptop",
                                technicianId="DEMO-TECHNICIAN", created=at("11:05"), assignedAt=at("11:15"), status="closed",
                                slaTargetMinutes=240, slaElapsedMinutes=55, requesterFeedback="Laptop usable after update",
                                lifecycleHistory=[dict(stage="assigned", time=at("11:15")),
                                                  dict(stage="resolved", time=at("12:00")),
                                                  dict(stage="closed", time="2026-11-27T12:00:00+05:30")])],
        "auditLogs": [dict(id=f"AUD-OPS-{index:03}", module=module, action=action, timestamp=stamp, severity="info")
                      for index, (module, action, stamp) in enumerate(audit_events, 1)],
    }
    return {collection: [{"synthetic": True, "postId": "north-gate", **row} for row in records]
            for collection, records in rows.items()}


def module_samples():
    """Two linked demo workflows spanning reception, deliveries, safety and maintenance."""
    records = defaultdict(list)
    scenarios = (
        ("2026-11-25", "north-gate", "Iris Suri", "Meridian Lift Services", "Receiving dock",
         "dock leveller", "hydraulic hose", "Facilities", "DEMO-TECHNICIAN", "resolved"),
        ("2026-11-26", "south-gate", "Noah Menon", "Quartz Office Systems", "Training wing",
         "visitor badge printer", "print head", "IT", "DEMO-TECHNICIAN-OTHER", "assigned"),
    )
    for index, (day, gate, guest, vendor, location, asset, part, department, technician, status) in enumerate(scenarios, 1):
        suffix = f"-MODULE-{index:03}"

        def at(time):
            return f"{day}T{time}:00+05:30"

        plate = f"DEMO MODULE {index:03}"
        room = f"{location} briefing room"
        worker = f"CTR{suffix}"
        route = f"RT{suffix}"
        checkpoint = f"FP{suffix}"
        movement = f"MAT{suffix}"
        gate_pass = f"GP{suffix}"
        asset_id = f"AST{suffix}"
        work_order = f"WO{suffix}"
        rows = {
            "visitors": dict(id=f"VIS{suffix}", name=guest, company=vendor, host="Swetha",
                             visitType="pre-invited" if index == 1 else "walk-in", badge=f"BADGE{suffix}",
                             meeting=room, visitDate=day, status="checked-out", registrationPoint="reception",
                             entryRecordedAt=at("08:30"), exitRecordedAt=at("10:10")),
            "gatePasses": dict(id=gate_pass, name=f"{part.capitalize()} delivery vehicle", company=vendor,
                               type="Vehicle pass", passType="Material transit", date=day, status="completed",
                               vehicleNo=plate, gate=gate, materialTransit=True, linkedMovementId=movement,
                               purpose="Unloading materials", entryPurpose="unloading", entryRecordedAt=at("08:45"),
                               unloadingCompletedAt=at("09:05"), exitRecordedAt=at("09:15")),
            "materials": dict(id=movement, description=f"Two {part} units delivered for the {asset}", qty=2,
                              vendor=vendor, vehicleNo=plate, vehiclePassId=gate_pass, dispatchDate=day, type="inward",
                              invoiceNo=f"INV{suffix}", grnNumber=f"GRN{suffix}", status="received",
                              technicianId=technician),
            "contractorCompanies": dict(id=f"VND{suffix}", name=vendor, vendorCode=f"VC{suffix}"),
            "contractors": dict(id=worker, name=guest, company=vendor, trade=f"{asset.capitalize()} repair",
                                 inductionExpiry="2027-02-28", lastEntryDate=day, workOrder=work_order, status="active"),
            "permits": dict(id=f"WP{suffix}", type="Equipment isolation", location=location, area=department,
                             date=day, contractor=vendor, assignedWorkers=[worker], workOrder=work_order,
                             status="closed" if index == 1 else "suspended",
                             suspendedReason="" if index == 1 else "Awaiting electrical isolation verification",
                             technicianId=technician),
            "rooms": dict(id=f"ROOM{suffix}", name=room, floor="Ground", capacity=6, bookedBy="Swetha",
                          current=f"{asset.capitalize()} maintenance briefing", linkedVisitors=[guest], status="booked"),
            "couriers": dict(id=f"CR{suffix}", awbNumber=f"AWB{suffix}", courierPartner="Demo Parcel Service",
                             packageDetails=f"{asset.capitalize()} warranty paperwork", department=department,
                             time=at("09:20"), type="inbound", status="collected" if index == 1 else "pending collection"),
            "routes": dict(id=route, name=f"{location} patrol", zone=location, shift="Day", status="completed",
                           checkpointsList=[dict(id=checkpoint, name=f"{location} NFC checkpoint", scannedAt=at("09:30"))]),
            "facilityPoints": dict(id=checkpoint, name=f"{location} NFC checkpoint", kind="NFC", zone=location),
            "patrolAlerts": dict(id=f"PA{suffix}", routeId=route, checkpointId=checkpoint,
                                 checkpointName=f"{location} NFC checkpoint", type="Equipment hazard reported",
                                 severity="medium", timestamp=at("09:31"), status="resolved" if index == 1 else "open"),
            "assets": dict(id=asset_id, name=asset.capitalize(), category=department, department=department,
                           location=location, vendor=vendor, qrTag=f"QR{suffix}", warrantyExpiry="2027-11-30",
                           status="active" if index == 1 else "in repair", technicianId=technician),
            "serviceTickets": dict(id=f"ST{suffix}", ticketType="complaint", title=f"{asset.capitalize()} failure reported",
                                   faultDescription=f"Staff reported that the {asset} stopped operating at the {location}.",
                                   location=location, category=department, technicianId=technician, assetId=asset_id,
                                   assetName=asset.capitalize(), created=at("09:35"), assignedAt=at("09:45"),
                                   slaTargetMinutes=240, status=status, priority="medium",
                                   lifecycleHistory=[dict(stage="assigned", time=at("09:45"))]
                                   + ([dict(stage="resolved", time=at("11:35"))] if status == "resolved" else [])),
        }
        for collection, row in rows.items():
            records[collection].append({"postId": gate, "synthetic": True, **row})
    return dict(records)
