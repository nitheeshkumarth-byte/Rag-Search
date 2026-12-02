"""Create fixed synthetic examples for recognized missing-data searches."""

from datetime import timedelta


SAMPLE_TYPES = {
    "guards_on_duty": ("shiftHandovers", "Create a roster with two synthetic guards on duty."),
    "expired_gate_pass_exits": ("gatePasses", "Create an expired sample gate pass with a logged entry and no exit."),
    "lounge_presence": ("visitors", "Create a sample visitor marked as waiting in the reception lounge."),
    "unloading_vehicles": ("gatePasses", "Create a sample vehicle entry recorded for unloading."),
    "unloading_vehicle_exits": ("gatePasses", "Create a sample vehicle that exited after unloading."),
}
DEMO_WRITERS = frozenset({"site-admin", "super-admin"})


def create_sample(search, scope, kind, request_id):
    collection, _ = SAMPLE_TYPES[kind]
    now = search.now()
    as_of = now if now.tzinfo else now.astimezone()
    stamp = as_of.isoformat()
    day = as_of.date().isoformat()
    suffix = request_id.upper()
    if kind == "guards_on_duty":
        row = {"id": f"SH-SAMPLE-{suffix}", "shift": "Sample guard duty roster", "timestamp": stamp,
               "supervisorStatus": "reviewed", "onDutyGuards": ["SAMPLE-GUARD-1", "SAMPLE-GUARD-2"],
               "dutyEndsAt": (as_of + timedelta(hours=1)).isoformat()}
    elif kind == "lounge_presence":
        row = {"id": f"VIS-SAMPLE-{suffix}", "name": "Sample lounge visitor", "status": "checked-in",
               "visitDate": day, "registrationPoint": "reception", "entryRecordedAt": stamp,
               "exitRecordedAt": None, "loungeStatus": "waiting", "loungeUpdatedAt": stamp}
    elif kind in {"unloading_vehicles", "unloading_vehicle_exits"}:
        row = {"id": f"GP-SAMPLE-{suffix}", "name": "Sample unloading vehicle", "type": "Vehicle pass",
               "status": "approved", "date": day, "vehicleNo": f"SAMPLE {suffix}", "materialTransit": True,
               "entryPurpose": "unloading", "entryRecordedAt": stamp}
        if kind == "unloading_vehicle_exits":
            row.update(status="completed", entryRecordedAt=(as_of - timedelta(hours=1)).isoformat(),
                       unloadingCompletedAt=(as_of - timedelta(minutes=15)).isoformat(), exitRecordedAt=stamp)
    else:
        row = {"id": f"GP-SAMPLE-{suffix}", "name": "Sample expired gate pass", "type": "Vehicle pass",
               "status": "expired", "date": day, "entryRecordedAt": (as_of - timedelta(hours=2)).isoformat(),
               "validUntil": (as_of - timedelta(hours=1)).isoformat(), "exitRecordedAt": None}
    row.update({search.workplace_field: search.workplace_id, "siteId": "main", "postId": "north-gate", "synthetic": True})
    if (not search.demo_catalog or scope.aggregate_only or collection not in scope.collections
            or collection not in search.projection or not scope.permits_record(collection, row)):
        raise PermissionError("This role cannot create the sample record.")
    search.add_record_if_missing(collection, row)
    return row["id"]
