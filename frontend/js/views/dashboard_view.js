import { api } from "../api.js";
const { ref, onMounted } = Vue;

function fmt(ts) {
  if (!ts) return "";
  const d = new Date(typeof ts === "number" ? ts * 1000 : String(ts));
  if (Number.isNaN(d.getTime())) return String(ts);
  return d.toLocaleString();
}

export const DashboardView = {
  setup() {
    const data = ref(null); const health = ref(null); const err = ref("");
    const priority = ref([]); const contention = ref([]);
    async function reload() {
      err.value = "";
      try {
        health.value = await api("/api/health");
        data.value = await api("/api/dashboard");
        priority.value = (await api("/api/evaluate/priority")).items || [];
        contention.value = (await api("/api/locks/contention?limit=8")).items || [];
      } catch (e) { err.value = e.message || String(e); }
    }
    function stateLabel(s) {
      return {
        effective: "生效中", expired: "已过期", draft_no_expiry: "缺失效时刻",
        ledger_missing: "台账缺失", ledger_mismatch: "账实不符",
      }[s] || s;
    }
    onMounted(reload);
    return { data, health, priority, contention, err, reload, stateLabel, fmt };
  },
  template: `
  <div class="grid">
    <div class="panel span-12">
      <h2>发布控制台</h2>
      <p class="muted">{{ health && health.skeleton }}</p>
      <p class="hint">覆盖须带失效时刻：缺时刻正式覆盖零增；求值只认生效中且账实一致的覆盖；争用败方只留争用记录。</p>
      <div class="err" v-if="err">{{ err }}</div>
    </div>
    <div class="panel span-4" v-if="data"><div class="muted">开关数</div><p class="stat">{{ data.flags }}</p></div>
    <div class="panel span-4" v-if="data"><div class="muted">生效中覆盖</div><p class="stat">{{ data.override_effective }}</p></div>
    <div class="panel span-4" v-if="data">
      <div class="muted">缺时刻 / 已过期覆盖</div>
      <p class="stat danger">{{ data.override_no_expiry }} <span class="muted">/</span> <span class="stat warn" style="font-size:1.4rem">{{ data.override_expired }}</span></p>
    </div>
    <div class="panel span-6" v-if="data">
      <h2>状态分布</h2>
      <table><thead><tr><th>状态</th><th>数量</th></tr></thead>
      <tbody><tr v-for="s in data.by_status" :key="s.status"><td>{{ s.label }}</td><td>{{ s.c }}</td></tr></tbody></table>
      <h2 style="margin-top:1rem">覆盖优先序</h2>
      <table>
        <thead><tr><th>开关</th><th>主体</th><th>到期</th><th>状态</th></tr></thead>
        <tbody>
          <tr v-for="(p,i) in priority" :key="i">
            <td>{{ p.flag_id }}/{{ p.env_id }}</td><td>{{ p.subject_key }}</td>
            <td>{{ p.expires_at ? fmt(p.expires_at) : '—' }}</td>
            <td><span class="pill" :class="{danger: p.state!=='effective'}">{{ stateLabel(p.state) }}</span></td>
          </tr>
          <tr v-if="!priority.length"><td colspan="4" class="muted">暂无覆盖</td></tr>
        </tbody>
      </table>
    </div>
    <div class="panel span-6" v-if="data">
      <h2>最近变更</h2>
      <table><thead><tr><th>动作</th><th>详情</th><th>操作者</th></tr></thead>
      <tbody><tr v-for="h in data.recent" :key="h.id"><td>{{ h.action }}</td><td>{{ h.detail }}</td><td>{{ h.actor }}</td></tr></tbody></table>
      <h2 style="margin-top:1rem">覆盖争用（共 {{ data.contention }} 条）</h2>
      <table>
        <thead><tr><th>主体锁</th><th>败方</th><th>胜方</th></th></tr></thead>
        <tbody>
          <tr v-for="c in contention" :key="c.id"><td><code>{{ c.lock_key }}</code></td><td>{{ c.loser }}</td><td>{{ c.winner }}</td></tr>
          <tr v-if="!contention.length"><td colspan="3" class="muted">暂无争用</td></tr>
        </tbody>
      </table>
      <button class="btn secondary" style="margin-top:0.7rem" @click="reload">刷新</button>
    </div>
  </div>`
};
