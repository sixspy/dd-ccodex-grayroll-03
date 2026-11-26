import { api } from "../api.js";
const { ref, onMounted } = Vue;

function fmt(ts) {
  if (!ts) return "";
  const d = new Date(typeof ts === "number" ? ts * 1000 : String(ts));
  if (Number.isNaN(d.getTime())) return String(ts);
  return d.toLocaleString();
}

const IGNORED_LABEL = {
  missing_expiry: "覆盖缺失效时刻，已忽略（不当作强制开）",
  expired: "覆盖已过期，已忽略",
  ledger_mismatch: "覆盖与优先序台账账实不符，已忽略",
};

const STATE_LABEL = {
  effective: "生效中",
  expired: "已过期",
  draft_no_expiry: "缺失效时刻",
  ledger_missing: "台账缺失",
  ledger_mismatch: "账实不符",
};

export const EvaluateView = {
  setup() {
    const form = ref({ flag_key: "feed.ranking_v2", env_code: "prod", subject_key: "u-ttl-1001" });
    const result = ref(null); const board = ref(null); const priority = ref([]); const err = ref("");
    async function reloadBoard() {
      const [b, p] = await Promise.all([api("/api/evaluate/board"), api("/api/evaluate/priority")]);
      board.value = b; priority.value = p.items || [];
    }
    async function run() {
      err.value = "";
      try { result.value = await api("/api/evaluate", { method: "POST", body: JSON.stringify(form.value) }); }
      catch (e) { err.value = e.message || String(e); }
    }
    function ignoredLabel(r) { return IGNORED_LABEL[r] || ""; }
    function stateLabel(s) { return STATE_LABEL[s] || s; }
    onMounted(reloadBoard);
    return { form, result, board, priority, err, run, reloadBoard, ignoredLabel, stateLabel, fmt };
  },
  template: `
  <div class="grid">
    <div class="panel span-5">
      <h2>在线求值</h2>
      <p class="hint">求值只认「已升正、带失效时刻、未过期、账实一致」的正式覆盖；缺时刻草稿不会被当成已强制开。</p>
      <div class="field"><label>开关键</label><input v-model="form.flag_key" /></div>
      <div class="field"><label>环境</label>
        <select v-model="form.env_code"><option>dev</option><option>staging</option><option>prod</option></select>
      </div>
      <div class="field"><label>主体键</label><input v-model="form.subject_key" /></div>
      <button class="btn" @click="run">求值</button>
      <div class="err" v-if="err">{{ err }}</div>
      <div v-if="result" style="margin-top:0.8rem">
        <span class="pill" :class="{danger: !result.enabled}">{{ result.enabled ? '命中开' : '未命中' }}</span>
        <span class="muted" style="margin-left:0.5rem">原因：{{ result.reason }}</span>
        <p class="muted" v-if="result.override_expires_at">覆盖到期：{{ fmt(result.override_expires_at) }}</p>
        <p class="muted" v-if="result.override_ignored">覆盖被忽略：{{ ignoredLabel(result.override_ignored) }}</p>
        <pre>{{ result }}</pre>
      </div>
    </div>
    <div class="panel span-7">
      <h2>覆盖优先序账实</h2>
      <table>
        <thead><tr><th>开关ID</th><th>环境ID</th><th>主体</th><th>效果</th><th>到期</th><th>状态</th></tr></thead>
        <tbody>
          <tr v-for="(p,i) in priority" :key="i">
            <td>{{ p.flag_id }}</td><td>{{ p.env_id }}</td><td>{{ p.subject_key }}</td>
            <td>{{ p.effect }}</td><td>{{ p.expires_at ? fmt(p.expires_at) : '—（缺时刻）' }}</td>
            <td><span class="pill" :class="{danger: p.state!=='effective', warn: p.state==='ledger_missing'||p.state==='ledger_mismatch'}">{{ stateLabel(p.state) }}</span></td>
          </tr>
        </tbody>
      </table>
      <h2 style="margin-top:1rem">正式规则板</h2>
      <table v-if="board">
        <thead><tr><th>开关</th><th>环境</th><th>类型</th><th>%</th><th>版本</th></tr></thead>
        <tbody>
          <tr v-for="(r,i) in board.rules" :key="i">
            <td>{{ r.flag_key }}</td><td>{{ r.env_code }}</td><td>{{ r.kind }}</td><td>{{ r.percent }}</td><td>v{{ r.version }}</td>
          </tr>
        </tbody>
      </table>
      <button class="btn secondary" style="margin-top:0.7rem" @click="reloadBoard">刷新</button>
    </div>
  </div>`
};
