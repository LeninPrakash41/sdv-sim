let latestReport = null;

function apiHeaders(extra = {}) {
    const headers = { ...extra };
    const token = localStorage.getItem('ztna_token');
    const peer = localStorage.getItem('ztna_peer') || 'clops-ssh-admin';
    if (token) {
        headers['Authorization'] = `Bearer ${token}`;
        headers['X-ZTNA-Peer'] = peer;
    }
    return headers;
}

function renderEcuTable(ecus) {
    const tbody = document.getElementById('adm_ecu_tbody');
    if (!tbody) return;
    const rows = Object.entries(ecus || {});
    if (!rows.length) {
        tbody.innerHTML = '<tr><td colspan="9" class="trace-empty">No ECU data.</td></tr>';
        return;
    }

    tbody.innerHTML = rows
        .map(([ecuId, info]) => {
            if (!info || !info.ok) {
                return `<tr><td><strong>${ecuId}</strong></td><td colspan="8" class="error-text">OFFLINE (${info?.error || 'timeout'})</td></tr>`;
            }
            const fods = Object.keys(info.features || {}).join(', ') || 'none';
            return `<tr>
                <td><strong>${ecuId}</strong></td>
                <td><span class="badge badge-ok">${info.mode}</span></td>
                <td><strong>Slot ${info.slots?.current || '—'}</strong></td>
                <td>${info.versions?.A || '—'}</td>
                <td>${info.versions?.B || '—'}</td>
                <td>${info.monotonic_counter ?? '—'}</td>
                <td>${info.uds_session || 'DEFAULT'}</td>
                <td>${(info.dtcs || []).length}</td>
                <td>${fods}</td>
            </tr>`;
        })
        .join('');
}

function renderDtcTable(dtcs) {
    const tbody = document.getElementById('adm_dtc_tbody');
    if (!tbody) return;
    if (!dtcs || !dtcs.length) {
        tbody.innerHTML = '<tr><td colspan="5" class="trace-empty">No active DTCs.</td></tr>';
        return;
    }
    tbody.innerHTML = dtcs
        .map(
            (d) => `<tr>
            <td>${d.ecu_id}</td>
            <td><code>${d.code}</code></td>
            <td><span class="badge badge-warn">${d.severity || 'warning'}</span></td>
            <td>${d.description || ''}</td>
            <td>${d.active_version || '—'}</td>
        </tr>`
        )
        .join('');
}

function renderEventSummary(summary) {
    const container = document.getElementById('adm_event_summary');
    if (!container) return;
    const entries = Object.entries(summary || {});
    if (!entries.length) {
        container.innerHTML = '<span class="trace-empty">No events recorded yet.</span>';
        return;
    }
    container.innerHTML = entries
        .sort((a, b) => b[1] - a[1])
        .map(([name, count]) => `<div class="summary-chip"><span>${name}</span><strong>${count}</strong></div>`)
        .join('');
}

function renderTraces() {
    const listEl = document.getElementById('adm_trace_list');
    const filter = document.getElementById('adm_svc_filter')?.value || 'all';
    if (!listEl || !latestReport) return;

    const events = (latestReport.traces || []).filter(
        (ev) => filter === 'all' || ev.service === filter
    );
    if (!events.length) {
        listEl.innerHTML = '<div class="trace-empty">No matching trace events.</div>';
        return;
    }

    listEl.innerHTML = events
        .slice()
        .reverse()
        .map((ev) => {
            const ts = (ev.timestamp || '').slice(11, 19);
            const details = JSON.stringify(ev.data || {});
            return `<div class="trace-row admin-trace-row">
                <span>${ts}</span>
                <span class="trace-svc">${ev.service || 'sim'}</span>
                <span class="trace-evt">${ev.event || 'EVENT'}</span>
                <span class="mono-meta">${details}</span>
            </div>`;
        })
        .join('');
}

async function fetchAdminReport() {
    try {
        const res = await fetch('/api/admin/report?limit=100', { headers: apiHeaders() });
        if (!res.ok) return;
        const data = await res.json();
        latestReport = data;

        const h = data.health || {};
        const vs = data.vehicle_state || {};
        document.getElementById('adm_vin').innerText = h.vehicle_id || 'VIN_SIM_0001';
        document.getElementById('adm_campaign').innerText = `Campaign: ${h.campaign_id || '—'}`;
        document.getElementById('adm_state').innerText = h.state || 'IDLE';
        document.getElementById('kpi_state').innerText = h.state || 'IDLE';
        document.getElementById('kpi_job').innerText = `Job: ${h.job_id || '—'}`;
        document.getElementById('kpi_dtcs').innerText = (data.dtcs || []).length;
        document.getElementById('kpi_freeze').innerText = `SoC ${vs.battery_soc ?? '—'}% | Gear ${vs.gear ?? '—'}`;
        document.getElementById('kpi_traces').innerText = (data.traces || []).length;
        document.getElementById('kpi_updated').innerText = `Last sync: ${new Date().toLocaleTimeString()}`;
        document.getElementById('kpi_ztna').innerText = h.ztna_enforced ? 'ENFORCED' : 'OPEN';

        renderEcuTable(data.ecus);
        renderDtcTable(data.dtcs);
        renderEventSummary(data.trace_summary);
        renderTraces();
    } catch (e) {
        console.error('Failed to fetch admin report', e);
    }
}

async function clearAllDtcs(ecuId) {
    try {
        await fetch('/api/diagnostics/dtc', {
            method: 'POST',
            headers: apiHeaders({ 'Content-Type': 'application/json' }),
            body: JSON.stringify({ ecu_id: ecuId, action: 'clear' }),
        });
        await fetchAdminReport();
    } catch (e) {
        console.error('Failed to clear DTCs', e);
    }
}

function exportReport() {
    if (!latestReport) return;
    const blob = new Blob([JSON.stringify(latestReport, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `sdv-ota-report-${Date.now()}.json`;
    a.click();
    URL.revokeObjectURL(url);
}

window.fetchAdminReport = fetchAdminReport;
window.renderTraces = renderTraces;
window.clearAllDtcs = clearAllDtcs;
window.exportReport = exportReport;

fetchAdminReport();
setInterval(fetchAdminReport, 2000);
