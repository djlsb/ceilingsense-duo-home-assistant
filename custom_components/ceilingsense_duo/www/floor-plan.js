const maxImageLength = 700000;
const corners = ["lower-left", "lower-right", "upper-left"];
const landmarks = ["landmark-1", "landmark-2", "landmark-3"];

function cornerVectors(points) {
  if (!points.every(Boolean)) return null;
  const [[x, y], [x2, y2], [x3, y3]] = points;
  const ax = x2 - x, ay = y2 - y, bx = x3 - x, by = y3 - y;
  const det = ax * by - ay * bx;
  const a = Math.hypot(ax, ay), b = Math.hypot(bx, by);
  if (Math.min(a, b) < 5 || Math.abs(det) < .25 * a * b) return null;
  return {x, y, ax, ay, bx, by, det};
}

export function planMatrix(plan, px, py) {
  if (plan.zone_alignment) {
    const {points, rect: [x1, y1, x2, y2]} = plan.zone_alignment;
    return matchingMatrix(points, [[x1, y1], [x2, y1], [x1, y2]], px, py);
  }
  if (plan.landmark_alignment) {
    const {points, radar} = plan.landmark_alignment;
    return matchingMatrix(points, radar, px, py);
  }
  // Render previously saved one-landmark plans until their owner recalibrates.
  const [u, v] = plan.sensor;
  const du = plan.landmark[0] - u;
  const dv = plan.landmark[1] - v;
  const [x, y] = plan.radar;
  const square = du * du + dv * dv;
  // Fit in physical space first because the plot can use different X and Y scales.
  const a = (du * x - dv * y) / square;
  const b = (-du * y - dv * x) / square;
  const sx = px(1) - px(0);
  const sy = py(0) - py(1);
  return [sx * a, sy * b, -sx * b, sy * a,
    px(0) - sx * (a * u - b * v), py(0) - sy * (b * u + a * v)];
}

function matchingMatrix(points, radar, px, py) {
  const {x, y, ax, ay, bx, by, det} = cornerVectors(points);
  const [[X, Y], [X2, Y2], [X3, Y3]] = radar.map(([u, v]) => [px(u), py(v)]);
  const ux = X2 - X, uy = Y2 - Y, vx = X3 - X, vy = Y3 - Y;
  const a = (ux * by - vx * ay) / det, c = (vx * ax - ux * bx) / det;
  const b = (uy * by - vy * ay) / det, d = (vy * ax - uy * bx) / det;
  return [a, b, c, d, X - a * x - c * y, Y - b * x - d * y];
}

const distances = points => [[0, 1], [0, 2], [1, 2]].map(([i, j]) =>
  Math.hypot(points[i][0] - points[j][0], points[i][1] - points[j][1]));

function landmarkProblem(points, radar) {
  const count = points.filter((p, i) => p && radar[i]).length;
  if (count < 3) return count + " of 3 landmarks paired.";
  const planEdges = distances(points), radarEdges = distances(radar);
  if (!cornerVectors(points) || Math.min(...planEdges) < 5) {
    return "Choose three plan marks that form a triangle.";
  }
  if (!cornerVectors(radar) || Math.min(...radarEdges) < 500) {
    return "Use three radar positions at least 0.5 m apart that form a triangle.";
  }
  const scales = radarEdges.map((distance, i) => distance / planEdges[i]);
  return Math.max(...scales) > 2 * Math.min(...scales)
    ? "Radar spacing and floor-plan spacing disagree. Check which reading belongs to each mark."
    : "";
}

async function prepareImage(file) {
  if (!["image/jpeg", "image/png", "image/webp"].includes(file.type) || file.size > 20_000_000) {
    throw Error("Choose a JPEG, PNG or WebP image under 20 MB.");
  }
  const url = URL.createObjectURL(file);
  const image = new Image();
  try {
    image.src = url;
    await image.decode();
    const scale = Math.min(1, 1800 / Math.max(image.naturalWidth, image.naturalHeight));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
    canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
    const context = canvas.getContext("2d");
    if (!context) throw Error("The browser could not prepare the image.");
    context.fillStyle = "#fff";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    for (const quality of [0.9, 0.78, 0.62, 0.45]) {
      const jpeg = canvas.toDataURL("image/jpeg", quality);
      if (jpeg.startsWith("data:image/jpeg;base64,") && jpeg.length <= maxImageLength) {
        return {image: jpeg, width: canvas.width, height: canvas.height};
      }
    }
    throw Error("Crop the image to the area around this sensor and try again.");
  } finally {
    URL.revokeObjectURL(url);
  }
}

export function setupFloorPlan({map, api, px, py, minY, stable, getZones}) {
  const get = id => document.getElementById("plan-" + id);
  const details = get("controls");
  const editor = get("editor");
  const picker = get("picker");
  const fields = [get("x"), get("y")];
  const backdrop = get("backdrop");
  const message = get("message");
  const image = get("image");
  const file = get("file");
  const mode = get("mode");
  const zoneSelect = get("zone");
  fields[1].min = minY / 1000;
  let saved, draft, working = false, previewing = false, pick = landmarks[0];
  let zoneOptions = "";

  const useZone = () => mode.value === "zone";
  const currentZone = () => getZones().find(z => z.id === zoneSelect.value);
  const zonePoints = () => corners.map(name => draft?.[name]);

  function refreshZones() {
    const zones = getZones();
    const options = JSON.stringify(zones.map(z => [z.id, z.name, z.rect]));
    if (options === zoneOptions) return false;
    zoneOptions = options;
    const previous = zoneSelect.value;
    zoneSelect.replaceChildren(...zones.map(z => new Option(z.name, z.id)));
    if (zones.some(z => z.id === previous)) zoneSelect.value = previous;
    mode.options[0].disabled = !zones.length;
    return true;
  }

  function withinPlot(target) {
    if (!target) return false;
    const [x, y] = target;
    return Math.abs(x) <= 6000 && y >= minY && y <= 6000;
  }

  function radarPoint(name) {
    const value = draft?.readings[name];
    if (!value || value.some(field => field.trim() === "")) return null;
    const target = value.map(field => Number(field) * 1000);
    return withinPlot(target) ? target : null;
  }

  function landmarkPairs() {
    return {points: landmarks.map(name => draft?.[name]), radar: landmarks.map(radarPoint)};
  }

  function captureAvailable() {
    return !useZone() && !!draft?.[pick] && withinPlot(stable()) && !working;
  }

  function aligned() {
    if (!draft) return null;
    const {image, width, height} = draft;
    const base = {image, width, height};
    if (useZone()) {
      const zone = currentZone();
      const points = zonePoints();
      if (!zone || !cornerVectors(points)) return null;
      return {...base, zone_alignment: {points, rect: zone.rect, zone_id: zone.id}};
    }
    const {points, radar} = landmarkPairs();
    return landmarkProblem(points, radar) ? null : {...base, landmark_alignment: {points, radar}};
  }

  function draw() {
    const candidate = editor.hidden ? null : aligned();
    const plan = get("show").checked ? ((useZone() || previewing ? candidate : null) || saved?.plan) : null;
    if (plan) {
      if (backdrop.getAttribute("href") !== plan.image) backdrop.setAttribute("href", plan.image);
      backdrop.setAttribute("width", plan.width);
      backdrop.setAttribute("height", plan.height);
      backdrop.setAttribute("transform", "matrix(" + planMatrix(plan, px, py).join(" ") + ")");
    } else {
      backdrop.removeAttribute("href");
    }
    backdrop.setAttribute("visibility", plan ? "visible" : "hidden");
    get("grid").setAttribute("stroke-opacity", plan ? ".45" : "1");
    get("show-label").hidden = !saved?.plan && !candidate;
    get("edit").hidden = !saved?.plan || !editor.hidden;
    get("remove").hidden = get("edit").hidden;
    get("edit").disabled = get("remove").disabled = working;
    file.disabled = !saved || working;
    editor.disabled = working;
    get("save").disabled = !candidate || working;
    get("capture").disabled = !captureAvailable();
    get("preview-alignment").hidden = useZone();
    get("preview-alignment").disabled = !candidate || working;
    if (!editor.hidden && !useZone()) {
      const {points, radar} = landmarkPairs();
      get("check").textContent = landmarkProblem(points, radar)
        || "Three landmarks paired. Preview the alignment before saving.";
      for (const [index, name] of landmarks.entries()) {
        get(name + "-pick").textContent = (index + 1) + " · Landmark" + (points[index] && radar[index] ? " ✓" : "");
      }
    }
  }

  function drawPicker() {
    picker.setAttribute("viewBox", "0 0 " + draft.width + " " + draft.height);
    image.setAttribute("href", draft.image);
    image.setAttribute("width", draft.width);
    image.setAttribute("height", draft.height);
    get("zone-controls").hidden = !useZone();
    get("landmark-picks").hidden = useZone();
    get("landmark-controls").hidden = useZone();
    const radius = Math.max(draft.width, draft.height) * .014;
    for (const name of [...landmarks, ...corners]) {
      const pin = get(name + "-pin");
      const location = (useZone() ? corners : landmarks).includes(name) && draft[name];
      pin.setAttribute("visibility", location ? "visible" : "hidden");
      if (location) {
        pin.setAttribute("cx", location[0]);
        pin.setAttribute("cy", location[1]);
        pin.setAttribute("r", radius);
      }
      const label = landmarks.includes(name) && get(name + "-label");
      if (label) {
        label.setAttribute("visibility", location ? "visible" : "hidden");
        if (location) {
          label.setAttribute("x", location[0]);
          label.setAttribute("y", location[1]);
          label.style.fontSize = radius * 1.25 + "px";
        }
      }
      get(name + "-pick").setAttribute("aria-pressed", String(pick === name));
    }
    const edge = useZone() && cornerVectors(zonePoints());
    if (edge) {
      const {x, y, ax, ay, bx, by} = edge;
      get("outline").setAttribute("points", [...zonePoints().slice(0, 2), [x + ax + bx, y + ay + by], zonePoints()[2]].join(" "));
    } else {
      get("outline").removeAttribute("points");
    }
    get("instructions").textContent = useZone()
      ? "Tap corner " + (corners.indexOf(pick) + 1) + " (" + pick.replace("-", " ") + ") of this zone on the floor plan."
      : "Mark landmark " + (landmarks.indexOf(pick) + 1) + " on the floor plan, then capture or enter its radar position.";
    get("measurement-label").textContent = "Radar position for landmark " + (landmarks.indexOf(pick) + 1);
    draw();
  }

  function selectPoint(name) {
    pick = name;
    if (!useZone()) {
      fields.forEach((field, index) => { field.value = draft.readings[name]?.[index] ?? ""; });
    }
    drawPicker();
  }

  function start(plan) {
    draft = {...plan, readings: {}};
    previewing = false;
    refreshZones();
    mode.value = getZones().length && !plan.landmark_alignment && !plan.sensor ? "zone" : "landmark";
    if (plan.zone_alignment) {
      const {points, zone_id: zoneId} = plan.zone_alignment;
      corners.forEach((name, i) => { draft[name] = points[i]; });
      if (getZones().some(z => z.id === zoneId)) zoneSelect.value = zoneId;
    }
    if (plan.landmark_alignment) {
      const {points, radar} = plan.landmark_alignment;
      landmarks.forEach((name, i) => {
        draft[name] = points[i];
        draft.readings[name] = radar[i].map(value => String(value / 1000));
      });
    }
    get("show").checked = true;
    editor.hidden = false;
    selectPoint((useZone() ? corners : landmarks)[0]);
  }

  function close() {
    draft = null;
    previewing = false;
    editor.hidden = true;
    image.removeAttribute("href");
    draw();
  }

  async function perform(action) {
    if (working) return;
    working = true;
    message.textContent = "";
    draw();
    try {
      await action();
    } catch (error) {
      message.textContent = error.message || "The floor plan request failed.";
    } finally {
      working = false;
      draw();
    }
  }

  function load() {
    return perform(async () => {
      saved = await api("floor-plan");
    });
  }

  async function save(plan) {
    const body = JSON.stringify({revision: saved.revision, plan});
    saved = await api("floor-plan/change", {method: "POST", headers: {"Content-Type": "application/json"}, body});
    close();
    message.textContent = plan ? "Floor plan saved for this sensor." : "Floor plan removed.";
  }

  file.onchange = () => {
    const selected = file.files[0];
    file.value = "";
    if (selected) perform(async () => start(await prepareImage(selected)));
  };
  get("edit").onclick = () => start(saved.plan);
  get("remove").onclick = () => {
    if (window.confirm("Remove the saved floor plan from this sensor?")) perform(() => save(null));
  };
  get("cancel").onclick = () => { message.textContent = ""; close(); };
  get("show").onchange = draw;
  mode.onchange = () => {
    previewing = false;
    selectPoint((useZone() ? corners : landmarks)[0]);
  };
  zoneSelect.onchange = () => {
    for (const name of corners) delete draft[name];
    pick = corners[0];
    drawPicker();
  };
  get("save").onclick = () => {
    const plan = aligned();
    if (plan) perform(() => save(plan));
  };
  get("preview-alignment").onclick = () => {
    previewing = true;
    get("show").checked = true;
    draw();
    map.scrollIntoView({block: "start"});
  };
  for (const name of [...landmarks, ...corners]) get(name + "-pick").onclick = () => {
    selectPoint(name);
  };
  picker.onclick = event => {
    if (!draft || working) return;
    const matrix = picker.getScreenCTM();
    if (!matrix) return;
    const p = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse());
    if (p.x < 0 || p.y < 0 || p.x > draft.width || p.y > draft.height) return;
    draft[pick] = [Math.round(p.x), Math.round(p.y)];
    previewing = false;
    const next = useZone() && corners.find(name => !draft[name]);
    if (next) pick = next;
    drawPicker();
  };
  get("capture").onclick = () => {
    const target = stable();
    if (!draft?.[pick] || !withinPlot(target)) return;
    fields.forEach((field, index) => { field.value = target[index] / 1000; });
    saveReading();
  };
  function saveReading() {
    previewing = false;
    draft.readings[pick] = fields.map(field => field.value);
    draw();
  }
  for (const field of fields) field.oninput = saveReading;
  map.addEventListener("radar-sample", () => {
    if (editor.hidden) return;
    if (useZone()) {
      if (refreshZones()) draw();
    } else {
      get("capture").disabled = !captureAvailable();
    }
  });
  details.addEventListener("toggle", () => {
    if (details.open && !saved) load();
  });
  window.addEventListener("radar-ready", load, {once: true});
  if (!document.body.hasAttribute("data-radar-bridge")) load();
  draw();
}
