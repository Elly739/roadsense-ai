const $ = (selector) => document.querySelector(selector);
const analysisSelect = $("#analysis-select");
const video = $("#analysis-video");
const emptyState = $(".empty-state");
const uploadForm = $("#upload-form");
let analyses = [];

function number(value) {
  return Number.isFinite(Number(value)) ? Number(value).toLocaleString() : "—";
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
  $("#flow-forward").textContent = "—";
  $("#flow-reverse").textContent = "—";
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

  $("#selected-title").textContent = item.input?.filename || `Analysis ${id.slice(0, 8)}`;
  $("#analysis-status").textContent = (item.status || "unknown").replaceAll("_", " ");
  $("#video-spec").textContent = item.video ? `${item.video.width_px} × ${item.video.height_px} · ${number(processing.frames_processed)} frames processed` : "Video metadata unavailable";
  $("#metric-tracks").textContent = number(processing.unique_track_ids);
  $("#metric-crossings").textContent = number(lineCount.unique_tracks_crossed);
  $("#crossing-note").textContent = `From ${number(processing.frames_processed)} processed frames`;
  $("#flow-forward").textContent = number(directions.negative_to_positive);
  $("#flow-reverse").textContent = number(directions.positive_to_negative);

  renderClasses(processing.detection_observations_by_class || {});
  if (output.annotated_video) {
    video.src = `/api/v1/analyses/${encodeURIComponent(id)}/artifacts/annotated.mp4`;
    video.hidden = false;
    emptyState.hidden = true;
    video.load();
  } else {
    showVideoUnavailable();
  }
}

function showVideoUnavailable() {
  video.hidden = true;
  video.removeAttribute("src");
  video.load();
  emptyState.hidden = false;
  emptyState.querySelector("strong").textContent = "No annotated video in this run";
  emptyState.querySelector("span").textContent = "Run vehicle analysis to create a playback artifact.";
}

video.addEventListener("error", () => {
  if (video.hidden) return;
  video.hidden = true;
  emptyState.hidden = false;
  emptyState.querySelector("strong").textContent = "This browser could not play the video";
  emptyState.querySelector("span").textContent = "Try a current browser or select a different analysis.";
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
