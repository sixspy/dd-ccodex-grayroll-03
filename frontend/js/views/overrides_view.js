import { api } from "../api.js";
const { ref, onMounted, computed } = Vue;

function toIso(local) {
  if (!local) return "";
  const d = new Date(local);
  if (Number.isNaN(d.getTime())) return "";
  return d.toISOString();
}

function fmt(ts) {
  if (!ts) return "";
  const d = new Date(typeof ts === "number" ? ts * 1000 : String(ts));
  if (Number.isNaN(d.getTime())) return String(ts);
  return d.toLocaleString();
}

export const OverridesView = {
  setup() {
    const items = ref([]);
    const priority = ref([]);
    const form = ref({
      flag_id: 3, env_id: 3, subject_key: "u-ttl-1001", effect: "force_on",
      note: "客服个案", expires_at: "",
    });
    const err = ref(""); const msg = ref("");
    async function reload() {
      const [a, b] = await Promise.all([api("/api/overrides"), api("/api/evaluate/priority")]);
      items.value = a.items || [];
      priority.value = b.items || [];
    }
    const stateOf = computed(() => {
      const m = new Map();
      for (const p of priority.value) m.set(`${p.flag_id}:${p.env_id}:${p.subject_key}`, p.state);
      return m;
    });
    const STATE_LABEL = {
      effective: "生效中（求值优先命中）",
      expired: "已过期（求值不认）",
      draft_no_expiry: "缺失效时刻（正式覆盖已忽略）",
      ledger_missing: "账实不符：台账缺失",
      ledger_mismatch: "账实不符：到期不一致",
    };
    function stateLabel(it) {
      const s = stateOf.value.get(`${it.flag_id}:${it.env_id}:${it.subject_key}`);
      return STATE_LABEL[s] || (it.active ? "生效中" : "已停用");
    }
    function stateClass(it) {
      const s = stateOf.value.get(`${it.flag_id}:${it.env_id}:${it.subject_key}`);
      if (s === "effective") return "pill";
      if (s === "expired" || s === "draft_no_expiry") return "pill danger";
      return "pill warn";
    }
    async function submit() {
      err.value = ""; msg.value = "";
      if (!form.value.expires_at) {
        err.value = "强制开/关覆盖必须填写失效时刻（缺失效时刻整笔拒写）";
        return;
      }
      try {
        const body = { ...form.value, expires_at: toIso(form.value.expires_at) };
        const res = await api("/api/overrides", { method: "POST", body: JSON.stringify(body) });
        msg.value = `已写入覆盖 #${res.id}，到期 ${fmt(res.expires_at)}`;
        await reload();
      } catch (e) { err.value = e.message || String(e); }
    }
    async function disable(id) {
      err.value = ""; msg.value = "";
      try { await api(`/api/overrides/${id}/disable`, { method: "POST", body: "{}" }); await reload(); }
      catch (e) { err.value = e.message || String(e); }
    }
    onMounted(reload);
    return {
      items, form, err, msg, submit, disable, reload, stateLabel, stateClass, fmt,
    };
  },
  template: `
  <div class="grid">
    <div class="panel span-5">
      <h2>单点覆盖（甲口径）</h2>
      <p class="hint">强制开/关覆盖必须同时写入失效时刻；缺失效时刻整笔拒写，覆盖正式册零增。同一主体上的覆盖互斥，争用败方只留争用记录。</p>
      <div class="field"><label>开关ID</label><input type="number" v-model.number="form.flag_id" /></div>
      <div class="field"><label>环境ID</label><input type="number" v-model.number="form.env_id" /></div>
      <div class="field"><label>主体键</label><input v-model="form.subject_key" /></div>
      <div class="field"><label>效果</label>
        <select v-model="form.effect"><option value="force_on">强制开</option><option value="force_off">强制关</option></select>
      </div>
      <div class="field"><label>失效时刻（必填）</label><input type="datetime-local" v-model="form.expires_at" /></div>
      <button class="btn" @click="submit">保存覆盖</button>
      <p class="muted" v-if="msg">{{ msg }}</p>
      <div class="err" v-if="err">{{ err }}</div>
    </div>
    <div class="panel span-7">
      <h2>覆盖列表</h2>
      <table><thead><tr><th>开关</th><th>环境</th><th>主体</th><th>效果</th><th>到期</th><th>状态</th><th></th></tr></thead>
      <tbody>
        <tr v-for="it in items" :key="it.id">
          <td>{{ it.flag_key }}</td><td>{{ it.env_code }}</td><td>{{ it.subject_key }}</td>
          <td>{{ it.effect }}</td>
          <td>{{ it.expires_at ? fmt(it.expires_at) : '—（缺时刻）' }}</td>
          <td><span :class="stateClass(it)">{{ stateLabel(it) }}</span></td>
          <td><button class="btn secondary" v-if="it.active" @click="disable(it.id)">停用</button></td>
        </tr>
      </tbody></table>
      <button class="btn secondary" style="margin-top:0.7rem" @click="reload">刷新</button>
    </div>
  </div>`
};
