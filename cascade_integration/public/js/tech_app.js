// Cascade Field: technician web app (/tech). Plain JS, no build step.
// Screens: #/ (my tasks and jobs), #/p/<project> (job dashboard), #/t/<task> (task).
(function () {
	"use strict";
	const app = document.getElementById("app");
	const state = { projectTab: "tasks", filter: "open", room: "" };

	// ---------------------------------------------------------------- helpers
	const esc = (v) =>
		String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
	const hrs = (v) => `${Math.round((v || 0) * 100) / 100} h`;
	const toast = (msg) => {
		const t = document.getElementById("toast");
		t.textContent = msg;
		t.hidden = false;
		clearTimeout(t._h);
		t._h = setTimeout(() => (t.hidden = true), 2200);
	};

	async function call(method, args, post) {
		const url = `/api/method/cascade_integration.api.tech.${method}`;
		const opts = { headers: { Accept: "application/json", "X-Frappe-CSRF-Token": window.CASCADE_CSRF }, credentials: "same-origin" };
		let res;
		if (post) {
			opts.method = "POST";
			opts.headers["Content-Type"] = "application/json";
			opts.body = JSON.stringify(args || {});
			res = await fetch(url, opts);
		} else {
			res = await fetch(`${url}?${new URLSearchParams(args || {})}`, opts);
		}
		const data = await res.json().catch(() => ({}));
		if (!res.ok) {
			let msg = "Something went wrong";
			try {
				msg = JSON.parse(JSON.parse(data._server_messages)[0]).message;
			} catch (e) {
				msg = data.exception || msg;
			}
			if (res.status === 403 && !data._server_messages) window.location = "/login?redirect-to=/tech";
			throw new Error(msg);
		}
		return data.message;
	}

	async function upload(task, file) {
		const form = new FormData();
		form.append("file", file, file.name);
		form.append("doctype", "Task");
		form.append("docname", task);
		form.append("is_private", "1");
		const res = await fetch("/api/method/upload_file", {
			method: "POST",
			body: form,
			headers: { "X-Frappe-CSRF-Token": window.CASCADE_CSRF },
			credentials: "same-origin",
		});
		if (!res.ok) throw new Error("Upload failed");
	}

	const progress = (pct) => `<div class="progress"><span style="width:${Math.min(100, pct || 0)}%"></span></div>`;
	const statusClass = (s) => (s === "Pending Review" ? "Pending" : s);

	function taskRow(t, showProject) {
		return `<a class="task ${t.status === "Completed" ? "done" : ""}" href="#/t/${encodeURIComponent(t.name)}">
			<span class="dot ${statusClass(t.status)}" title="${esc(t.status)}"></span>
			<span class="body">
				<div class="title">${esc(t.subject)}</div>
				<div class="meta">
					${showProject && t.project ? `<span class="pill">${esc(t.project)}</span>` : ""}
					${t.phase ? `<span class="pill phase">${esc(t.phase)}</span>` : ""}
					${t.skill ? `<span class="pill">${esc(t.skill)}</span>` : ""}
					${t.mine ? `<span class="pill mine">Mine</span>` : ""}
				</div>
			</span>
			<span class="hrs">${hrs(t.hours)}${t.actual ? `<br><small>${hrs(t.actual)} logged</small>` : ""}</span>
		</a>`;
	}

	// ---------------------------------------------------------------- home
	async function renderHome() {
		const d = await call("home");
		const mine = d.my_tasks.length
			? `<div class="card">${d.my_tasks.map((t) => taskRow(t, true)).join("")}</div>`
			: `<div class="card empty">No tasks assigned to you. Open a job and tap "Assign to me" on a task.</div>`;
		const jobs = d.jobs.length
			? d.jobs
					.map(
						(j) => `<a class="card" href="#/p/${encodeURIComponent(j.name)}">
				<div class="row"><div class="title">${esc(j.title)}</div><span class="sub">${j.percent}%</span></div>
				<div class="meta">
					${j.current_phase ? `<span class="pill phase">Now: ${esc(j.current_phase)}</span>` : `<span class="pill">All done</span>`}
					<span class="pill">${j.open} open of ${j.tasks}</span>
					${j.mine ? `<span class="pill mine">${j.mine} mine</span>` : ""}
				</div>
				${progress(j.percent)}
				<div class="sub" style="margin-top:6px">${hrs(j.done)} of ${hrs(j.estimated)} estimated done · ${hrs(j.actual)} logged</div>
			</a>`
					)
					.join("")
			: `<div class="card empty">No open jobs yet. Win a quote and use Create Job Tasks on the Sales Order.</div>`;
		app.innerHTML = `<h2>My tasks</h2>${mine}<h2>Jobs</h2>${jobs}`;
	}

	// ---------------------------------------------------------------- project
	async function renderProject(name) {
		const d = await call("project_dashboard", { project: name });
		const t = d.totals;
		const head = `<a class="back" href="#/">‹ All jobs</a>
			<div class="card">
				<h1>${esc(d.title)}</h1>
				<div class="sub">${esc(d.customer || "")}${d.end ? ` · due ${esc(d.end)}` : ""}</div>
				${d.address ? `<div style="margin-top:8px"><a href="${esc(d.map_url)}" target="_blank" rel="noopener">📍 ${esc(d.address)}</a></div>` : ""}
				${d.contact ? `<div style="margin-top:4px">${esc(d.contact)}${d.phone ? ` · <a href="tel:${esc(d.phone)}">${esc(d.phone)}</a>` : ""}</div>` : ""}
				${progress(t.percent)}
				<div class="stats">
					<div class="stat"><b>${t.percent}%</b><span>Done</span></div>
					<div class="stat"><b>${t.open}</b><span>Open tasks</span></div>
					<div class="stat"><b>${Math.round(t.estimated * 10) / 10}</b><span>Est. hours</span></div>
					<div class="stat"><b>${Math.round(t.actual * 10) / 10}</b><span>Logged</span></div>
				</div>
			</div>
			<div class="tabs">
				${["tasks", "phases", "rooms", "equipment"]
					.map((k) => `<button data-tab="${k}" class="${state.projectTab === k ? "on" : ""}">${k[0].toUpperCase() + k.slice(1)}</button>`)
					.join("")}
			</div>
			<div id="tab"></div>`;
		app.innerHTML = head;
		app.querySelectorAll("[data-tab]").forEach((b) =>
			b.addEventListener("click", () => {
				state.projectTab = b.dataset.tab;
				renderProject(name);
			})
		);
		const tab = document.getElementById("tab");
		if (state.projectTab === "tasks") tab.innerHTML = tasksTab(d);
		if (state.projectTab === "phases") tab.innerHTML = summaryTab(d.phases, "phase");
		if (state.projectTab === "rooms") tab.innerHTML = summaryTab(d.rooms, "room");
		if (state.projectTab === "equipment") tab.innerHTML = equipmentTab(d);
		tab.querySelectorAll("[data-filter]").forEach((b) =>
			b.addEventListener("click", () => {
				state.filter = b.dataset.filter;
				renderProject(name);
			})
		);
		const roomSel = tab.querySelector("#room");
		if (roomSel)
			roomSel.addEventListener("change", () => {
				state.room = roomSel.value;
				renderProject(name);
			});
	}

	function tasksTab(d) {
		const rooms = [...new Set(d.phases.flatMap((p) => p.tasks_list.map((t) => t.room)).filter(Boolean))];
		const keep = (t) =>
			(state.filter === "all" || (state.filter === "open" ? t.status !== "Completed" : t.mine)) && (!state.room || t.room === state.room);
		const chips = `<div class="chips">
			${[
				["open", "Open"],
				["mine", "Mine"],
				["all", "All"],
			]
				.map(([k, l]) => `<button data-filter="${k}" class="${state.filter === k ? "on" : ""}">${l}</button>`)
				.join("")}
			<select id="room"><option value="">All rooms</option>${rooms
				.map((r) => `<option ${state.room === r ? "selected" : ""}>${esc(r)}</option>`)
				.join("")}</select>
		</div>`;
		const groups = d.phases
			.map((p) => {
				const list = p.tasks_list.filter(keep);
				if (!list.length) return "";
				return `<details class="card phase" open>
					<summary><div class="row"><span class="title">${esc(p.phase)}</span>
					<span class="sub">${p.percent}% · ${hrs(p.estimated)}</span></div>${progress(p.percent)}</summary>
					${list.map((t) => taskRow(t)).join("")}
				</details>`;
			})
			.join("");
		return chips + (groups || `<div class="card empty">Nothing here.</div>`);
	}

	function summaryTab(rows, key) {
		return rows
			.map(
				(r) => `<div class="card"><div class="row"><span class="title">${esc(r[key])}</span><span class="sub">${r.percent}%</span></div>
				${progress(r.percent)}
				<div class="sub" style="margin-top:6px">${r.open} open of ${r.tasks} · ${hrs(r.done)} of ${hrs(r.estimated)} done · ${hrs(r.actual)} logged</div></div>`
			)
			.join("");
	}

	function equipmentTab(d) {
		if (!d.equipment.length) return `<div class="card empty">No equipment list on the order.</div>`;
		return d.equipment
			.map(
				(g) => `<div class="card"><div class="title" style="margin-bottom:6px">${esc(g.room)}</div>
				${g.items
					.map(
						(i) => `<div class="log"><div class="row"><span>${esc(i.item_name)}</span><b>${i.qty} ${esc(i.uom || "")}</b></div>
						<div class="sub">${esc(i.item_code)}${i.system ? ` · ${esc(i.system)}` : ""}${i.package ? ` · ${esc(i.package)}` : ""}</div></div>`
					)
					.join("")}</div>`
			)
			.join("");
	}

	// ---------------------------------------------------------------- task
	async function renderTask(name) {
		const t = await call("task_detail", { task: name });
		let pickHours = 0;
		const statusBtns = {
			Open: `<button class="btn amber" data-status="Working">Start</button><button class="btn green" data-status="Completed">Complete</button>`,
			Working: `<button class="btn" data-status="Pending Review">Needs review</button><button class="btn green" data-status="Completed">Complete</button>`,
			"Pending Review": `<button class="btn amber" data-status="Working">Back to work</button><button class="btn green" data-status="Completed">Complete</button>`,
			Completed: `<button class="btn" data-status="Working">Reopen</button><span></span>`,
		}[t.status] || "";
		app.innerHTML = `<a class="back" href="#/p/${encodeURIComponent(t.project)}">‹ ${esc(t.project_title || t.project)}</a>
			<div class="card">
				<div class="row"><span class="pill">${esc(t.status)}</span>${t.mine ? `<span class="pill mine">Mine</span>` : ""}</div>
				<h1>${esc(t.subject)}</h1>
				<dl class="kv" style="margin-top:10px">
					${t.room ? `<dt>Room</dt><dd>${esc(t.room)}</dd>` : ""}
					${t.phase ? `<dt>Phase</dt><dd>${esc(t.phase)}</dd>` : ""}
					${t.skill ? `<dt>Skill</dt><dd>${esc(t.skill)}</dd>` : ""}
					${t.item ? `<dt>Item</dt><dd>${esc(t.item_name || t.item)}${t.quantity ? ` × ${t.quantity}` : ""}</dd>` : ""}
					${t.package ? `<dt>Package</dt><dd>${esc(t.package)}</dd>` : ""}
					<dt>Hours</dt><dd>${hrs(t.hours)} estimated · ${hrs(t.actual)} logged</dd>
				</dl>
				<div class="btns">${statusBtns}</div>
				${t.mine ? "" : `<button class="btn primary" style="margin-top:8px" id="assign">Assign to me</button>`}
			</div>
			${t.description ? `<h2>Checklist and notes</h2><div class="notes">${t.description}</div>` : ""}
			<h2>Log time</h2>
			<div class="card">
				<div class="quick">${[0.25, 0.5, 1, 2].map((h) => `<button data-h="${h}">${h} h</button>`).join("")}</div>
				<input type="number" id="hours" min="0" max="24" step="0.25" placeholder="Hours" inputmode="decimal">
				<textarea id="timenote" placeholder="What was done (optional)" style="margin-top:8px"></textarea>
				<button class="btn primary" id="logtime" style="margin-top:8px">Log time</button>
			</div>
			<h2>Photos</h2>
			<div class="card">
				<label class="btn">📷 Add photo<input type="file" id="photo" accept="image/*" capture="environment" hidden multiple></label>
				<div class="photos">${t.photos.map((u) => `<a href="${esc(u)}" target="_blank"><img src="${esc(u)}" loading="lazy" alt=""></a>`).join("")}</div>
			</div>
			<h2>Notes</h2>
			<div class="card">
				<textarea id="note" placeholder="Add a note for the office or the next tech"></textarea>
				<button class="btn" id="addnote" style="margin-top:8px">Add note</button>
				${t.comments.map((c) => `<div class="log"><div class="sub">${esc(c.by)} · ${esc(String(c.when).slice(0, 16))}</div>${esc(c.text)}</div>`).join("")}
			</div>
			${
				t.time_logs.length
					? `<h2>Time logged</h2><div class="card">${t.time_logs
							.map((l) => `<div class="log"><div class="row"><span>${esc(l.by)}</span><b>${hrs(l.hours)}</b></div><div class="sub">${esc(String(l.from).slice(0, 16))}${l.note ? ` · ${esc(l.note)}` : ""}</div></div>`)
							.join("")}</div>`
					: ""
			}`;

		const busy = async (btn, fn) => {
			btn.disabled = true;
			try {
				await fn();
			} catch (e) {
				toast(e.message);
			} finally {
				btn.disabled = false;
			}
		};
		app.querySelectorAll("[data-status]").forEach((b) =>
			b.addEventListener("click", () =>
				busy(b, async () => {
					await call("set_status", { task: name, status: b.dataset.status }, true);
					toast(`Marked ${b.dataset.status}`);
					renderTask(name);
				})
			)
		);
		const assign = document.getElementById("assign");
		if (assign)
			assign.addEventListener("click", () =>
				busy(assign, async () => {
					await call("assign_to_me", { task: name }, true);
					toast("Assigned to you");
					renderTask(name);
				})
			);
		app.querySelectorAll("[data-h]").forEach((b) =>
			b.addEventListener("click", () => {
				pickHours = parseFloat(b.dataset.h);
				document.getElementById("hours").value = pickHours;
				app.querySelectorAll("[data-h]").forEach((x) => x.classList.toggle("on", x === b));
			})
		);
		const logBtn = document.getElementById("logtime");
		logBtn.addEventListener("click", () =>
			busy(logBtn, async () => {
				const h = parseFloat(document.getElementById("hours").value || pickHours);
				if (!h) throw new Error("Enter the hours first");
				await call("log_time", { task: name, hours: h, note: document.getElementById("timenote").value }, true);
				toast(`${h} h logged`);
				renderTask(name);
			})
		);
		const noteBtn = document.getElementById("addnote");
		noteBtn.addEventListener("click", () =>
			busy(noteBtn, async () => {
				await call("add_note", { task: name, text: document.getElementById("note").value }, true);
				toast("Note added");
				renderTask(name);
			})
		);
		document.getElementById("photo").addEventListener("change", async (e) => {
			const files = [...e.target.files];
			if (!files.length) return;
			toast("Uploading…");
			try {
				for (const f of files) await upload(name, f);
				toast(files.length > 1 ? `${files.length} photos added` : "Photo added");
				renderTask(name);
			} catch (err) {
				toast(err.message);
			}
		});
	}

	// ---------------------------------------------------------------- router
	async function route() {
		const hash = decodeURIComponent(location.hash.slice(1) || "/");
		const [, kind, ...rest] = hash.split("/");
		const id = rest.join("/");
		if (kind !== "p") state.room = "";
		try {
			if (kind === "p" && id) await renderProject(id);
			else if (kind === "t" && id) await renderTask(id);
			else await renderHome();
		} catch (e) {
			app.innerHTML = `<div class="card empty">${esc(e.message)}<br><a href="#/">Back to jobs</a></div>`;
		}
		window.scrollTo(0, 0);
	}
	window.addEventListener("hashchange", route);
	route();
})();
