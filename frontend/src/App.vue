<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from "vue";

const apiBase = (import.meta.env.VITE_API_BASE || "").replace(/\/$/, "");

const file = ref(null);
const fileName = ref("未选择文件");
const jobId = ref("");
const status = ref({ log: [] });
const lastStageId = ref("");
const models = ref([]);
const model = ref("");
const tikz = ref(false);
const busy = ref(false);
const error = ref("");
let pollTimer = null;

const stageBlocks = computed(() => [
  { id: "upload", label: "上传 PDF", keywords: ["upload", "queued", "init"] },
  { id: "parse", label: "解析与抽取", keywords: ["parse pdf", "docling", "ingest", "convert document"] },
  { id: "plan", label: "规划与一致性", keywords: ["plan charts", "plan", "claims"] },
  { id: "plot", label: "绘图", keywords: ["render charts", "rendering chart", "plot"] },
  { id: "write", label: "生成正文", keywords: ["generate results", "results section", "writer"] },
  { id: "latex", label: "组装 LaTeX", keywords: ["assemble full latex", "report.tex", "latex"] },
  { id: "compile", label: "编译 PDF", keywords: ["compile latex", "xelatex", "pdf"] },
  { id: "done", label: "完成", keywords: ["all done", "consistency", "finished"] },
]);

const inferStageId = () => {
  const txt = (status.value.stage || "").toLowerCase();
  if (status.value.status === "succeeded") return "done";
  console.log(txt);
  if (!txt) {
    return lastStageId.value || (status.value.status === "running" ? "upload" : "");
  }
  
  for (const s of stageBlocks.value) {
    if (s.keywords.some((k) => txt.includes(k))) return s.id;
  }
  return lastStageId.value;
};

const previewUrl = computed(() =>
  jobId.value ? `${apiBase}/api/preview/${jobId.value}` : ""
);

const downloadUrl = computed(() =>
  jobId.value ? `${apiBase}/api/download/${jobId.value}` : ""
);

const activeStageIndex = computed(() => {
  const id = inferStageId();
  if (id) {
    lastStageId.value = id;
  }
  return stageBlocks.value.findIndex((s) => s.id === id);
});

const stageState = (idx) => {
  if (status.value.status === "succeeded") return "done";
  if (status.value.status === "failed") return idx === activeStageIndex.value ? "error" : "pending";
  if (activeStageIndex.value < 0) return "pending";
  if (idx < activeStageIndex.value) return "done";
  if (idx === activeStageIndex.value) return "active";
  return "pending";
};

const onFileChange = (event) => {
  const selected = event.target.files?.[0];
  file.value = selected || null;
  fileName.value = selected ? selected.name : "未选择文件";
};

const apiFetch = async (path, options = {}) => {
  const res = await fetch(`${apiBase}${path}`, options);
  if (!res.ok) {
    const msg = await res.text();
    throw new Error(msg || "请求失败");
  }
  return res.json();
};

const fetchModels = async () => {
  try {
    const data = await apiFetch("/api/models");
    models.value = data.models || [];
    model.value = data.default || models.value[0] || "";
  } catch (e) {
    error.value = e.message || "无法获取模型列表";
  }
};

const upload = async () => {
  if (!file.value) throw new Error("请先选择 PDF 文件");
  const form = new FormData();
  form.append("file", file.value);
  const res = await fetch(`${apiBase}/api/upload`, { method: "POST", body: form });
  if (!res.ok) throw new Error("上传失败");
  return res.json();
};

const pollStatus = async () => {
  if (!jobId.value) return;
  try {
    const data = await apiFetch(`/api/status/${jobId.value}`);
    status.value = data;
  } catch (e) {
    error.value = e.message || "无法获取任务状态";
  }
};

const schedulePoll = () => {
  if (pollTimer) clearTimeout(pollTimer);
  pollTimer = window.setTimeout(async () => {
    if (!jobId.value) {
      pollTimer = null;
      return;
    }
    await pollStatus();
    schedulePoll();
  }, 2000);
};

const startJob = async () => {
  if (!file.value) return;
  busy.value = true;
  error.value = "";
  try {
    const up = await upload();
    const payload = {
      pdf_path: up.pdf_path,
      model: model.value,
      tikz: tikz.value,
    };
    const data = await apiFetch("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    jobId.value = data.job_id;
    status.value = { status: "running", stage: "queued", log: [] };
    if (pollTimer) clearTimeout(pollTimer);
    await pollStatus();
    schedulePoll();
  } catch (e) {
    error.value = e.message || "任务启动失败";
  } finally {
    busy.value = false;
  }
};

const download = () => {
  if (!jobId.value || status.value.status !== "succeeded") return;
  window.open(downloadUrl.value, "_blank");
};

onMounted(() => {
  fetchModels();
  schedulePoll();
});

onBeforeUnmount(() => {
  if (pollTimer) clearTimeout(pollTimer);
});
</script>

<template>
  <div class="page">
    <header class="hero card">
      <div class="hero__header">
        <div>
          <p class="eyebrow">Multimodal · TikZ ready</p>
          <h1>Multimodal Report Builder</h1>
          <p class="lede">
            上传论文 PDF，自动解析表格、多指标绘图，生成 LaTeX / TikZ 报告并提供预览下载。
          </p>
        </div>
        <div v-if="jobId" class="badge-set">
          <div class="pill">任务 {{ jobId }}</div>
          <div class="pill pill--status" :data-state="status.status || 'idle'">
            {{ status.status || "idle" }}
          </div>
        </div>
      </div>

      <div class="form-grid">
        <label class="field">
          <span>PDF 文件</span>
          <div class="file-input">
            <input type="file" accept="application/pdf" @change="onFileChange" />
            <span class="file-label">{{ fileName }}</span>
          </div>
        </label>
        <label class="field">
          <span>模型</span>
          <select v-model="model">
            <option v-for="m in models" :key="m" :value="m">{{ m }}</option>
          </select>
        </label>
        <label class="field">
          <span>绘图方式</span>
          <select v-model="tikz">
            <option :value="false">matplotlib</option>
            <option :value="true">TikZ</option>
          </select>
        </label>
        <div class="actions">
          <button class="btn primary" :disabled="!file || busy" @click="startJob">
            {{ busy ? "处理中..." : "开始分析" }}
          </button>
          <button class="btn ghost" :disabled="!jobId" @click="pollStatus">刷新状态</button>
        </div>
      </div>

      <p v-if="error" class="error">{{ error }}</p>
    </header>

    <section class="card">
      <div class="section-head">
        <div>
          <p class="eyebrow">进度</p>
          <h2>Pipeline</h2>
        </div>
        <div class="section-actions">
          <button class="btn ghost" :disabled="!jobId" @click="pollStatus">刷新</button>
          <button class="btn success" :disabled="status.status !== 'succeeded'" @click="download">
            下载 PDF
          </button>
        </div>
      </div>
      <div class="stage-grid">
        <div
          v-for="(stage, idx) in stageBlocks"
          :key="stage.id"
          class="stage"
          :data-state="stageState(idx)"
        >
          <div class="stage__title">{{ stage.label }}</div>
          <div v-if="stageState(idx) === 'active'" class="spinner"></div>
        </div>
      </div>
    </section>

    <section class="card grid-2">
      <div>
        <div class="section-head">
          <div>
            <p class="eyebrow">日志</p>
            <h2>Server Log</h2>
          </div>
        </div>
        <div class="log">
          <div v-for="(line, idx) in (status.log || []).slice(-50)" :key="idx" class="log-line">
            {{ line }}
          </div>
        </div>
      </div>
      <div class="preview" v-if="status.output_pdf">
        <div class="section-head">
          <div>
            <p class="eyebrow">输出</p>
            <h2>PDF 预览</h2>
          </div>
        </div>
        <iframe :src="previewUrl" title="report preview"></iframe>
      </div>
    </section>
  </div>
</template>

<style scoped>
.page {
  max-width: 1200px;
  margin: 0 auto;
  padding: 32px 20px 48px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.card {
  background: linear-gradient(145deg, rgba(255, 255, 255, 0.03), rgba(255, 255, 255, 0.04));
  border: 1px solid var(--border);
  border-radius: 16px;
  padding: 18px 20px;
  box-shadow: 0 24px 60px rgba(0, 0, 0, 0.35);
  backdrop-filter: blur(6px);
}

.hero__header {
  display: flex;
  justify-content: space-between;
  gap: 14px;
  align-items: center;
}

h1 {
  margin: 4px 0 6px;
  font-size: 28px;
  letter-spacing: 0.2px;
}

h2 {
  margin: 0;
  font-size: 20px;
}

.eyebrow {
  margin: 0;
  font-size: 12px;
  letter-spacing: 0.4px;
  text-transform: uppercase;
  color: var(--muted);
  font-weight: 600;
}

.lede {
  margin: 4px 0 0;
  color: #b8c0d6;
  max-width: 760px;
}

.badge-set {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.pill {
  padding: 8px 12px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: rgba(255, 255, 255, 0.03);
  color: #cbd5e1;
  font-weight: 600;
  font-size: 13px;
}

.pill--status[data-state="succeeded"] {
  color: #10b981;
  border-color: rgba(16, 185, 129, 0.5);
}

.pill--status[data-state="running"],
.pill--status[data-state="pending"] {
  color: var(--accent);
  border-color: rgba(34, 211, 238, 0.5);
}

.pill--status[data-state="failed"] {
  color: var(--danger);
  border-color: rgba(239, 68, 68, 0.5);
}

.form-grid {
  margin-top: 16px;
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
  gap: 14px;
  align-items: end;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 14px;
  color: #d8dfee;
}

.field select,
.field input[type="text"] {
  background: var(--panel);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 10px 12px;
  color: var(--text);
}

.file-input {
  position: relative;
  background: var(--panel);
  border: 1px dashed var(--border);
  border-radius: 12px;
  padding: 10px 12px;
  color: #cbd5e1;
}

.file-input input[type="file"] {
  position: absolute;
  inset: 0;
  opacity: 0;
  cursor: pointer;
}

.file-label {
  display: inline-block;
  font-weight: 600;
  color: #e2e8f0;
}

.actions {
  display: flex;
  gap: 10px;
  align-items: center;
}

.btn {
  border: 1px solid transparent;
  border-radius: 12px;
  padding: 10px 16px;
  cursor: pointer;
  font-weight: 700;
  color: var(--text);
  background: var(--panel-strong);
  transition: transform 0.1s ease, box-shadow 0.2s ease, background 0.2s ease;
}

.btn:hover:enabled {
  transform: translateY(-1px);
  box-shadow: 0 12px 24px rgba(0, 0, 0, 0.25);
}

.btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.btn.primary {
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  color: #0b1224;
  border: none;
  box-shadow: 0 12px 30px rgba(34, 211, 238, 0.25);
}

.btn.ghost {
  background: transparent;
  border-color: var(--border);
}

.btn.success {
  background: rgba(52, 211, 153, 0.12);
  border-color: rgba(52, 211, 153, 0.4);
  color: #34d399;
}

.error {
  margin: 8px 0 0;
  color: var(--danger);
  font-weight: 600;
}

.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}

.section-actions {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}

.stage-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
  gap: 10px;
  position: relative;
}

.stage {
  position: relative;
  padding: 14px 12px;
  border-radius: 14px;
  background: var(--panel);
  border: 1px solid var(--border);
  color: #cbd5e1;
  min-height: 70px;
  display: flex;
  align-items: center;
  justify-content: center;
  text-align: center;
  overflow: hidden;
  isolation: isolate;
}

.stage[data-state="active"] {
  border-color: rgba(34, 211, 238, 0.6);
  box-shadow: 0 12px 26px rgba(34, 211, 238, 0.25);
  color: #e5e7eb;
}

.stage[data-state="done"] {
  border-color: rgba(52, 211, 153, 0.6);
  box-shadow: 0 12px 26px rgba(52, 211, 153, 0.18);
  color: #c9f6e2;
}

.stage[data-state="error"] {
  border-color: rgba(239, 68, 68, 0.6);
  box-shadow: 0 12px 26px rgba(239, 68, 68, 0.2);
}

.stage__title {
  font-weight: 700;
}

.debug {
  margin: 6px 0 12px;
  color: #94a3b8;
  font-size: 13px;
}

.spinner {
  position: absolute;
  top: 10px;
  right: 10px;
  width: 18px;
  height: 18px;
  border: 2px solid rgba(255, 255, 255, 0.3);
  border-top-color: white;
  border-radius: 50%;
  animation: spin 0.7s linear infinite;
  opacity: 0.8;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.grid-2 {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
  gap: 16px;
}

.log {
  background: #0b1221;
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 10px 12px;
  max-height: 320px;
  overflow: auto;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 13px;
  color: #cbd5e1;
  white-space: pre-wrap;
}

.log-line + .log-line {
  margin-top: 2px;
}

.preview iframe {
  width: 100%;
  height: 360px;
  border: 1px solid var(--border);
  border-radius: 12px;
  background: #0b1221;
}

@media (max-width: 720px) {
  .hero__header {
    flex-direction: column;
    align-items: flex-start;
  }

  .actions {
    flex-wrap: wrap;
  }
}
</style>
