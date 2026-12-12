import base64
import hashlib
import hmac
import json
import os
import sys
import time
from cryptography.hazmat.primitives.asymmetric import ed25519
from can_bus import CanRPC
from trace_logger import TraceLogger

# Configuration
VEHICLE_ID = os.getenv("VEHICLE_ID", "VIN_SIM_0001")
ECU_ID = os.getenv("ECU_ID", "unknown_ecu")
TRACER = TraceLogger(f"ecu-{ECU_ID}")
PUB_KEY_B64 = os.getenv("OTA_PUBLIC_KEY")
UDS_SEC_KEY = os.getenv("UDS_SECURITY_KEY", "sdv-uds-seed-secret").encode()

# CAN IDs
# Engine: Listen 0x100, Reply 0x101
# ADAS:   Listen 0x200, Reply 0x201
CAN_IDS = {
    "engine": 0x100,
    "adas": 0x200,
}
LISTEN_ID = CAN_IDS.get(ECU_ID, 0x000)
REPLY_ID = LISTEN_ID + 1

if LISTEN_ID == 0:
    print(f"Unknown ECU ID: {ECU_ID}")
    sys.exit(1)

print(f"ECU {ECU_ID} starting on CAN Bus (Listen: {hex(LISTEN_ID)})...")

# State Machine
state = {
    "mode": "IDLE",  # IDLE, PROGRAMMING, VERIFIED, ACTIVATED, CONFIRMED
    "uds_session": "DEFAULT",  # DEFAULT, EXTENDED, PROGRAMMING
    "security_unlocked": False,
    "pending_seed": None,
    "buffer": bytearray(),
    "expected_size": 0,
    "expected_sha256": None,
    "expected_signature": None,
    "target_version": "2.0.0",
    "monotonic_counter": 1,
}

slots = {"current": "A", "target": "B"}
versions = {"A": "1.0.0", "B": None}
dtcs = []
features = {}
pub_key = ed25519.Ed25519PublicKey.from_public_bytes(base64.b64decode(PUB_KEY_B64))

can_rpc = CanRPC(LISTEN_ID)


def _parse_version(ver_str):
    parts = []
    for part in str(ver_str or "0").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def record_dtc(code, description, severity="warning"):
    entry = {
        "code": code,
        "ecu_id": ECU_ID,
        "description": description,
        "severity": severity,
        "timestamp": time.time(),
        "active_version": versions[slots["current"]],
    }
    dtcs.append(entry)
    TRACER.log("DTC_RECORDED", {"code": code, "severity": severity})
    return entry


def fail(reason, dtc_code=None):
    print(f"ERROR: {reason}")
    if dtc_code:
        record_dtc(dtc_code, reason, severity="error")
    return {"ok": False, "error": reason}


def success(**extra):
    res = {"ok": True}
    res.update(extra)
    return res


def handle_uds(params):
    sid = (params or {}).get("sid")
    sub = (params or {}).get("sub")

    if sid == "0x10":  # DiagnosticSessionControl
        sessions = {"0x01": "DEFAULT", "0x02": "PROGRAMMING", "0x03": "EXTENDED"}
        if sub not in sessions:
            return fail("UDS NRC 0x12: subFunctionNotSupported")
        state["uds_session"] = sessions[sub]
        return success(session=state["uds_session"])

    if sid == "0x22":  # ReadDataByIdentifier (Active SW Version)
        return success(
            did="0xF189",
            active_slot=slots["current"],
            active_version=versions[slots["current"]],
        )

    if sid == "0x19":  # ReadDTCInformation (0x02)
        return success(sub=sub or "0x02", dtcs=list(dtcs), count=len(dtcs))

    if sid == "0x27":  # SecurityAccess (Seed-Key)
        if sub == "0x01":
            seed = os.urandom(8).hex()
            state["pending_seed"] = seed
            return success(seed=seed)
        if sub == "0x02":
            if not state["pending_seed"]:
                return fail("UDS NRC 0x24: requestSequenceError")
            expected = hmac.new(UDS_SEC_KEY, state["pending_seed"].encode(), hashlib.sha256).hexdigest()
            if hmac.compare_digest((params or {}).get("key", ""), expected):
                state["security_unlocked"] = True
                state["pending_seed"] = None
                return success(unlocked=True)
            return fail("UDS NRC 0x35: invalidKey", dtc_code="U0401_SEC")

    return fail("UDS NRC 0x11: serviceNotSupported")


def handle_activate_feature(params):
    cert = (params or {}).get("certificate") or {}
    sig_b64 = (params or {}).get("signature", "")
    try:
        payload_bytes = json.dumps(cert, sort_keys=True).encode()
        pub_key.verify(base64.b64decode(sig_b64), payload_bytes)
    except Exception as e:
        return fail(f"FoD certificate signature invalid: {e}", dtc_code="U0426_FOD_SIG")

    if cert.get("expires_at", 0) < time.time():
        return fail("Subscription Expired", dtc_code="B1001_FOD_EXP")

    if cert.get("vehicle_id") != VEHICLE_ID or cert.get("ecu_id") != ECU_ID:
        return fail("Hardware/VIN binding mismatch", dtc_code="U0426_FOD_BIND")

    fid = cert.get("feature_id")
    features[fid] = {
        "enabled": True,
        "expires_at": cert["expires_at"],
        "tier": cert.get("tier", "subscription"),
    }
    TRACER.log("FOD_ACTIVATED", {"feature_id": fid, "ecu_id": ECU_ID})
    return success(feature_id=fid, enabled=True)


def handle_rpc(method, params):
    global state
    print(f"RPC: {method}")

    if method == "enter_programming":
        params = params or {}
        target_ver = params.get("target_version", "2.0.0")
        current_ver = versions[slots["current"]] or "0.0.0"
        if _parse_version(target_ver) <= _parse_version(current_ver):
            return fail(
                f"Rollback attack blocked: target {target_ver} <= active {current_ver}",
                dtc_code="U0426_ROLLBACK",
            )

        state["mode"] = "PROGRAMMING"
        state["uds_session"] = "PROGRAMMING"
        TRACER.log("FLASH_STARTED", {"expected_size": params.get("expected_size"), "target_version": target_ver})
        state["buffer"] = bytearray()
        state["expected_size"] = params.get("expected_size")
        state["expected_sha256"] = params.get("expected_sha256")
        state["expected_signature"] = params.get("expected_signature")
        state["target_version"] = target_ver
        return success()

    elif method == "write_block":
        if state["mode"] != "PROGRAMMING":
            return fail("bad state")

        offset = params.get("offset")
        block = base64.b64decode(params.get("block_b64"))

        if len(state["buffer"]) < offset:
            state["buffer"].extend(b"\x00" * (offset - len(state["buffer"])))
        state["buffer"][offset : offset + len(block)] = block
        return success()

    elif method == "verify":
        if state["mode"] != "PROGRAMMING":
            return fail("bad state")

        h = hashlib.sha256(state["buffer"]).hexdigest()
        if h != state["expected_sha256"]:
            state["mode"] = "IDLE"
            return fail("sha mismatch", dtc_code="P0601_SHA")

        try:
            sig = base64.b64decode(state["expected_signature"])
            pub_key.verify(sig, state["expected_sha256"].encode())
        except Exception as e:
            state["mode"] = "IDLE"
            return fail(f"signature invalid: {e}", dtc_code="U0426_SIG")

        state["mode"] = "VERIFIED"
        return success()

    elif method == "activate":
        simulate_failure = (params or {}).get("simulate_failure", False)
        if state["mode"] != "VERIFIED":
            return fail("bad state")

        if simulate_failure:
            state["mode"] = "IDLE"
            return fail("Boot loop detected. Rolled back.", dtc_code="P0602_BOOTLOOP")

        slots["current"], slots["target"] = slots["target"], slots["current"]
        state["mode"] = "ACTIVATED"
        TRACER.log("FLASH_COMPLETED", {"status": "success", "active_slot": slots["current"]})
        return success()

    elif method == "confirm":
        if state["mode"] != "ACTIVATED":
            return fail("bad state")
        target_version = (params or {}).get("version") or state.get("target_version", "2.0.0")
        versions[slots["current"]] = target_version
        state["monotonic_counter"] += 1
        state["mode"] = "CONFIRMED"
        state["uds_session"] = "DEFAULT"
        return success()

    elif method == "rollback":
        # Atomic multi-ECU rollback: revert active slot pointer back to previous bank
        if slots["current"] == "B" and versions.get("A"):
            slots["current"], slots["target"] = slots["target"], slots["current"]
        state["mode"] = "IDLE"
        state["uds_session"] = "DEFAULT"
        record_dtc("U0400_ATOMIC_RB", "Rolled back due to peer ECU failure", severity="warning")
        return success(active_slot=slots["current"], active_version=versions[slots["current"]])

    elif method == "uds_request":
        return handle_uds(params)

    elif method == "activate_feature":
        return handle_activate_feature(params)

    elif method == "trigger_dtc":
        p = params or {}
        entry = record_dtc(
            p.get("code", "P0300"),
            p.get("description", "Simulated sensor anomaly"),
            p.get("severity", "warning"),
        )
        return success(dtc=entry)

    elif method == "clear_dtcs":
        dtcs.clear()
        return success(cleared=True)

    elif method == "get_status":
        return {
            "ok": True,
            "ecu_id": ECU_ID,
            "mode": state["mode"],
            "uds_session": state["uds_session"],
            "monotonic_counter": state["monotonic_counter"],
            "slots": dict(slots),
            "versions": dict(versions),
            "dtcs": list(dtcs),
            "features": dict(features),
        }

    return fail("method not found")


if __name__ == "__main__":
    while True:
        req = can_rpc.receive(LISTEN_ID)
        if req:
            resp = handle_rpc(req.get("m"), req.get("p"))
            can_rpc.send(REPLY_ID, "response", resp)
