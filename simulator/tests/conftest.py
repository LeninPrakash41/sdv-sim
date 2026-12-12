import base64
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

from cryptography.hazmat.primitives.asymmetric import ed25519

SIM_DIR = Path(__file__).resolve().parent.parent
GATEWAY_DIR = SIM_DIR / "gateway"
ECU_DIR = SIM_DIR / "ecu"

for path in (str(GATEWAY_DIR), str(ECU_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

# Provide lightweight stubs for Docker-only dependencies during hermetic unit tests
if "paho" not in sys.modules:
    paho_mod = types.ModuleType("paho")
    mqtt_mod = types.ModuleType("paho.mqtt")
    client_mod = types.ModuleType("paho.mqtt.client")
    client_mod.Client = MagicMock
    paho_mod.mqtt = mqtt_mod
    mqtt_mod.client = client_mod
    sys.modules["paho"] = paho_mod
    sys.modules["paho.mqtt"] = mqtt_mod
    sys.modules["paho.mqtt.client"] = client_mod

if "grpc" not in sys.modules:
    sys.modules["grpc"] = MagicMock()
if "ota_pb2" not in sys.modules:
    sys.modules["ota_pb2"] = MagicMock()
if "ota_pb2_grpc" not in sys.modules:
    sys.modules["ota_pb2_grpc"] = MagicMock()
if "can" not in sys.modules:
    sys.modules["can"] = MagicMock()


def make_test_keypair():
    """Return (private_key, public_b64) matching the simulator's Ed25519 format."""
    priv = ed25519.Ed25519PrivateKey.generate()
    pub_b64 = base64.b64encode(priv.public_key().public_bytes_raw()).decode()
    return priv, pub_b64
