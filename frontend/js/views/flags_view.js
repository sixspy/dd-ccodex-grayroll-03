import { api } from "../api.js";
const { ref, onMounted } = Vue;

export const FlagsView = {
  setup() {
    const items = ref([]);
    const form = ref({ key: "promo.banner_v3", title: "活动横幅 v3", description: "首页横幅实验", owner: "writer" });
    const err = ref(""); const msg = ref("");
    async function reload() {
      err.value = "";
      try { items.value = (await api("/api/flags")).items || []; }
      catch (e) { err.value = e.message || String(e); }
    }
    async function create() {
      err.value = ""; msg.value = "";
      try {
        const res = await api("/api/flags", { method: "POST", body: JSON.stringify(form.value) });
        msg.value = `已登记 ${res.key}`;
        await reload();
      } catch (e) { err.value = e.message || String(e); }
    }
    function hasBadOverride(f) {
      return (f.override_no_expiry || 0) + (f.override_expired || 0) > 0;
    }
    onMounted(reload);
    return { items, form, err, msg, create, reload, hasBadOverride };
  },
  template: `
  <div class="grid">
    <div class="panel span-5">
      <h2>登记开关</h2>
      <div class="field"><label>开关键</label><input v-model="form.key" /></div>
      <div class="field"><label>标题</label><input v-model="form.title" /></div>
      <div class="field"><label>说明</label><textarea v-model="form.description" rows="2"></textarea></div>
      <button class="btn" @click="create">创建</button>
      <p class="muted" v-if="msg">{{ msg }}</p>
      <div class="err" v-if="err">{{ err }}</div>
    </div>
    <div class="panel span-7">
      <h2>开关列表</h2>
      <p class="hint">开关页联动覆盖正式册：覆盖必须带失效时刻；缺时刻或已过期的覆盖会被求值忽略，不计入强制开。</p>
      <table>
        <thead><tr><th>键</th><th>标题</th><th>状态</th><th>负责人</th><th>生效/缺时刻/过期 覆盖</th></tr></thead>
        <tbody>
          <tr v-for="it in items" :key="it.id">
            <td><code>{{ it.key }}</code></td><td>{{ it.title }}</td>
            <td><span class="pill" :class="{'danger': it.status==='killed'}">{{ it.status_label || it.status }}</span></td>
            <td>{{ it.owner }}</td>
            <td>
              <span v-if="!it.override_active" class="muted">无覆盖</span>
              <span v-else class="pill" :class="{danger: hasBadOverride(it)}">
                {{ it.override_effective }} / {{ it.override_no_expiry }} / {{ it.override_expired }}
              </span>
            </td>
          </tr>
        </tbody>
      </table>
      <button class="btn secondary" style="margin-top:0.7rem" @click="reload">刷新</button>
    </div>
  </div>`
};
