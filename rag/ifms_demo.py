"""Build the normalized, synthetic IFMS database from the demo search snapshot."""

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from psycopg import sql
from psycopg.types.json import Jsonb

from .roles import load_roles


DEMO_TIME = datetime(2026, 11, 26, 8, tzinfo=timezone(timedelta(hours=5, minutes=30)))
DDL = Path(__file__).with_name("ifms_demo.sql")
SITE_CODES = ("main", "annex", "pilot")


def identity(table, key):
    return uuid5(NAMESPACE_URL, f"workplace-ifms-demo/{table}/{key}")


def timestamp(value, fallback=None):
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=DEMO_TIME.tzinfo)
        except ValueError:
            pass
    return fallback


def number(value, fallback=1):
    try:
        parsed = Decimal(str(value))
        return parsed if parsed.is_finite() and parsed >= 0 else Decimal(fallback)
    except InvalidOperation:
        return Decimal(fallback)


def build_rows(snapshot):
    tables = defaultdict(list)

    def add(table, **values):
        tables[table].append(values)

    def records(collection):
        return [row for row in snapshot.get(collection, ()) if row.get("workplaceId") == "demo"
                and row.get("siteId", "main") in SITE_CODES[:2]]

    def site(row):
        return identity("site", row.get("siteId", "main"))

    def zone(row):
        return identity("zone", row.get("siteId", "main"))

    def label(row, key, default="Demo record"):
        return str(row.get(key) or default).strip() or default

    def status(row, key="status", default="OPEN"):
        return label(row, key, default).upper().replace("-", "_").replace(" ", "_")[:30]

    parent = identity("parent", "demo")
    org = identity("organization", "workplace")
    sister = identity("organization", "sister")
    add("parent_organizations", parent_org_id=parent, parent_org_code="DEMO-GROUP",
        legal_name="Example Workplace Group", headquarters_country="India")
    for index, (org_id, name) in enumerate(((org, "Example Workplace Services"), (sister, "Example Logistics Services")), 1):
        add("organizations", organization_id=org_id, parent_org_id=parent, org_code=f"IFMS-DEMO-{index}",
            company_name=name, tax_identifier=f"DEMO-NONVALID-TAX-{index}", industry_vertical="Facilities")
    for code in SITE_CODES:
        add("sites", site_id=identity("site", code), organization_id=sister if code == "pilot" else org, site_code=code.upper(),
            site_name=f"Demo {code.title()} Campus", reception_desk_phone="DEMO-EXT-100", security_gate_phone="DEMO-EXT-200")
        for tier, zone_code in enumerate((code, f"{code}-reception"), 1):
            add("zones", zone_id=identity("zone", zone_code), site_id=identity("site", code), zone_code=zone_code.upper(),
                zone_name=f"{code.title()} {'Operations' if tier == 1 else 'Reception'}", security_tier=tier)
        add("campus_transit_sla_matrices", sla_matrix_id=identity("sla", code), site_id=identity("site", code),
            origin_zone_id=identity("zone", code), destination_zone_id=identity("zone", f"{code}-reception"),
            standard_transit_minutes=10, inclement_weather_transit_minutes=15)

    directory = {str(row["id"]): row for row in records("INITIAL_USERS") + records("employees")}
    default_user = "EMP-DEMO-EMPLOYEE-01"
    by_name = {label(row, "name"): code for code, row in directory.items()}
    original_roles = {str(row["id"]): row.get("roleId") for row in records("INITIAL_USERS")}

    def user(code, *, fallback=True):
        code = by_name.get(str(code), str(code))
        if code in directory:
            return identity("user", code)
        return identity("user", default_user) if fallback else None

    granted = load_roles().visible_roles
    for code, row in sorted(directory.items()):
        add("users", user_id=user(code), organization_id=org, site_id=site(row), employee_code=code,
            email=f"ifms-{user(code).hex}@example.invalid", full_name=label(row, "name"), masked_phone="******0000",
            encrypted_phone_payload="DEMO-NO-PHONE", department=label(row, "department", label(row, "dept", "Operations")),
            presence_status="AVAILABLE", is_active=status(row, default="ACTIVE") == "ACTIVE")
    permissions = sorted(set().union(*(scope.collections for _, scope in granted.values())))
    for key in permissions:
        add("permissions", permission_id=identity("permission", key), permission_code=f"read:{key}",
            description=f"Read authorized demo {key} records")
    for key, (name, scope) in granted.items():
        role_id = identity("role", key)
        add("roles", role_id=role_id, organization_id=org, role_code=key, role_name=name, is_system_role=True)
        for collection in sorted(scope.collections):
            add("role_permissions", role_id=role_id, permission_id=identity("permission", collection))
    for code, row in directory.items():
        key = original_roles.get(code) or "employee"
        if key in granted:
            add("user_roles", user_id=user(code), role_id=identity("role", key), site_id=site(row))

    visitor_ids = set()
    for row in records("visitors"):
        code = str(row["id"])
        visitor_code = label(row, "visitorIdentityId", code)
        visitor_id = identity("visitor", visitor_code)
        if visitor_id not in visitor_ids:
            visitor_ids.add(visitor_id)
            add("visitors", visitor_id=visitor_id, organization_id=org, full_name=label(row, "name", "Demo visitor"),
                masked_phone=f"DEMO-{visitor_id.hex[:18]}", encrypted_phone_payload="DEMO-NO-PHONE",
                company_representation=row.get("company"))
        start = timestamp(row.get("visitDate"), DEMO_TIME)
        add("visitor_passes", pass_id=identity("visitor-pass", code), organization_id=org, site_id=site(row), visitor_id=visitor_id,
            host_user_id=user(row.get("employeeId") or row.get("host")), pass_code=code, verification_flow="OPTICAL_QR",
            hmac_token_hash="DEMO-DISABLED", valid_from=start, valid_until=start + timedelta(days=1),
            gate_ingress_time=timestamp(row.get("entryRecordedAt")), checkout_time=timestamp(row.get("exitRecordedAt")), status=status(row))
    for row in records("gatePasses"):
        code = str(row["id"])
        plate = str(row.get("vehicleNo") or "").strip()[:30]
        add("vehicle_gate_passes", gate_pass_id=identity("gate-pass", code), organization_id=org, site_id=site(row), pass_number=code,
            transport_mode="LOGISTICS_TRUCK" if len(plate) >= 4 else "PEDESTRIAN_WALK_IN", vehicle_number=plate if len(plate) >= 4 else None,
            driver_name="Demo driver", ingress_time=timestamp(row.get("entryRecordedAt")), egress_time=timestamp(row.get("exitRecordedAt")),
            status=status(row), created_at=timestamp(row.get("date"), DEMO_TIME))

    material_codes = set()
    for row in records("materials"):
        code = str(row["id"])
        material_codes.add(code)
        pass_id = identity("material-pass", code)
        add("material_gate_passes", mgp_id=pass_id, organization_id=org, site_id=site(row), pass_number=code,
            pass_type="RGP" if row.get("type") == "outward" else "NRGP", movement_context="INTERNAL_TRANSFER",
            document_type="STOCK_TRANSFER_NOTE", supporting_document_url=f"https://example.invalid/materials/{code}",
            initiator_user_id=user(row.get("employeeId")), vendor_consignee_name=label(row, "vendor", "Demo stores"),
            overall_status=status(row), created_at=timestamp(row.get("dispatchDate"), DEMO_TIME))
        add("material_items", item_id=identity("material-item", code), mgp_id=pass_id, item_name=label(row, "description")[:200],
            quantity_dispatched=number(row.get("qty")), unit_of_measure="each", item_status=status(row))
    for row in records("inventory"):
        code = str(row["id"])
        key, quantity = identity("stock", code), number(row.get("quantityOnHand"), 0)
        add("inventory_items", inventory_item_id=key, site_id=site(row), sku=label(row, "sku", code), item_name=label(row, "name"),
            category=label(row, "category", "Spares"), storage_location=label(row, "location", "Demo stores"), quantity_on_hand=quantity,
            reorder_level=number(row.get("reorderLevel"), 0), unit_of_measure=label(row, "unit", "each"))
        if quantity:
            material = row.get("materialId")
            add("inventory_movements", movement_id=identity("stock-movement", code), inventory_item_id=key,
                material_item_id=identity("material-item", material) if material in material_codes else None,
                quantity_change=quantity, movement_type="OPENING_RECEIPT", recorded_at=DEMO_TIME)

    companies = {label(row, "company", label(row, "name")) for row in records("contractors") + records("contractorCompanies")}
    companies |= {label(row, "contractor", "Demo contractor") for row in records("permits")}
    for company in sorted(companies):
        contractor_id = identity("contractor", company)
        add("contractors", contractor_id=contractor_id, organization_id=org, company_name=company[:200],
            license_registration_number=f"DEMO-LICENSE-{contractor_id.hex}", agreement_expiry_date=date(2027, 12, 31))
    for row in records("permits"):
        code = str(row["id"])
        key = identity("permit", code)
        start = timestamp(row.get("validFrom") or row.get("date"), DEMO_TIME)
        add("work_permits", permit_id=key, organization_id=org, site_id=site(row), zone_id=zone(row),
            contractor_id=identity("contractor", label(row, "contractor", "Demo contractor")), permit_code=code,
            permit_type=label(row, "type", "Inspection")[:50], status=status(row), valid_from=start, valid_until=start + timedelta(hours=8),
            jsa_document_url=f"https://example.invalid/permits/{code}", worksite_qr_code=f"DEMO-DISABLED-{code}")
        add("permit_gas_logs", gas_log_id=identity("gas", code), permit_id=key, tested_by_user_id=user("Priya Nandan"),
            oxygen_percentage=Decimal("20.90"), combustible_lel_percentage=0, h2s_ppm=0, co_ppm=0,
            is_atmosphere_safe=True, recorded_at=start)
        add("permit_loto_records", loto_id=identity("loto", code), permit_id=key, isolation_point="Demo equipment isolator",
            lockout_padlock_serial=f"DEMO-LOCK-{code}", zero_energy_verified=True, applied_by_user_id=user("Aditya Rao"), applied_at=start)

    route_codes = set()
    for row in records("routes"):
        code = str(row["id"])
        route_codes.add(code)
        route_id = identity("route", code)
        add("patrol_routes", route_id=route_id, site_id=site(row), route_name=label(row, "name"), expected_duration_minutes=25)
        for step, point in enumerate(row.get("checkpointsList") or (), 1):
            if not isinstance(point, dict):
                continue
            checkpoint_id = identity("checkpoint", f"{code}/{step}")
            coordinates = Jsonb({"type": "Point", "coordinates": [0, 0]})
            add("patrol_checkpoints", checkpoint_id=checkpoint_id, route_id=route_id, checkpoint_name=label(point, "name")[:100],
                sequence_order=step, nfc_tag_uid="DEMO-DISABLED", qr_fallback_code="DEMO-DISABLED", geo_point=coordinates)
            add("patrol_scans", scan_id=identity("scan", f"{code}/{step}"), checkpoint_id=checkpoint_id,
                guard_user_id=user(row.get("guard") or "Morgan Reed"), scan_method="HARDWARE_NFC", scan_geo_point=coordinates,
                is_geofence_compliant=True, scanned_at=timestamp(point.get("scannedAt"), DEMO_TIME))

    asset_codes = set()
    for row in records("assets"):
        code = str(row["id"])
        asset_codes.add(code)
        add("enterprise_assets", asset_id=identity("asset", code), organization_id=org, site_id=site(row), zone_id=zone(row),
            asset_tag_barcode=code, asset_name=label(row, "name"), category=label(row, "category", "Equipment")[:50],
            serial_number=f"DEMO-SERIAL-{code}", warranty_expiry_date=timestamp(row.get("warrantyExpiry"), DEMO_TIME + timedelta(days=365)).date(),
            assigned_user_id=user(row.get("employeeId") or row.get("custodian"), fallback=False), status=status(row))
    for row in records("serviceTickets"):
        code, asset = str(row["id"]), row.get("assetId")
        add("service_tickets", ticket_id=identity("ticket", code), organization_id=org, site_id=site(row), ticket_code=code,
            requester_user_id=user(row.get("createdBy")), assigned_technician_id=user(row.get("assignee") or "Aditya Rao"),
            category=label(row, "category", "Facilities")[:50], routing_queue="FACILITIES", priority=status(row, "priority", "MEDIUM")[:20],
            issue_description=label(row, "faultDescription", label(row, "title")), status=status(row),
            asset_id=identity("asset", asset) if asset in asset_codes else None, created_at=timestamp(row.get("created"), DEMO_TIME))

    for source, table, key in (("attendance", "employee_attendance", "attendance_id"), ("employeeLeaves", "employee_leaves", "leave_id")):
        for row in records(source):
            start = timestamp(row.get("date" if source == "attendance" else "start"), DEMO_TIME).date()
            end = timestamp(row.get("end"), DEMO_TIME).date() if row.get("end") else start
            dates = {"record_date": start} if source == "attendance" else {"start_date": start, "end_date": max(start, end)}
            add(table, **{key: identity(table, row["id"])}, user_id=user(row.get("employeeId")), status=status(row), **dates)

    for row in records("rooms"):
        code = str(row["id"])
        add("meeting_rooms", room_id=identity("room", code), site_id=site(row), room_code=code, room_name=label(row, "name"),
            floor=label(row, "floor", "Ground"), capacity=max(1, int(number(row.get("capacity")))), status=status(row))
    for row in records("couriers"):
        add("couriers", courier_id=identity("courier", row["id"]), site_id=site(row), tracking_number=label(row, "awbNumber"),
            courier_partner=label(row, "courierPartner"), department=label(row, "department", "Operations"), status=status(row),
            received_at=timestamp(row.get("time"), DEMO_TIME))
    for row in records("facilityPoints"):
        code = str(row["id"])
        add("facility_points", facility_point_id=identity("point", code), site_id=site(row), point_code=code,
            point_name=label(row, "name"), point_kind=label(row, "kind", "Checkpoint"), zone_name=label(row, "zone", "Operations"))
    for row in records("zoneTimings"):
        add("zone_timings", timing_id=identity("timing", row["id"]), site_id=site(row), zone_name=label(row, "name"),
            minutes=max(1, int(number(row.get("minutes")))))
    for row in records("incidents"):
        code = str(row["id"])
        add("security_incidents", incident_id=identity("incident", code), site_id=site(row), incident_code=code,
            incident_type=label(row, "type"), description=label(row, "description"), location=label(row, "location"),
            severity=label(row, "severity", "Low"), status=status(row), occurred_at=timestamp(row.get("time"), DEMO_TIME))
    for row in records("patrolAlerts"):
        route = row.get("routeId")
        add("patrol_alerts", alert_id=identity("patrol-alert", row["id"]), site_id=site(row), alert_type=label(row, "type"),
            route_id=identity("route", route) if route in route_codes else None, severity=label(row, "severity", "Low"),
            status=status(row), raised_at=timestamp(row.get("timestamp"), DEMO_TIME))
    for row in records("sosAlerts"):
        add("sos_alerts", sos_id=identity("sos", row["id"]), site_id=site(row), reason=label(row, "reason"), location=label(row, "location"),
            severity=label(row, "severity", "Low"), status=status(row), raised_at=timestamp(row.get("timestamp"), DEMO_TIME))
    for row in records("shiftHandovers"):
        add("shift_handovers", handover_id=identity("handover", row["id"]), site_id=site(row), shift_name=label(row, "shift", "Day"),
            incoming_guard_user_id=user(row.get("incomingGuard"), fallback=False), supervisor_status=status(row, "supervisorStatus"),
            handed_over_at=timestamp(row.get("timestamp"), DEMO_TIME))
    for index, stamp in enumerate((DEMO_TIME, DEMO_TIME + timedelta(days=10)), 1):
        add("audit_logs", audit_id=index, organization_id=org, actor_user_id=user(default_user),
            event_action="DEMO_SEED", target_entity="organization", record_id=org,
            origin_ip_address="127.0.0.1", cryptographic_hmac="DEMO-DISABLED", created_at=stamp)
    return tables


def initialize_ifms_demo(database, snapshot):
    rows = build_rows(snapshot)
    with database.transaction(write=True) as connection, connection.cursor() as cursor:
        cursor.execute("CREATE SCHEMA IF NOT EXISTS ifms_demo")
        cursor.execute("SET LOCAL search_path = ifms_demo, public")
        cursor.execute(DDL.read_text(encoding="utf-8"))
        for table, records in rows.items():
            columns = tuple(records[0])
            insert = sql.SQL("INSERT INTO {} ({}) VALUES ({}) ON CONFLICT DO NOTHING").format(
                sql.Identifier("ifms_demo", table), sql.SQL(", ").join(map(sql.Identifier, columns)),
                sql.SQL(", ").join(sql.Placeholder() for _ in columns),
            )
            cursor.executemany(insert, (tuple(row[column] for column in columns) for row in records))
