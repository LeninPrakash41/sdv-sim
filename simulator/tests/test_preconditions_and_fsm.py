from unittest.mock import MagicMock, patch

import pytest


def _make_agent(tmp_path):
    import ota_agent

    with (
        patch.object(ota_agent, "ControlPlaneClient", return_value=MagicMock()),
        patch.object(ota_agent, "OTAEventListener", return_value=MagicMock()),
        patch.object(ota_agent, "ArtifactDownloader", return_value=MagicMock()),
        patch.object(ota_agent.threading, "Thread", return_value=MagicMock()),
    ):
        agent = ota_agent.OTAAgent("VIN_PRECOND_01", MagicMock())
        agent.storage_path = str(tmp_path / "ota_state.json")
        agent.state = ota_agent.STATES["WAITING_FOR_APPROVAL"]
        agent.manifest = {
            "policy": {
                "min_battery_soc": 20,
                "required_gear": "P",
                "requires_parking_brake": True,
                "requires_ignition_state": "ON",
            }
        }
        return agent, ota_agent


@pytest.mark.unit
@pytest.mark.parametrize(
    "override,expected_fragment",
    [
        ({"battery_soc": 10}, "Battery too low"),
        ({"gear": "D"}, "Gear must be in P"),
        ({"parking_brake": False}, "Parking Brake must be engaged"),
        ({"ignition": "OFF"}, "Ignition must be ON"),
    ],
)
def test_preconditions_block_unsafe_approval(tmp_path, override, expected_fragment):
    agent, _ = _make_agent(tmp_path)
    agent.set_vehicle_state(override)

    ok, reason = agent.approve_update()
    assert not ok
    assert expected_fragment in reason
    assert not agent.user_approved


@pytest.mark.unit
def test_preconditions_allow_safe_approval(tmp_path):
    agent, _ = _make_agent(tmp_path)
    agent.set_vehicle_state(
        {"battery_soc": 80, "gear": "P", "parking_brake": True, "ignition": "ON"}
    )

    ok, reason = agent.approve_update(simulate_failure=False)
    assert ok
    assert reason == "OK"
    assert agent.user_approved


@pytest.mark.unit
def test_emergency_stop_transitions_to_stopped(tmp_path):
    agent, ota_agent = _make_agent(tmp_path)
    agent.state = ota_agent.STATES["INSTALLING"]
    agent.cp_client.confirm_emergency_stop.return_value = {"active": True}

    agent.on_mqtt_stop({"stop_scope": "fleet", "nonce": "n-123"})
    assert agent.state == ota_agent.STATES["STOPPED"]
