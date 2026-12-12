// --- CLOCK ---
function updateClock() {
    const now = new Date();
    const clockEl = document.getElementById('clock');
    if (clockEl) {
        clockEl.innerText = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    }
}
setInterval(updateClock, 1000);
updateClock();

// --- OPTIONAL ZTNA HEADERS (for clops SSH ZTNA mode) ---
function apiHeaders(extra = {}) {
    const headers = { ...extra };
    const token = localStorage.getItem('ztna_token');
    const peer = localStorage.getItem('ztna_peer') || 'clops-ssh-ui';
    if (token) {
        headers['Authorization'] = `Bearer ${token}`;
        headers['X-ZTNA-Peer'] = peer;
    }
    return headers;
}

// --- VEHICLE SIMULATOR ---
const simState = {
    battery_soc: 50,
    gear: 'P',
    parking_brake: true,
    ignition: 'ON',
};

function syncSimHud() {
    const set = (id, txt) => {
        const el = document.getElementById(id);
        if (el) el.innerText = txt;
    };
    set('hud_soc', `${simState.battery_soc}%`);
    set('hud_gear', simState.gear);
    set('chk_soc', `${simState.battery_soc}%`);
    set('chk_gear', simState.gear);
    set('chk_brake', simState.parking_brake ? 'Engaged' : 'Released');
    set('chk_ign', simState.ignition);
}

function openSimControls() {
    const dlg = document.getElementById('sim_app');
    if (dlg && !dlg.open) dlg.showModal();
}

function closeSimControls() {
    const dlg = document.getElementById('sim_app');
    if (dlg && dlg.open) dlg.close();
}

function updateSimVal(key, val) {
    if (key === 'soc') {
        document.getElementById('val_soc').innerText = `${val}%`;
        simState.battery_soc = parseInt(val, 10);
    }
    pushSimState();
}

function toggleSim(key) {
    if (key === 'brake') {
        simState.parking_brake = !simState.parking_brake;
        const btn = document.getElementById('sim_brake');
        btn.classList.toggle('active', simState.parking_brake);
        btn.innerText = simState.parking_brake ? 'Engaged' : 'Released';
    }
    pushSimState();
}

function pushSimState() {
    simState.gear = document.getElementById('sim_gear').value;
    simState.ignition = document.getElementById('sim_ign').value;
    syncSimHud();

    fetch('/api/vehicle/state', {
        method: 'POST',
        headers: apiHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify(simState),
    }).catch(console.error);
}

syncSimHud();
pushSimState();

// --- OTA LOGIC ---
let updateAcknowledged = false;

function openOTA() {
    const dlg = document.getElementById('ota_app');
    if (dlg && !dlg.open) dlg.showModal();
    document.getElementById('update_toast').classList.remove('visible');

    const warnBox = document.getElementById('precondition_warn');
    if (warnBox) {
        warnBox.classList.add('hidden');
        warnBox.innerText = '';
    }
}

function closeOTA() {
    const dlg = document.getElementById('ota_app');
    if (dlg && dlg.open) dlg.close();
}

function showView(viewId) {
    const views = ['view_approval', 'view_progress', 'view_success', 'view_failed'];
    views.forEach((id) => {
        const el = document.getElementById(id);
        if (el) el.classList.toggle('hidden', id !== viewId);
    });
}

async function approve() {
    const fail = document.getElementById('fail_check').checked;
    const warnBox = document.getElementById('precondition_warn');

    try {
        const res = await fetch('/api/approve', {
            method: 'POST',
            headers: apiHeaders({ 'Content-Type': 'application/json' }),
            body: JSON.stringify({ simulate_failure: fail }),
        });
        const data = await res.json();

        if (data.ok) {
            if (warnBox) warnBox.classList.add('hidden');
            showView('view_progress');
        } else if (warnBox) {
            warnBox.innerText = `Cannot install: ${data.error}`;
            warnBox.classList.remove('hidden');
        }
    } catch (e) {
        console.error('Approval failed', e);
    }
}

function rebootSystem() {
    closeOTA();
    updateAcknowledged = true;
    document.body.style.opacity = '0.2';
    setTimeout(() => {
        document.body.style.opacity = '1';
    }, 350);
}

// --- TELEMETRY & POLLING ---
function updateBar(id, data) {
    const bar = document.getElementById(`bar_${id}`);
    const label = document.getElementById(`label_${id}`);
    if (bar && data) {
        bar.value = data.percent;
        bar.classList.toggle('success', data.percent === 100);
    }
    if (label && data) {
        label.innerText = `${data.status} (${data.percent}%)`;
    }
}

function renderEcuCard(ecuId, info) {
    const modeEl = document.getElementById(`ecu_${ecuId}_mode`);
    const slotA = document.getElementById(`ecu_${ecuId}_slot_a`);
    const slotB = document.getElementById(`ecu_${ecuId}_slot_b`);
    const verA = document.getElementById(`ecu_${ecuId}_ver_a`);
    const verB = document.getElementById(`ecu_${ecuId}_ver_b`);

    if (!info || !info.ok) {
        if (modeEl) {
            modeEl.innerText = 'OFFLINE';
            modeEl.className = 'badge badge-warn';
        }
        return;
    }

    if (modeEl) {
        modeEl.innerText = info.mode || 'IDLE';
        modeEl.className = 'badge badge-ok';
    }
    const current = info.slots?.current || 'A';
    if (slotA) slotA.classList.toggle('active-slot', current === 'A');
    if (slotB) slotB.classList.toggle('active-slot', current === 'B');
    if (verA) verA.innerText = info.versions?.A || '—';
    if (verB) verB.innerText = info.versions?.B || '—';

    const dtcEl = document.getElementById(`ecu_${ecuId}_dtcs`);
    if (dtcEl) dtcEl.innerText = `${(info.dtcs || []).length} DTCs`;

    const fodEl = document.getElementById(`ecu_${ecuId}_fod`);
    if (fodEl) {
        const activeFod = Object.keys(info.features || {});
        fodEl.innerText = activeFod.length ? `FoD: ${activeFod.join(', ')}` : 'FoD: none';
    }
}

async function readDtcs() {
    try {
        const res = await fetch('/api/diagnostics/dtc', { headers: apiHeaders() });
        const data = await res.json();
        const engCount = data.ecus?.engine?.count ?? 0;
        const adasCount = data.ecus?.adas?.count ?? 0;
        const summary = document.getElementById('diag_summary');
        if (summary) {
            summary.innerText = `Engine: ${engCount} DTCs | ADAS: ${adasCount} DTCs (SoC ${data.freeze_frame?.battery_soc}%)`;
        }
        refreshTelemetry();
    } catch (e) {
        console.error('DTC read failed', e);
    }
}

async function injectTestDtc() {
    try {
        await fetch('/api/diagnostics/dtc', {
            method: 'POST',
            headers: apiHeaders({ 'Content-Type': 'application/json' }),
            body: JSON.stringify({ ecu_id: 'engine', code: 'P0300', description: 'Simulated misfire fault' }),
        });
        await readDtcs();
    } catch (e) {
        console.error('DTC inject failed', e);
    }
}

async function refreshTelemetry() {
    try {
        const [ecuRes, traceRes] = await Promise.all([
            fetch('/api/ecus', { headers: apiHeaders() }),
            fetch('/api/traces?limit=12', { headers: apiHeaders() }),
        ]);

        if (ecuRes.ok) {
            const ecuJson = await ecuRes.json();
            if (ecuJson.ecus) {
                renderEcuCard('engine', ecuJson.ecus.engine);
                renderEcuCard('adas', ecuJson.ecus.adas);
            }
        }

        if (traceRes.ok) {
            const traceJson = await traceRes.json();
            const listEl = document.getElementById('trace_list');
            const countEl = document.getElementById('trace_count');
            if (countEl) countEl.innerText = `${traceJson.count || 0} events`;
            if (listEl && Array.isArray(traceJson.events) && traceJson.events.length) {
                listEl.innerHTML = '';
                traceJson.events
                    .slice()
                    .reverse()
                    .forEach((ev) => {
                        const row = document.createElement('div');
                        row.className = 'trace-row';
                        const ts = (ev.timestamp || '').slice(11, 19);
                        const svc = ev.service || 'sim';
                        const eventName = ev.event || 'EVENT';
                        row.innerHTML = `<span>${ts}</span><span class="trace-svc">${svc}</span><span class="trace-evt">${eventName}</span>`;
                        listEl.appendChild(row);
                    });
            }
        }
    } catch (e) {
        console.error('Telemetry fetch failed', e);
    }
}

async function pollStatus() {
    const otaDlg = document.getElementById('ota_app');
    const otaOpen = Boolean(otaDlg && otaDlg.open);

    try {
        const res = await fetch('/api/status', { headers: apiHeaders() });
        const data = await res.json();
        const s = data.state;

        const fsmBadge = document.getElementById('fsm_badge');
        const widgetState = document.getElementById('widget_ota_state');
        if (fsmBadge) fsmBadge.innerText = s;
        if (widgetState) widgetState.innerText = s;

        if (s === 'NOTIFIED') {
            if (!otaOpen && !data.approved && !updateAcknowledged) {
                document.getElementById('update_toast').classList.add('visible');
            }
        } else if (s === 'WAITING_FOR_APPROVAL') {
            if (otaOpen) showView('view_approval');
        } else if (['DOWNLOADING', 'STAGED', 'INSTALLING', 'VALIDATING'].includes(s)) {
            if (!otaOpen) openOTA();
            showView('view_progress');

            const pRes = await fetch('/api/progress', { headers: apiHeaders() });
            const pData = await pRes.json();

            updateBar('engine', pData.progress.engine);
            updateBar('adas', pData.progress.adas);

            if (pData.logs && pData.logs.length) {
                document.getElementById('term_log').innerText = `> ${pData.logs[pData.logs.length - 1]}`;
            }
        } else if (s === 'SUCCEEDED') {
            if (!updateAcknowledged) {
                if (!otaOpen) openOTA();
                showView('view_success');
            }
        } else if (['FAILED', 'ROLLED_BACK'].includes(s)) {
            if (!updateAcknowledged) {
                if (!otaOpen) openOTA();
                showView('view_failed');
                if (data.details && data.details.reason) {
                    document.getElementById('fail_reason').innerText = data.details.reason;
                }
            }
        }
    } catch (e) {
        console.error(e);
    }
    setTimeout(pollStatus, 1000);
}

function refreshAll() {
    refreshTelemetry();
}

window.openOTA = openOTA;
window.closeOTA = closeOTA;
window.approve = approve;
window.rebootSystem = rebootSystem;
window.openSimControls = openSimControls;
window.closeSimControls = closeSimControls;
window.updateSimVal = updateSimVal;
window.toggleSim = toggleSim;
window.pushSimState = pushSimState;
window.refreshAll = refreshAll;
window.readDtcs = readDtcs;
window.injectTestDtc = injectTestDtc;

pollStatus();
refreshTelemetry();
setInterval(refreshTelemetry, 3000);
