import { api } from "../api.js";
const { ref, onMounted } = Vue;

function fmt(ts) {
  if (!ts) return "";
  const d = new Date(typeof ts === "number" ? ts * 1000 : String(ts));
  if (Number.isNaN(d.getTime())) return String(ts);
  return d.toLocaleString();
}

const ACTION_LABEL = {
  override: "写入覆盖",
  override_off: "停用覆盖",
  publish: "发布",
  release_shadow: "影子发布",
  release_promote: "影子升正",
  kill: "熔断",
  kill_shadow: "影子熔断",
  kill_promote: "熔断升正",
  restore: "恢复",
};

export const HistoryView = {
  setup() {
    const items = ref([]); const err = ref("");
    const onlyOverride = ref(false);
    async function reload() {
      err.value = "";
      try {
        const q = onlyOverride.value ? "/api/history?limit=200" : "/api/history";
        const res = await api(q);
        const list = res.items || [];
        items.value = onlyOverride.value
          ? list.filter((x) => x.action.startsWith("override"))
          : list;
      } catch (e) { err.value = e.message || String(e); }
    }
    function actionLabel(a) { return ACTION_LABEL[a] || a; }
    onMounted(reload);
    return { items, err, reload, onlyOverride, actionLabel, fmt };
  },
  template: `
  <div class="panel">
    <h2>变更历史</h2>
    <p class="hint">覆盖类变更须带失效时刻：历史行「到期」列与覆盖边界同源，缺时刻即视为未生效。</p>
    <div class="field"><label><input type="checkbox" v-model="onlyOverride" @change="reload" /> 只看覆盖相关</label></div>
    <div class="err" v-if="err">{{ err }}</div>
    <table>
      <thead><tr><th>动作</th><th>开关</th><th>环境</th><th>详情</th><th>到期</th><th>操作者</th><th>时间</th></tr></thead>
      <tbody>
        <tr v-for="it in items" :key="it.id">
          <td>{{ actionLabel(it.action) }}</td><td>{{ it.flag_key || '-' }}</td><td>{{ it.env_code || '-' }}</td>
          <td>{{ it.detail }}</td>
          <td><span v-if="it.expires_at" class="pill">{{ fmt(it.expires_at) }}</span><span v-else class="muted">—</span></td>
          <td>{{ it.actor }}</td><td class="muted">{{ fmt(it.created_at) }}</td>
        </tr>
      </tbody>
    </table>
    <button class="btn secondary" style="margin-top:0.7rem" @click="reload">刷新</button>
  </div>`
};
