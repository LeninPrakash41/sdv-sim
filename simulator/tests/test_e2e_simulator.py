import os

import pytest
import requests

GATEWAY = os.getenv("GATEWAY_URL", "http://localhost:8080")


def _headers():
    token = os.getenv("ZTNA_TOKEN", "")
    peer = os.getenv("ZTNA_PEER", "clops-ssh-tester")
    if token:
        return {"Authorization": f"Bearer {token}", "X-ZTNA-Peer": peer}
    return {}


@pytest.mark.e2e
def test_gateway_health_and_ecu_status():
    health = requests.get(f"{GATEWAY}/api/health", timeout=5)
    assert health.status_code == 200
    body = health.json()
    assert body["ok"] is True
    assert "state" in body

    ecus = requests.get(f"{GATEWAY}/api/ecus", headers=_headers(), timeout=5)
    assert ecus.status_code == 200
    ecu_data = ecus.json()["ecus"]
    assert "engine" in ecu_data
    assert "adas" in ecu_data
    assert ecu_data["engine"]["ok"] is True
    assert ecu_data["adas"]["ok"] is True


@pytest.mark.e2e
def test_vehicle_state_and_traces():
    resp = requests.post(
        f"{GATEWAY}/api/vehicle/state",
        json={"battery_soc": 85, "gear": "P", "parking_brake": True, "ignition": "ON"},
        headers=_headers(),
        timeout=5,
    )
    assert resp.status_code == 200
    assert resp.json()["ok"] is True

    traces = requests.get(f"{GATEWAY}/api/traces?limit=10", headers=_headers(), timeout=5)
    assert traces.status_code == 200
    assert traces.json()["ok"] is True


@pytest.mark.e2e
def test_remote_diagnostics_uds_and_dtc_lifecycle():
    # UDS 0x22 ReadDataByIdentifier
    uds = requests.post(
        f"{GATEWAY}/api/diagnostics/uds",
        json={"ecu_id": "engine", "sid": "0x22"},
        headers=_headers(),
        timeout=5,
    )
    assert uds.status_code == 200
    assert uds.json()["ok"] is True
    assert uds.json()["active_slot"] in ("A", "B")

    # Inject DTC -> ReadDTC (0x19 0x02) + freeze frame -> Clear DTCs
    inj = requests.post(
        f"{GATEWAY}/api/diagnostics/dtc",
        json={"ecu_id": "engine", "action": "trigger", "code": "P0420"},
        headers=_headers(),
        timeout=5,
    )
    assert inj.status_code == 200
    assert inj.json()["ok"] is True

    diag = requests.get(f"{GATEWAY}/api/diagnostics/dtc", headers=_headers(), timeout=5)
    assert diag.status_code == 200
    body = diag.json()
    assert body["ok"] is True
    assert "freeze_frame" in body
    assert any(d["code"] == "P0420" for d in body["ecus"]["engine"]["dtcs"])

    clr = requests.post(
        f"{GATEWAY}/api/diagnostics/dtc",
        json={"ecu_id": "engine", "action": "clear"},
        headers=_headers(),
        timeout=5,
    )
    assert clr.status_code == 200
    assert clr.json()["ok"] is True


@pytest.mark.e2e
def test_admin_workspace_and_live_report():
    page = requests.get(f"{GATEWAY}/admin", timeout=5)
    assert page.status_code == 200
    assert "ADMIN WORKSPACE" in page.text

    report = requests.get(f"{GATEWAY}/api/admin/report", headers=_headers(), timeout=5)
    assert report.status_code == 200
    body = report.json()
    assert body["ok"] is True
    assert "health" in body
    assert "ecus" in body
    assert "traces" in body
    assert "vehicle_state" in body
