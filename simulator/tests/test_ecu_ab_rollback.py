import base64
import hashlib
import importlib
import sys
from unittest.mock import MagicMock, patch

import pytest

from conftest import make_test_keypair


def _load_ecu_app(monkeypatch, pub_b64):
    monkeypatch.setenv("ECU_ID", "engine")
    monkeypatch.setenv("OTA_PUBLIC_KEY", pub_b64)
    sys.modules.pop("ecu_app", None)
    with patch("can_bus.CanRPC", return_value=MagicMock()):
        return importlib.import_module("ecu_app")


@pytest.mark.unit
def test_ecu_ab_flash_and_slot_swap(monkeypatch):
    priv, pub_b64 = make_test_keypair()
    ecu = _load_ecu_app(monkeypatch, pub_b64)

    fw = b"B" * 1024
    sha = hashlib.sha256(fw).hexdigest()
    sig = base64.b64encode(priv.sign(sha.encode())).decode()

    assert ecu.handle_rpc(
        "enter_programming",
        {"expected_size": len(fw), "expected_sha256": sha, "expected_signature": sig},
    )["ok"]

    for off in range(0, len(fw), 512):
        assert ecu.handle_rpc(
            "write_block",
            {"offset": off, "block_b64": base64.b64encode(fw[off : off + 512]).decode()},
        )["ok"]

    assert ecu.handle_rpc("verify", {})["ok"]
    assert ecu.handle_rpc("activate", {"simulate_failure": False})["ok"]
    assert ecu.handle_rpc("confirm", {"version": "2.1.0"})["ok"]

    status = ecu.handle_rpc("get_status", {})
    assert status["ok"]
    assert status["slots"]["current"] == "B"
    assert status["versions"]["B"] == "2.1.0"


@pytest.mark.unit
def test_ecu_boot_loop_triggers_rollback(monkeypatch):
    priv, pub_b64 = make_test_keypair()
    ecu = _load_ecu_app(monkeypatch, pub_b64)

    fw = b"C" * 512
    sha = hashlib.sha256(fw).hexdigest()
    sig = base64.b64encode(priv.sign(sha.encode())).decode()

    ecu.handle_rpc(
        "enter_programming",
        {"expected_size": len(fw), "expected_sha256": sha, "expected_signature": sig},
    )
    ecu.handle_rpc("write_block", {"offset": 0, "block_b64": base64.b64encode(fw).decode()})
    assert ecu.handle_rpc("verify", {})["ok"]

    act = ecu.handle_rpc("activate", {"simulate_failure": True})
    assert not act["ok"]
    assert "Rolled back" in act["error"]
    assert ecu.slots["current"] == "A"


@pytest.mark.unit
def test_agent_flash_ecu_propagates_activate_failure(tmp_path):
    import ota_agent

    with (
        patch.object(ota_agent, "ControlPlaneClient", return_value=MagicMock()),
        patch.object(ota_agent, "OTAEventListener", return_value=MagicMock()),
        patch.object(ota_agent, "ArtifactDownloader", return_value=MagicMock()),
        patch.object(ota_agent.threading, "Thread", return_value=MagicMock()),
    ):
        can_mock = MagicMock()
        # enter_programming ok, write_block ok, verify ok, activate FAILS
        can_mock.receive.side_effect = [
            {"ok": True},
            {"ok": True},
            {"ok": True},
            {"ok": False, "error": "Boot loop detected. Rolled back."},
        ]
        agent = ota_agent.OTAAgent("VIN_ROLLBACK_01", can_mock)
        agent.storage_path = str(tmp_path / "ota_state.json")
        agent.simulate_failure = True
        agent.manifest = {
            "targets": [{"ecu_id": "engine", "artifact_signature": "sig", "target_version": "2.0"}]
        }

        assert agent.flash_ecu("engine", b"X" * 256) is False
