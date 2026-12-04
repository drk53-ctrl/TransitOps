(function () {
    const state = {
        token: localStorage.getItem("transitops_token") || "",
        user: null,
        view: "dashboard",
        charts: [],
    };

    function getApiBaseUrl() {
        const cfg = (window.TRANSITOPS_CONFIG && window.TRANSITOPS_CONFIG.API_BASE_URL) || "";
        if (cfg && cfg !== "__BACKEND_API_URL__") {
            return cfg.replace(/\/+$/, "");
        }
        return "http://127.0.0.1:8000";
    }

    function esc(val) {
        return String(val ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    function showAlert(targetId, msg, type = "error") {
        const el = document.getElementById(targetId);
        if (!el) return;
        if (!msg) {
            el.innerHTML = "";
            return;
        }
        const cls = type === "success" ? "alert-success" : type === "warning" ? "alert-warning" : "alert-error";
        el.innerHTML = `<div class="alert ${cls}">${esc(msg)}</div>`;
    }

    function formatApiError(data, status) {
        if (!data) return `Request failed (${status})`;
        if (typeof data.detail === "string") return data.detail;
        if (Array.isArray(data.detail)) {
            return data.detail
                .map((item) => (item && item.msg ? item.msg : JSON.stringify(item)))
                .join("; ");
        }
        return `Request failed (${status})`;
    }

    async function apiFetch(path, options = {}) {
        const headers = Object.assign({}, options.headers || {});
        if (state.token) {
            headers["Authorization"] = `Bearer ${state.token}`;
        }
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 60000);
        let res;
        try {
            res = await fetch(
                `${getApiBaseUrl()}${path}`,
                Object.assign({}, options, { headers, signal: controller.signal })
            );
        } catch (err) {
            if (err && err.name === "AbortError") {
                throw new Error("Server request timed out. If the Render backend is waking up from sleep, please try again in a few seconds.");
            }
            throw new Error("Could not reach the backend server. Please verify the backend is running and CORS allows this site.");
        } finally {
            clearTimeout(timer);
        }
        const text = await res.text();
        let data = null;
        try {
            data = text ? JSON.parse(text) : null;
        } catch {
            data = { detail: text };
        }
        if (res.status === 401 && !path.startsWith("/auth/")) {
            logout();
            throw new Error("Session expired. Please log in again.");
        }
        if (!res.ok) {
            throw new Error(formatApiError(data, res.status));
        }
        return data;
    }

    function isManagerOrAdmin() {
        return state.user && (state.user.role === "Admin" || state.user.role === "Manager");
    }

    function clearCharts() {
        state.charts.forEach((c) => c.destroy());
        state.charts = [];
    }

    function badgeForStatus(status) {
        if (["Available", "Completed", "Valid"].includes(status)) return "badge-green";
        if (["Running", "Dispatched", "On Trip", "In Progress"].includes(status)) return "badge-blue";
        if (["Scheduled", "Pending", "Maintenance", "Draft"].includes(status)) return "badge-yellow";
        if (["Expired"].includes(status)) return "badge-red";
        return "badge-gray";
    }

    function logout() {
        state.token = "";
        state.user = null;
        localStorage.removeItem("transitops_token");
        document.getElementById("app-screen").style.display = "none";
        document.getElementById("auth-screen").style.display = "flex";
    }

    async function initSession() {
        if (!state.token) {
            logout();
            return;
        }
        try {
            state.user = await apiFetch("/auth/me");
            document.getElementById("auth-screen").style.display = "none";
            document.getElementById("app-screen").style.display = "flex";
            document.getElementById("navbar-user-info").innerHTML =
                `<strong>${esc(state.user.full_name || state.user.email)}</strong> <span class="badge badge-blue">${esc(state.user.role)}</span>`;
            document.getElementById("nav-users-link").style.display = state.user.role === "Admin" ? "block" : "none";
            const hashView = window.location.hash.replace("#", "") || "dashboard";
            await navigate(hashView);
        } catch (err) {
            logout();
            showAlert("auth-alert", err.message);
        }
    }

    async function navigate(view) {
        state.view = view;
        window.location.hash = view;
        showAlert("app-alert", "");
        clearCharts();

        document.querySelectorAll("#sidebar-nav a").forEach((a) => {
            a.classList.toggle("active", a.dataset.view === view);
        });

        const container = document.getElementById("view-container");
        container.innerHTML = `<div class="panel">Loading ${esc(view)}...</div>`;

        try {
            if (view === "dashboard") await renderDashboard(container);
            else if (view === "vehicles") await renderVehicles(container);
            else if (view === "drivers") await renderDrivers(container);
            else if (view === "trips") await renderTrips(container);
            else if (view === "maintenance") await renderMaintenance(container);
            else if (view === "fuel") await renderFuel(container);
            else if (view === "expenses") await renderExpenses(container);
            else if (view === "reports") await renderReports(container);
            else if (view === "users") await renderUsers(container);
            else if (view === "profile") renderProfile(container);
            else await renderDashboard(container);
        } catch (err) {
            showAlert("app-alert", err.message);
            container.innerHTML = "";
        }
    }

    async function renderDashboard(el) {
        const data = await apiFetch("/api/dashboard");
        const s = data.summary;
        const eb = data.expense_breakdown;
        el.innerHTML = `
            <div class="page-header"><h1>Operations Dashboard</h1></div>
            <div class="cards">
                <div class="card"><h3>Total Vehicles</h3><div class="stat-value">${s.total_vehicles}</div><div class="stat-sub">${s.available_vehicles} available · ${s.maintenance_vehicles} maintenance</div></div>
                <div class="card"><h3>Fleet Utilization</h3><div class="stat-value">${s.utilization_rate}%</div><div class="stat-sub">${s.on_trip_vehicles} vehicles on trip</div></div>
                <div class="card"><h3>Drivers Available</h3><div class="stat-value">${s.available_drivers} / ${s.total_drivers}</div><div class="stat-sub">${s.expired_licenses_count} expired · ${s.expiring_licenses_count} expiring soon</div></div>
                <div class="card"><h3>Active Trips</h3><div class="stat-value">${s.active_trips}</div><div class="stat-sub">${s.scheduled_trips} scheduled · ${s.completed_trips} completed</div></div>
                <div class="card"><h3>Maintenance Alerts</h3><div class="stat-value">${s.pending_maintenance}</div><div class="stat-sub">${s.overdue_maintenance} overdue</div></div>
                <div class="card"><h3>Operational Cost</h3><div class="stat-value">₹ ${Number(s.total_expenses).toFixed(2)}</div><div class="stat-sub">Revenue: ₹ ${Number(s.total_revenue).toFixed(2)}</div></div>
            </div>
            <div class="grid-2">
                <div class="panel">
                    <h2>Recent Trips</h2>
                    <div class="table-wrapper"><table>
                        <thead><tr><th>ID</th><th>Vehicle</th><th>Driver</th><th>Route</th><th>Status</th></tr></thead>
                        <tbody>
                            ${data.recent_trips.map((t) => `<tr><td>#${t.id}</td><td>${esc(t.vehicle_number || t.vehicle_id)}</td><td>${esc(t.driver_name || t.driver_id)}</td><td>${esc(t.source)} &rarr; ${esc(t.destination)}</td><td><span class="badge ${badgeForStatus(t.status)}">${esc(t.status)}</span></td></tr>`).join("") || '<tr><td colspan="5">No trips yet.</td></tr>'}
                        </tbody>
                    </table></div>
                </div>
                <div class="panel">
                    <h2>Expense Breakdown</h2>
                    <canvas id="spa-dash-chart" height="200"></canvas>
                </div>
            </div>
        `;
        if (window.Chart) {
            state.charts.push(new Chart(document.getElementById("spa-dash-chart"), {
                type: "doughnut",
                data: {
                    labels: ["Fuel", "Maintenance", "Tolls", "Other"],
                    datasets: [{ data: [eb.fuel_expense, eb.maintenance_expense, eb.toll_expense, eb.other_expense], backgroundColor: ["#2563eb", "#f59e0b", "#10b981", "#64748b"] }],
                },
            }));
        }
    }

    async function renderVehicles(el) {
        const vehicles = await apiFetch("/api/vehicles");
        const canEdit = isManagerOrAdmin();
        el.innerHTML = `
            <div class="page-header"><h1>Vehicles</h1></div>
            ${canEdit ? `
            <form id="spa-vehicle-form" class="card-form">
                <h2>Add Vehicle</h2>
                <div class="form-grid">
                    <div><label>Vehicle Number *</label><input name="vehicle_number" required></div>
                    <div><label>Type *</label><input name="vehicle_type" placeholder="Truck, Van..." required></div>
                    <div><label>Model</label><input name="model"></div>
                    <div><label>Year</label><input name="year" type="number"></div>
                    <div><label>Capacity (kg)</label><input name="capacity" type="number" step="0.1" min="0"></div>
                    <div><label>Odometer (km)</label><input name="odometer" type="number" step="0.1" min="0" value="0"></div>
                    <div><label>Acquisition Cost (₹)</label><input name="acquisition_cost" type="number" step="0.01" min="0" value="0"></div>
                    <div><label>Status</label><select name="status"><option value="Available">Available</option><option value="Maintenance">Maintenance</option><option value="Inactive">Inactive</option></select></div>
                </div>
                <div class="form-actions"><button type="submit">Add Vehicle</button></div>
            </form>` : ""}
            <div class="table-wrapper"><table>
                <thead><tr><th>Number</th><th>Type</th><th>Model</th><th>Capacity</th><th>Odometer</th><th>Status</th>${canEdit ? "<th>Actions</th>" : ""}</tr></thead>
                <tbody>
                    ${vehicles.map((v) => `<tr>
                        <td><strong>${esc(v.vehicle_number)}</strong></td>
                        <td>${esc(v.vehicle_type)}</td>
                        <td>${esc(v.model || "-")}</td>
                        <td>${v.capacity ?? "-"} kg</td>
                        <td>${Number(v.odometer || 0).toFixed(1)} km</td>
                        <td><span class="badge ${badgeForStatus(v.status)}">${esc(v.status)}</span></td>
                        ${canEdit ? `<td><button class="btn-sm btn-danger" data-del-veh="${v.id}">Delete</button></td>` : ""}
                    </tr>`).join("") || '<tr><td colspan="7">No vehicles found.</td></tr>'}
                </tbody>
            </table></div>
        `;
        const form = document.getElementById("spa-vehicle-form");
        if (form) {
            form.onsubmit = async (e) => {
                e.preventDefault();
                const fd = new FormData(form);
                try {
                    await apiFetch("/api/vehicles", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({
                            vehicle_number: fd.get("vehicle_number"),
                            vehicle_type: fd.get("vehicle_type"),
                            model: fd.get("model") || null,
                            year: fd.get("year") ? Number(fd.get("year")) : null,
                            capacity: fd.get("capacity") ? Number(fd.get("capacity")) : null,
                            odometer: Number(fd.get("odometer") || 0),
                            acquisition_cost: Number(fd.get("acquisition_cost") || 0),
                            status: fd.get("status"),
                        }),
                    });
                    await renderVehicles(el);
                } catch (err) {
                    showAlert("app-alert", err.message);
                }
            };
        }
        el.querySelectorAll("[data-del-veh]").forEach((btn) => {
            btn.onclick = async () => {
                if (!confirm("Delete this vehicle?")) return;
                try {
                    await apiFetch(`/api/vehicles/${btn.dataset.delVeh}`, { method: "DELETE" });
                    await renderVehicles(el);
                } catch (err) {
                    showAlert("app-alert", err.message);
                }
            };
        });
    }

    async function renderDrivers(el) {
        const drivers = await apiFetch("/api/drivers");
        const canEdit = isManagerOrAdmin();
        const todayStr = new Date().toISOString().slice(0, 10);
        el.innerHTML = `
            <div class="page-header"><h1>Drivers</h1></div>
            ${canEdit ? `
            <form id="spa-driver-form" class="card-form">
                <h2>Add Driver</h2>
                <div class="form-grid">
                    <div><label>Name *</label><input name="name" required></div>
                    <div><label>Phone</label><input name="phone"></div>
                    <div><label>License Number *</label><input name="license_number" required></div>
                    <div><label>Category</label><select name="license_category"><option value="Commercial">Commercial</option><option value="Light Vehicle">Light Vehicle</option><option value="Hazmat">Hazmat</option></select></div>
                    <div><label>License Expiry *</label><input name="license_expiry" type="date" required></div>
                    <div><label>Safety Score</label><input name="safety_score" type="number" min="0" max="100" value="100"></div>
                </div>
                <div class="form-actions"><button type="submit">Add Driver</button></div>
            </form>` : ""}
            <div class="table-wrapper"><table>
                <thead><tr><th>Name</th><th>License #</th><th>Expiry</th><th>Safety</th><th>Status</th>${canEdit ? "<th>Actions</th>" : ""}</tr></thead>
                <tbody>
                    ${drivers.map((d) => {
                        const expired = !d.license_expiry || d.license_expiry < todayStr;
                        return `<tr>
                            <td><strong>${esc(d.name)}</strong></td>
                            <td>${esc(d.license_number)}</td>
                            <td>${esc(d.license_expiry || "Missing")} ${expired ? '<span class="badge badge-red">Expired</span>' : '<span class="badge badge-green">Valid</span>'}</td>
                            <td>${Number(d.safety_score ?? 100).toFixed(0)}/100</td>
                            <td><span class="badge ${badgeForStatus(d.status)}">${esc(d.status)}</span></td>
                            ${canEdit ? `<td><button class="btn-sm btn-danger" data-del-drv="${d.id}">Delete</button></td>` : ""}
                        </tr>`;
                    }).join("") || '<tr><td colspan="6">No drivers found.</td></tr>'}
                </tbody>
            </table></div>
        `;
        const form = document.getElementById("spa-driver-form");
        if (form) {
            form.onsubmit = async (e) => {
                e.preventDefault();
                const fd = new FormData(form);
                try {
                    await apiFetch("/api/drivers", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({
                            name: fd.get("name"),
                            phone: fd.get("phone") || null,
                            license_number: fd.get("license_number"),
                            license_category: fd.get("license_category"),
                            license_expiry: fd.get("license_expiry"),
                            safety_score: Number(fd.get("safety_score") || 100),
                        }),
                    });
                    await renderDrivers(el);
                } catch (err) {
                    showAlert("app-alert", err.message);
                }
            };
        }
        el.querySelectorAll("[data-del-drv]").forEach((btn) => {
            btn.onclick = async () => {
                if (!confirm("Delete this driver?")) return;
                try {
                    await apiFetch(`/api/drivers/${btn.dataset.delDrv}`, { method: "DELETE" });
                    await renderDrivers(el);
                } catch (err) {
                    showAlert("app-alert", err.message);
                }
            };
        });
    }

    async function renderTrips(el) {
        const [trips, vehicles, drivers] = await Promise.all([
            apiFetch("/api/trips"),
            apiFetch("/api/vehicles"),
            apiFetch("/api/drivers"),
        ]);
        const vMap = Object.fromEntries(vehicles.map((v) => [v.id, v]));
        const dMap = Object.fromEntries(drivers.map((d) => [d.id, d]));

        el.innerHTML = `
            <div class="page-header"><h1>Trips &amp; Dispatch</h1></div>
            <form id="spa-trip-form" class="card-form">
                <h2>Create / Schedule Trip</h2>
                <div class="form-grid">
                    <div><label>Vehicle *</label><select name="vehicle_id" required>${vehicles.map((v) => `<option value="${v.id}">${esc(v.vehicle_number)} (Cap: ${v.capacity ?? "N/A"} kg · ${esc(v.status)})</option>`).join("")}</select></div>
                    <div><label>Driver *</label><select name="driver_id" required>${drivers.map((d) => `<option value="${d.id}">${esc(d.name)} (Exp: ${esc(d.license_expiry || "None")} · ${esc(d.status)})</option>`).join("")}</select></div>
                    <div><label>Source *</label><input name="source" required></div>
                    <div><label>Destination *</label><input name="destination" required></div>
                    <div><label>Cargo Weight (kg)</label><input name="cargo_weight" type="number" step="0.1" min="0" value="0"></div>
                    <div><label>Planned Distance (km)</label><input name="distance" type="number" step="0.1" min="0" value="0"></div>
                    <div><label>Mode</label><select name="status"><option value="Running">Dispatch Now</option><option value="Scheduled">Schedule</option></select></div>
                    <div><label>Toll Cost (₹)</label><input name="toll_cost" type="number" step="0.01" min="0" value="0"></div>
                    <div><label>Revenue (₹)</label><input name="revenue" type="number" step="0.01" min="0" value="0"></div>
                </div>
                <div class="form-actions"><button type="submit">Create Trip</button></div>
            </form>
            <div class="table-wrapper"><table>
                <thead><tr><th>ID</th><th>Vehicle</th><th>Driver</th><th>Route</th><th>Cargo</th><th>Status</th><th>Actions</th></tr></thead>
                <tbody>
                    ${trips.map((t) => `<tr>
                        <td>#${t.id}</td>
                        <td>${esc((vMap[t.vehicle_id] && vMap[t.vehicle_id].vehicle_number) || t.vehicle_id)}</td>
                        <td>${esc((dMap[t.driver_id] && dMap[t.driver_id].name) || t.driver_id)}</td>
                        <td>${esc(t.source)} &rarr; ${esc(t.destination)}</td>
                        <td>${Number(t.cargo_weight || 0).toFixed(1)} kg</td>
                        <td><span class="badge ${badgeForStatus(t.status)}">${esc(t.status)}</span></td>
                        <td class="actions-cell">
                            ${t.status === "Scheduled" ? `<button class="btn-sm btn-success" data-disp-trip="${t.id}">Dispatch</button>` : ""}
                            ${["Running", "Dispatched"].includes(t.status) ? `<button class="btn-sm btn-success" data-comp-trip="${t.id}">Complete</button>` : ""}
                            ${["Scheduled", "Running", "Dispatched"].includes(t.status) ? `<button class="btn-sm btn-danger" data-canc-trip="${t.id}">Cancel</button>` : ""}
                        </td>
                    </tr>`).join("") || '<tr><td colspan="7">No trips yet.</td></tr>'}
                </tbody>
            </table></div>
        `;
        document.getElementById("spa-trip-form").onsubmit = async (e) => {
            e.preventDefault();
            const fd = new FormData(e.target);
            try {
                await apiFetch("/api/trips", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        vehicle_id: Number(fd.get("vehicle_id")),
                        driver_id: Number(fd.get("driver_id")),
                        source: fd.get("source"),
                        destination: fd.get("destination"),
                        cargo_weight: Number(fd.get("cargo_weight") || 0),
                        distance: Number(fd.get("distance") || 0),
                        status: fd.get("status"),
                        toll_cost: Number(fd.get("toll_cost") || 0),
                        revenue: Number(fd.get("revenue") || 0),
                    }),
                });
                await renderTrips(el);
            } catch (err) {
                showAlert("app-alert", err.message);
            }
        };
        el.querySelectorAll("[data-disp-trip]").forEach((b) => (b.onclick = async () => {
            try { await apiFetch(`/api/trips/${b.dataset.dispTrip}/dispatch`, { method: "POST" }); await renderTrips(el); }
            catch (err) { showAlert("app-alert", err.message); }
        }));
        el.querySelectorAll("[data-comp-trip]").forEach((b) => (b.onclick = async () => {
            try { await apiFetch(`/api/trips/${b.dataset.compTrip}/complete`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}) }); await renderTrips(el); }
            catch (err) { showAlert("app-alert", err.message); }
        }));
        el.querySelectorAll("[data-canc-trip]").forEach((b) => (b.onclick = async () => {
            try { await apiFetch(`/api/trips/${b.dataset.cancTrip}/cancel`, { method: "POST" }); await renderTrips(el); }
            catch (err) { showAlert("app-alert", err.message); }
        }));
    }

    async function renderMaintenance(el) {
        const [records, vehicles] = await Promise.all([apiFetch("/api/maintenance"), apiFetch("/api/vehicles")]);
        const vMap = Object.fromEntries(vehicles.map((v) => [v.id, v]));
        el.innerHTML = `
            <div class="page-header"><h1>Maintenance &amp; Service</h1></div>
            <form id="spa-maint-form" class="card-form">
                <h2>Schedule / Log Service</h2>
                <div class="form-grid">
                    <div><label>Vehicle *</label><select name="vehicle_id" required>${vehicles.map((v) => `<option value="${v.id}">${esc(v.vehicle_number)} (${esc(v.status)})</option>`).join("")}</select></div>
                    <div><label>Service Type</label><input name="service_type" value="Routine Service"></div>
                    <div><label>Cost (₹)</label><input name="cost" type="number" step="0.01" min="0" value="0"></div>
                    <div><label>Next Service Date</label><input name="next_service_date" type="date"></div>
                    <div><label>Status</label><select name="status"><option value="Pending">Pending</option><option value="Completed">Completed</option></select></div>
                </div>
                <label>Description</label><textarea name="description" rows="2"></textarea>
                <div class="form-actions"><button type="submit">Save Service</button></div>
            </form>
            <div class="table-wrapper"><table>
                <thead><tr><th>Vehicle</th><th>Type</th><th>Description</th><th>Next Service</th><th>Cost</th><th>Status</th><th>Actions</th></tr></thead>
                <tbody>
                    ${records.map((m) => `<tr>
                        <td>${esc((vMap[m.vehicle_id] && vMap[m.vehicle_id].vehicle_number) || m.vehicle_id)}</td>
                        <td>${esc(m.service_type)}</td>
                        <td>${esc(m.description || "-")}</td>
                        <td>${esc(m.next_service_date || "-")}</td>
                        <td>₹ ${Number(m.cost || 0).toFixed(2)}</td>
                        <td><span class="badge ${badgeForStatus(m.status)}">${esc(m.status)}</span></td>
                        <td>${m.status !== "Completed" ? `<button class="btn-sm btn-success" data-comp-maint="${m.id}">Complete</button>` : ""}</td>
                    </tr>`).join("") || '<tr><td colspan="7">No maintenance records.</td></tr>'}
                </tbody>
            </table></div>
        `;
        document.getElementById("spa-maint-form").onsubmit = async (e) => {
            e.preventDefault();
            const fd = new FormData(e.target);
            try {
                await apiFetch("/api/maintenance", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        vehicle_id: Number(fd.get("vehicle_id")),
                        service_type: fd.get("service_type"),
                        description: fd.get("description") || null,
                        cost: Number(fd.get("cost") || 0),
                        next_service_date: fd.get("next_service_date") || null,
                        status: fd.get("status"),
                    }),
                });
                await renderMaintenance(el);
            } catch (err) {
                showAlert("app-alert", err.message);
            }
        };
        el.querySelectorAll("[data-comp-maint]").forEach((b) => (b.onclick = async () => {
            try { await apiFetch(`/api/maintenance/${b.dataset.compMaint}/complete`, { method: "POST" }); await renderMaintenance(el); }
            catch (err) { showAlert("app-alert", err.message); }
        }));
    }

    async function renderFuel(el) {
        const [fuels, vehicles] = await Promise.all([apiFetch("/api/fuel"), apiFetch("/api/vehicles")]);
        const vMap = Object.fromEntries(vehicles.map((v) => [v.id, v]));
        el.innerHTML = `
            <div class="page-header"><h1>Fuel Management</h1></div>
            <form id="spa-fuel-form" class="card-form">
                <h2>Add Fuel Log</h2>
                <div class="form-grid">
                    <div><label>Vehicle *</label><select name="vehicle_id" required>${vehicles.map((v) => `<option value="${v.id}">${esc(v.vehicle_number)}</option>`).join("")}</select></div>
                    <div><label>Quantity (L) *</label><input name="quantity" type="number" step="0.01" min="0.01" required></div>
                    <div><label>Cost (₹) *</label><input name="cost" type="number" step="0.01" min="0" required></div>
                    <div><label>Odometer (km)</label><input name="odometer" type="number" step="0.1" min="0"></div>
                    <div><label>Station</label><input name="station"></div>
                    <div><label>Date</label><input name="date" type="date" value="${new Date().toISOString().slice(0, 10)}"></div>
                </div>
                <div class="form-actions"><button type="submit">Add Fuel Log</button></div>
            </form>
            <div class="table-wrapper"><table>
                <thead><tr><th>Vehicle</th><th>Quantity</th><th>Cost</th><th>Odometer</th><th>Station</th><th>Date</th></tr></thead>
                <tbody>
                    ${fuels.map((f) => `<tr><td>${esc((vMap[f.vehicle_id] && vMap[f.vehicle_id].vehicle_number) || f.vehicle_id)}</td><td>${Number(f.quantity).toFixed(2)} L</td><td>₹ ${Number(f.cost).toFixed(2)}</td><td>${f.odometer ?? "-"}</td><td>${esc(f.station || "-")}</td><td>${esc(f.date)}</td></tr>`).join("") || '<tr><td colspan="6">No fuel logs.</td></tr>'}
                </tbody>
            </table></div>
        `;
        document.getElementById("spa-fuel-form").onsubmit = async (e) => {
            e.preventDefault();
            const fd = new FormData(e.target);
            try {
                await apiFetch("/api/fuel", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        vehicle_id: Number(fd.get("vehicle_id")),
                        quantity: Number(fd.get("quantity")),
                        cost: Number(fd.get("cost")),
                        odometer: fd.get("odometer") ? Number(fd.get("odometer")) : null,
                        station: fd.get("station") || null,
                        date: fd.get("date") || null,
                    }),
                });
                await renderFuel(el);
            } catch (err) {
                showAlert("app-alert", err.message);
            }
        };
    }

    async function renderExpenses(el) {
        const [expenses, summary, vehicles] = await Promise.all([
            apiFetch("/api/expenses"),
            apiFetch("/api/expenses/summary"),
            apiFetch("/api/vehicles"),
        ]);
        const vMap = Object.fromEntries(vehicles.map((v) => [v.id, v]));
        el.innerHTML = `
            <div class="page-header"><h1>Operational Expenses</h1></div>
            <div class="cards">
                <div class="card"><h3>Total Operational</h3><div class="stat-value">₹ ${summary.total_expense.toFixed(2)}</div></div>
                <div class="card"><h3>Fuel</h3><div class="stat-value">₹ ${summary.fuel_expense.toFixed(2)}</div></div>
                <div class="card"><h3>Maintenance &amp; Repairs</h3><div class="stat-value">₹ ${summary.maintenance_expense.toFixed(2)}</div></div>
                <div class="card"><h3>Tolls</h3><div class="stat-value">₹ ${summary.toll_expense.toFixed(2)}</div></div>
                <div class="card"><h3>Other</h3><div class="stat-value">₹ ${summary.other_expense.toFixed(2)}</div></div>
            </div>
            <form id="spa-exp-form" class="card-form">
                <h2>Add Expense</h2>
                <div class="form-grid">
                    <div><label>Category *</label><select name="category"><option value="Tolls">Tolls</option><option value="Repairs">Repairs</option><option value="Maintenance">Maintenance</option><option value="Insurance">Insurance</option><option value="Other">Other</option></select></div>
                    <div><label>Vehicle</label><select name="vehicle_id"><option value="">-- Fleet-wide --</option>${vehicles.map((v) => `<option value="${v.id}">${esc(v.vehicle_number)}</option>`).join("")}</select></div>
                    <div><label>Amount (₹) *</label><input name="amount" type="number" step="0.01" min="0" required></div>
                    <div><label>Date</label><input name="date" type="date" value="${new Date().toISOString().slice(0, 10)}"></div>
                </div>
                <label>Description</label><textarea name="description" rows="2"></textarea>
                <div class="form-actions"><button type="submit">Add Expense</button></div>
            </form>
            <div class="table-wrapper"><table>
                <thead><tr><th>Category</th><th>Vehicle</th><th>Description</th><th>Amount</th><th>Date</th><th>Source</th></tr></thead>
                <tbody>
                    ${expenses.map((x) => `<tr><td><span class="badge badge-blue">${esc(x.category)}</span></td><td>${esc((vMap[x.vehicle_id] && vMap[x.vehicle_id].vehicle_number) || "-")}</td><td>${esc(x.description || "-")}</td><td>₹ ${Number(x.amount).toFixed(2)}</td><td>${esc(x.date)}</td><td>${esc(x.source_type || "manual")}</td></tr>`).join("") || '<tr><td colspan="6">No expenses yet.</td></tr>'}
                </tbody>
            </table></div>
        `;
        document.getElementById("spa-exp-form").onsubmit = async (e) => {
            e.preventDefault();
            const fd = new FormData(e.target);
            try {
                await apiFetch("/api/expenses", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        category: fd.get("category"),
                        vehicle_id: fd.get("vehicle_id") ? Number(fd.get("vehicle_id")) : null,
                        amount: Number(fd.get("amount")),
                        description: fd.get("description") || null,
                        date: fd.get("date") || null,
                    }),
                });
                await renderExpenses(el);
            } catch (err) {
                showAlert("app-alert", err.message);
            }
        };
    }

    async function renderReports(el) {
        const r = await apiFetch("/api/reports");
        el.innerHTML = `
            <h1>Reports &amp; Analytics</h1>
            <div class="cards">
                <div class="card"><h3>Fleet Utilization</h3><div class="stat-value">${r.utilization_percent}%</div><div class="stat-sub">${r.active_trips} active · ${r.completed_trips} completed</div></div>
                <div class="card"><h3>Total Distance</h3><div class="stat-value">${r.total_distance.toFixed(1)} km</div><div class="stat-sub">Fuel Eff: ${r.fuel_efficiency} km/L</div></div>
                <div class="card"><h3>Total Cost</h3><div class="stat-value">₹ ${r.total_expense.toFixed(2)}</div><div class="stat-sub">Cost/km: ₹ ${r.cost_per_km.toFixed(2)}</div></div>
                <div class="card"><h3>Net Profit</h3><div class="stat-value">₹ ${r.net_profit.toFixed(2)}</div><div class="stat-sub">Revenue: ₹ ${r.total_revenue.toFixed(2)}</div></div>
                <div class="card"><h3>Fleet ROI</h3><div class="stat-value">${r.fleet_roi}%</div></div>
            </div>
            <div class="table-wrapper"><table>
                <thead><tr><th>Vehicle</th><th>Trips</th><th>Distance</th><th>Fuel (L)</th><th>Total Cost</th><th>Revenue</th><th>Net Profit</th><th>ROI %</th></tr></thead>
                <tbody>
                    ${r.vehicle_metrics.map((vm) => `<tr><td><strong>${esc(vm.vehicle_number)}</strong></td><td>${vm.trip_count}</td><td>${vm.total_distance.toFixed(1)} km</td><td>${vm.fuel_litres.toFixed(1)}</td><td>₹ ${vm.total_expense.toFixed(2)}</td><td>₹ ${vm.revenue.toFixed(2)}</td><td>₹ ${vm.net_profit.toFixed(2)}</td><td>${vm.roi_percent}%</td></tr>`).join("") || '<tr><td colspan="8">No data yet.</td></tr>'}
                </tbody>
            </table></div>
        `;
    }

    async function renderUsers(el) {
        const users = await apiFetch("/api/users");
        el.innerHTML = `
            <h1>User Management (RBAC)</h1>
            <form id="spa-user-form" class="card-form">
                <h2>Create User</h2>
                <div class="form-grid">
                    <div><label>Full Name</label><input name="full_name"></div>
                    <div><label>Email *</label><input name="email" type="email" required></div>
                    <div><label>Password *</label><input name="password" type="password" minlength="4" required></div>
                    <div><label>Role *</label><select name="role"><option value="Staff">Staff</option><option value="Manager">Manager</option><option value="Admin">Admin</option></select></div>
                </div>
                <div class="form-actions"><button type="submit">Create User</button></div>
            </form>
            <div class="table-wrapper"><table>
                <thead><tr><th>ID</th><th>Name</th><th>Email</th><th>Role</th><th>Status</th><th>Actions</th></tr></thead>
                <tbody>
                    ${users.map((u) => `<tr>
                        <td>#${u.id}</td>
                        <td>${esc(u.full_name || "-")}</td>
                        <td>${esc(u.email)}</td>
                        <td><span class="badge badge-blue">${esc(u.role)}</span></td>
                        <td>${u.is_active ? "Active" : "Inactive"}</td>
                        <td>${u.id !== state.user.id ? `<button class="btn-sm btn-danger" data-del-usr="${u.id}">Delete</button>` : "Current User"}</td>
                    </tr>`).join("")}
                </tbody>
            </table></div>
        `;
        document.getElementById("spa-user-form").onsubmit = async (e) => {
            e.preventDefault();
            const fd = new FormData(e.target);
            try {
                await apiFetch("/api/users", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        full_name: fd.get("full_name") || null,
                        email: fd.get("email"),
                        password: fd.get("password"),
                        role: fd.get("role"),
                    }),
                });
                await renderUsers(el);
            } catch (err) {
                showAlert("app-alert", err.message);
            }
        };
        el.querySelectorAll("[data-del-usr]").forEach((b) => (b.onclick = async () => {
            if (!confirm("Delete this user?")) return;
            try { await apiFetch(`/api/users/${b.dataset.delUsr}`, { method: "DELETE" }); await renderUsers(el); }
            catch (err) { showAlert("app-alert", err.message); }
        }));
    }

    function renderProfile(el) {
        el.innerHTML = `
            <h1>Account Profile</h1>
            <div class="panel">
                <p><strong>ID:</strong> #${state.user.id}</p>
                <p><strong>Name:</strong> ${esc(state.user.full_name || "Not set")}</p>
                <p><strong>Email:</strong> ${esc(state.user.email)}</p>
                <p><strong>Role:</strong> <span class="badge badge-blue">${esc(state.user.role)}</span></p>
            </div>
        `;
    }

    // Event bindings
    function setAuthMode(mode) {
        const forms = {
            login: document.getElementById("login-form"),
            signup: document.getElementById("signup-form"),
            forgot: document.getElementById("forgot-form"),
            reset: document.getElementById("reset-form"),
        };
        Object.entries(forms).forEach(([key, formEl]) => {
            if (formEl) formEl.style.display = key === mode ? "block" : "none";
        });

        const subtitles = {
            login: "Sign in to manage fleet operations",
            signup: "Create a TransitOps account",
            forgot: "Enter your registered email to receive a 6-digit OTP",
            reset: "Enter the 6-digit OTP sent to your email and choose a new password",
        };
        document.getElementById("auth-subtitle").textContent = subtitles[mode] || subtitles.login;

        const toggleLink = document.getElementById("toggle-auth-mode");
        toggleLink.dataset.mode = mode;
        toggleLink.textContent = mode === "login" ? "Create an account" : "Back to Login";
        showAlert("auth-alert", "");
    }

    document.getElementById("toggle-auth-mode").onclick = (e) => {
        e.preventDefault();
        const currentMode = e.target.dataset.mode || "login";
        setAuthMode(currentMode === "login" ? "signup" : "login");
    };

    document.getElementById("open-forgot-password").onclick = (e) => {
        e.preventDefault();
        const loginEmail = document.getElementById("login-email").value.trim();
        setAuthMode("forgot");
        if (loginEmail) {
            document.getElementById("forgot-email").value = loginEmail;
        }
    };

    document.getElementById("open-reset-password").onclick = (e) => {
        e.preventDefault();
        const forgotEmail = document.getElementById("forgot-email").value.trim();
        setAuthMode("reset");
        if (forgotEmail) {
            document.getElementById("reset-email").value = forgotEmail;
        }
    };

    document.getElementById("resend-otp-link").onclick = (e) => {
        e.preventDefault();
        const resetEmail = document.getElementById("reset-email").value.trim();
        setAuthMode("forgot");
        if (resetEmail) {
            document.getElementById("forgot-email").value = resetEmail;
        }
    };

    async function signInWithCredentials(email, password) {
        const body = new URLSearchParams({
            username: email.trim(),
            password: password,
        });
        const data = await apiFetch("/auth/token", {
            method: "POST",
            headers: { "Content-Type": "application/x-www-form-urlencoded" },
            body: body.toString(),
        });
        state.token = data.access_token;
        localStorage.setItem("transitops_token", state.token);
        await initSession();
    }

    document.getElementById("login-form").onsubmit = async (e) => {
        e.preventDefault();
        showAlert("auth-alert", "");
        const btn = document.getElementById("login-submit-btn");
        const prevText = btn.textContent;
        btn.disabled = true;
        btn.textContent = "Signing in...";
        try {
            await signInWithCredentials(
                document.getElementById("login-email").value,
                document.getElementById("login-password").value
            );
        } catch (err) {
            showAlert("auth-alert", err.message);
        } finally {
            btn.disabled = false;
            btn.textContent = prevText;
        }
    };

    document.getElementById("signup-form").onsubmit = async (e) => {
        e.preventDefault();
        showAlert("auth-alert", "");
        const btn = document.getElementById("signup-submit-btn");
        const prevText = btn.textContent;
        btn.disabled = true;
        btn.textContent = "Creating account...";
        const email = document.getElementById("signup-email").value.trim();
        const password = document.getElementById("signup-password").value;
        try {
            await apiFetch("/auth/api-signup", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    full_name: document.getElementById("signup-name").value || null,
                    email: email,
                    password: password,
                    role: document.getElementById("signup-role").value,
                }),
            });
            try {
                await signInWithCredentials(email, password);
            } catch {
                document.getElementById("toggle-auth-mode").click();
                document.getElementById("login-email").value = email;
                showAlert("auth-alert", "Account created! Please sign in.", "success");
            }
        } catch (err) {
            showAlert("auth-alert", err.message);
        } finally {
            btn.disabled = false;
            btn.textContent = prevText;
        }
    };

    document.getElementById("forgot-form").onsubmit = async (e) => {
        e.preventDefault();
        showAlert("auth-alert", "");
        const btn = document.getElementById("forgot-submit-btn");
        const prevText = btn.textContent;
        btn.disabled = true;
        btn.textContent = "Sending OTP...";
        const email = document.getElementById("forgot-email").value.trim();
        try {
            const data = await apiFetch("/auth/api-forgot-password", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ email }),
            });
            setAuthMode("reset");
            document.getElementById("reset-email").value = email;
            showAlert("auth-alert", data.message || "OTP sent! Check your email.", "success");
        } catch (err) {
            showAlert("auth-alert", err.message);
        } finally {
            btn.disabled = false;
            btn.textContent = prevText;
        }
    };

    document.getElementById("reset-form").onsubmit = async (e) => {
        e.preventDefault();
        showAlert("auth-alert", "");
        const email = document.getElementById("reset-email").value.trim();
        const otp = document.getElementById("reset-otp").value.trim();
        const newPassword = document.getElementById("reset-password").value;
        const confirmPassword = document.getElementById("reset-confirm-password").value;
        if (newPassword !== confirmPassword) {
            showAlert("auth-alert", "Passwords do not match.");
            return;
        }
        const btn = document.getElementById("reset-submit-btn");
        const prevText = btn.textContent;
        btn.disabled = true;
        btn.textContent = "Resetting...";
        try {
            const data = await apiFetch("/auth/api-reset-password", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    email,
                    otp,
                    new_password: newPassword,
                    confirm_password: confirmPassword,
                }),
            });
            setAuthMode("login");
            document.getElementById("login-email").value = email;
            document.getElementById("login-password").value = "";
            showAlert("auth-alert", data.message || "Password reset successfully. Please log in.", "success");
        } catch (err) {
            showAlert("auth-alert", err.message);
        } finally {
            btn.disabled = false;
            btn.textContent = prevText;
        }
    };

    document.getElementById("logout-btn").onclick = logout;
    document.querySelectorAll("#sidebar-nav a").forEach((a) => {
        a.onclick = (e) => {
            e.preventDefault();
            navigate(a.dataset.view);
        };
    });

    // Wake up Render free-tier backend in the background as soon as the page loads
    fetch(`${getApiBaseUrl()}/api/health`).catch(() => {});
    initSession();
})();
