"""Search-safe employee, asset, and stock fixtures for the IFMS demo."""

from .collection_samples import SCENARIOS
from .site_sample import sample_users


def register_samples():
    return {
        "employees": [
            dict(id=user["id"], employeeId=user["id"], name=user["name"], department=user["dept"],
                 jobTitle=user["role"], status=user["status"])
            for user in sample_users()
        ],
        "assets": [
            dict(id="AST-DEMO-001", name="Loading bay roller door", category="Access equipment", department="Facilities",
                 location="North loading bay", status="in repair", technicianId="DEMO-TECHNICIAN"),
        ] + [
            dict(id=f"AST-BATCH-{index:03}", name=equipment.capitalize(), category="Workplace equipment",
                 department="Facilities", location=location, status="in use", warrantyExpiry="2027-10-01",
                 employeeId="EMP-DEMO-EMPLOYEE-01" if index % 2 else "EMP-DEMO-EMPLOYEE-02",
                 technicianId="DEMO-TECHNICIAN" if index % 2 else "DEMO-TECHNICIAN-OTHER")
            for index, (location, equipment, *_) in enumerate(SCENARIOS, 1)
        ],
        "inventory": [
            dict(id=f"INV-BATCH-{index:03}", name=f"Replacement {equipment} kit", sku=f"SKU-BATCH-{index:03}",
                 category="Maintenance spares", location=f"Stores bin B-{index:02}", quantityOnHand=2 * index - 1,
                 reorderLevel=5, unit="kit", materialId=f"MAT-BATCH-{index:03}",
                 status="low stock" if 2 * index - 1 < 5 else "in stock")
            for index, (_, equipment, *_) in enumerate(SCENARIOS, 1)
        ],
    }
