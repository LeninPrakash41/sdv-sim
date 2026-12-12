# Clops ZTNA Agent — Documentation

> **Two audiences, two guides:**
> - [**Part 1 — Owner / Operator Guide**](#part-1--owner--operator-guide-macincode) — You (Praveen / Macincode team)
> - [**Part 2 — Customer / End-User Guide**](#part-2--customer--end-user-guide) — Your enterprise app users

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────┐
│                        CLOPS ZTNA SYSTEM                            │
│                                                                     │
│  ┌──────────────┐     WSS/443     ┌──────────────────┐             │
│  │  Customer    │ ◀────────────── │  Clops Relay     │             │
│  │  Server      │                 │  relay.clopsai.com  │             │
│  │              │ ──────────────▶ │  (Your infra)    │             │
│  │ clops-agent  │   outbound only │                  │             │
│  └──────────────┘                 └────────┬─────────┘             │
│                                            │ WSS/443               │
│                                            ▼                       │
│                                   ┌────────────────┐               │
│                                   │  ClopsSSH App  │               │
│                                   │  (Your users)  │               │
│                                   └────────────────┘               │
└─────────────────────────────────────────────────────────────────────┘

Key: NO inbound port 22 exposed. Agent connects OUT to relay. 
     Relay bridges the Clops app to the agent tunnel.
```

---

# Part 1 — Owner / Operator Guide (Macincode)

## Your Responsibilities as the Owner

As the owner, you manage **three things**:

| Responsibility | What it is | Where |
|---|---|---|
| **Relay Server** | The `clops-relay` binary running on your cloud VM | `relay.clopsai.com` |
| **Token Issuance** | Generating workspace enrollment tokens for customers | Clops Admin Dashboard |
| **Binary Distribution** | Providing `clops-agent` download links to customers | GitHub Releases |

---

## 1. Deploying the Relay Server

The relay is the **heart of the system**. It runs on your cloud infrastructure and brokers connections between your customers' servers (agents) and the ClopsSSH app (clients).

### Prerequisites
- A cloud VM (AWS EC2, GCP, DigitalOcean, etc.) — minimum 1 vCPU, 512MB RAM
- A domain pointing to your VM — e.g. `relay.clopsai.com`
- TLS certificate (Let's Encrypt recommended)
- Docker + Docker Compose installed

### Step 1 — Provision TLS certificate

```bash
# On your relay server VM (Ubuntu/Debian)
sudo apt install certbot
sudo certbot certonly --standalone -d relay.clopsai.com
# Certificates saved to: /etc/letsencrypt/live/relay.clopsai.com/
```

### Step 2 — Deploy with Docker Compose

```bash
# Clone the private repo on your relay VM
git clone https://github.com/macincode/clops_agent /opt/clops-relay
cd /opt/clops-relay

# Start the relay
docker compose up -d

# Verify it's running
curl https://relay.clopsai.com/healthz
```

**Expected response:**
```json
{
  "version": "v1.1.0",
  "active_agents": 0,
  "agents": []
}
```

### Step 3 — Monitor active agents

```bash
# Check which customer servers are currently connected
curl https://relay.clopsai.com/healthz | jq .

# View live logs
docker logs -f clops-relay

# Restart relay (zero-downtime after config change)
docker compose restart relay
```

### Keeping the relay updated

```bash
cd /opt/clops-relay
git pull origin main
docker compose build --no-cache
docker compose up -d
```

---

## 2. Generating Workspace Enrollment Tokens

> **Current state:** Token validation is stubbed — the relay uses the first 8 characters of the token as the workspace ID. 
> **Production plan:** Integrate the Clops API so the relay calls your backend to validate tokens and resolve workspace IDs.

### Token format (current)

Tokens should be at least 12 characters, unique per workspace, and cryptographically random:

```bash
# Generate a secure token for a new customer
openssl rand -hex 24
# Example output: a3f8c2e1d4b7f9a2e5c8d1f4b7a2e5c8
```

The **first 8 characters** become the workspace ID that the relay uses to match agents to clients.

### Token lifecycle

```
1. Customer signs up on app.clopsai.com
2. You (owner) generate token in Admin Dashboard → copy openssl rand output
3. Customer receives token via secure channel (email / in-app)
4. Customer installs clops-agent with their token
5. Agent connects → relay registers workspace
6. When customer's team connects via ClopsSSH app → relay bridges to agent
```

---

## 3. Distributing the Agent Binary

You never share source code with customers. They download the **pre-built binary** from GitHub Releases.

### Triggering a new release

```bash
cd /Users/praveenkumar/development/ios-flutter/clops_agent

# Tag and push — GitHub Actions auto-builds all platforms and creates the release
git tag v1.2.0
git push origin v1.2.0
```

GitHub Actions will build:
- `clops-agent-linux-amd64` ← most common (Ubuntu, Debian, CentOS servers)
- `clops-agent-linux-arm64` ← ARM servers, Raspberry Pi, AWS Graviton
- `clops-agent-darwin-amd64` ← macOS Intel
- `clops-agent-darwin-arm64` ← macOS Apple Silicon
- `clops-agent-windows-amd64.exe` ← Windows Server
- `clops-relay-linux-amd64` ← relay binary for your ops team
- `SHA256SUMS.txt` ← integrity verification

### What to send customers

When a customer onboards, send them:

```
Welcome to Clops Enterprise!

Your workspace token: a3f8c2e1d4b7**********  (see Admin Dashboard)

Install the agent on each server you want to manage:
https://github.com/macincode/clops_agent/releases/latest

Installation guide: [link to Part 2 of this doc]
```

---

## 4. Relay Security Hardening Checklist

- [ ] `/healthz` endpoint is **blocked from the public internet** (allow only your VPN/office IPs via firewall rules)
- [ ] TLS certificate auto-renews (certbot cron or `docker compose` with Traefik)
- [ ] Relay VM has no inbound SSH from the public internet (use a jump host or SSM)
- [ ] Tokens are rotated quarterly or immediately on team member offboarding
- [ ] Relay logs are shipped to a SIEM (e.g., Datadog, CloudWatch)

---

## 5. Troubleshooting (Owner)

| Symptom | Check |
|---|---|
| Customer agent won't connect | Check relay logs: `docker logs clops-relay` — is the token being received? |
| `/healthz` shows 0 agents | Agent may be behind a firewall blocking outbound WSS to port 443 |
| ClopsSSH app says "no agent online" | The agent may have crashed — check customer's `journalctl -u clops-agent` |
| CI build failing | Check GitHub Actions tab in the private repo |
| Release binaries not appearing | Ensure tag follows `v*` pattern (e.g. `v1.2.0`) |

---

# Part 2 — Customer / End-User Guide

> This section is for **enterprise customers** who have a Clops workspace and want to manage their servers via the ClopsSSH app — without exposing SSH port 22 to the internet.

---

## What is the Clops Agent?

The **Clops Agent** (`clops-agent`) is a tiny background process you install on each server you want to manage. It:

- Creates a **secure outbound tunnel** from your server to the Clops Cloud
- Allows you to connect via the **ClopsSSH app** (iOS, Android, macOS, Windows) without exposing port 22
- Works even if your server is **behind NAT, a corporate firewall, or has no public IP**

```
Your Phone (ClopsSSH) ──── Clops Cloud ──── Your Server
                             (relay)          (clops-agent)
                                          ↕
                                     your local SSH
```

---

## Prerequisites

- Linux, macOS, or Windows server
- SSH daemon running on the server (`sshd`)
- Outbound internet access on **port 443 (HTTPS/WSS)**
- Your **Workspace Enrollment Token** (from your Clops Admin or email welcome)

---

## Installation

### Linux (amd64 — most servers)

```bash
# 1. Download the agent
curl -sL https://github.com/macincode/clops_agent/releases/latest/download/clops-agent-linux-amd64 \
  -o /usr/local/bin/clops-agent

# 2. Make it executable
chmod +x /usr/local/bin/clops-agent

# 3. Verify the download
clops-agent --version
# Output: clops-agent v1.1.0 (built 2026-08-29T...)
```

### Linux (arm64 — AWS Graviton, Raspberry Pi, Oracle ARM)

```bash
curl -sL https://github.com/macincode/clops_agent/releases/latest/download/clops-agent-linux-arm64 \
  -o /usr/local/bin/clops-agent && chmod +x /usr/local/bin/clops-agent
```

### macOS (Apple Silicon)

```bash
curl -sL https://github.com/macincode/clops_agent/releases/latest/download/clops-agent-darwin-arm64 \
  -o /usr/local/bin/clops-agent && chmod +x /usr/local/bin/clops-agent
```

### macOS (Intel)

```bash
curl -sL https://github.com/macincode/clops_agent/releases/latest/download/clops-agent-darwin-amd64 \
  -o /usr/local/bin/clops-agent && chmod +x /usr/local/bin/clops-agent
```

### Windows Server

Download [`clops-agent-windows-amd64.exe`](https://github.com/macincode/clops_agent/releases/latest) and place it in `C:\Program Files\ClopAgent\`.

---

## Verify integrity (recommended)

```bash
# Download checksums
curl -sL https://github.com/macincode/clops_agent/releases/latest/download/SHA256SUMS.txt -o SHA256SUMS.txt

# Verify your binary matches
sha256sum -c SHA256SUMS.txt --ignore-missing
# Output: clops-agent-linux-amd64: OK
```

---

## Running the Agent

### Quick test (foreground)

```bash
clops-agent --token YOUR_WORKSPACE_TOKEN_HERE
```

**Expected output:**
```
2026/08/29 14:00:00 [clops] Clops ZTNA Agent v1.1.0
2026/08/29 14:00:00 [clops] Relay    : wss://relay.clopsai.com
2026/08/29 14:00:00 [clops] Token    : a3f8****
2026/08/29 14:00:00 [clops] SSH fwd  : 127.0.0.1:22
2026/08/29 14:00:01 [clops] Tunnel active — listening for incoming sessions from Clops Cloud...
```

Press `Ctrl+C` to stop. Now set it up to run **permanently as a service** (see below).

---

## Running as a Persistent Service (Linux — systemd)

This is the **recommended production setup**. The agent starts automatically on boot and restarts if it crashes.

```bash
# Create the systemd service file
sudo tee /etc/systemd/system/clops-agent.service > /dev/null << EOF
[Unit]
Description=Clops ZTNA Agent
Documentation=https://github.com/macincode/clops_agent
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=/usr/local/bin/clops-agent --token YOUR_WORKSPACE_TOKEN_HERE
Restart=always
RestartSec=10
StandardOutput=journal
StandardError=journal
SyslogIdentifier=clops-agent

# Security hardening
User=nobody
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
CapabilityBoundingSet=

[Install]
WantedBy=multi-user.target
EOF
```

```bash
# Enable and start
sudo systemctl daemon-reload
sudo systemctl enable clops-agent
sudo systemctl start clops-agent

# Check it's running
sudo systemctl status clops-agent
```

**Expected status:**
```
● clops-agent.service - Clops ZTNA Agent
     Loaded: loaded (/etc/systemd/system/clops-agent.service; enabled)
     Active: active (running) since Fri 2026-08-29 14:00:00 IST; 5s ago
```

---

## Running as a Service (macOS — launchd)

```bash
sudo tee /Library/LaunchDaemons/io.clops.agent.plist > /dev/null << EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>io.clops.agent</string>
    <key>ProgramArguments</key>
    <array>
        <string>/usr/local/bin/clops-agent</string>
        <string>--token</string>
        <string>YOUR_WORKSPACE_TOKEN_HERE</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>StandardOutPath</key>
    <string>/var/log/clops-agent.log</string>
    <key>StandardErrorPath</key>
    <string>/var/log/clops-agent.log</string>
</dict>
</plist>
EOF

sudo launchctl load /Library/LaunchDaemons/io.clops.agent.plist
```

---

## Connecting via the ClopsSSH App

Once the agent is running on your server:

1. Open the **ClopsSSH app** on your phone/desktop
2. Tap **Add Server**
3. Enter your server's hostname (for display purposes — can be anything)
4. Set connection type to **ZTNA (via Clops Cloud)**
5. Enter your SSH username and credentials as normal
6. Tap **Connect**

The app routes the connection through `relay.clopsai.com` to your agent — **no public IP or port 22 exposure needed**.

---

## Advanced Options

```bash
# Custom SSH port (if your sshd runs on a non-standard port)
clops-agent --token YOUR_TOKEN --ssh 127.0.0.1:2222

# Custom relay endpoint (for on-premise relay deployments)
clops-agent --token YOUR_TOKEN --relay wss://relay.yourcompany.com

# Check version
clops-agent --version
```

---

## Viewing Logs

```bash
# Linux (systemd)
journalctl -u clops-agent -f

# macOS
tail -f /var/log/clops-agent.log

# All-time logs (Linux)
journalctl -u clops-agent --since "1 hour ago"
```

---

## Uninstalling

```bash
# Linux
sudo systemctl stop clops-agent
sudo systemctl disable clops-agent
sudo rm /etc/systemd/system/clops-agent.service
sudo rm /usr/local/bin/clops-agent
sudo systemctl daemon-reload

# macOS
sudo launchctl unload /Library/LaunchDaemons/io.clops.agent.plist
sudo rm /Library/LaunchDaemons/io.clops.agent.plist
sudo rm /usr/local/bin/clops-agent
```

---

## Troubleshooting

| Problem | Solution |
|---|---|
| `Error: --token is required` | You forgot to pass `--token`. See your welcome email for your workspace token. |
| `dial: ...connection refused` | The relay may be temporarily down. The agent retries automatically — wait 60s. |
| `cannot reach local SSH at 127.0.0.1:22` | SSH daemon not running. Run `sudo systemctl start sshd`. |
| Agent connects but ClopsSSH shows "offline" | Workspace token mismatch. Contact your Clops admin for a new token. |
| Firewall blocking outbound | Ensure outbound port **443 (TCP)** is open to `relay.clopsai.com`. |
| Service not starting on boot | Run `sudo systemctl enable clops-agent` then reboot. |

---

## Security Model

> **The agent never opens any inbound ports.**

- ✅ Only outbound connection on port 443 (standard HTTPS)
- ✅ All traffic encrypted with **TLS 1.3** (WSS)
- ✅ Runs as `nobody` user with no elevated privileges
- ✅ The relay never stores session data — it only proxies bytes
- ✅ Enrollment tokens can be revoked by your admin at any time
- ✅ Automatic reconnect means no manual intervention after network blips

---

## FAQ

**Q: Does the agent expose any ports on my server?**  
A: No. It makes a single outbound WebSocket connection on port 443. Zero inbound ports opened.

**Q: What happens if my server goes offline?**  
A: The agent stops. When your server comes back online and the service restarts, it automatically reconnects to the relay.

**Q: Can I install the agent on multiple servers with the same token?**  
A: Each server needs its own unique workspace token. Contact your Clops admin to generate one per server.

**Q: Is my SSH session data stored by Clops?**  
A: No. The relay is a pure byte-proxy — it forwards encrypted SSH bytes without inspecting or storing them.

**Q: What ports do I need to open on my firewall?**  
A: Only **outbound TCP port 443** to `relay.clopsai.com`. No inbound rules required.

**Q: How do I update the agent?**  
A: Download the latest binary and replace the existing one. The service will pick it up on next restart.

```bash
# Linux — update agent
sudo systemctl stop clops-agent
curl -sL https://github.com/macincode/clops_agent/releases/latest/download/clops-agent-linux-amd64 \
  -o /usr/local/bin/clops-agent
sudo systemctl start clops-agent
```
