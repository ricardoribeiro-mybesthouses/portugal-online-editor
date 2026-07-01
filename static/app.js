let currentJobId = null;
let categories = [];
let pollTimer = null;

const $ = (sel) => document.querySelector(sel);

async function loadTrends() {
  const res = await fetch("/api/trends");
  const data = await res.json();
  const body = $("#trends-body");
  body.innerHTML = `
    <div class="trend-section">
      <h4>Formatos que mais performam</h4>
      <ul>${data.formatos_que_mais_performam.map(t => `<li>${t}</li>`).join("")}</ul>
    </div>
    <div class="trend-section">
      <h4>Temas em alta</h4>
      <ul>${data.temas_em_alta.map(t => `<li>${t}</li>`).join("")}</ul>
    </div>
    <div class="trend-section">
      <h4>Ganchos de título sugeridos</h4>
      <ul>${data.ganchos_de_titulo.map(t => `<li>${t}</li>`).join("")}</ul>
    </div>
    <div class="trend-section">
      <h4>Hashtags</h4>
      <div>${data.hashtags_sugeridas.map(h => `<span class="pill">${h}</span>`).join("")}</div>
    </div>
    <p class="muted" style="margin-top:8px">Atualizado em ${data.atualizado_em}.</p>
  `;
}

async function loadCategories() {
  const res = await fetch("/api/categories");
  categories = await res.json();
}

async function uploadFiles() {
  const input = $("#file-input");
  if (!input.files.length) {
    alert("Selecione pelo menos um vídeo.");
    return;
  }
  const fd = new FormData();
  for (const f of input.files) fd.append("files", f);

  $("#btn-upload").disabled = true;
  $("#upload-status").textContent = "Enviando arquivos...";

  const res = await fetch("/api/jobs", { method: "POST", body: fd });
  const data = await res.json();
  if (data.error) {
    $("#upload-status").textContent = "Erro: " + data.error;
    $("#btn-upload").disabled = false;
    return;
  }
  currentJobId = data.job_id;

  const autoCut = $("#auto-cut").checked;
  $("#upload-status").textContent = autoCut
    ? "Analisando vídeos (detectando trechos escuros, silêncio longo)..."
    : "Preparando vídeos (corte automático desligado, mantendo os takes quase inteiros)...";

  const sensitivity = $("#sensitivity").value;
  await fetch(`/api/jobs/${currentJobId}/analyze`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ sensitivity, auto_cut: autoCut }),
  });

  pollJob();
}

function renderClips(job) {
  const list = $("#clips-list");
  list.innerHTML = "";
  job.clips.forEach((clip) => {
    const div = document.createElement("div");
    div.className = "clip-item";

    const statsHtml = clip.duration_original !== undefined
      ? `Original: ${clip.duration_original}s · Mantido: ${clip.duration_kept}s · Removido: ${clip.duration_removed}s`
      : "Analisando...";

    div.innerHTML = `
      <img src="${clip.thumb || ''}" onerror="this.style.visibility='hidden'">
      <div class="clip-fields">
        <div class="name">${clip.filename}</div>
        <div class="stats">${statsHtml}</div>
        <select data-clip="${clip.clip_id}" data-field="category" class="cat-select">
          ${categories.map(c => `<option value="${c.id}" ${c.id === clip.category ? "selected" : ""}>${c.label}</option>`).join("")}
        </select>
        <input type="text" data-clip="${clip.clip_id}" data-field="caption" placeholder="Texto na tela (ex: Bacalhau à Brás - 14,90€)" value="${clip.caption || ""}">
      </div>
    `;
    list.appendChild(div);
  });

  list.querySelectorAll("select.cat-select, input[type=text]").forEach((el) => {
    el.addEventListener("change", async (e) => {
      const clipId = e.target.dataset.clip;
      const field = e.target.dataset.field;
      await fetch(`/api/jobs/${currentJobId}/clip/${clipId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ [field]: e.target.value }),
      });
    });
  });
}

async function pollJob() {
  if (pollTimer) clearTimeout(pollTimer);
  const res = await fetch(`/api/jobs/${currentJobId}`);
  const job = await res.json();

  if (job.error) {
    $("#upload-status").textContent = "Erro: " + job.error;
    $("#render-status").textContent = "Erro: " + job.error;
    $("#btn-upload").disabled = false;
    return;
  }

  if (job.status === "analisado" || job.status === "pronto" || job.status === "renderizando") {
    $("#clips-card").classList.remove("hidden");
    renderClips(job);
  }

  if (job.status === "analisado") {
    $("#upload-status").textContent = "Análise concluída. Revise abaixo e gere o vídeo final.";
    $("#btn-upload").disabled = false;
    return;
  }

  if (job.status === "renderizando") {
    $("#render-status").textContent = "Gerando vídeo final, isso pode levar alguns minutos...";
  }

  if (job.status === "pronto") {
    $("#render-status").textContent = "Vídeo final pronto!";
    $("#result-card").classList.remove("hidden");
    $("#result-video").src = `/api/jobs/${currentJobId}/preview?ts=${Date.now()}`;
    $("#download-link").href = `/api/jobs/${currentJobId}/download`;
    return;
  }

  pollTimer = setTimeout(pollJob, 2000);
}

async function renderFinal() {
  if (!currentJobId) return;
  $("#btn-render").disabled = true;
  $("#render-status").textContent = "Iniciando geração do vídeo final...";
  const orientation = $("#orientation").value;
  const title = $("#video-title").value || "Vídeo sem título";
  await fetch(`/api/jobs/${currentJobId}/render`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ orientation, title }),
  });
  pollJob();
}

$("#btn-upload").addEventListener("click", uploadFiles);
$("#btn-render").addEventListener("click", renderFinal);

loadTrends();
loadCategories();
