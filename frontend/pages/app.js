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

    function setServerStatus(status, label) {
        const cls =
            status === "online"
                ? "server-pill server-pill-online"
                : status === "offline"
                ? "server-pill server-pill-offline"
                : "server-pill server-pill-waking";
        ["auth-server-status", "navbar-server-status"].forEach((id) => {
            const el = document.getElementById(id);
            if (!el) return;
            el.className = cls;
            el.textContent = label;
        });
    }

    function showAlert(targetId, msg, type = "error") {
        const el = document.getElementById(targetId);
        if (!el) return;
        if (!msg) {
            el.innerHTML = "";
            return;
        }
        const cls =
            type === "success"
                ? "alert-success"
                : type === "warning"
                ? "alert-warning"
                : "alert-error";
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
            setServerStatus("online", "Online");
        } catch (err) {
            if (err && err.name === "AbortError") {
                setServerStatus("waking", "Waking server...");
                throw new Error(
                    "Server request timed out. If the Render backend is waking up from sleep, please try again in a few seconds."
                );
            }
            setServerStatus("offline", "Offline");
            throw new Error(
                "Could not reach the backend server. Please verify the backend is running and CORS allows this site."
            );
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

    async function pingBackend() {
        setServerStatus("waking", "Waking server...");
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 20000);
        try {
            const res = await fetch(`${getApiBaseUrl()}/api/health`, { signal: controller.signal });
            if (res.ok) {
                setServerStatus("online", "Online");
            } else {
                setServerStatus("offline", "Backend Error");
            }
        } catch {
            setServerStatus("waking", "Waking up...");
        } finally {
            clearTimeout(timer);
        }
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
        if (["Expired", "Cancelled"].includes(status)) return "badge-red";
        return "badge-gray";
    }

    function openModal(title, html, onMount) {
        const modal = document.getElementById("app-modal");
        document.getElementById("modal-title").textContent = title;
        showAlert("modal-alert", "");
        const body = document.getElementById("modal-body");
        body.innerHTML = html;
        modal.style.display = "flex";
        if (typeof onMount === "function") {
            onMount(body);
        }
    }

    function closeModal() {
        const modal = document.getElementById("app-modal");
        modal.style.display = "none";
        document.getElementById("modal-body").innerHTML = "";
        showAlert("modal-alert", "");
    }

    function closeMobileNav() {
        const sidebar = document.getElementById("app-sidebar");
        if (sidebar) sidebar.classList.remove("open");
    }

    function logout() {
        state.token = "";
        state.user = null;
        localStorage.removeItem("transitops_token");
        closeModal();
        closeMobileNav();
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
            document.getElementById("nav-users-link").style.display =
                state.user.role === "Admin" ? "block" : "none";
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
        closeMobileNav();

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
        const expiredDrivers = data.expired_license_drivers || [];
        const upcomingMaint = data.upcoming_maintenance || [];

        el.innerHTML = `
            <div class="page-header">
                <h1>Operations Dashboard</h1>
                <div class="actions-cell">
                    <button type="button" class="btn" id="dash-go-trips">+ Dispatch Trip</button>
                    <button type="button" class="btn btn-secondary" id="dash-go-reports">View Analytics</button>
                </div>
            </div>
            <div class="cards">
                <div class="card"><h3>Total Vehicles</h3><div class="stat-value">${s.total_vehicles}</div><div class="stat-sub">${s.available_vehicles} available · ${s.maintenance_vehicles} maintenance</div></div>
                <div class="card"><h3>Fleet Utilization</h3><div class="stat-value">${s.utilization_rate}%</div><div class="stat-sub">${s.on_trip_vehicles} vehicles on trip</div></div>
                <div class="card"><h3>Drivers Available</h3><div class="stat-value">${s.available_drivers} / ${s.total_drivers}</div><div class="stat-sub">${s.expired_licenses_count} expired · ${s.expiring_licenses_count} expiring soon</div></div>
                <div class="card"><h3>Active Trips</h3><div class="stat-value">${s.active_trips}</div><div class="stat-sub">${s.scheduled_trips} scheduled · ${s.completed_trips} completed</div></div>
                <div class="card"><h3>Maintenance Alerts</h3><div class="stat-value">${s.pending_maintenance}</div><div class="stat-sub">${s.overdue_maintenance} overdue</div></div>
                <div class="card"><h3>Operational Cost</h3><div class="stat-value">₹ ${Number(s.total_expenses).toFixed(2)}</div><div class="stat-sub">Revenue: ₹ ${Number(s.total_revenue).toFixed(2)}</div></div>
            </div>
            ${expiredDrivers.length ? `<div class="alert alert-error"><strong>License Alert:</strong> ${expiredDrivers.length} driver(s) have expired licenses and are blocked from dispatch: ${expiredDrivers.map((d) => esc(d.name)).join(", ")}.</div>` : ""}
            ${s.overdue_maintenance > 0 ? `<div class="alert alert-warning"><strong>Maintenance Alert:</strong> ${s.overdue_maintenance} maintenance schedule(s) are overdue.</div>` : ""}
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
            <div class="panel" style="margin-top:20px;">
                <h2>Upcoming &amp; Pending Maintenance</h2>
                <div class="table-wrapper"><table>
                    <thead><tr><th>Vehicle</th><th>Type</th><th>Description</th><th>Next Service</th><th>Status</th></tr></thead>
                    <tbody>
                        ${upcomingMaint.map((m) => `<tr><td>${esc(m.vehicle_number || m.vehicle_id)}</td><td>${esc(m.service_type)}</td><td>${esc(m.description || "-")}</td><td>${esc(m.next_service_date || "-")}</td><td><span class="badge ${badgeForStatus(m.status)}">${esc(m.status)}</span></td></tr>`).join("") || '<tr><td colspan="5">No pending or upcoming maintenance alerts.</td></tr>'}
                    </tbody>
                </table></div>
            </div>
        `;
        document.getElementById("dash-go-trips").onclick = () => navigate("trips");
        document.getElementById("dash-go-reports").onclick = () => navigate("reports");

        if (window.Chart) {
            state.charts.push(
                new Chart(document.getElementById("spa-dash-chart"), {
                    type: "doughnut",
                    data: {
                        labels: ["Fuel", "Maintenance", "Tolls", "Other"],
                        datasets: [
                            {
                                data: [
                                    eb.fuel_expense,
                                    eb.maintenance_expense,
                                    eb.toll_expense,
                                    eb.other_expense,
                                ],
                                backgroundColor: ["#2563eb", "#f59e0b", "#10b981", "#64748b"],
                            },
                        ],
                    },
                    options: { responsive: true, plugins: { legend: { position: "bottom" } } },
                })
            );
        }
    }

    async function renderVehicles(el, filters = { status: "All", search: "" }) {
        const params = new URLSearchParams();
        if (filters.status && filters.status !== "All") params.set("status", filters.status);
        if (filters.search) params.set("search", filters.search);
        const query = params.toString() ? `?${params.toString()}` : "";
        const vehicles = await apiFetch(`/api/vehicles${query}`);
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
            <div class="toolbar">
                <input type="search" id="veh-search" placeholder="Search number, type, model..." value="${esc(filters.search || "")}">
                <select id="veh-status-filter">
                    ${["All", "Available", "On Trip", "Maintenance", "Inactive"].map((st) => `<option value="${st}" ${filters.status === st ? "selected" : ""}>${st}</option>`).join("")}
                </select>
                <button type="button" class="btn-secondary" id="veh-apply-filter">Filter</button>
            </div>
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
                        ${canEdit ? `<td class="actions-cell">
                            <button class="btn-sm btn-secondary" data-edit-veh="${v.id}">Edit</button>
                            <button class="btn-sm btn-danger" data-del-veh="${v.id}">Delete</button>
                        </td>` : ""}
                    </tr>`).join("") || `<tr><td colspan="${canEdit ? 7 : 6}">No vehicles found.</td></tr>`}
                </tbody>
            </table></div>
        `;

        const vMap = Object.fromEntries(vehicles.map((v) => [String(v.id), v]));
        const applyFilter = () =>
            renderVehicles(el, {
                status: document.getElementById("veh-status-filter").value,
                search: document.getElementById("veh-search").value.trim(),
            });
        document.getElementById("veh-apply-filter").onclick = applyFilter;
        document.getElementById("veh-status-filter").onchange = applyFilter;
        document.getElementById("veh-search").onkeydown = (e) => {
            if (e.key === "Enter") applyFilter();
        };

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
                    await renderVehicles(el, filters);
                } catch (err) {
                    showAlert("app-alert", err.message);
                }
            };
        }

        el.querySelectorAll("[data-edit-veh]").forEach((btn) => {
            btn.onclick = () => {
                const v = vMap[btn.dataset.editVeh];
                if (!v) return;
                openModal(
                    `Edit Vehicle ${v.vehicle_number}`,
                    `<form id="modal-veh-form">
                        <div class="form-grid">
                            <div><label>Vehicle Number *</label><input name="vehicle_number" value="${esc(v.vehicle_number)}" required></div>
                            <div><label>Type *</label><input name="vehicle_type" value="${esc(v.vehicle_type)}" required></div>
                            <div><label>Model</label><input name="model" value="${esc(v.model || "")}"></div>
                            <div><label>Year</label><input name="year" type="number" value="${esc(v.year ?? "")}"></div>
                            <div><label>Capacity (kg)</label><input name="capacity" type="number" step="0.1" min="0" value="${esc(v.capacity ?? "")}"></div>
                            <div><label>Odometer (km)</label><input name="odometer" type="number" step="0.1" min="0" value="${esc(v.odometer ?? 0)}"></div>
                            <div><label>Acquisition Cost (₹)</label><input name="acquisition_cost" type="number" step="0.01" min="0" value="${esc(v.acquisition_cost ?? 0)}"></div>
                            <div><label>Status</label><select name="status">
                                ${["Available", "On Trip", "Maintenance", "Inactive"].map((st) => `<option value="${st}" ${v.status === st ? "selected" : ""}>${st}</option>`).join("")}
                            </select></div>
                        </div>
                        <div class="form-actions"><button type="submit">Save Changes</button></div>
                    </form>`,
                    (body) => {
                        body.querySelector("#modal-veh-form").onsubmit = async (e) => {
                            e.preventDefault();
                            const fd = new FormData(e.target);
                            try {
                                await apiFetch(`/api/vehicles/${v.id}`, {
                                    method: "PUT",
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
                                closeModal();
                                await renderVehicles(el, filters);
                            } catch (err) {
                                showAlert("modal-alert", err.message);
                            }
                        };
                    }
                );
            };
        });

        el.querySelectorAll("[data-del-veh]").forEach((btn) => {
            btn.onclick = async () => {
                if (!confirm("Delete this vehicle?")) return;
                try {
                    await apiFetch(`/api/vehicles/${btn.dataset.delVeh}`, { method: "DELETE" });
                    await renderVehicles(el, filters);
                } catch (err) {
                    showAlert("app-alert", err.message);
                }
            };
        });
    }

    async function renderDrivers(el, filters = { status: "All", search: "" }) {
        const params = new URLSearchParams();
        if (filters.status && filters.status !== "All") params.set("status", filters.status);
        if (filters.search) params.set("search", filters.search);
        const query = params.toString() ? `?${params.toString()}` : "";
        const drivers = await apiFetch(`/api/drivers${query}`);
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
            <div class="toolbar">
                <input type="search" id="drv-search" placeholder="Search name, license, phone..." value="${esc(filters.search || "")}">
                <select id="drv-status-filter">
                    ${["All", "Available", "On Trip", "Inactive"].map((st) => `<option value="${st}" ${filters.status === st ? "selected" : ""}>${st}</option>`).join("")}
                </select>
                <button type="button" class="btn-secondary" id="drv-apply-filter">Filter</button>
            </div>
            <div class="table-wrapper"><table>
                <thead><tr><th>Name</th><th>Phone</th><th>License #</th><th>Expiry</th><th>Safety</th><th>Status</th>${canEdit ? "<th>Actions</th>" : ""}</tr></thead>
                <tbody>
                    ${drivers.map((d) => {
                        const expired = !d.license_expiry || d.license_expiry < todayStr;
                        return `<tr>
                            <td><strong>${esc(d.name)}</strong></td>
                            <td>${esc(d.phone || "-")}</td>
                            <td>${esc(d.license_number)}</td>
                            <td>${esc(d.license_expiry || "Missing")} ${expired ? '<span class="badge badge-red">Expired</span>' : '<span class="badge badge-green">Valid</span>'}</td>
                            <td>${Number(d.safety_score ?? 100).toFixed(0)}/100 (${d.incident_count ?? 0} inc.)</td>
                            <td><span class="badge ${badgeForStatus(d.status)}">${esc(d.status)}</span></td>
                            ${canEdit ? `<td class="actions-cell">
                                <button class="btn-sm btn-secondary" data-edit-drv="${d.id}">Edit</button>
                                <button class="btn-sm btn-danger" data-del-drv="${d.id}">Delete</button>
                            </td>` : ""}
                        </tr>`;
                    }).join("") || `<tr><td colspan="${canEdit ? 7 : 6}">No drivers found.</td></tr>`}
                </tbody>
            </table></div>
        `;

        const dMap = Object.fromEntries(drivers.map((d) => [String(d.id), d]));
        const applyFilter = () =>
            renderDrivers(el, {
                status: document.getElementById("drv-status-filter").value,
                search: document.getElementById("drv-search").value.trim(),
            });
        document.getElementById("drv-apply-filter").onclick = applyFilter;
        document.getElementById("drv-status-filter").onchange = applyFilter;
        document.getElementById("drv-search").onkeydown = (e) => {
            if (e.key === "Enter") applyFilter();
        };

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
                    await renderDrivers(el, filters);
                } catch (err) {
                    showAlert("app-alert", err.message);
                }
            };
        }

        el.querySelectorAll("[data-edit-drv]").forEach((btn) => {
            btn.onclick = () => {
                const d = dMap[btn.dataset.editDrv];
                if (!d) return;
                openModal(
                    `Edit Driver ${d.name}`,
                    `<form id="modal-drv-form">
                        <div class="form-grid">
                            <div><label>Name *</label><input name="name" value="${esc(d.name)}" required></div>
                            <div><label>Phone</label><input name="phone" value="${esc(d.phone || "")}"></div>
                            <div><label>License Number *</label><input name="license_number" value="${esc(d.license_number)}" required></div>
                            <div><label>Category</label><select name="license_category">
                                ${["Commercial", "Light Vehicle", "Hazmat"].map((c) => `<option value="${c}" ${d.license_category === c ? "selected" : ""}>${c}</option>`).join("")}
                            </select></div>
                            <div><label>License Expiry</label><input name="license_expiry" type="date" value="${esc(d.license_expiry || "")}"></div>
                            <div><label>Safety Score</label><input name="safety_score" type="number" min="0" max="100" value="${esc(d.safety_score ?? 100)}"></div>
                            <div><label>Incidents</label><input name="incident_count" type="number" min="0" value="${esc(d.incident_count ?? 0)}"></div>
                            <div><label>Status</label><select name="status">
                                ${["Available", "On Trip", "Inactive"].map((st) => `<option value="${st}" ${d.status === st ? "selected" : ""}>${st}</option>`).join("")}
                            </select></div>
                        </div>
                        <label>Safety Notes</label><textarea name="safety_notes" rows="2">${esc(d.safety_notes || "")}</textarea>
                        <div class="form-actions"><button type="submit">Save Changes</button></div>
                    </form>`,
                    (body) => {
                        body.querySelector("#modal-drv-form").onsubmit = async (e) => {
                            e.preventDefault();
                            const fd = new FormData(e.target);
                            try {
                                await apiFetch(`/api/drivers/${d.id}`, {
                                    method: "PUT",
                                    headers: { "Content-Type": "application/json" },
                                    body: JSON.stringify({
                                        name: fd.get("name"),
                                        phone: fd.get("phone") || null,
                                        license_number: fd.get("license_number"),
                                        license_category: fd.get("license_category"),
                                        license_expiry: fd.get("license_expiry") || null,
                                        safety_score: Number(fd.get("safety_score") || 100),
                                        incident_count: Number(fd.get("incident_count") || 0),
                                        safety_notes: fd.get("safety_notes") || null,
                                        status: fd.get("status"),
                                    }),
                                });
                                closeModal();
                                await renderDrivers(el, filters);
                            } catch (err) {
                                showAlert("modal-alert", err.message);
                            }
                        };
                    }
                );
            };
        });

        el.querySelectorAll("[data-del-drv]").forEach((btn) => {
            btn.onclick = async () => {
                if (!confirm("Delete this driver?")) return;
                try {
                    await apiFetch(`/api/drivers/${btn.dataset.delDrv}`, { method: "DELETE" });
                    await renderDrivers(el, filters);
                } catch (err) {
                    showAlert("app-alert", err.message);
                }
            };
        });
    }

    async function renderTrips(el, filters = { status: "All", search: "" }) {
        const params = new URLSearchParams();
        if (filters.status && filters.status !== "All") params.set("status", filters.status);
        if (filters.search) params.set("search", filters.search);
        const query = params.toString() ? `?${params.toString()}` : "";

        const [trips, vehicles, drivers] = await Promise.all([
            apiFetch(`/api/trips${query}`),
            apiFetch("/api/vehicles"),
            apiFetch("/api/drivers"),
        ]);
        const vMap = Object.fromEntries(vehicles.map((v) => [v.id, v]));
        const dMap = Object.fromEntries(drivers.map((d) => [d.id, d]));
        const tMap = Object.fromEntries(trips.map((t) => [String(t.id), t]));
        const canDelete = isManagerOrAdmin();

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
                    <div><label>Scheduled Start</label><input name="scheduled_start" type="datetime-local"></div>
                    <div><label>Scheduled End</label><input name="scheduled_end" type="datetime-local"></div>
                    <div><label>Toll Cost (₹)</label><input name="toll_cost" type="number" step="0.01" min="0" value="0"></div>
                    <div><label>Revenue (₹)</label><input name="revenue" type="number" step="0.01" min="0" value="0"></div>
                </div>
                <label>Notes</label><textarea name="notes" rows="2" placeholder="Optional dispatch instructions"></textarea>
                <div class="form-actions"><button type="submit">Create Trip</button></div>
            </form>
            <div class="toolbar">
                <input type="search" id="trip-search" placeholder="Search source or destination..." value="${esc(filters.search || "")}">
                <select id="trip-status-filter">
                    ${["All", "Running", "Scheduled", "Completed", "Cancelled"].map((st) => `<option value="${st}" ${filters.status === st ? "selected" : ""}>${st}</option>`).join("")}
                </select>
                <button type="button" class="btn-secondary" id="trip-apply-filter">Filter</button>
            </div>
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
                            <button class="btn-sm btn-secondary" data-view-trip="${t.id}">Details</button>
                            ${["Scheduled", "Draft"].includes(t.status) ? `<button class="btn-sm btn-success" data-disp-trip="${t.id}">Dispatch</button>` : ""}
                            ${["Running", "Dispatched"].includes(t.status) ? `<button class="btn-sm btn-success" data-comp-trip="${t.id}">Complete</button>` : ""}
                            ${["Scheduled", "Draft", "Running", "Dispatched"].includes(t.status) ? `<button class="btn-sm btn-danger" data-canc-trip="${t.id}">Cancel</button>` : ""}
                            ${canDelete && !["Running", "Dispatched"].includes(t.status) ? `<button class="btn-sm btn-danger" data-del-trip="${t.id}">Delete</button>` : ""}
                        </td>
                    </tr>`).join("") || '<tr><td colspan="7">No trips yet.</td></tr>'}
                </tbody>
            </table></div>
        `;

        const applyFilter = () =>
            renderTrips(el, {
                status: document.getElementById("trip-status-filter").value,
                search: document.getElementById("trip-search").value.trim(),
            });
        document.getElementById("trip-apply-filter").onclick = applyFilter;
        document.getElementById("trip-status-filter").onchange = applyFilter;
        document.getElementById("trip-search").onkeydown = (e) => {
            if (e.key === "Enter") applyFilter();
        };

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
                        scheduled_start: fd.get("scheduled_start") || null,
                        scheduled_end: fd.get("scheduled_end") || null,
                        toll_cost: Number(fd.get("toll_cost") || 0),
                        revenue: Number(fd.get("revenue") || 0),
                        notes: fd.get("notes") || null,
                    }),
                });
                await renderTrips(el, filters);
            } catch (err) {
                showAlert("app-alert", err.message);
            }
        };

        el.querySelectorAll("[data-view-trip]").forEach((b) => {
            b.onclick = () => {
                const t = tMap[b.dataset.viewTrip];
                if (!t) return;
                const veh = vMap[t.vehicle_id];
                const drv = dMap[t.driver_id];
                openModal(
                    `Trip #${t.id} Details`,
                    `<div class="details-grid">
                        <div class="details-item"><strong>Vehicle</strong><span>${esc((veh && veh.vehicle_number) || t.vehicle_id)}</span></div>
                        <div class="details-item"><strong>Driver</strong><span>${esc((drv && drv.name) || t.driver_id)}</span></div>
                        <div class="details-item"><strong>Route</strong><span>${esc(t.source)} &rarr; ${esc(t.destination)}</span></div>
                        <div class="details-item"><strong>Status</strong><span class="badge ${badgeForStatus(t.status)}">${esc(t.status)}</span></div>
                        <div class="details-item"><strong>Cargo Weight</strong><span>${Number(t.cargo_weight || 0).toFixed(1)} kg</span></div>
                        <div class="details-item"><strong>Distance (Planned / Actual)</strong><span>${Number(t.distance || 0).toFixed(1)} / ${t.actual_distance != null ? Number(t.actual_distance).toFixed(1) : "-"} km</span></div>
                        <div class="details-item"><strong>Odometer</strong><span>${t.start_odometer ?? "-"} &rarr; ${t.end_odometer ?? "-"}</span></div>
                        <div class="details-item"><strong>Fuel Used</strong><span>${t.fuel_used != null ? `${Number(t.fuel_used).toFixed(2)} L` : "-"}</span></div>
                        <div class="details-item"><strong>Toll Cost</strong><span>₹ ${Number(t.toll_cost || 0).toFixed(2)}</span></div>
                        <div class="details-item"><strong>Revenue</strong><span>₹ ${Number(t.revenue || 0).toFixed(2)}</span></div>
                    </div>
                    ${t.notes ? `<p style="margin-top:14px;"><strong>Notes:</strong> ${esc(t.notes)}</p>` : ""}`
                );
            };
        });

        el.querySelectorAll("[data-disp-trip]").forEach((b) => (b.onclick = async () => {
            try {
                await apiFetch(`/api/trips/${b.dataset.dispTrip}/dispatch`, { method: "POST" });
                await renderTrips(el, filters);
            } catch (err) {
                showAlert("app-alert", err.message);
            }
        }));

        el.querySelectorAll("[data-comp-trip]").forEach((b) => {
            b.onclick = () => {
                const t = tMap[b.dataset.compTrip];
                if (!t) return;
                const veh = vMap[t.vehicle_id];
                const curOdo = veh ? Number(veh.odometer || 0) : 0;
                openModal(
                    `Complete Trip #${t.id}`,
                    `<form id="modal-comp-trip-form">
                        <div class="form-grid">
                            <div><label>Final Odometer (km) (Current: ${curOdo})</label><input name="end_odometer" type="number" step="0.1" min="${curOdo}" placeholder="Leave blank to use planned distance"></div>
                            <div><label>Fuel Used (L)</label><input name="fuel_used" type="number" step="0.01" min="0" placeholder="Optional"></div>
                            <div><label>Fuel Cost (₹)</label><input name="fuel_cost" type="number" step="0.01" min="0" placeholder="Auto-logs Fuel & Expense"></div>
                            <div><label>Total Toll Cost (₹)</label><input name="toll_cost" type="number" step="0.01" min="0" value="${Number(t.toll_cost || 0)}"></div>
                            <div><label>Final Revenue (₹)</label><input name="revenue" type="number" step="0.01" min="0" value="${Number(t.revenue || 0)}"></div>
                        </div>
                        <div class="form-actions"><button type="submit" class="btn-success">Complete Trip</button></div>
                    </form>`,
                    (body) => {
                        body.querySelector("#modal-comp-trip-form").onsubmit = async (e) => {
                            e.preventDefault();
                            const fd = new FormData(e.target);
                            const payload = {};
                            if (fd.get("end_odometer")) payload.end_odometer = Number(fd.get("end_odometer"));
                            if (fd.get("fuel_used")) payload.fuel_used = Number(fd.get("fuel_used"));
                            if (fd.get("fuel_cost")) payload.fuel_cost = Number(fd.get("fuel_cost"));
                            if (fd.get("toll_cost") !== "") payload.toll_cost = Number(fd.get("toll_cost"));
                            if (fd.get("revenue") !== "") payload.revenue = Number(fd.get("revenue"));
                            try {
                                await apiFetch(`/api/trips/${t.id}/complete`, {
                                    method: "POST",
                                    headers: { "Content-Type": "application/json" },
                                    body: JSON.stringify(payload),
                                });
                                closeModal();
                                await renderTrips(el, filters);
                            } catch (err) {
                                showAlert("modal-alert", err.message);
                            }
                        };
                    }
                );
            };
        });

        el.querySelectorAll("[data-canc-trip]").forEach((b) => (b.onclick = async () => {
            if (!confirm("Cancel this trip?")) return;
            try {
                await apiFetch(`/api/trips/${b.dataset.cancTrip}/cancel`, { method: "POST" });
                await renderTrips(el, filters);
            } catch (err) {
                showAlert("app-alert", err.message);
            }
        }));

        el.querySelectorAll("[data-del-trip]").forEach((b) => (b.onclick = async () => {
            if (!confirm("Delete this trip record?")) return;
            try {
                await apiFetch(`/api/trips/${b.dataset.delTrip}`, { method: "DELETE" });
                await renderTrips(el, filters);
            } catch (err) {
                showAlert("app-alert", err.message);
            }
        }));
    }

    async function renderMaintenance(el) {
        const [records, alerts, vehicles] = await Promise.all([
            apiFetch("/api/maintenance"),
            apiFetch("/api/maintenance/alerts"),
            apiFetch("/api/vehicles"),
        ]);
        const vMap = Object.fromEntries(vehicles.map((v) => [v.id, v]));
        const mMap = Object.fromEntries(records.map((m) => [String(m.id), m]));
        const canEdit = isManagerOrAdmin();

        el.innerHTML = `
            <div class="page-header"><h1>Maintenance &amp; Service</h1></div>
            <div class="cards">
                <div class="card"><h3>Pending / Active</h3><div class="stat-value">${alerts.pending.length}</div></div>
                <div class="card"><h3>Overdue Alerts</h3><div class="stat-value">${alerts.overdue.length}</div></div>
                <div class="card"><h3>Upcoming (30d)</h3><div class="stat-value">${alerts.upcoming.length}</div></div>
            </div>
            <form id="spa-maint-form" class="card-form">
                <h2>Schedule / Log Service</h2>
                <div class="form-grid">
                    <div><label>Vehicle *</label><select name="vehicle_id" required>${vehicles.map((v) => `<option value="${v.id}">${esc(v.vehicle_number)} (${esc(v.status)})</option>`).join("")}</select></div>
                    <div><label>Service Type</label><input name="service_type" value="Routine Service"></div>
                    <div><label>Service Date</label><input name="service_date" type="date" value="${new Date().toISOString().slice(0, 10)}"></div>
                    <div><label>Next Service Date</label><input name="next_service_date" type="date"></div>
                    <div><label>Cost (₹)</label><input name="cost" type="number" step="0.01" min="0" value="0"></div>
                    <div><label>Status</label><select name="status"><option value="Pending">Pending</option><option value="In Progress">In Progress</option><option value="Completed">Completed</option></select></div>
                </div>
                <label>Description</label><textarea name="description" rows="2"></textarea>
                <div class="form-actions"><button type="submit">Save Service</button></div>
            </form>
            <div class="table-wrapper"><table>
                <thead><tr><th>Vehicle</th><th>Type</th><th>Description</th><th>Service Date</th><th>Next Service</th><th>Cost</th><th>Status</th><th>Actions</th></tr></thead>
                <tbody>
                    ${records.map((m) => `<tr>
                        <td>${esc((vMap[m.vehicle_id] && vMap[m.vehicle_id].vehicle_number) || m.vehicle_id)}</td>
                        <td>${esc(m.service_type)}</td>
                        <td>${esc(m.description || "-")}</td>
                        <td>${esc(m.service_date || "-")}</td>
                        <td>${esc(m.next_service_date || "-")}</td>
                        <td>₹ ${Number(m.cost || 0).toFixed(2)}</td>
                        <td><span class="badge ${badgeForStatus(m.status)}">${esc(m.status)}</span></td>
                        <td class="actions-cell">
                            ${m.status !== "Completed" ? `<button class="btn-sm btn-success" data-comp-maint="${m.id}">Complete</button>` : ""}
                            ${canEdit ? `<button class="btn-sm btn-secondary" data-edit-maint="${m.id}">Edit</button><button class="btn-sm btn-danger" data-del-maint="${m.id}">Delete</button>` : ""}
                        </td>
                    </tr>`).join("") || '<tr><td colspan="8">No maintenance records.</td></tr>'}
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
                        service_date: fd.get("service_date") || null,
                        next_service_date: fd.get("next_service_date") || null,
                        cost: Number(fd.get("cost") || 0),
                        status: fd.get("status"),
                    }),
                });
                await renderMaintenance(el);
            } catch (err) {
                showAlert("app-alert", err.message);
            }
        };

        el.querySelectorAll("[data-comp-maint]").forEach((b) => (b.onclick = async () => {
            try {
                await apiFetch(`/api/maintenance/${b.dataset.compMaint}/complete`, { method: "POST" });
                await renderMaintenance(el);
            } catch (err) {
                showAlert("app-alert", err.message);
            }
        }));

        el.querySelectorAll("[data-edit-maint]").forEach((b) => {
            b.onclick = () => {
                const m = mMap[b.dataset.editMaint];
                if (!m) return;
                openModal(
                    `Edit Maintenance #${m.id}`,
                    `<form id="modal-maint-form">
                        <div class="form-grid">
                            <div><label>Service Type</label><input name="service_type" value="${esc(m.service_type || "Routine Service")}"></div>
                            <div><label>Service Date</label><input name="service_date" type="date" value="${esc(m.service_date || "")}"></div>
                            <div><label>Next Service Date</label><input name="next_service_date" type="date" value="${esc(m.next_service_date || "")}"></div>
                            <div><label>Cost (₹)</label><input name="cost" type="number" step="0.01" min="0" value="${Number(m.cost || 0)}"></div>
                            <div><label>Status</label><select name="status">
                                ${["Pending", "In Progress", "Completed"].map((st) => `<option value="${st}" ${m.status === st ? "selected" : ""}>${st}</option>`).join("")}
                            </select></div>
                        </div>
                        <label>Description</label><textarea name="description" rows="2">${esc(m.description || "")}</textarea>
                        <div class="form-actions"><button type="submit">Save Changes</button></div>
                    </form>`,
                    (body) => {
                        body.querySelector("#modal-maint-form").onsubmit = async (e) => {
                            e.preventDefault();
                            const fd = new FormData(e.target);
                            try {
                                await apiFetch(`/api/maintenance/${m.id}`, {
                                    method: "PUT",
                                    headers: { "Content-Type": "application/json" },
                                    body: JSON.stringify({
                                        service_type: fd.get("service_type"),
                                        description: fd.get("description") || null,
                                        service_date: fd.get("service_date") || null,
                                        next_service_date: fd.get("next_service_date") || null,
                                        cost: Number(fd.get("cost") || 0),
                                        status: fd.get("status"),
                                    }),
                                });
                                closeModal();
                                await renderMaintenance(el);
                            } catch (err) {
                                showAlert("modal-alert", err.message);
                            }
                        };
                    }
                );
            };
        });

        el.querySelectorAll("[data-del-maint]").forEach((b) => (b.onclick = async () => {
            if (!confirm("Delete this maintenance record?")) return;
            try {
                await apiFetch(`/api/maintenance/${b.dataset.delMaint}`, { method: "DELETE" });
                await renderMaintenance(el);
            } catch (err) {
                showAlert("app-alert", err.message);
            }
        }));
    }

    async function renderFuel(el) {
        const [fuels, vehicles, trips] = await Promise.all([
            apiFetch("/api/fuel"),
            apiFetch("/api/vehicles"),
            apiFetch("/api/trips"),
        ]);
        const vMap = Object.fromEntries(vehicles.map((v) => [v.id, v]));
        const totalLitres = fuels.reduce((acc, f) => acc + Number(f.quantity || 0), 0);
        const totalCost = fuels.reduce((acc, f) => acc + Number(f.cost || 0), 0);
        const avgCost = totalLitres > 0 ? totalCost / totalLitres : 0;
        const canEdit = isManagerOrAdmin();

        el.innerHTML = `
            <div class="page-header"><h1>Fuel Management</h1></div>
            <div class="cards">
                <div class="card"><h3>Total Fuel Consumed</h3><div class="stat-value">${totalLitres.toFixed(2)} L</div></div>
                <div class="card"><h3>Total Fuel Cost</h3><div class="stat-value">₹ ${totalCost.toFixed(2)}</div></div>
                <div class="card"><h3>Average Cost / Litre</h3><div class="stat-value">₹ ${avgCost.toFixed(2)}</div></div>
            </div>
            <form id="spa-fuel-form" class="card-form">
                <h2>Add Fuel Log</h2>
                <div class="form-grid">
                    <div><label>Vehicle *</label><select name="vehicle_id" required>${vehicles.map((v) => `<option value="${v.id}">${esc(v.vehicle_number)}</option>`).join("")}</select></div>
                    <div><label>Linked Trip (optional)</label><select name="trip_id"><option value="">-- None --</option>${trips.slice(0, 25).map((t) => `<option value="${t.id}">#${t.id} · ${esc((vMap[t.vehicle_id] && vMap[t.vehicle_id].vehicle_number) || t.vehicle_id)} (${esc(t.source)} &rarr; ${esc(t.destination)})</option>`).join("")}</select></div>
                    <div><label>Quantity (L) *</label><input name="quantity" type="number" step="0.01" min="0.01" required></div>
                    <div><label>Cost (₹) *</label><input name="cost" type="number" step="0.01" min="0" required></div>
                    <div><label>Odometer (km)</label><input name="odometer" type="number" step="0.1" min="0"></div>
                    <div><label>Station</label><input name="station"></div>
                    <div><label>Date</label><input name="date" type="date" value="${new Date().toISOString().slice(0, 10)}"></div>
                </div>
                <div class="form-actions"><button type="submit">Add Fuel Log</button></div>
            </form>
            <div class="table-wrapper"><table>
                <thead><tr><th>Vehicle</th><th>Trip</th><th>Quantity</th><th>Cost</th><th>Odometer</th><th>Station</th><th>Date</th>${canEdit ? "<th>Actions</th>" : ""}</tr></thead>
                <tbody>
                    ${fuels.map((f) => `<tr>
                        <td>${esc((vMap[f.vehicle_id] && vMap[f.vehicle_id].vehicle_number) || f.vehicle_id)}</td>
                        <td>${f.trip_id ? `#${f.trip_id}` : "-"}</td>
                        <td>${Number(f.quantity).toFixed(2)} L</td>
                        <td>₹ ${Number(f.cost).toFixed(2)}</td>
                        <td>${f.odometer ?? "-"}</td>
                        <td>${esc(f.station || "-")}</td>
                        <td>${esc(f.date)}</td>
                        ${canEdit ? `<td><button class="btn-sm btn-danger" data-del-fuel="${f.id}">Delete</button></td>` : ""}
                    </tr>`).join("") || `<tr><td colspan="${canEdit ? 8 : 7}">No fuel logs.</td></tr>`}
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
                        trip_id: fd.get("trip_id") ? Number(fd.get("trip_id")) : null,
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

        el.querySelectorAll("[data-del-fuel]").forEach((b) => (b.onclick = async () => {
            if (!confirm("Delete this fuel log and its linked expense?")) return;
            try {
                await apiFetch(`/api/fuel/${b.dataset.delFuel}`, { method: "DELETE" });
                await renderFuel(el);
            } catch (err) {
                showAlert("app-alert", err.message);
            }
        }));
    }

    async function renderExpenses(el, selectedCategory = "All") {
        const query = selectedCategory && selectedCategory !== "All" ? `?category=${encodeURIComponent(selectedCategory)}` : "";
        const [expenses, summary, vehicles] = await Promise.all([
            apiFetch(`/api/expenses${query}`),
            apiFetch("/api/expenses/summary"),
            apiFetch("/api/vehicles"),
        ]);
        const vMap = Object.fromEntries(vehicles.map((v) => [v.id, v]));
        const canDelete = isManagerOrAdmin();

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
            <div class="toolbar">
                <select id="exp-cat-filter">
                    ${["All", "Fuel", "Maintenance", "Repairs", "Tolls", "Insurance", "Other"].map((c) => `<option value="${c}" ${selectedCategory === c ? "selected" : ""}>${c}</option>`).join("")}
                </select>
            </div>
            <div class="table-wrapper"><table>
                <thead><tr><th>Category</th><th>Vehicle</th><th>Description</th><th>Amount</th><th>Date</th><th>Source</th>${canDelete ? "<th>Actions</th>" : ""}</tr></thead>
                <tbody>
                    ${expenses.map((x) => `<tr>
                        <td><span class="badge badge-blue">${esc(x.category)}</span></td>
                        <td>${esc((vMap[x.vehicle_id] && vMap[x.vehicle_id].vehicle_number) || "-")}</td>
                        <td>${esc(x.description || "-")}</td>
                        <td>₹ ${Number(x.amount).toFixed(2)}</td>
                        <td>${esc(x.date)}</td>
                        <td>${esc(x.source_type || "manual")}</td>
                        ${canDelete ? `<td><button class="btn-sm btn-danger" data-del-exp="${x.id}">Delete</button></td>` : ""}
                    </tr>`).join("") || `<tr><td colspan="${canDelete ? 7 : 6}">No expenses yet.</td></tr>`}
                </tbody>
            </table></div>
        `;

        document.getElementById("exp-cat-filter").onchange = (e) => renderExpenses(el, e.target.value);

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
                await renderExpenses(el, selectedCategory);
            } catch (err) {
                showAlert("app-alert", err.message);
            }
        };

        el.querySelectorAll("[data-del-exp]").forEach((b) => (b.onclick = async () => {
            if (!confirm("Delete this expense record?")) return;
            try {
                await apiFetch(`/api/expenses/${b.dataset.delExp}`, { method: "DELETE" });
                await renderExpenses(el, selectedCategory);
            } catch (err) {
                showAlert("app-alert", err.message);
            }
        }));
    }

    async function renderReports(el) {
        const r = await apiFetch("/api/reports");
        el.innerHTML = `
            <div class="page-header">
                <h1>Reports &amp; Analytics</h1>
                <button type="button" class="btn btn-secondary" id="export-csv-btn">Export Vehicle CSV</button>
            </div>
            <div class="cards">
                <div class="card"><h3>Fleet Utilization</h3><div class="stat-value">${r.utilization_percent}%</div><div class="stat-sub">${r.active_trips} active · ${r.completed_trips} completed</div></div>
                <div class="card"><h3>Total Distance</h3><div class="stat-value">${r.total_distance.toFixed(1)} km</div><div class="stat-sub">Fuel Eff: ${r.fuel_efficiency} km/L</div></div>
                <div class="card"><h3>Total Cost</h3><div class="stat-value">₹ ${r.total_expense.toFixed(2)}</div><div class="stat-sub">Cost/km: ₹ ${r.cost_per_km.toFixed(2)}</div></div>
                <div class="card"><h3>Net Profit</h3><div class="stat-value">₹ ${r.net_profit.toFixed(2)}</div><div class="stat-sub">Revenue: ₹ ${r.total_revenue.toFixed(2)}</div></div>
                <div class="card"><h3>Fleet ROI</h3><div class="stat-value">${r.fleet_roi}%</div><div class="stat-sub">Acq: ₹ ${r.total_acquisition_cost.toFixed(2)}</div></div>
            </div>
            <div class="grid-2">
                <div class="panel"><h2>Operational Expenses Breakdown</h2><canvas id="spa-rep-exp-chart" height="200"></canvas></div>
                <div class="panel"><h2>Vehicle Revenue vs Expense</h2><canvas id="spa-rep-roi-chart" height="200"></canvas></div>
            </div>
            <div class="table-wrapper" style="margin-top:20px;"><table>
                <thead><tr><th>Vehicle</th><th>Trips</th><th>Distance</th><th>Fuel (L)</th><th>Total Cost</th><th>Revenue</th><th>Net Profit</th><th>ROI %</th></tr></thead>
                <tbody>
                    ${r.vehicle_metrics.map((vm) => `<tr><td><strong>${esc(vm.vehicle_number)}</strong></td><td>${vm.trip_count} (${vm.completed_trips})</td><td>${vm.total_distance.toFixed(1)} km</td><td>${vm.fuel_litres.toFixed(1)}</td><td>₹ ${vm.total_expense.toFixed(2)}</td><td>₹ ${vm.revenue.toFixed(2)}</td><td>₹ ${vm.net_profit.toFixed(2)}</td><td><span class="badge ${vm.roi_percent > 0 ? "badge-green" : vm.roi_percent < 0 ? "badge-red" : "badge-gray"}">${vm.roi_percent}%</span></td></tr>`).join("") || '<tr><td colspan="8">No data yet.</td></tr>'}
                </tbody>
            </table></div>
        `;

        document.getElementById("export-csv-btn").onclick = () => {
            const headers = ["Vehicle", "Type", "Status", "Trips", "Completed", "Distance_km", "Fuel_L", "Total_Expense", "Revenue", "Net_Profit", "ROI_Percent"];
            const rows = r.vehicle_metrics.map((vm) => [
                vm.vehicle_number,
                vm.vehicle_type,
                vm.status,
                vm.trip_count,
                vm.completed_trips,
                vm.total_distance,
                vm.fuel_litres,
                vm.total_expense,
                vm.revenue,
                vm.net_profit,
                vm.roi_percent,
            ]);
            const csv = [headers, ...rows]
                .map((row) => row.map((cell) => `"${String(cell ?? "").replace(/"/g, '""')}"`).join(","))
                .join("\n");
            const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = `transitops-report-${new Date().toISOString().slice(0, 10)}.csv`;
            a.click();
            URL.revokeObjectURL(url);
        };

        if (window.Chart) {
            state.charts.push(
                new Chart(document.getElementById("spa-rep-exp-chart"), {
                    type: "bar",
                    data: {
                        labels: ["Fuel", "Maintenance", "Tolls", "Other"],
                        datasets: [{
                            label: "Amount (₹)",
                            data: [r.fuel_expense, r.maintenance_expense, r.toll_expense, r.other_expense],
                            backgroundColor: ["#2563eb", "#f59e0b", "#10b981", "#64748b"],
                        }],
                    },
                })
            );
            state.charts.push(
                new Chart(document.getElementById("spa-rep-roi-chart"), {
                    type: "bar",
                    data: {
                        labels: r.vehicle_metrics.map((vm) => vm.vehicle_number),
                        datasets: [
                            { label: "Revenue (₹)", data: r.vehicle_metrics.map((vm) => vm.revenue), backgroundColor: "#16a34a" },
                            { label: "Expenses (₹)", data: r.vehicle_metrics.map((vm) => vm.total_expense), backgroundColor: "#ef4444" },
                        ],
                    },
                })
            );
        }
    }

    async function renderUsers(el) {
        const users = await apiFetch("/api/users");
        el.innerHTML = `
            <div class="page-header"><h1>User Management (RBAC)</h1></div>
            <form id="spa-user-form" class="card-form">
                <h2>Create User</h2>
                <div class="form-grid">
                    <div><label>Full Name</label><input name="full_name"></div>
                    <div><label>Email *</label><input name="email" type="email" required></div>
                    <div><label>Password *</label><input name="password" type="password" minlength="4" maxlength="72" required></div>
                    <div><label>Role *</label><select name="role"><option value="Staff">Staff</option><option value="Manager">Manager</option><option value="Admin">Admin</option></select></div>
                </div>
                <div class="form-actions"><button type="submit">Create User</button></div>
            </form>
            <div class="table-wrapper"><table>
                <thead><tr><th>ID</th><th>Name</th><th>Email</th><th>Role &amp; Status</th><th>Actions</th></tr></thead>
                <tbody>
                    ${users.map((u) => `<tr>
                        <td>#${u.id}</td>
                        <td>${esc(u.full_name || "-")}</td>
                        <td><strong>${esc(u.email)}</strong></td>
                        <td>
                            <div class="actions-cell">
                                <select class="inline-select" data-usr-role="${u.id}">
                                    ${["Staff", "Manager", "Admin"].map((r) => `<option value="${r}" ${u.role === r ? "selected" : ""}>${r}</option>`).join("")}
                                </select>
                                <select class="inline-select" data-usr-active="${u.id}">
                                    <option value="1" ${u.is_active ? "selected" : ""}>Active</option>
                                    <option value="0" ${!u.is_active ? "selected" : ""}>Inactive</option>
                                </select>
                                <button class="btn-sm btn-secondary" data-save-usr="${u.id}">Save</button>
                            </div>
                        </td>
                        <td>${u.id !== state.user.id ? `<button class="btn-sm btn-danger" data-del-usr="${u.id}">Delete</button>` : '<span class="badge badge-blue">Current User</span>'}</td>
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
        el.querySelectorAll("[data-save-usr]").forEach((b) => (b.onclick = async () => {
            const uid = b.dataset.saveUsr;
            const role = el.querySelector(`[data-usr-role="${uid}"]`).value;
            const is_active = Number(el.querySelector(`[data-usr-active="${uid}"]`).value);
            try {
                await apiFetch(`/api/users/${uid}`, {
                    method: "PUT",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ role, is_active }),
                });
                await renderUsers(el);
                showAlert("app-alert", "User updated.", "success");
            } catch (err) {
                showAlert("app-alert", err.message);
            }
        }));
        el.querySelectorAll("[data-del-usr]").forEach((b) => (b.onclick = async () => {
            if (!confirm("Delete this user?")) return;
            try {
                await apiFetch(`/api/users/${b.dataset.delUsr}`, { method: "DELETE" });
                await renderUsers(el);
            } catch (err) {
                showAlert("app-alert", err.message);
            }
        }));
    }

    function renderProfile(el) {
        el.innerHTML = `
            <div class="page-header"><h1>Account Profile</h1></div>
            <div class="panel" style="margin-bottom:20px;">
                <div class="details-grid">
                    <div class="details-item"><strong>Account ID</strong><span>#${state.user.id}</span></div>
                    <div class="details-item"><strong>Name</strong><span>${esc(state.user.full_name || "Not set")}</span></div>
                    <div class="details-item"><strong>Email</strong><span>${esc(state.user.email)}</span></div>
                    <div class="details-item"><strong>Role</strong><span class="badge badge-blue">${esc(state.user.role)}</span></div>
                </div>
            </div>
            <div class="grid-2">
                <form id="spa-profile-name-form" class="card-form">
                    <h2>Update Display Name</h2>
                    <label>Full Name</label>
                    <input name="full_name" value="${esc(state.user.full_name || "")}" placeholder="Your name">
                    <div class="form-actions"><button type="submit">Save Profile</button></div>
                </form>
                <form id="spa-profile-pwd-form" class="card-form">
                    <h2>Change Password</h2>
                    <label>Current Password *</label>
                    <input name="current_password" type="password" required>
                    <label>New Password *</label>
                    <input name="new_password" type="password" minlength="4" maxlength="72" required>
                    <label>Confirm New Password *</label>
                    <input name="confirm_password" type="password" minlength="4" maxlength="72" required>
                    <div class="form-actions"><button type="submit">Update Password</button></div>
                </form>
            </div>
        `;

        document.getElementById("spa-profile-name-form").onsubmit = async (e) => {
            e.preventDefault();
            const fd = new FormData(e.target);
            try {
                state.user = await apiFetch("/auth/me", {
                    method: "PUT",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ full_name: fd.get("full_name") || null }),
                });
                document.getElementById("navbar-user-info").innerHTML =
                    `<strong>${esc(state.user.full_name || state.user.email)}</strong> <span class="badge badge-blue">${esc(state.user.role)}</span>`;
                renderProfile(el);
                showAlert("app-alert", "Profile updated.", "success");
            } catch (err) {
                showAlert("app-alert", err.message);
            }
        };

        document.getElementById("spa-profile-pwd-form").onsubmit = async (e) => {
            e.preventDefault();
            const fd = new FormData(e.target);
            if (fd.get("new_password") !== fd.get("confirm_password")) {
                showAlert("app-alert", "New passwords do not match.");
                return;
            }
            try {
                const res = await apiFetch("/auth/change-password", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        current_password: fd.get("current_password"),
                        new_password: fd.get("new_password"),
                        confirm_password: fd.get("confirm_password"),
                    }),
                });
                e.target.reset();
                showAlert("app-alert", res.message || "Password updated.", "success");
            } catch (err) {
                showAlert("app-alert", err.message);
            }
        };
    }

    // Auth Mode switching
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
        if (loginEmail) document.getElementById("forgot-email").value = loginEmail;
    };

    document.getElementById("open-reset-password").onclick = (e) => {
        e.preventDefault();
        const forgotEmail = document.getElementById("forgot-email").value.trim();
        setAuthMode("reset");
        if (forgotEmail) document.getElementById("reset-email").value = forgotEmail;
    };

    document.getElementById("resend-otp-link").onclick = (e) => {
        e.preventDefault();
        const resetEmail = document.getElementById("reset-email").value.trim();
        setAuthMode("forgot");
        if (resetEmail) document.getElementById("forgot-email").value = resetEmail;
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
                }),
            });
            try {
                await signInWithCredentials(email, password);
            } catch {
                setAuthMode("login");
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
    document.getElementById("modal-close-btn").onclick = closeModal;
    document.getElementById("app-modal").onclick = (e) => {
        if (e.target.id === "app-modal") closeModal();
    };
    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") closeModal();
    });
    document.getElementById("mobile-nav-toggle").onclick = () => {
        document.getElementById("app-sidebar").classList.toggle("open");
    };
    document.getElementById("mobile-nav-close").onclick = closeMobileNav;

    document.querySelectorAll("#sidebar-nav a").forEach((a) => {
        a.onclick = (e) => {
            e.preventDefault();
            navigate(a.dataset.view);
        };
    });

    window.addEventListener("hashchange", () => {
        if (state.token && state.user) {
            const hashView = window.location.hash.replace("#", "") || "dashboard";
            if (hashView !== state.view) {
                navigate(hashView);
            }
        }
    });

    pingBackend();
    initSession();
})();
