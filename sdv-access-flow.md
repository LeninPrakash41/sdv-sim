# The Automotive SDV Toolkit (V2 Enterprise) features:

### 1. 📈 Live SDV Diagnostics (MQTT Telemetry & CAN Bus Sniffer)
This is accessible directly from any connected server:
1. From the **Home Screen**, tap on any server in your list to open the **Server Details Dashboard**.
2. Scroll down slightly and you will see a large Glassmorphism card titled **"Automotive SDV Toolkit"** with a description.
3. Tap the **"Open SDV Diagnostics"** button.
4. You will instantly enter the full-screen diagnostics module which is split into two tabs at the top:
   - **MQTT Tab:** Enter your broker details, subscribe to a topic, and watch the JSON payloads dynamically render into beautiful streaming `fl_chart` graphs.
   - **CAN Interface Tab:** Enter your interface (e.g., `vcan0`). Tap the **"Load DBC"** button natively to select your `.dbc` file from your device, then tap **"Start"**. You'll see the raw `candump` hex instantly decode into human-readable vehicular signals (RPM, Speed, etc.).

### 2. 🚢 OTA Firmware Deployments
This is accessible globally for massive fleet deployments:
1. From the **Home Screen**, tap the **"Fleet Orchestration"** tab at the bottom navigation bar.
2. Select your target test-track edge nodes (servers) by checking them in the list.
3. Toggle on **"OTA Firmware Rollout Mode"**.
4. Use the native file picker to select your firmware payload (`.bin` or `.tar.gz`) from your device.
5. Tap **Execute**. The payload is pushed concurrently to all selected vehicles via SFTP!

### 3. 🔐 Zero-Trust Offline Vaults & Compliance
This is accessible via your Global Workspace Settings:
1. From the **Home Screen**, navigate to the **Settings** or **Workspace Management** tab.
2. **For Air-gapping:** Tap **"Export Offline Vault"** to generate the encrypted `.clops_sync` file to share via USB with technicians on offline test tracks. (Technicians can import this via the **Cloud Sync -> Import Offline Vault** tab on a disconnected device).
3. **For Compliance:** Tap **"Generate Compliance Report"** to instantly generate the ISO 26262 / WP.29 SOC2 PDF containing the immutable Firestore audit logs of your team's OTA/Diagnostic actions.