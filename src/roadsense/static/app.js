const $ = (selector) => document.querySelector(selector);
const analysisSelect = $("#analysis-select");
const video = $("#analysis-video");
const emptyState = $(".empty-state");
const uploadForm = $("#upload-form");
let analyses = [];
let selectedAnalysisId = null;
let calibrationGates = { gate_a: null, gate_b: null };
let activeGate = null;
let dragStart = null;
let currentSpeedSummary = null;
let videoLoadTimer = null;

function number(value) {
  return Number.isFinite(Number(value)) ? Number(value).toLocaleString() : "—";
}

function formatSpeed(value) {
  const speed = Number(value);
  if (!Number.isFinite(speed)) return "— km/h";
  return `${speed.toFixed(speed > 0 && speed < 1 ? 2 : 1)} km/h`;
}

function optionLabel(item) {
  const date = item.created_at_utc ? new Date(item.created_at_utc).toLocaleString() : item.analysis_id;
  return `${date} · ${item.status || "unknown"}`;
}

async function loadAnalyses(preferredId = null) {
  const response = await fetch("/api/v1/analyses");
  if (!response.ok) throw new Error("Could not load analyses");
  const payload = await response.json();
  analyses = payload.analyses || [];
  analysisSelect.replaceChildren();
  if (analyses.length === 0) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = "No analyses yet";
    analysisSelect.append(option);
    showEmpty();
    return;
  }
  for (const item of analyses) {
    const option = document.createElement("option");
    option.value = item.analysis_id;
    option.textContent = optionLabel(item);
    analysisSelect.append(option);
  }
  const selected = preferredId || analysisSelect.value || analyses[0].analysis_id;
  analysisSelect.value = selected;
  await loadAnalysis(selected);
}

function showEmpty() {
  video.hidden = true;
  video.removeAttribute("src");
  video.load();
  emptyState.hidden = false;
  $("#selected-title").textContent = "Select an analysis";
  $("#analysis-status").textContent = "Waiting for analysis";
  $("#metric-tracks").textContent = "—";
  $("#metric-crossings").textContent = "—";
  setSpeedMetric(null);
  renderSpeedResults(null);
  $("#flow-forward").textContent = "—";
  $("#flow-reverse").textContent = "—";
  selectedAnalysisId = null;
  currentSpeedSummary = null;
  setDrawHint("");
  calibrationGates = { gate_a: null, gate_b: null };
  $("#distance-m").value = "";
  updateCalibrationControls(false);
  $("#calibration-message").textContent = "Select an analysis with tracked vehicles to place gates.";
  $("#class-breakdown").replaceChildren(Object.assign(document.createElement("div"), { className: "muted-empty", textContent: "Select a completed analysis to view detections." }));
}

async function loadAnalysis(id) {
  if (!id) return showEmpty();
  const response = await fetch(`/api/v1/analyses/${encodeURIComponent(id)}`);
  if (!response.ok) throw new Error("Could not load analysis details");
  const item = await response.json();
  const processing = item.processing || {};
  const lineCount = processing.line_count || {};
  const directions = lineCount.directions || {};
  const output = processing.outputs || {};
  selectedAnalysisId = id;
  currentSpeedSummary = processing.speed_summary || null;

  $("#selected-title").textContent = item.input?.filename || `Analysis ${id.slice(0, 8)}`;
  $("#analysis-status").textContent = (item.status || "unknown").replaceAll("_", " ");
  $("#video-spec").textContent = item.video ? `${item.video.width_px} × ${item.video.height_px} · ${number(processing.frames_processed)} frames processed` : "Video metadata unavailable";
  $("#metric-tracks").textContent = number(processing.unique_track_ids);
  $("#metric-crossings").textContent = number(lineCount.unique_tracks_crossed);
  $("#crossing-note").textContent = `From ${number(processing.frames_processed)} processed frames`;
  $("#flow-forward").textContent = number(directions.negative_to_positive);
  $("#flow-reverse").textContent = number(directions.positive_to_negative);
  setSpeedMetric(processing.speed_summary || null);
  renderSpeedResults(processing.speed_summary || null);
  calibrationGates = processing.speed_calibration
    ? { gate_a: processing.speed_calibration.gate_a, gate_b: processing.speed_calibration.gate_b }
    : { gate_a: null, gate_b: null };
  activeGate = null;
  dragStart = null;
  calibrationCanvas.hidden = !(calibrationGates.gate_a || calibrationGates.gate_b);
  calibrationCanvas.classList.remove("active");
  setDrawHint("");
  $("#distance-m").value = processing.speed_calibration?.distance_m ?? "";
  updateCalibrationControls(Boolean(output.tracks && output.annotated_video));
  $("#calibration-message").className = "calibration-message";
  $("#calibration-message").textContent = processing.speed_summary?.quality_note
    || "Draw both gates across one lane, then enter the measured road distance between them.";
  drawCalibration();

  renderClasses(processing.detection_observations_by_class || {});
  if (output.annotated_video) {
    video.src = `/api/v1/analyses/${encodeURIComponent(id)}/artifacts/annotated.mp4`;
    video.hidden = false;
    emptyState.hidden = true;
    video.load();
    updateCalibrationControls();
  } else {
    showVideoUnavailable();
    updateCalibrationControls(false);
  }
}

function showVideoUnavailable() {
  video.hidden = true;
  calibrationCanvas.hidden = true;
  calibrationCanvas.classList.remove("active");
  setDrawHint("");
  video.removeAttribute("src");
  video.load();
  emptyState.hidden = false;
  emptyState.querySelector("strong").textContent = "No annotated video in this run";
  emptyState.querySelector("span").textContent = "Run vehicle analysis to create a playback artifact.";
}

function setSpeedMetric(summary) {
  const value = $("#metric-speed");
  const note = $("#speed-note");
  value.replaceChildren();
  const hasEstimate = summary && Number(summary.sample_count) > 0 && Number.isFinite(Number(summary.average_kmh));
  value.append(document.createTextNode(hasEstimate ? `${formatSpeed(summary.average_kmh).replace(" km/h", "")} ` : "— "));
  const unit = document.createElement("small");
  unit.textContent = "km/h";
  value.append(unit);
  if (hasEstimate) note.textContent = `${number(summary.sample_count)} vehicles · segment average`;
  else note.textContent = summary ? `No valid tracks across both gates · ${number(summary.rejected_track_pairs)} rejected` : "Requires a measured road segment";
}

function renderSpeedResults(summary) {
  const empty = $("#speed-results-empty");
  const count = $("#speed-result-count");
  const summaryGrid = $("#speed-summary-grid");
  const tableWrap = $("#speed-table-wrap");
  const body = $("#speed-table-body");
  body.replaceChildren();
  const rows = Array.isArray(summary?.vehicles) ? summary.vehicles : [];

  if (!summary) {
    count.textContent = "Not calculated";
    empty.hidden = false;
    empty.textContent = "Complete the two-gate calibration to see the measured segment speeds here.";
    summaryGrid.hidden = true;
    tableWrap.hidden = true;
    return;
  }

  if (rows.length === 0) {
    count.textContent = "0 vehicles";
    empty.hidden = false;
    const crossedA = number(summary.gate_a_crossings || 0);
    const crossedB = number(summary.gate_b_crossings || 0);
    const matched = number(summary.tracks_crossing_both_gates || 0);
    empty.textContent = `Gate A: ${crossedA} tracks crossed · Gate B: ${crossedB} · Same track across both: ${matched}. Place both tripwires across the same lane and vehicle path, with B farther along the direction of travel. Then recalculate. Frame stride 1 can help tracking continuity.`;
    summaryGrid.hidden = true;
    tableWrap.hidden = true;
    return;
  }

  count.textContent = `${number(rows.length)} vehicles`;
  empty.hidden = true;
  summaryGrid.hidden = false;
  tableWrap.hidden = false;
  $("#speed-average").textContent = formatSpeed(summary.average_kmh);
  $("#speed-median").textContent = formatSpeed(summary.median_kmh);
  $("#speed-maximum").textContent = formatSpeed(summary.max_kmh);

  for (const vehicle of rows) {
    const row = document.createElement("tr");
    const direction = vehicle.direction === "gate_a_to_gate_b" ? "A → B" : "B → A";
    for (const value of [
      `#${vehicle.track_id}`,
      vehicle.class_name || "Vehicle",
      formatSpeed(vehicle.speed_kmh),
      `${Number(vehicle.elapsed_seconds).toFixed(2)} s`,
      direction,
    ]) {
      const cell = document.createElement("td");
      cell.textContent = value;
      row.append(cell);
    }
    body.append(row);
  }
}

const calibrationCanvas = $("#calibration-canvas");
const videoFrame = $("#video-frame");

function updateCalibrationControls(hasVideo = Boolean(selectedAnalysisId && !video.hidden)) {
  const ready = Boolean(selectedAnalysisId && hasVideo && video.readyState >= HTMLMediaElement.HAVE_METADATA);
  const available = Boolean(selectedAnalysisId && hasVideo);
  $("#gate-a-button").disabled = !available;
  $("#gate-b-button").disabled = !available;
  const distance = Number($("#distance-m").value);
  const hasDistance = Number.isFinite(distance) && distance > 0 && distance <= 10000;
  $("#save-calibration").disabled = !available;
  $("#gate-a-state").textContent = calibrationGates.gate_a ? "Placed · click to replace" : "Not placed";
  $("#gate-b-state").textContent = calibrationGates.gate_b ? "Placed · click to replace" : "Not placed";
  if (selectedAnalysisId && hasVideo && !ready) {
    $("#calibration-message").textContent = "Loading video dimensions… Gate drawing will be available when the preview is ready.";
  }
  $("#save-calibration").title = !ready
    ? "Wait for the video preview to load"
    : !calibrationGates.gate_a || !calibrationGates.gate_b
      ? "Place both gates on the video first"
      : !hasDistance ? "Enter a measured distance between 0 and 10,000 metres" : "Calculate average segment speeds";
}

function setDrawHint(text) {
  const hint = $("#draw-hint");
  hint.textContent = text;
  hint.hidden = !text;
}

function videoContentRect() {
  if (!video.videoWidth || !video.videoHeight) return null;
  const rect = video.getBoundingClientRect();
  const scale = Math.min(rect.width / video.videoWidth, rect.height / video.videoHeight);
  const width = video.videoWidth * scale;
  const height = video.videoHeight * scale;
  return { left: rect.left + (rect.width - width) / 2, top: rect.top + (rect.height - height) / 2, width, height };
}

function pointerToNormalized(clientX, clientY) {
  const content = videoContentRect();
  if (!content || clientX < content.left || clientX > content.left + content.width || clientY < content.top || clientY > content.top + content.height) return null;
  return [(clientX - content.left) / content.width, (clientY - content.top) / content.height];
}

function pointerToNormalizedClamped(clientX, clientY) {
  const content = videoContentRect();
  if (!content) return null;
  return [
    Math.max(0, Math.min(1, (clientX - content.left) / content.width)),
    Math.max(0, Math.min(1, (clientY - content.top) / content.height)),
  ];
}

function normalizedToCanvas(point) {
  const content = videoContentRect();
  const frame = videoFrame.getBoundingClientRect();
  if (!content) return null;
  return [content.left - frame.left + point[0] * content.width, content.top - frame.top + point[1] * content.height];
}

function gateCanvasPoints(gate) {
  if (!Array.isArray(gate) || gate.length !== 4) return null;
  return [normalizedToCanvas([gate[0], gate[1]]), normalizedToCanvas([gate[2], gate[3]])];
}

function drawGate(context, start, end, color, label) {
  context.save();
  context.strokeStyle = color;
  context.lineWidth = 3;
  context.setLineDash([8, 5]);
  context.beginPath();
  context.moveTo(start[0], start[1]);
  context.lineTo(end[0], end[1]);
  context.stroke();
  context.setLineDash([]);
  context.fillStyle = color;
  context.beginPath();
  context.arc(start[0], start[1], 5, 0, Math.PI * 2);
  context.fill();
  context.font = "700 11px Segoe UI, Arial, sans-serif";
  context.fillText(`Gate ${label}`, start[0] + 8, start[1] - 8);
  context.restore();
}

function drawCalibration(preview = null) {
  if (!calibrationCanvas || calibrationCanvas.hidden) return;
  const rect = videoFrame.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  calibrationCanvas.width = Math.max(1, Math.round(rect.width * dpr));
  calibrationCanvas.height = Math.max(1, Math.round(rect.height * dpr));
  const context = calibrationCanvas.getContext("2d");
  context.setTransform(dpr, 0, 0, dpr, 0, 0);
  context.clearRect(0, 0, rect.width, rect.height);
  for (const [key, color, label] of [["gate_a", "#f5bd63", "A"], ["gate_b", "#4bd2d5", "B"]]) {
    const points = gateCanvasPoints(calibrationGates[key]);
    if (points && points[0] && points[1]) drawGate(context, points[0], points[1], color, label);
  }
  if (preview && activeGate && dragStart) {
    const start = normalizedToCanvas(dragStart);
    const end = normalizedToCanvas(preview);
    const color = activeGate === "gate_a" ? "#f5bd63" : "#4bd2d5";
    if (start && end) drawGate(context, start, end, color, activeGate === "gate_a" ? "A" : "B");
  }
}

function beginGatePlacement(key) {
  if (!selectedAnalysisId || video.hidden || video.readyState < HTMLMediaElement.HAVE_METADATA) {
    $("#calibration-message").textContent = "Wait for the video preview to finish loading, then place the gate.";
    return;
  }
  activeGate = key;
  dragStart = null;
  calibrationCanvas.hidden = false;
  calibrationCanvas.classList.add("active");
  drawCalibration();
  $("#calibration-message").className = "calibration-message";
  const label = key === "gate_a" ? "A" : "B";
  $("#calibration-message").textContent = `Drawing gate ${label}: drag from one side of the lane to the other.`;
  setDrawHint(`DRAW GATE ${label} · drag across the lane · Esc to cancel`);
}

calibrationCanvas.addEventListener("pointerdown", (event) => {
  if (!activeGate) return;
  const point = pointerToNormalized(event.clientX, event.clientY);
  if (!point) return;
  dragStart = point;
  calibrationCanvas.setPointerCapture(event.pointerId);
  drawCalibration(point);
});

calibrationCanvas.addEventListener("pointermove", (event) => {
  if (!activeGate || !dragStart) return;
  const point = pointerToNormalizedClamped(event.clientX, event.clientY);
  if (point) drawCalibration(point);
});

calibrationCanvas.addEventListener("pointerup", (event) => {
  if (!activeGate || !dragStart) return;
  const point = pointerToNormalizedClamped(event.clientX, event.clientY);
  if (!point) return;
  if (Math.hypot(point[0] - dragStart[0], point[1] - dragStart[1]) < 0.015) {
    $("#calibration-message").textContent = "Drag across the lane to draw a gate line.";
    drawCalibration();
    return;
  }
  calibrationGates[activeGate] = [...dragStart, ...point];
  const placed = activeGate;
  dragStart = null;
  activeGate = placed === "gate_a" && !calibrationGates.gate_b ? "gate_b" : null;
  calibrationCanvas.classList.toggle("active", Boolean(activeGate));
  updateCalibrationControls();
  drawCalibration();
  if (activeGate) {
    $("#calibration-message").textContent = "Gate A saved. Now draw gate B across the same lane.";
    setDrawHint("GATE A SAVED · DRAW GATE B ACROSS THE SAME LANE");
  } else if (calibrationGates.gate_a && calibrationGates.gate_b) {
    $("#calibration-message").textContent = "Both gates are placed. Enter their measured distance to calculate speed.";
    setDrawHint("");
  } else {
    $("#calibration-message").textContent = `Gate ${placed === "gate_a" ? "A" : "B"} saved. Place the other gate across the same lane.`;
    setDrawHint("");
  }
});

calibrationCanvas.addEventListener("pointercancel", () => {
  dragStart = null;
  drawCalibration();
});

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || !activeGate) return;
  activeGate = null;
  dragStart = null;
  calibrationCanvas.classList.remove("active");
  setDrawHint("");
  drawCalibration();
  $("#calibration-message").textContent = "Gate placement cancelled. Choose a gate to continue.";
});

$("#gate-a-button").addEventListener("click", () => beginGatePlacement("gate_a"));
$("#gate-b-button").addEventListener("click", () => beginGatePlacement("gate_b"));
$("#distance-m").addEventListener("input", updateCalibrationControls);
video.addEventListener("loadedmetadata", () => {
  clearTimeout(videoLoadTimer);
  updateCalibrationControls();
  drawCalibration();
  if (currentSpeedSummary && Number(currentSpeedSummary.sample_count) > 0) {
    $("#calibration-message").className = "calibration-message success";
    $("#calibration-message").textContent = `${currentSpeedSummary.sample_count} vehicle speeds are shown below. ${currentSpeedSummary.quality_note}`;
  } else if (currentSpeedSummary) {
    $("#calibration-message").className = "calibration-message";
    $("#calibration-message").textContent = `Calculation complete: ${number(currentSpeedSummary.gate_a_crossings || 0)} tracks crossed A and ${number(currentSpeedSummary.gate_b_crossings || 0)} crossed B, but none crossed both.`;
  } else if (!calibrationGates.gate_a && !calibrationGates.gate_b) {
    $("#calibration-message").className = "calibration-message";
    $("#calibration-message").textContent = "Video ready. Choose Draw on video for gate A to begin.";
  } else {
    $("#calibration-message").className = "calibration-message";
    $("#calibration-message").textContent = "Saved gates loaded. Adjust them if needed, enter the measured road distance, and calculate.";
  }
});
video.addEventListener("loadstart", () => {
  clearTimeout(videoLoadTimer);
  updateCalibrationControls();
  $("#calibration-message").textContent = "Loading video preview…";
  const loadingAnalysisId = selectedAnalysisId;
  videoLoadTimer = setTimeout(() => {
    if (selectedAnalysisId !== loadingAnalysisId || video.readyState >= HTMLMediaElement.HAVE_METADATA) return;
    $("#calibration-message").className = "calibration-message error";
    $("#calibration-message").textContent = "The preview is taking too long to load. You can still calculate with the saved gates; refresh the page before redrawing them.";
  }, 12000);
});
window.addEventListener("resize", drawCalibration);

$("#save-calibration").addEventListener("click", async () => {
  const distance = Number($("#distance-m").value);
  const message = $("#calibration-message");
  if (!selectedAnalysisId || video.hidden) {
    message.className = "calibration-message error";
    message.textContent = "Select an analysis with an annotated video before calculating.";
    return;
  }
  if (!calibrationGates.gate_a || !calibrationGates.gate_b) {
    message.className = "calibration-message";
    message.textContent = `Place gate ${!calibrationGates.gate_a ? "A" : "B"} on the video first.`;
    return;
  }
  if (!Number.isFinite(distance) || distance <= 0 || distance > 10000) {
    message.className = "calibration-message error";
    message.textContent = "Enter the measured distance between the gates (greater than 0 and at most 10,000 metres).";
    return;
  }
  const button = $("#save-calibration");
  button.disabled = true;
  message.className = "calibration-message";
  message.textContent = "Calculating segment speeds from tracked vehicles…";
  try {
    const response = await fetch(`/api/v1/analyses/${encodeURIComponent(selectedAnalysisId)}/speed-calibration`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ distance_m: distance, gate_a: calibrationGates.gate_a, gate_b: calibrationGates.gate_b }),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "Could not calculate speed");
    await loadAnalysis(selectedAnalysisId);
    message.className = payload.summary.sample_count ? "calibration-message success" : "calibration-message";
    message.textContent = payload.summary.sample_count
      ? `${payload.summary.sample_count} vehicle speeds calculated. ${payload.summary.quality_note}`
      : "Calibration saved, but no tracks crossed both gates. Adjust the gates or process more frames.";
  } catch (error) {
    message.className = "calibration-message error";
    message.textContent = error.message || "Speed calculation failed";
  } finally {
    updateCalibrationControls();
  }
});

video.addEventListener("error", () => {
  clearTimeout(videoLoadTimer);
  if (video.hidden) return;
  video.hidden = true;
  calibrationCanvas.hidden = true;
  calibrationCanvas.classList.remove("active");
  activeGate = null;
  dragStart = null;
  emptyState.hidden = false;
  emptyState.querySelector("strong").textContent = "This browser could not play the video";
  emptyState.querySelector("span").textContent = "Try a current browser or select a different analysis.";
  setDrawHint("");
  updateCalibrationControls(false);
  $("#calibration-message").className = "calibration-message error";
  $("#calibration-message").textContent = "The preview did not load, so calibration is unavailable. Refresh or select another analysis.";
});

function renderClasses(distribution) {
  const container = $("#class-breakdown");
  container.replaceChildren();
  const entries = Object.entries(distribution).sort((a, b) => b[1] - a[1]);
  if (entries.length === 0) {
    const empty = document.createElement("div");
    empty.className = "muted-empty";
    empty.textContent = "No vehicle observations in this analysis.";
    container.append(empty);
    return;
  }
  const max = Math.max(...entries.map(([, count]) => count), 1);
  for (const [name, count] of entries) {
    const row = document.createElement("div");
    row.className = "class-row";
    const label = document.createElement("span");
    label.className = "class-name";
    label.textContent = name;
    const track = document.createElement("div");
    track.className = "bar-track";
    const fill = document.createElement("div");
    fill.className = "bar-fill";
    fill.style.width = `${Math.max(3, (count / max) * 100)}%`;
    track.append(fill);
    const value = document.createElement("span");
    value.className = "class-count";
    value.textContent = number(count);
    row.append(label, track, value);
    container.append(row);
  }
}

analysisSelect.addEventListener("change", () => loadAnalysis(analysisSelect.value).catch(showError));
$("#refresh-button").addEventListener("click", () => loadAnalyses(analysisSelect.value).catch(showError));

function showError(error) {
  $("#job-message").textContent = error.message || "Something went wrong";
  $("#job-message").className = "job-message error";
}

async function pollJob(jobId) {
  for (;;) {
    await new Promise((resolve) => setTimeout(resolve, 1800));
    const response = await fetch(`/api/v1/jobs/${encodeURIComponent(jobId)}`);
    if (!response.ok) throw new Error("Could not read analysis job status");
    const job = await response.json();
    const percent = Math.round((job.progress || 0) * 100);
    setProgress(percent, job.message || (job.status === "running" ? "Processing video" : "Waiting for the analysis worker"));
    if (job.status === "complete") return job.analysis_id;
    if (job.status === "error") throw new Error(job.error || "Analysis failed");
  }
}

function setProgress(percent, label) {
  const value = Math.max(0, Math.min(100, percent));
  $("#job-progress").hidden = false;
  $("#progress-fill").style.width = `${value}%`;
  $("#progress-percent").textContent = `${Math.round(value)}%`;
  $("#progress-stage").textContent = label;
}

function uploadVideo(formData) {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", "/api/v1/jobs");
    request.timeout = 30 * 60 * 1000;
    request.upload.addEventListener("progress", (event) => {
      if (!event.lengthComputable) {
        setProgress(0, "Uploading video…");
        return;
      }
      const percent = Math.round((event.loaded / event.total) * 100);
      const loaded = (event.loaded / (1024 * 1024)).toFixed(1);
      const total = (event.total / (1024 * 1024)).toFixed(1);
      setProgress(percent, `Uploading video · ${loaded} of ${total} MB`);
    });
    request.addEventListener("load", () => {
      let payload = {};
      try { payload = JSON.parse(request.responseText); } catch { /* report HTTP status below */ }
      if (request.status >= 200 && request.status < 300) resolve(payload);
      else reject(new Error(payload.detail || `Upload failed (HTTP ${request.status})`));
    });
    request.addEventListener("error", () => reject(new Error("Network error while uploading the video")));
    request.addEventListener("timeout", () => reject(new Error("Upload timed out. Try a shorter or smaller video.")));
    request.addEventListener("abort", () => reject(new Error("Upload cancelled")));
    request.send(formData);
  });
}

uploadForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $("#analyze-button");
  const message = $("#job-message");
  const formData = new FormData(uploadForm);
  button.disabled = true;
  message.className = "job-message";
  message.textContent = "Uploading video…";
  setProgress(0, "Starting upload");
  try {
    const payload = await uploadVideo(formData);
    setProgress(0, "Upload complete · preparing video analysis");
    const analysisId = await pollJob(payload.job_id);
    message.className = "job-message success";
    message.textContent = "Analysis complete. Results loaded.";
    await loadAnalyses(analysisId);
  } catch (error) {
    showError(error);
  } finally {
    button.disabled = false;
  }
});

loadAnalyses().catch(showError);
