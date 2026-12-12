from flask import Flask, request, render_template, jsonify
import os
import hmac
import json
from can_bus import CanRPC
from ota_agent import OTAAgent

app = Flask(__name__)
VEHICLE_ID = os.getenv("VEHICLE_ID", "VIN_SIM_0001")
ZTNA_ENFORCE = os.getenv("ZTNA_ENFORCE", "false").lower() == "true"
ZTNA_TOKEN = os.getenv("ZTNA_TOKEN", "")
TRACE_FILE = os.getenv("TRACE_FILE", "/app/traces/simulation_trace.jsonl")

# Initialize Shared CAN RPC
# Gateway Listen: 0x001 (Self) - but responses come to 0x101/0x201
can_rpc = CanRPC(0x001)

# Initialize OTA Agent
ota_agent = OTAAgent(VEHICLE_ID, can_rpc)


@app.before_request
def enforce_ztna_policy():
    """Enforce optional Zero-Trust / ZTNA peer & bearer token checks on API routes."""
    if not ZTNA_ENFORCE or not request.path.startswith("/api/") or request.path == "/api/health":
        return None
    auth_header = request.headers.get("Authorization", "")
    peer_header = request.headers.get("X-ZTNA-Peer", "")
    token = auth_header[7:] if auth_header.startswith("Bearer ") else ""
    if not ZTNA_TOKEN or not hmac.compare_digest(token, ZTNA_TOKEN) or not peer_header:
        return jsonify(ok=False, error="ZTNA unauthorized: missing valid bearer token or X-ZTNA-Peer"), 401
    return None

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/admin")
def admin_workspace():
    return render_template("admin.html")

@app.route("/api/approve", methods=["POST"])
def api_approve():
    data = request.json or {}
    simulate_failure = data.get("simulate_failure", False)

    ok, reason = ota_agent.approve_update(simulate_failure)
    if ok:
        return jsonify(ok=True)
    else:
        return jsonify(ok=False, error=reason)

@app.route("/api/vehicle/state", methods=["GET", "POST"])
def api_vehicle_state():
    if request.method == "POST":
        data = request.json or {}
        ota_agent.set_vehicle_state(data)
        return jsonify(ok=True)
    else:
        # Return defaults if not set
        if not hasattr(ota_agent, 'vehicle_state'):
             ota_agent.set_vehicle_state({})
        return jsonify(ota_agent.vehicle_state)

@app.route("/api/status", methods=["GET"])
def api_status():
    return jsonify({
        "approved": ota_agent.user_approved,
        "simulate_failure": getattr(ota_agent, "simulate_failure", False),
        "state": ota_agent.state,
        "job_id": ota_agent.job_id,
        "campaign_id": ota_agent.campaign_id,
        "details": {"reason": getattr(ota_agent, "failure_reason", None)} # Pass failure reason if any
    })

@app.route("/api/health", methods=["GET"])
def api_health():
    return jsonify({
        "ok": True,
        "vehicle_id": VEHICLE_ID,
        "state": ota_agent.state,
        "ztna_enforced": ZTNA_ENFORCE
    })

@app.route("/api/ecus", methods=["GET"])
def api_ecus():
    return jsonify({"ok": True, "ecus": ota_agent.get_ecu_statuses()})

@app.route("/api/schedule", methods=["POST"])
def api_schedule():
    data = request.json or {}
    scheduled_at = data.get("scheduled_at")
    if scheduled_at is None:
        delay = float(data.get("delay_seconds", 60))
        import time
        scheduled_at = time.time() + delay
    ok, msg = ota_agent.schedule_update(scheduled_at)
    return jsonify(ok=ok, message=msg, scheduled_at=scheduled_at)


@app.route("/api/diagnostics/dtc", methods=["GET", "POST"])
def api_diagnostics_dtc():
    if request.method == "GET":
        return jsonify({"ok": True, **ota_agent.read_dtcs_with_freeze_frame()})
    data = request.json or {}
    ecu_id = data.get("ecu_id", "engine")
    action = data.get("action", "trigger")
    if action == "clear":
        return jsonify(ota_agent.send_ecu_rpc(ecu_id, "clear_dtcs", {}))
    return jsonify(
        ota_agent.send_ecu_rpc(
            ecu_id,
            "trigger_dtc",
            {
                "code": data.get("code", "P0300"),
                "description": data.get("description", "Simulated sensor anomaly"),
                "severity": data.get("severity", "warning"),
            },
        )
    )


@app.route("/api/diagnostics/uds", methods=["POST"])
def api_diagnostics_uds():
    data = request.json or {}
    ecu_id = data.get("ecu_id", "engine")
    return jsonify(
        ota_agent.send_ecu_rpc(
            ecu_id,
            "uds_request",
            {"sid": data.get("sid"), "sub": data.get("sub"), "key": data.get("key", "")},
        )
    )


@app.route("/api/fod", methods=["GET", "POST"])
def api_fod():
    if request.method == "GET":
        return jsonify({"ok": True, "keystore": ota_agent.fod_keystore})
    data = request.json or {}
    ecu_id = data.get("ecu_id", "engine")
    certificate = data.get("certificate") or {}
    signature = data.get("signature", "")
    return jsonify(ota_agent.install_fod_certificate(ecu_id, certificate, signature))


@app.route("/api/admin/report", methods=["GET"])
def api_admin_report():
    limit = min(int(request.args.get("limit", 100)), 500)
    events = []
    event_counts = {}
    if os.path.exists(TRACE_FILE):
        with open(TRACE_FILE, "r") as f:
            lines = f.readlines()[-limit:]
        for line in lines:
            try:
                ev = json.loads(line)
                events.append(ev)
                name = ev.get("event", "UNKNOWN")
                event_counts[name] = event_counts.get(name, 0) + 1
            except json.JSONDecodeError:
                pass

    ecus = ota_agent.get_ecu_statuses()
    all_dtcs = []
    for ecu_id, info in ecus.items():
        if isinstance(info, dict):
            for dtc in info.get("dtcs", []):
                all_dtcs.append({**dtc, "ecu_id": ecu_id})

    if not hasattr(ota_agent, "vehicle_state"):
        ota_agent.set_vehicle_state({})

    return jsonify({
        "ok": True,
        "health": {
            "vehicle_id": VEHICLE_ID,
            "state": ota_agent.state,
            "job_id": ota_agent.job_id,
            "campaign_id": ota_agent.campaign_id,
            "scheduled_at": getattr(ota_agent, "scheduled_at", None),
            "failure_reason": getattr(ota_agent, "failure_reason", None),
            "ztna_enforced": ZTNA_ENFORCE,
        },
        "vehicle_state": dict(ota_agent.vehicle_state),
        "ecus": ecus,
        "dtcs": all_dtcs,
        "fod_keystore": getattr(ota_agent, "fod_keystore", {}),
        "trace_summary": event_counts,
        "traces": events,
    })


@app.route("/api/traces", methods=["GET"])
def api_traces():
    limit = min(int(request.args.get("limit", 50)), 500)
    events = []
    if os.path.exists(TRACE_FILE):
        with open(TRACE_FILE, "r") as f:
            lines = f.readlines()[-limit:]
        for line in lines:
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return jsonify({"ok": True, "count": len(events), "events": events})

@app.route("/api/progress", methods=["GET"])
def api_progress():
    prog_obj = getattr(ota_agent, "ecu_progress", None) or {
        "engine": {"percent": ota_agent.progress["percent"], "status": ota_agent.progress["status"], "current": ota_agent.progress["percent"], "total": 100},
        "adas":   {"percent": ota_agent.progress["percent"], "status": ota_agent.progress["status"], "current": ota_agent.progress["percent"], "total": 100}
    }
    return jsonify({"progress": prog_obj, "logs": [f"State: {ota_agent.state}"]})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
