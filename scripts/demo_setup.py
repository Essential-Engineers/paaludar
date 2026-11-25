"""Reset the dev database to a demo state: simulated data, one cloth-bag order in production,
every member's share accepted. Prints the order id for calls and the simulator.

  uv run python scripts/demo_setup.py
"""

from datetime import date

from fastapi.testclient import TestClient

from paaludar.api.main import app
from paaludar.core.money import rupees
from paaludar.seed import seed

if __name__ == "__main__":
    seed()
    c = TestClient(app)
    today = date.today().isoformat()
    oid = c.post("/orders", json={
        "federation_id": "SIM-CLF-01", "buyer": "Simulated Corporate Buyer", "product": "cloth bag",
        "quantity": 10_000, "price_per_piece": rupees(48), "material_per_piece": rupees(18),
        "overhead_total": rupees(20_000), "due": "2026-12-15",
    }).json()["id"]
    c.post(f"/orders/{oid}/quote", json={"daily_wage": rupees(400)})
    c.post(f"/orders/{oid}/split", json={"today": today})
    c.post(f"/orders/{oid}/split/approve", json={"approver": "SIM-CLF-01:office-bearer"})
    for g in ("SIM-SHG-01", "SIM-SHG-02", "SIM-SHG-03", "SIM-SHG-04"):
        c.post(f"/orders/{oid}/groups/{g}/split", json={"leader": f"{g}-M01", "today": today})
    for a in c.get(f"/orders/{oid}").json()["assignments"]:
        c.post(f"/assignments/{a['id']}/respond", json={"accept": a["proposed"]})
    print(f"order {oid} in production; members accepted their shares")
