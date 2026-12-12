# Clops SSH — ZTNA & SDV Feature Workflow
### Complete Guide for Owner & App User

> **App:** Clops SSH (`MacSSH` Flutter project)  
> **Relay Agent:** `clops_agent` (Go binary)  
> **Domain:** `clopsai.com`  
> **Last Updated:** 2026-09-03

---

## Table of Contents

1. [Feature Overview](#1-feature-overview)
2. [ZTNA — Zero Trust Network Access](#2-ztna--zero-trust-network-access)
   - 2.1 [What It Is](#21-what-it-is)
   - 2.2 [Architecture](#22-architecture)
   - 2.3 [Owner Setup Guide](#23-owner-setup-guide)
   - 2.4 [App User Guide](#24-app-user-guide)
   - 2.5 [Testing Workflow (Local Dev)](#25-testing-workflow-local-dev)
   - 2.6 [Production Deployment](#26-production-deployment)
3. [SDV — Software-Defined Vehicle Diagnostics](#3-sdv--software-defined-vehicle-diagnostics)
   - 3.1 [What It Is](#31-what-it-is)
   - 3.2 [Architecture](#32-architecture)
   - 3.3 [Owner Setup Guide](#33-owner-setup-guide)
   - 3.4 [App User Guide](#34-app-user-guide)
   - 3.5 [Testing Workflow](#35-testing-workflow)
4. [Combined Testing Checklist](#4-combined-testing-checklist)
5. [Known Limitations & Roadmap](#5-known-limitations--roadmap)

---

## 1. Feature Overview

| Feature | What It Solves | Who Uses It |
|---|---|---|
| **ZTNA Relay** | SSH access to servers with no public IP, behind NAT/firewall | DevOps, sysadmins, remote engineers |
| **SDV Diagnostics** | Real-time vehicle ECU telemetry via MQTT + CAN bus over SSH | Automotive engineers, SDV platform teams |

Both features work **through the same Clops SSH app** — they are accessed from the **Server Details** screen and share the same underlying SSH tunnel.

---

## 2. ZTNA — Zero Trust Network Access

### 2.1 What It Is

ZTNA (Zero Trust Network Access) allows the Clops SSH app to connect to a server that has **no public IP address**, is **behind a corporate firewall**, or sits inside a **private VPC** — without requiring VPN, port forwarding, or any firewall rule changes.

The server owner runs a lightweight **Clops Agent** (`clops_agent`) on the target machine. The agent calls *out* to your relay server (making an outbound WebSocket connection). Your Clops SSH app then connects *in* through the relay using raw TCP — just like a normal SSH client.

**Key properties:**
- ✅ No open inbound ports on the target server
- ✅ No VPN required
- ✅ End-to-end SSH encryption (dartssh2 handles SSH layer)
- ✅ Works behind NAT, corporate firewalls, home routers
- ✅ Agent auto-reconnects if relay drops

---

### 2.2 Architecture

```
┌─────────────────────────────────────────────────────────────┐
│ Clops SSH App (Flutter / dartssh2)                          │
│   • User opens terminal for a ZTNA-flagged server           │
│   • ssh_service.dart routes to relay TCP bridge             │
└────────────────────┬────────────────────────────────────────┘
                     │ Raw SSH TCP (port 2222 dev / 22 prod)
                     ▼
┌─────────────────────────────────────────────────────────────┐
│ RELAY SERVER (relay.clopsai.com)                            │
│   relay/main.go                                             │
│   Port :8443  → WebSocket endpoint (agent registers here)   │
│   Port :2222  → TCP bridge (app SSH client connects here)   │
│                                                             │
│   Flow: TCP packet → relay buffers → WS frame → agent       │
└────────────────────┬────────────────────────────────────────┘
                     │ WebSocket (TLS in prod)
                     ▼
┌─────────────────────────────────────────────────────────────┐
│ CLOPS AGENT (running on target server — private machine)    │
│   main.go                                                   │
│   • Connects OUT to relay via WebSocket                     │
│   • Forwards frames to local sshd (127.0.0.1:22)           │
│   • Auto-reconnects with exponential backoff                │
└────────────────────┬────────────────────────────────────────┘
                     │ Raw TCP (localhost)
                     ▼
┌─────────────────────────────────────────────────────────────┐
│ LOCAL SSH DAEMON (sshd on target machine — port 22)         │
│   • Standard OpenSSH                                        │
│   • No config changes needed                                │
└─────────────────────────────────────────────────────────────┘
```

**Relay Protocol (v1.2.0):**
- Agent registers by connecting WebSocket to `/agent/connect?token=<TOKEN>`
- `0xFF` byte = new session signal (relay → agent)
- Subsequent frames = raw binary SSH data (bidirectional)
- `writeMu` mutex prevents interleaving on WebSocket writes

---

### 2.3 Owner Setup Guide

> **You are the owner of `clopsai.com` and the relay server.**

#### Step 1 — Build the Relay Binary

```bash
cd /path/to/clops_agent
go build -o clops-relay ./relay/
```

#### Step 2 — Deploy Relay to Your Server

```bash
# Copy binary to your relay server
scp clops-relay user@relay.clopsai.com:~/

# On the relay server, run it:
./clops-relay --addr :8443 --bridge :2222
```

**Production flags:**
```bash
# With TLS (recommended):
./clops-relay \
  --addr :443 \
  --bridge :22 \
  --tls-cert /etc/letsencrypt/live/clopsai.com/fullchain.pem \
  --tls-key  /etc/letsencrypt/live/clopsai.com/privkey.pem
```

> **Note:** TLS flags are planned for v1.3.0. For now, use nginx/caddy as a TLS terminator in front of the relay.

#### Step 3 — Issue Tokens to Customers

Each customer (server owner) gets a **unique token**. The token is the workspace identifier — first 8 characters are used as the workspace key.

```
Token format: <random-32-char-string>
Example:      test12345678abcdef901234
Workspace ID: test1234  (first 8 chars, used by relay to route sessions)
```

Keep a token registry (CSV or database):

| Customer | Token | Server | Status |
|---|---|---|---|
| Acme Corp | `prod_abc123...` | acme-prod-01 | Active |
| DevTeam A | `dev_xyz789...` | dev-jenkins  | Active |

#### Step 4 — Customer Installs the Agent

Share these instructions with each customer:

```bash
# Download agent binary (or build from source)
curl -L https://clopsai.com/download/clops-agent -o clops-agent
chmod +x clops-agent

# Run agent (keep running, e.g. via systemd)
./clops-agent \
  --token YOUR_TOKEN_HERE \
  --relay wss://relay.clopsai.com/agent/connect
```

**systemd service** (for auto-start):
```ini
[Unit]
Description=Clops ZTNA Agent
After=network.target

[Service]
ExecStart=/usr/local/bin/clops-agent \
  --token YOUR_TOKEN_HERE \
  --relay wss://relay.clopsai.com/agent/connect
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

---

### 2.4 App User Guide

> **You are a customer/app user who has received a token and installed the agent.**

#### Adding a ZTNA Server in the App

1. Open **Clops SSH** app
2. Tap the **+** (Add Server) button
3. Fill in the form:

| Field | What to Enter |
|---|---|
| **Name** | Anything descriptive, e.g. "Office Server (ZTNA)" |
| **Hostname** | The server's internal hostname or any placeholder |
| **Port** | `22` (standard SSH — relay handles routing) |
| **Username** | Your SSH username on the target server |
| **Auth Type** | Password or SSH Key (same as regular SSH) |
| **Password/Key** | Your SSH credentials for the target server |

4. Scroll down to **ZTNA — ZERO TRUST NETWORK ACCESS**
5. Toggle **"Clops ZTNA Tunnel"** → **ON** (turns purple 🟣 with shield icon)
6. Tap **Save**

#### Connecting

1. On the server list, tap your ZTNA server
2. Tap **Open Terminal** (or the connect button)
3. The app will:
   - Skip the entered hostname/port
   - Connect to the relay's TCP bridge instead
   - Route your SSH session through: App → Relay → Agent → Your Server
4. You get a full interactive SSH terminal ✅

> **In debug builds:** Routes to `localhost:2222`  
> **In production builds:** Routes to `relay.clopsai.com:22`

---

### 2.5 Testing Workflow (Local Dev)

#### Terminal 1 — Start Relay

```bash
cd /Users/praveenkumar/development/ios-flutter/clops_agent
go run ./relay/ --addr :8443 --bridge :2222
```

**Expected:**
```
[relay] Clops Relay dev — WS agent endpoint on :8443 (dev), TCP bridge on :2222
[relay] TCP bridge listening on :2222 → forwarding to registered agents
```

#### Terminal 2 — Start Agent

```bash
cd /Users/praveenkumar/development/ios-flutter/clops_agent
go run . --token test12345678 --relay ws://localhost:8443
```

**Expected:**
```
[clops] Tunnel established. Waiting for sessions...
```

After relay sees agent:
```
[relay] Agent registered for workspace test1234
```

#### Terminal 3 — Verify SSH Bridge (manual test)

```bash
ssh -p 2222 anburajramesh@localhost
```

**Expected:** SSH password prompt → login → shell. ✅

#### Terminal 4 — Flutter App Test

```bash
cd /Users/praveenkumar/development/ios-flutter/MacSSH
flutter run
```

- Add server with ZTNA toggle ON
- Username: `anburajramesh`, Password: your macOS password
- Connect → terminal opens ✅

**Relay should log:**
```
[relay] TCP client connected from [::1]:XXXXX
[relay] Bridging [::1]:XXXXX ↔ agent test1234
```
**Agent should log:**
```
[clops] New session → 127.0.0.1:22
```

---

### 2.6 Production Deployment

| Config | Dev | Production |
|---|---|---|
| Relay WS endpoint | `ws://localhost:8443` | `wss://relay.clopsai.com/agent/connect` |
| TCP bridge port | `:2222` | `:22` or `:443` (via stunnel/nginx) |
| App routes to | `localhost:2222` | `relay.clopsai.com:22` |
| TLS | None | Let's Encrypt (nginx terminator) |
| Flutter mode | `kDebugMode = true` | `kDebugMode = false` (release build) |

**nginx config for production:**

```nginx
server {
    listen 443 ssl;
    server_name relay.clopsai.com;

    ssl_certificate /etc/letsencrypt/live/clopsai.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/clopsai.com/privkey.pem;

    # WebSocket endpoint for agents
    location /agent/connect {
        proxy_pass http://localhost:8443;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
    }
}

# TCP bridge via stream block (SSH pass-through)
stream {
    server {
        listen 22;
        proxy_pass localhost:2222;
    }
}
```

---

## 3. SDV — Software-Defined Vehicle Diagnostics

### 3.1 What It Is

The SDV Diagnostics feature turns the Clops SSH app into an **automotive engineering toolkit**. When connected to a server (typically an embedded Linux ECU, edge compute unit, or SDV platform), engineers can:

- **Monitor real-time telemetry** from vehicle systems via MQTT (speed, RPM, temperature, battery state, etc.)
- **Sniff live CAN bus traffic** via SSH + `candump`
- **Decode raw CAN frames** using uploaded `.dbc` (Database CAN) files
- **Visualize telemetry data** as live charts

---

### 3.2 Architecture

```
┌─────────────────────────────────────────────────────────────┐
│ Clops SSH App — SDV Diagnostics Screen                      │
│   Two tabs: [MQTT Telemetry] [CAN Bus]                      │
└──────────┬──────────────────────────┬───────────────────────┘
           │ MQTT (port 1883)          │ SSH (port 22)
           ▼                           ▼
┌──────────────────────┐   ┌──────────────────────────────────┐
│ MQTT Broker          │   │ SSH Server on ECU/SDV Platform   │
│  (on target server)  │   │   Runs: candump <interface>      │
│  Publishes vehicle   │   │   CAN interface: vcan0, can0     │
│  telemetry topics    │   └──────────────────────────────────┘
└──────────────────────┘                │
           │                            │ CAN Bus Hardware
           ▼                            ▼
    Live telemetry               Raw CAN frames
    charts & logs             → DBC decoded signals
```

**Data paths:**
- **MQTT:** Direct TCP connection from app → MQTT broker on server (port 1883)
- **CAN Bus:** SSH session → execute `candump <interface>` → stream stdout → parse + decode in app

---

### 3.3 Owner Setup Guide

> **You are deploying Clops SSH for an automotive engineering team.**

#### Prerequisites on the Target Server (ECU / SDV Platform)

```bash
# 1. Install MQTT broker (Mosquitto)
sudo apt install mosquitto mosquitto-clients -y
sudo systemctl enable mosquitto
sudo systemctl start mosquitto

# 2. Install CAN utilities
sudo apt install can-utils -y

# 3. Set up virtual CAN (for testing without hardware)
sudo modprobe vcan
sudo ip link add dev vcan0 type vcan
sudo ip link set up vcan0

# 4. Verify
candump vcan0  # should start listening (no output until frames arrive)
```

#### Publishing Test Telemetry (MQTT)

```bash
# Publish test data to your MQTT broker
mosquitto_pub -h localhost -t vehicle/telemetry \
  -m '{"speed":72.5,"rpm":3200,"temp":92.1,"battery":85.3}'

# Or set up a continuous publisher (for demo)
while true; do
  mosquitto_pub -h localhost -t vehicle/telemetry \
    -m "{\"speed\":$(shuf -i 60-120 -n1),\"rpm\":$(shuf -i 1500-6000 -n1)}"
  sleep 2
done
```

#### Publishing Test CAN Frames (vcan)

```bash
# Inject fake CAN frames for testing
cansend vcan0 123#DEADBEEF
cangen vcan0 -g 10 -i &  # generate random frames every 10ms
```

#### Server Access Requirements

- SSH access (username + password or key)
- MQTT port 1883 accessible from app (or via SSH tunnel)
- `candump` in PATH on server
- CAN interface present (`can0`, `vcan0`, etc.)

---

### 3.4 App User Guide

> **You are an automotive engineer using the app.**

#### Step 1 — Add the SDV Server

1. Add the ECU/platform server as a regular SSH server (see ZTNA guide above if the server is behind a firewall)
2. No special SDV toggle needed — SDV Diagnostics is available on any SSH server

#### Step 2 — Open SDV Diagnostics

1. From the server list, tap your ECU/SDV server
2. Tap the **server card** → opens **Server Details** screen
3. Scroll to **SDV DIAGNOSTICS** section
4. Tap **"Open SDV Diagnostics"** → opens the diagnostics screen

#### Step 3 — MQTT Telemetry Tab

The MQTT tab lets you subscribe to real-time vehicle telemetry topics.

| Action | How |
|---|---|
| Enter topic | Type in the topic field (default: `vehicle/telemetry`) |
| Connect | Tap **Connect** — app connects to server's MQTT broker on port 1883 |
| View messages | Messages stream in real time in the log view |
| View charts | Data is parsed as JSON and plotted on live charts automatically |
| Disconnect | Tap **Disconnect** |

**Expected JSON format** for auto-charting:
```json
{
  "speed": 72.5,
  "rpm": 3200,
  "temp_coolant": 92.1,
  "battery_soc": 85.3,
  "brake_pressure": 12.4
}
```
Any numeric key will appear as a chart series.

#### Step 4 — CAN Bus Tab

The CAN Bus tab streams raw CAN frames decoded (optionally) by a DBC file.

| Action | How |
|---|---|
| Set CAN interface | Type interface name (default: `vcan0`, change to `can0` for real hardware) |
| Load DBC file | Tap **Load DBC** → pick `.dbc` file from device storage |
| Connect | Tap **Connect** — app SSH-connects to server and runs `candump <interface>` |
| View frames | Raw frames appear: `vcan0  123   [8]  DE AD BE EF 00 01 02 03` |
| Decoded view | If DBC loaded, decoded signal names and values appear instead |
| Disconnect | Tap **Disconnect** |

**Raw CAN frame format:**
```
vcan0  123   [4]  DE AD BE EF
       ↑     ↑    ↑
   interface ID  payload bytes
```

**Decoded (with DBC):**
```
EngineControl (ID: 0x123):
  - EngineRPM: 3200.0
  - ThrottlePosition: 72.5
  - CoolantTemp: 92.1
```

---

### 3.5 Testing Workflow

#### Pre-requisites

- [ ] SSH server with `mosquitto` and `can-utils` installed
- [ ] Virtual CAN interface set up: `sudo ip link add dev vcan0 type vcan && sudo ip link set up vcan0`
- [ ] Server added in Clops SSH app

#### Test A — MQTT Telemetry

```bash
# On server: publish telemetry every 2 seconds
while true; do
  mosquitto_pub -h localhost -t vehicle/telemetry \
    -m "{\"speed\":$(shuf -i 40-140 -n1).$(shuf -i 0-9 -n1),\"rpm\":$(shuf -i 800-7000 -n1),\"temp\":$(shuf -i 80-110 -n1)}"
  sleep 2
done
```

**In app:**
1. Open SDV Diagnostics → MQTT tab
2. Topic: `vehicle/telemetry`
3. Tap Connect
4. ✅ Messages should appear with speed/rpm/temp values
5. ✅ Live chart should animate

#### Test B — CAN Bus Sniffing

```bash
# On server: inject frames continuously
cangen vcan0 -g 100 -i &
```

**In app:**
1. SDV Diagnostics → CAN Bus tab
2. Interface: `vcan0`
3. Tap Connect
4. ✅ Raw CAN frames appear in log
5. (Optional) Load a `.dbc` file → ✅ Decoded signals appear

#### Test C — ZTNA + SDV Combined

1. Agent running on the ECU (via ZTNA tunnel)
2. App connects to ECU via ZTNA (ZTNA toggle ON)
3. App opens SDV Diagnostics → both MQTT and CAN Bus work over the tunnel
4. ✅ Full remote automotive diagnostics without any public IP on the ECU

---

## 4. Combined Testing Checklist

### ZTNA Checklist

- [ ] `sudo systemsetup -getremotelogin` → `Remote Login: On`
- [ ] Build relay: `go build -o clops-relay ./relay/`
- [ ] Start relay: `go run ./relay/ --addr :8443 --bridge :2222`
- [ ] Relay logs: `TCP bridge listening on :2222`
- [ ] Start agent: `go run . --token test12345678 --relay ws://localhost:8443`
- [ ] Relay logs: `Agent registered for workspace test1234`
- [ ] Agent logs: `Tunnel established. Waiting for sessions...`
- [ ] Verify bridge: `ssh -p 2222 anburajramesh@localhost` → login succeeds ✅
- [ ] Flutter app: Add server with ZTNA ON → Connect → Terminal opens ✅

### SDV Checklist

- [ ] MQTT broker running on target server (port 1883)
- [ ] Test publisher running: `mosquitto_pub -h <server> -t vehicle/telemetry -m '...'`
- [ ] CAN interface active: `ip link show vcan0` → `UP`
- [ ] CAN frame generator running: `cangen vcan0 -g 100`
- [ ] App connects to MQTT → messages appear ✅
- [ ] App connects to CAN Bus → frames appear ✅
- [ ] (Optional) DBC file loaded → decoded signals appear ✅

---

## 5. Known Limitations & Roadmap

### ZTNA

| Limitation | Planned Fix |
|---|---|
| Single agent per token | Multi-agent load balancing (v1.4.0) |
| No TLS on relay itself | nginx TLS terminator (production ready) |
| Token in plain text | JWT-signed tokens with expiry (v1.3.0) |
| No audit log of sessions | Relay-side session logging (v1.3.0) |
| Single relay server | Relay clustering with Redis (v2.0.0) |

### SDV

| Limitation | Planned Fix |
|---|---|
| MQTT on port 1883 (unencrypted) | MQTT over TLS / MQTTS (v1.3.0) |
| CAN Bus requires `candump` on server | OBD-II plugin support (v1.4.0) |
| Charts show last 50 data points | Configurable window + export to CSV |
| DBC parser is basic | Full DBC v2.0 spec support (v1.4.0) |
| No offline DBC storage | Save DBC to app's secure storage |

### SDV + ZTNA Combined (Future)

The ultimate goal is:

```
Automotive engineer (anywhere in world)
    → Clops SSH app (ZTNA ON)
    → relay.clopsai.com
    → clops-agent on ECU (in vehicle, no public IP)
    → SSH + MQTT + CAN Bus
    → Live vehicle diagnostics from anywhere
```

This is already architecturally supported — the SDV diagnostics feature uses SSH for CAN and direct TCP for MQTT. MQTT over ZTNA will require SSH port forwarding (planned).

---

*Document generated: 2026-09-03 | Clops SSH v1.2.0 | clopsai.com*
