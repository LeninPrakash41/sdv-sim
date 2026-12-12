import base64
import hashlib
import importlib
import json
import sys
import time
from unittest.mock import MagicMock, patch

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519

from conftest import make_test_keypair


def _build_agent(pub_key, tmp_path):
    import ota_agent

    with (
        patch.object(ota_agent, "ControlPlaneClient", return_value=MagicMock()),
        patch.object(ota_agent, "OTAEventListener", return_value=MagicMock()),
        patch.object(ota_agent, "ArtifactDownloader", return_value=MagicMock()),
        patch.object(ota_agent.threading, "Thread", return_value=MagicMock()),
    ):
        agent = ota_agent.OTAAgent("VIN_TEST_01", MagicMock())
        agent.storage_path = str(tmp_path / "ota_state.json")
        agent.backend_pub_key = pub_key
        agent.state = ota_agent.STATES["CONFIRMING"]
        agent.campaign_id = "camp-sec-1"
        agent.job_id = "job-sec-1"
        return agent, ota_agent


@pytest.mark.unit
def test_manifest_valid_signature_accepted(tmp_path):
    priv, _ = make_test_keypair()
    agent, ota_agent = _build_agent(priv.public_key(), tmp_path)

    manifest = {
        "campaign_id": "camp-sec-1",
        "expires_at": time.time() + 600,
        "targets": [],
    }
    sig = base64.b64encode(priv.sign(json.dumps(manifest, sort_keys=True).encode())).decode()
    agent.cp_client.get_manifest.return_value = {"manifest": manifest, "signature": sig}

    agent.handle_confirming()
    assert agent.state == ota_agent.STATES["WAITING_FOR_APPROVAL"]


@pytest.mark.unit
def test_manifest_tampered_signature_rejected(tmp_path):
    priv, _ = make_test_keypair()
    agent, ota_agent = _build_agent(priv.public_key(), tmp_path)

    manifest = {"campaign_id": "camp-sec-1", "expires_at": time.time() + 600, "targets": []}
    sig = base64.b64encode(priv.sign(json.dumps(manifest, sort_keys=True).encode())).decode()
    # Tamper after signing
    manifest["targets"].append({"ecu_id": "engine", "artifact_url": "http://evil/fw.bin"})
    agent.cp_client.get_manifest.return_value = {"manifest": manifest, "signature": sig}

    agent.handle_confirming()
    assert agent.state == ota_agent.STATES["FAILED"]


@pytest.mark.unit
def test_manifest_expired_rejected(tmp_path):
    priv, _ = make_test_keypair()
    agent, ota_agent = _build_agent(priv.public_key(), tmp_path)

    manifest = {"campaign_id": "camp-sec-1", "expires_at": time.time() - 10, "targets": []}
    sig = base64.b64encode(priv.sign(json.dumps(manifest, sort_keys=True).encode())).decode()
    agent.cp_client.get_manifest.return_value = {"manifest": manifest, "signature": sig}

    agent.handle_confirming()
    assert agent.state == ota_agent.STATES["FAILED"]
    assert agent.failure_reason == "Manifest Expired"


@pytest.mark.unit
def test_ztna_middleware_enforces_token_and_peer(monkeypatch):
    monkeypatch.setenv("ZTNA_ENFORCE", "true")
    monkeypatch.setenv("ZTNA_TOKEN", "ztna-secret-token")

    mock_agent = MagicMock(
        state="IDLE",
        user_approved=False,
        simulate_failure=False,
        job_id=None,
        campaign_id=None,
        failure_reason=None,
    )
    with (
        patch("can_bus.CanRPC", return_value=MagicMock()),
        patch("ota_agent.OTAAgent", return_value=mock_agent),
    ):
        sys.modules.pop("gateway_app", None)
        gateway_app = importlib.import_module("gateway_app")
        client = gateway_app.app.test_client()

        # Health endpoint stays open for liveness probes
        assert client.get("/api/health").status_code == 200
        # Missing auth -> 401
        assert client.get("/api/status").status_code == 401
        # Valid token but missing X-ZTNA-Peer -> 401
        assert (
            client.get("/api/status", headers={"Authorization": "Bearer ztna-secret-token"}).status_code
            == 401
        )
        # Valid token + X-ZTNA-Peer -> 200
        resp = client.get(
            "/api/status",
            headers={"Authorization": "Bearer ztna-secret-token", "X-ZTNA-Peer": "clops-ssh-gw"},
        )
        assert resp.status_code == 200


@pytest.mark.unit
def test_firmware_sha256_and_ed25519_verification():
    priv = ed25519.Ed25519PrivateKey.generate()
    fw = b"firmware-v2-payload"
    digest = hashlib.sha256(fw).hexdigest()
    sig = priv.sign(digest.encode())
    priv.public_key().verify(sig, digest.encode())
