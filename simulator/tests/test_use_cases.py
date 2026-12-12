import base64
import hashlib
import hmac
import importlib
import json
import sys
import time
from unittest.mock import MagicMock, patch

import pytest

from conftest import make_test_keypair


def _load_ecu(monkeypatch, pub_b64, vin="VIN_SIM_0001", ecu_id="engine"):
    monkeypatch.setenv("VEHICLE_ID", vin)
    monkeypatch.setenv("ECU_ID", ecu_id)
    monkeypatch.setenv("OTA_PUBLIC_KEY", pub_b64)
    sys.modules.pop("ecu_app", None)
    with patch("can_bus.CanRPC", return_value=MagicMock()):
        return importlib.import_module("ecu_app")


def _make_agent(tmp_path):
    import ota_agent

    with (
        patch.object(ota_agent, "ControlPlaneClient", return_value=MagicMock()),
        patch.object(ota_agent, "OTAEventListener", return_value=MagicMock()),
        patch.object(ota_agent, "ArtifactDownloader", return_value=MagicMock()),
        patch.object(ota_agent.threading, "Thread", return_value=MagicMock()),
    ):
        can_mock = MagicMock()
        agent = ota_agent.OTAAgent("VIN_USECASE_01", can_mock)
        agent.storage_path = str(tmp_path / "ota_state.json")
        return agent, ota_agent, can_mock


@pytest.mark.unit
def test_anti_rollback_blocks_downgrade_attempt(monkeypatch):
    _, pub_b64 = make_test_keypair()
    ecu = _load_ecu(monkeypatch, pub_b64)

    res = ecu.handle_rpc("enter_programming", {"target_version": "0.9.0", "expected_size": 128})
    assert not res["ok"]
    assert "Rollback attack blocked" in res["error"]
    assert any(d["code"] == "U0426_ROLLBACK" for d in ecu.dtcs)


@pytest.mark.unit
def test_multi_ecu_atomic_rollback_on_second_ecu_failure(tmp_path):
    agent, ota_agent, can_mock = _make_agent(tmp_path)
    agent.artifacts_map = {"engine": b"E" * 64, "adas": b"A" * 64}
    can_mock.receive.return_value = {"ok": True}

    with patch.object(agent, "flash_ecu", side_effect=[True, False]):
        agent.handle_installing()

    assert agent.state == ota_agent.STATES["ROLLED_BACK"]
    # Verify rollback RPC was sent to engine (0x100) after adas failed
    rollback_calls = [c for c in can_mock.send.call_args_list if c.args[1] == "rollback"]
    assert len(rollback_calls) == 1
    assert rollback_calls[0].args[0] == 0x100


@pytest.mark.unit
def test_sota_drivable_vs_fota_non_drivable_preconditions(tmp_path):
    agent, ota_agent, _ = _make_agent(tmp_path)
    agent.state = ota_agent.STATES["WAITING_FOR_APPROVAL"]
    agent.set_vehicle_state({"battery_soc": 60, "gear": "D", "parking_brake": False, "ignition": "RUN"})

    # SOTA (drivable) allowed while driving
    agent.manifest = {"policy": {"update_type": "SOTA", "min_battery_soc": 20, "requires_parked": False}}
    ok, _ = agent.approve_update()
    assert ok

    # Reset and test FOTA (non-drivable) blocked while driving
    agent.user_approved = False
    agent.manifest = {
        "policy": {
            "update_type": "FOTA",
            "min_battery_soc": 20,
            "required_gear": "P",
            "requires_parking_brake": True,
        }
    }
    ok, reason = agent.approve_update()
    assert not ok
    assert "Gear must be in P" in reason


@pytest.mark.unit
def test_schedule_update_sets_timestamp(tmp_path):
    agent, ota_agent, _ = _make_agent(tmp_path)
    agent.state = ota_agent.STATES["WAITING_FOR_APPROVAL"]
    target_ts = time.time() + 3600
    ok, msg = agent.schedule_update(target_ts)
    assert ok
    assert msg == "Scheduled"
    assert agent.scheduled_at == target_ts


@pytest.mark.unit
def test_fod_certificate_activation_expiry_and_vin_binding(monkeypatch):
    priv, pub_b64 = make_test_keypair()
    ecu = _load_ecu(monkeypatch, pub_b64, vin="VIN_SIM_0001", ecu_id="engine")

    def sign_cert(cert):
        return base64.b64encode(priv.sign(json.dumps(cert, sort_keys=True).encode())).decode()

    # 1. Valid FoD certificate
    valid_cert = {
        "feature_id": "ACCELERATION_BOOST",
        "vehicle_id": "VIN_SIM_0001",
        "ecu_id": "engine",
        "expires_at": time.time() + 3600,
        "tier": "subscription",
    }
    res = ecu.handle_rpc("activate_feature", {"certificate": valid_cert, "signature": sign_cert(valid_cert)})
    assert res["ok"]
    assert ecu.features["ACCELERATION_BOOST"]["enabled"] is True

    # 2. Expired certificate
    expired_cert = {**valid_cert, "feature_id": "TRACK_MODE", "expires_at": time.time() - 10}
    res_exp = ecu.handle_rpc("activate_feature", {"certificate": expired_cert, "signature": sign_cert(expired_cert)})
    assert not res_exp["ok"]
    assert "Expired" in res_exp["error"]

    # 3. Wrong VIN binding
    wrong_vin = {**valid_cert, "vehicle_id": "VIN_OTHER_9999"}
    res_vin = ecu.handle_rpc("activate_feature", {"certificate": wrong_vin, "signature": sign_cert(wrong_vin)})
    assert not res_vin["ok"]
    assert "binding" in res_vin["error"]


@pytest.mark.unit
def test_uds_diagnostics_and_security_access(monkeypatch):
    _, pub_b64 = make_test_keypair()
    ecu = _load_ecu(monkeypatch, pub_b64)

    # Read SW version (0x22)
    did = ecu.handle_rpc("uds_request", {"sid": "0x22"})
    assert did["ok"]
    assert did["active_version"] == "1.0.0"

    # SecurityAccess Seed-Key (0x27)
    seed_resp = ecu.handle_rpc("uds_request", {"sid": "0x27", "sub": "0x01"})
    assert seed_resp["ok"]
    bad_key = ecu.handle_rpc("uds_request", {"sid": "0x27", "sub": "0x02", "key": "wrong"})
    assert not bad_key["ok"]
    assert "0x35" in bad_key["error"]

    seed2 = ecu.handle_rpc("uds_request", {"sid": "0x27", "sub": "0x01"})["seed"]
    good_key = hmac.new(ecu.UDS_SEC_KEY, seed2.encode(), hashlib.sha256).hexdigest()
    unlock = ecu.handle_rpc("uds_request", {"sid": "0x27", "sub": "0x02", "key": good_key})
    assert unlock["ok"]
    assert unlock["unlocked"] is True

    # Trigger DTC, ReadDTC (0x19 0x02), ClearDTC
    ecu.handle_rpc("trigger_dtc", {"code": "P0300", "description": "Misfire"})
    dtcs_resp = ecu.handle_rpc("uds_request", {"sid": "0x19", "sub": "0x02"})
    assert dtcs_resp["ok"]
    assert any(d["code"] == "P0300" for d in dtcs_resp["dtcs"])
    assert ecu.handle_rpc("clear_dtcs", {})["ok"]
    assert ecu.handle_rpc("uds_request", {"sid": "0x19", "sub": "0x02"})["count"] == 0
