/**
 * Enregistrement audio dans le navigateur (MediaRecorder) et envoi au serveur.
 * Opus/WebM est privilégié : ~10x plus léger qu'un WAV, donc upload et
 * transcription plus rapides. Safari utilise MP4/AAC.
 */
(() => {
  "use strict";
  const root = document.getElementById("recorder");
  if (!root) return;

  const maxSeconds = Number(root.dataset.maxSeconds) || 300;
  const maxBytes = (Number(root.dataset.maxMb) || 10) * 1024 * 1024;
  const uploadUrl = root.dataset.uploadUrl;
  const $ = (id) => document.getElementById(id);
  const recordBtn = $("record-btn"), timerEl = $("timer"), hint = $("record-hint");
  const preview = $("preview"), actions = $("record-actions"), errorBox = $("record-error");
  const sendBtn = $("send-btn"), discardBtn = $("discard-btn"), canvas = $("visualizer");

  let recorder = null, chunks = [], blob = null, stream = null, startedAt = 0, tick = null, raf = null;

  const pickMime = () =>
    ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"]
      .find((t) => window.MediaRecorder && MediaRecorder.isTypeSupported(t)) || "";

  const fmt = (s) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;

  const showError = (msg) => { errorBox.textContent = msg; errorBox.classList.remove("d-none"); };
  const clearError = () => errorBox.classList.add("d-none");

  const csrfToken = () => {
    const input = document.querySelector("[name=csrfmiddlewaretoken]");
    return input ? input.value : "";
  };

  function drawLevel(analyser) {
    const ctx = canvas.getContext("2d");
    const data = new Uint8Array(analyser.frequencyBinCount);
    const draw = () => {
      analyser.getByteFrequencyData(data);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      const bars = 48, w = canvas.width / bars;
      for (let i = 0; i < bars; i++) {
        const v = data[Math.floor((i / bars) * data.length)] / 255;
        const h = Math.max(2, v * canvas.height);
        ctx.fillStyle = `rgba(200, 162, 255, ${0.3 + v * 0.7})`;
        ctx.fillRect(i * w + 1, (canvas.height - h) / 2, w - 2, h);
      }
      raf = requestAnimationFrame(draw);
    };
    draw();
  }

  async function start() {
    clearError();
    if (!navigator.mediaDevices || !window.MediaRecorder) {
      showError("Votre navigateur ne permet pas l'enregistrement. Utilisez l'import de fichier ou la saisie texte.");
      return;
    }
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    } catch (e) {
      showError("Accès au micro refusé. Autorisez le micro dans votre navigateur, ou écrivez votre rêve.");
      return;
    }
    const mimeType = pickMime();
    recorder = new MediaRecorder(stream, mimeType ? { mimeType, audioBitsPerSecond: 32000 } : undefined);
    chunks = [];
    recorder.ondataavailable = (e) => e.data.size && chunks.push(e.data);
    recorder.onstop = finish;
    recorder.start(1000);

    const audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    const analyser = audioCtx.createAnalyser();
    analyser.fftSize = 256;
    audioCtx.createMediaStreamSource(stream).connect(analyser);
    drawLevel(analyser);

    startedAt = Date.now();
    tick = setInterval(() => {
      const s = Math.floor((Date.now() - startedAt) / 1000);
      timerEl.textContent = fmt(s);
      if (s >= maxSeconds) stop();
    }, 250);
    recordBtn.classList.add("recording");
    recordBtn.setAttribute("aria-pressed", "true");
    recordBtn.setAttribute("aria-label", "Arrêter l'enregistrement");
    hint.textContent = "Enregistrement… appuyez à nouveau pour arrêter.";
    actions.classList.add("d-none");
    preview.classList.add("d-none");
  }

  function stop() {
    if (recorder && recorder.state !== "inactive") recorder.stop();
    if (stream) stream.getTracks().forEach((t) => t.stop());
    clearInterval(tick);
    cancelAnimationFrame(raf);
    recordBtn.classList.remove("recording");
    recordBtn.setAttribute("aria-pressed", "false");
    recordBtn.setAttribute("aria-label", "Démarrer l'enregistrement");
  }

  function finish() {
    blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
    if (Date.now() - startedAt < 2000) {
      showError("Enregistrement trop court : racontez votre rêve en quelques phrases.");
      blob = null;
      return;
    }
    if (blob.size > maxBytes) {
      showError("Enregistrement trop volumineux, raccourcissez-le.");
      blob = null;
      return;
    }
    preview.src = URL.createObjectURL(blob);
    preview.classList.remove("d-none");
    actions.classList.remove("d-none");
    hint.textContent = "Réécoutez puis envoyez votre rêve.";
  }

  async function send() {
    if (!blob) return;
    clearError();
    sendBtn.disabled = true;
    sendBtn.innerHTML = '<span class="spinner-border spinner-border-sm" role="status"></span> Envoi…';
    const ext = blob.type.includes("mp4") ? "m4a" : blob.type.includes("ogg") ? "ogg" : "webm";
    const body = new FormData();
    body.append("audio", blob, `reve.${ext}`);
    try {
      const res = await fetch(uploadUrl, {
        method: "POST",
        body,
        headers: { "X-CSRFToken": csrfToken(), Accept: "application/json" },
        credentials: "same-origin",
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || "Envoi impossible, réessayez.");
      window.location.assign(data.url);
    } catch (e) {
      showError(e.message);
      sendBtn.disabled = false;
      sendBtn.innerHTML = '<i class="bi bi-stars"></i> Synthétiser mon rêve';
    }
  }

  recordBtn.addEventListener("click", () => (recorder && recorder.state === "recording" ? stop() : start()));
  sendBtn.addEventListener("click", send);
  discardBtn.addEventListener("click", () => {
    blob = null;
    preview.classList.add("d-none");
    actions.classList.add("d-none");
    timerEl.textContent = "00:00";
    hint.textContent = "Appuyez sur le micro et racontez votre rêve à voix haute.";
  });
})();
