-- IFMS demo schema derived from the supplied specification. Spatial examples use JSONB coordinates.

CREATE TABLE IF NOT EXISTS parent_organizations (
    parent_org_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    parent_org_code VARCHAR(50) UNIQUE NOT NULL,
    legal_name VARCHAR(250) NOT NULL,
    headquarters_country VARCHAR(100) NOT NULL,
    is_active BOOLEAN DEFAULT TRUE NOT NULL,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP NOT NULL,
    deleted_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS organizations (
    organization_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    parent_org_id UUID REFERENCES parent_organizations(parent_org_id) ON DELETE RESTRICT NOT NULL,
    org_code VARCHAR(50) NOT NULL,
    company_name VARCHAR(250) NOT NULL,
    tax_identifier VARCHAR(100) NOT NULL,
    industry_vertical VARCHAR(100) NOT NULL,
    is_active BOOLEAN DEFAULT TRUE NOT NULL,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP NOT NULL,
    deleted_at TIMESTAMPTZ,
    CONSTRAINT uq_parent_org_code UNIQUE (parent_org_id, org_code)
);

CREATE TABLE IF NOT EXISTS sites (
    site_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID REFERENCES organizations(organization_id) ON DELETE RESTRICT NOT NULL,
    site_code VARCHAR(50) NOT NULL,
    site_name VARCHAR(200) NOT NULL,
    geographic_boundary JSONB,
    timezone VARCHAR(50) DEFAULT 'Asia/Kolkata' NOT NULL,
    reception_desk_phone VARCHAR(30) NOT NULL,
    security_gate_phone VARCHAR(30) NOT NULL,
    is_active BOOLEAN DEFAULT TRUE NOT NULL,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP NOT NULL,
    deleted_at TIMESTAMPTZ,
    CONSTRAINT uq_org_site_code UNIQUE (organization_id, site_code)
);

CREATE TABLE IF NOT EXISTS zones (
    zone_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    site_id UUID REFERENCES sites(site_id) ON DELETE CASCADE NOT NULL,
    zone_code VARCHAR(50) NOT NULL,
    zone_name VARCHAR(150) NOT NULL,
    security_tier INT CHECK (security_tier BETWEEN 1 AND 4) NOT NULL,
    -- 1=Public, 2=General Office, 3=Server Rooms, 4=Dangerous Industrial
    requires_escort BOOLEAN DEFAULT FALSE NOT NULL,
    is_active BOOLEAN DEFAULT TRUE NOT NULL,
    deleted_at TIMESTAMPTZ,
    CONSTRAINT uq_site_zone_code UNIQUE (site_id, zone_code)
);

CREATE TABLE IF NOT EXISTS users (
    user_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID REFERENCES organizations(organization_id) ON DELETE RESTRICT NOT NULL,
    site_id UUID REFERENCES sites(site_id) ON DELETE RESTRICT NOT NULL,
    employee_code VARCHAR(50) NOT NULL,
    email VARCHAR(150) NOT NULL,
    full_name VARCHAR(150) NOT NULL,
    masked_phone VARCHAR(25) NOT NULL, -- e.g. "******4910" for privacy
    encrypted_phone_payload TEXT NOT NULL,
    telephone_extension VARCHAR(10),
    department VARCHAR(100) NOT NULL,
    desk_seating_location VARCHAR(100),
    presence_status VARCHAR(30) DEFAULT 'OFFLINE' NOT NULL,
    -- 'IN_OFFICE', 'IN_MEETING', 'WORKING_REMOTE', 'ON_LEAVE', 'OFFLINE'
    is_active BOOLEAN DEFAULT TRUE NOT NULL,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP NOT NULL,
    deleted_at TIMESTAMPTZ,
    CONSTRAINT uq_org_employee_code UNIQUE (organization_id, employee_code),
    CONSTRAINT uq_org_user_email UNIQUE (organization_id, email)
);

CREATE TABLE IF NOT EXISTS roles (
    role_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID REFERENCES organizations(organization_id) ON DELETE CASCADE NOT NULL,
    role_code VARCHAR(50) NOT NULL,
    role_name VARCHAR(100) NOT NULL,
    is_system_role BOOLEAN DEFAULT FALSE NOT NULL,
    CONSTRAINT uq_org_role_code UNIQUE (organization_id, role_code)
);

CREATE TABLE IF NOT EXISTS permissions (
    permission_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    permission_code VARCHAR(100) UNIQUE NOT NULL,
    description TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS role_permissions (
    role_id UUID REFERENCES roles(role_id) ON DELETE CASCADE NOT NULL,
    permission_id UUID REFERENCES permissions(permission_id) ON DELETE CASCADE NOT NULL,
    PRIMARY KEY (role_id, permission_id)
);

CREATE TABLE IF NOT EXISTS user_roles (
    user_id UUID REFERENCES users(user_id) ON DELETE CASCADE NOT NULL,
    role_id UUID REFERENCES roles(role_id) ON DELETE CASCADE NOT NULL,
    site_id UUID REFERENCES sites(site_id) ON DELETE CASCADE,
    assigned_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP NOT NULL,
    PRIMARY KEY (user_id, role_id, site_id)
);

CREATE TABLE IF NOT EXISTS visitors (
    visitor_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID REFERENCES organizations(organization_id) ON DELETE RESTRICT NOT NULL,
    full_name VARCHAR(150) NOT NULL,
    masked_phone VARCHAR(25) NOT NULL,
    encrypted_phone_payload TEXT NOT NULL,
    email VARCHAR(150),
    company_representation VARCHAR(150),
    masked_gov_id VARCHAR(30),
    encrypted_gov_id_payload TEXT,
    photo_storage_url TEXT,
    is_pii_purged BOOLEAN DEFAULT FALSE NOT NULL,
    pii_purged_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP NOT NULL,
    deleted_at TIMESTAMPTZ,
    CONSTRAINT uq_org_visitor_phone UNIQUE (organization_id, masked_phone)
);

CREATE TABLE IF NOT EXISTS visitor_passes (
    pass_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID REFERENCES organizations(organization_id) ON DELETE RESTRICT NOT NULL,
    site_id UUID REFERENCES sites(site_id) ON DELETE RESTRICT NOT NULL,
    visitor_id UUID REFERENCES visitors(visitor_id) ON DELETE RESTRICT NOT NULL,
    host_user_id UUID REFERENCES users(user_id) ON DELETE RESTRICT NOT NULL,
    pass_code VARCHAR(100) UNIQUE NOT NULL,
    verification_flow VARCHAR(30) NOT NULL, -- 'OPTICAL_QR', 'DAILY_OTP', 'MOBILE_WALLET'
    wallet_pass_type VARCHAR(30),          -- 'APPLE_WALLET', 'GOOGLE_WALLET'
    wallet_push_token TEXT,
    hmac_token_hash VARCHAR(128) NOT NULL,
    daily_otp VARCHAR(6),
    valid_from TIMESTAMPTZ NOT NULL,
    valid_until TIMESTAMPTZ NOT NULL,
    gate_ingress_time TIMESTAMPTZ,
    front_office_arrival_time TIMESTAMPTZ,
    transit_overdue_alert_triggered BOOLEAN DEFAULT FALSE NOT NULL,
    checkout_time TIMESTAMPTZ,
    status VARCHAR(30) DEFAULT 'SCHEDULED' NOT NULL,
    guest_wifi_username VARCHAR(100),
    guest_wifi_password VARCHAR(100),
    execution_snapshot JSONB,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP NOT NULL,
    deleted_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS campus_transit_sla_matrices (
    sla_matrix_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    site_id UUID REFERENCES sites(site_id) ON DELETE CASCADE NOT NULL,
    origin_zone_id UUID REFERENCES zones(zone_id) ON DELETE CASCADE NOT NULL,
    destination_zone_id UUID REFERENCES zones(zone_id) ON DELETE CASCADE NOT NULL,
    standard_transit_minutes INT NOT NULL,
    inclement_weather_transit_minutes INT NOT NULL,
    CONSTRAINT uq_site_transit_pair UNIQUE (site_id, origin_zone_id, destination_zone_id)
);

CREATE TABLE IF NOT EXISTS vehicle_gate_passes (
    gate_pass_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID REFERENCES organizations(organization_id) ON DELETE RESTRICT NOT NULL,
    site_id UUID REFERENCES sites(site_id) ON DELETE RESTRICT NOT NULL,
    pass_number VARCHAR(100) UNIQUE NOT NULL,
    transport_mode VARCHAR(40) NOT NULL,
    -- 'PEDESTRIAN_WALK_IN', 'COMMERCIAL_RIDESHARE_CAB', 'PERSONAL_VEHICLE', 'LOGISTICS_TRUCK'
    vehicle_number VARCHAR(30),
    vehicle_classification VARCHAR(30), -- 'TWO_WHEELER', 'FOUR_WHEELER', 'HEAVY_COMMERCIAL'
    driver_name VARCHAR(150) NOT NULL,
    driver_contact VARCHAR(25),
    is_interview_candidate BOOLEAN DEFAULT FALSE NOT NULL,
    candidate_printable_pass_generated BOOLEAN DEFAULT FALSE NOT NULL,
    assigned_parking_bay VARCHAR(50),
    anpr_snapshot_url TEXT,
    ingress_officer_id UUID REFERENCES users(user_id) ON DELETE RESTRICT,
    ingress_time TIMESTAMPTZ,
    egress_officer_id UUID REFERENCES users(user_id) ON DELETE RESTRICT,
    egress_time TIMESTAMPTZ,
    status VARCHAR(30) DEFAULT 'ISSUED' NOT NULL,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT chk_vehicle_transport_logic CHECK (
        (transport_mode IN ('PERSONAL_VEHICLE', 'LOGISTICS_TRUCK') AND vehicle_number IS NOT NULL AND LENGTH(TRIM(vehicle_number)) >= 4) OR
        (transport_mode IN ('PEDESTRIAN_WALK_IN', 'COMMERCIAL_RIDESHARE_CAB') AND vehicle_number IS NULL)
    )
);

CREATE TABLE IF NOT EXISTS material_gate_passes (
    mgp_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID REFERENCES organizations(organization_id) ON DELETE RESTRICT NOT NULL,
    site_id UUID REFERENCES sites(site_id) ON DELETE RESTRICT NOT NULL,
    pass_number VARCHAR(100) UNIQUE NOT NULL,
    pass_type VARCHAR(20) NOT NULL, -- 'RGP' (Returnable), 'NRGP' (Non-Returnable)
    movement_context VARCHAR(50) NOT NULL,
    -- 'COMMERCIAL_SALE_DISPOSAL', 'VENDOR_REPAIR_MAINTENANCE', 'INTERNAL_TRANSFER', 'CLIENT_LOAN'
    document_type VARCHAR(50) NOT NULL,
    -- 'COMMERCIAL_TAX_INVOICE', 'INTERNAL_DELIVERY_CHALLAN', 'STOCK_TRANSFER_NOTE'
    supporting_document_url TEXT NOT NULL,
    initiator_user_id UUID REFERENCES users(user_id) ON DELETE RESTRICT NOT NULL,
    vendor_consignee_name VARCHAR(200) NOT NULL,
    carrier_vehicle_number VARCHAR(30),
    expected_return_date TIMESTAMPTZ,
    overall_status VARCHAR(30) DEFAULT 'DRAFT' NOT NULL,
    -- 'DRAFT', 'SUBMITTED', 'APPROVED', 'DISPATCHED', 'PARTIALLY_RETURNED', 'CLOSED'
    security_out_officer_id UUID REFERENCES users(user_id) ON DELETE RESTRICT,
    security_out_timestamp TIMESTAMPTZ,
    execution_snapshot JSONB,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP NOT NULL,
    deleted_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS material_items (
    item_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    mgp_id UUID REFERENCES material_gate_passes(mgp_id) ON DELETE CASCADE NOT NULL,
    item_name VARCHAR(200) NOT NULL,
    serial_number VARCHAR(100),
    is_under_warranty BOOLEAN DEFAULT FALSE NOT NULL,
    warranty_expiry_date DATE,
    warranty_service_center VARCHAR(150),
    asset_photograph_url TEXT,
    quantity_dispatched NUMERIC(10, 2) NOT NULL,
    quantity_returned NUMERIC(10, 2) DEFAULT 0.00 NOT NULL,
    unit_of_measure VARCHAR(20) NOT NULL,
    item_status VARCHAR(30) DEFAULT 'DISPATCHED' NOT NULL,
    -- 'DISPATCHED', 'PARTIALLY_RETURNED', 'FULLY_RETURNED', 'DISPOSED_SCRAP'
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS contractors (
    contractor_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID REFERENCES organizations(organization_id) ON DELETE CASCADE NOT NULL,
    company_name VARCHAR(200) NOT NULL,
    license_registration_number VARCHAR(100) NOT NULL,
    agreement_expiry_date DATE NOT NULL,
    is_blacklisted BOOLEAN DEFAULT FALSE NOT NULL,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP NOT NULL,
    deleted_at TIMESTAMPTZ,
    CONSTRAINT uq_org_contractor_code UNIQUE (organization_id, license_registration_number)
);

CREATE TABLE IF NOT EXISTS work_permits (
    permit_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID REFERENCES organizations(organization_id) ON DELETE RESTRICT NOT NULL,
    site_id UUID REFERENCES sites(site_id) ON DELETE RESTRICT NOT NULL,
    zone_id UUID REFERENCES zones(zone_id) ON DELETE RESTRICT NOT NULL,
    contractor_id UUID REFERENCES contractors(contractor_id) ON DELETE RESTRICT NOT NULL,
    permit_code VARCHAR(100) UNIQUE NOT NULL,
    permit_type VARCHAR(50) NOT NULL,
    -- 'HOT_WORK', 'CONFINED_SPACE', 'HEIGHT_WORK', 'ELECTRICAL_LOTO', 'EXCAVATION'
    status VARCHAR(30) DEFAULT 'DRAFT' NOT NULL,
    valid_from TIMESTAMPTZ NOT NULL,
    valid_until TIMESTAMPTZ NOT NULL,
    jsa_document_url TEXT NOT NULL,
    safety_officer_user_id UUID REFERENCES users(user_id) ON DELETE RESTRICT,
    worksite_qr_code VARCHAR(128) UNIQUE NOT NULL,
    execution_snapshot JSONB,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP NOT NULL,
    deleted_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS permit_gas_logs (
    gas_log_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    permit_id UUID REFERENCES work_permits(permit_id) ON DELETE CASCADE NOT NULL,
    tested_by_user_id UUID REFERENCES users(user_id) ON DELETE RESTRICT NOT NULL,
    oxygen_percentage NUMERIC(4, 2) NOT NULL,
    combustible_lel_percentage NUMERIC(4, 2) NOT NULL,
    h2s_ppm NUMERIC(5, 2) NOT NULL,
    co_ppm NUMERIC(5, 2) NOT NULL,
    is_atmosphere_safe BOOLEAN NOT NULL,
    recorded_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS permit_loto_records (
    loto_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    permit_id UUID REFERENCES work_permits(permit_id) ON DELETE CASCADE NOT NULL,
    isolation_point VARCHAR(100) NOT NULL,
    lockout_padlock_serial VARCHAR(100) NOT NULL,
    zero_energy_verified BOOLEAN DEFAULT FALSE NOT NULL,
    applied_by_user_id UUID REFERENCES users(user_id) ON DELETE RESTRICT NOT NULL,
    applied_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP NOT NULL,
    deisolated_at TIMESTAMPTZ,
    deisolated_by_user_id UUID REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS patrol_routes (
    route_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    site_id UUID REFERENCES sites(site_id) ON DELETE CASCADE NOT NULL,
    route_name VARCHAR(150) NOT NULL,
    expected_duration_minutes INT NOT NULL,
    is_active BOOLEAN DEFAULT TRUE NOT NULL,
    deleted_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS patrol_checkpoints (
    checkpoint_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    route_id UUID REFERENCES patrol_routes(route_id) ON DELETE CASCADE NOT NULL,
    checkpoint_name VARCHAR(100) NOT NULL,
    sequence_order INT NOT NULL,
    nfc_tag_uid VARCHAR(100) NOT NULL,
    qr_fallback_code VARCHAR(128) NOT NULL,
    geo_point JSONB NOT NULL,
    geofence_radius_meters INT DEFAULT 15 NOT NULL,
    CONSTRAINT uq_patrol_route_seq UNIQUE (route_id, sequence_order)
);

CREATE TABLE IF NOT EXISTS patrol_scans (
    scan_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    checkpoint_id UUID REFERENCES patrol_checkpoints(checkpoint_id) ON DELETE RESTRICT NOT NULL,
    guard_user_id UUID REFERENCES users(user_id) ON DELETE RESTRICT NOT NULL,
    scan_method VARCHAR(30) NOT NULL, -- 'HARDWARE_NFC', 'OPTICAL_QR_FALLBACK'
    scan_geo_point JSONB NOT NULL,
    is_geofence_compliant BOOLEAN NOT NULL,
    anomaly_detected BOOLEAN DEFAULT FALSE NOT NULL,
    anomaly_notes TEXT,
    anomaly_photo_url TEXT,
    scanned_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS enterprise_assets (
    asset_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID REFERENCES organizations(organization_id) ON DELETE RESTRICT NOT NULL,
    site_id UUID REFERENCES sites(site_id) ON DELETE RESTRICT NOT NULL,
    zone_id UUID REFERENCES zones(zone_id) ON DELETE RESTRICT NOT NULL,
    asset_tag_barcode VARCHAR(100) NOT NULL,
    asset_name VARCHAR(200) NOT NULL,
    category VARCHAR(50) NOT NULL,
    serial_number VARCHAR(100) NOT NULL,
    warranty_expiry_date DATE NOT NULL,
    antivirus_active BOOLEAN DEFAULT TRUE NOT NULL,
    assigned_user_id UUID REFERENCES users(user_id) ON DELETE SET NULL,
    status VARCHAR(30) DEFAULT 'IN_STORE' NOT NULL,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP NOT NULL,
    deleted_at TIMESTAMPTZ,
    CONSTRAINT uq_org_asset_barcode UNIQUE (organization_id, asset_tag_barcode)
);

CREATE TABLE IF NOT EXISTS service_tickets (
    ticket_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID REFERENCES organizations(organization_id) ON DELETE RESTRICT NOT NULL,
    site_id UUID REFERENCES sites(site_id) ON DELETE RESTRICT NOT NULL,
    ticket_code VARCHAR(50) UNIQUE NOT NULL,
    requester_user_id UUID REFERENCES users(user_id) ON DELETE RESTRICT NOT NULL,
    assigned_technician_id UUID REFERENCES users(user_id) ON DELETE SET NULL,
    category VARCHAR(50) NOT NULL,
    -- 'ELECTRICAL', 'HVAC_TEMPERATURE', 'PLUMBING', 'IT_PERIPHERAL', 'ERGONOMIC_FURNITURE', 'HOUSEKEEPING'
    routing_queue VARCHAR(50) NOT NULL,
    -- 'IT_ADMINISTRATION', 'HOUSEKEEPING', 'CARPENTER_FACILITIES'
    priority VARCHAR(20) DEFAULT 'MEDIUM' NOT NULL,
    issue_description TEXT NOT NULL,
    evidence_photo_url TEXT,
    asset_id UUID REFERENCES enterprise_assets(asset_id) ON DELETE SET NULL,
    status VARCHAR(30) DEFAULT 'OPEN' NOT NULL,
    -- 'OPEN', 'IN_PROGRESS', 'PENDING_VERIFICATION', 'CLOSED_VERIFIED', 'CLOSED_AUTO'
    close_out_otp VARCHAR(6),
    auto_closure_deadline TIMESTAMPTZ,
    csat_rating INT CHECK (csat_rating BETWEEN 1 AND 5),
    resolved_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP NOT NULL,
    deleted_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS audit_logs (
    audit_id BIGSERIAL,
    organization_id UUID NOT NULL,
    actor_user_id UUID,
    event_action VARCHAR(50) NOT NULL,
    target_entity VARCHAR(100) NOT NULL,
    record_id UUID NOT NULL,
    origin_ip_address INET NOT NULL,
    state_delta_before JSONB,
    state_delta_after JSONB,
    cryptographic_hmac VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP NOT NULL,
    PRIMARY KEY (audit_id, created_at)
) PARTITION BY RANGE (created_at);

CREATE TABLE IF NOT EXISTS audit_logs_2026_m11 PARTITION OF audit_logs
    FOR VALUES FROM ('2026-11-01 00:00:00+00') TO ('2026-12-01 00:00:00+00');

CREATE TABLE IF NOT EXISTS audit_logs_2026_m12 PARTITION OF audit_logs
    FOR VALUES FROM ('2026-12-01 00:00:00+00') TO ('2027-01-01 00:00:00+00');

CREATE TABLE IF NOT EXISTS inventory_items (
    inventory_item_id uuid PRIMARY KEY,
    site_id uuid NOT NULL REFERENCES sites(site_id),
    sku text NOT NULL,
    item_name text NOT NULL,
    category text NOT NULL,
    storage_location text NOT NULL,
    quantity_on_hand numeric NOT NULL CHECK (quantity_on_hand >= 0),
    reorder_level numeric NOT NULL CHECK (reorder_level >= 0),
    unit_of_measure text NOT NULL,
    UNIQUE (site_id, sku)
);

CREATE TABLE IF NOT EXISTS inventory_movements (
    movement_id uuid PRIMARY KEY,
    inventory_item_id uuid NOT NULL REFERENCES inventory_items(inventory_item_id),
    material_item_id uuid REFERENCES material_items(item_id),
    quantity_change numeric NOT NULL CHECK (quantity_change <> 0),
    movement_type text NOT NULL,
    recorded_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS meeting_rooms (
    room_id uuid PRIMARY KEY, site_id uuid NOT NULL REFERENCES sites(site_id),
    room_code text UNIQUE NOT NULL, room_name text NOT NULL, floor text NOT NULL,
    capacity integer NOT NULL CHECK (capacity > 0), status text NOT NULL
);

CREATE TABLE IF NOT EXISTS couriers (
    courier_id uuid PRIMARY KEY, site_id uuid NOT NULL REFERENCES sites(site_id),
    tracking_number text NOT NULL, courier_partner text NOT NULL, department text NOT NULL,
    status text NOT NULL, received_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS employee_attendance (
    attendance_id uuid PRIMARY KEY, user_id uuid NOT NULL REFERENCES users(user_id),
    record_date date NOT NULL, status text NOT NULL
);

CREATE TABLE IF NOT EXISTS employee_leaves (
    leave_id uuid PRIMARY KEY, user_id uuid NOT NULL REFERENCES users(user_id),
    start_date date NOT NULL, end_date date NOT NULL, status text NOT NULL,
    CHECK (end_date >= start_date)
);

CREATE TABLE IF NOT EXISTS facility_points (
    facility_point_id uuid PRIMARY KEY, site_id uuid NOT NULL REFERENCES sites(site_id),
    point_code text UNIQUE NOT NULL, point_name text NOT NULL, point_kind text NOT NULL, zone_name text NOT NULL
);

CREATE TABLE IF NOT EXISTS zone_timings (
    timing_id uuid PRIMARY KEY, site_id uuid NOT NULL REFERENCES sites(site_id),
    zone_name text NOT NULL, minutes integer NOT NULL CHECK (minutes > 0)
);

CREATE TABLE IF NOT EXISTS security_incidents (
    incident_id uuid PRIMARY KEY, site_id uuid NOT NULL REFERENCES sites(site_id),
    incident_code text UNIQUE NOT NULL, incident_type text NOT NULL, description text NOT NULL,
    location text NOT NULL, severity text NOT NULL, status text NOT NULL, occurred_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS patrol_alerts (
    alert_id uuid PRIMARY KEY, site_id uuid NOT NULL REFERENCES sites(site_id),
    route_id uuid REFERENCES patrol_routes(route_id), alert_type text NOT NULL,
    severity text NOT NULL, status text NOT NULL, raised_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS sos_alerts (
    sos_id uuid PRIMARY KEY, site_id uuid NOT NULL REFERENCES sites(site_id),
    reason text NOT NULL, location text NOT NULL, severity text NOT NULL,
    status text NOT NULL, raised_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS shift_handovers (
    handover_id uuid PRIMARY KEY, site_id uuid NOT NULL REFERENCES sites(site_id),
    incoming_guard_user_id uuid REFERENCES users(user_id), shift_name text NOT NULL,
    supervisor_status text NOT NULL, handed_over_at timestamptz NOT NULL
);
