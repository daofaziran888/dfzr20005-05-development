<template>
  <section class="page" data-module="migration">
    <header class="page-head">
      <div>
        <h2>转场调度</h2>
        <p class="page-desc">
          采蜜队长按车辆和同一目的蜂场批量排车，装载清单只收出发蜂场管辖且已确认的蜂群，
          装成后据此排定转场并办理发车。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记转场计划
        </button>
        <button class="btn" data-testid="open-batch" type="button" @click="openBatch">
          从待转蜂群批量排车
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">转场计划总数</span>
        <strong class="stat-value">{{ total }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待确认转场</span>
        <strong class="stat-value">{{ pendingCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已确认转场</span>
        <strong class="stat-value">{{ confirmedCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待发车装载清单</span>
        <strong class="stat-value">{{ pendingManifests }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              v-if="row['关联装载清单']"
              class="link"
              type="button"
              :data-testid="`manifest-${row.id}`"
              @click="inspectManifest(Number(row['关联装载清单']))"
            >
              回查装载清单
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无转场调度数据，可先登记转场计划或从待转蜂群批量排车
          </td>
        </tr>
      </tbody>
    </table>

    <!-- 批量排车抽屉 -->
    <div v-if="showBatch" class="modal-backdrop" data-testid="batch-modal">
      <div class="modal wide">
        <header class="modal-head">
          <h3>从待转蜂群批量排车</h3>
          <button class="btn ghost" type="button" data-testid="close-batch" @click="showBatch = false">关闭</button>
        </header>

        <form class="batch-form" @submit.prevent="loadCandidates">
          <label>
            <span>出发蜂场 ID</span>
            <input v-model="form.出发蜂场" data-testid="batch-departure" required />
          </label>
          <label>
            <span>目的蜂场 ID</span>
            <input v-model="form.目的蜂场" data-testid="batch-destination" required />
          </label>
          <label>
            <span>车辆</span>
            <select v-model="form.车辆ID" data-testid="batch-vehicle">
              <option value="">请选择车辆</option>
              <option v-for="vehicle in vehicles" :key="vehicle.id" :value="String(vehicle.id)">
                {{ vehicle.车牌号 }} {{ vehicle.车辆名称 }}（核定 {{ vehicle.核定载箱数 }} 箱）
              </option>
            </select>
          </label>
          <label>
            <span>班次</span>
            <input v-model="form.班次" data-testid="batch-shift" placeholder="早班" />
          </label>
          <label>
            <span>时段开始</span>
            <input v-model="form.时段开始" data-testid="batch-start" placeholder="2026-12-01" required />
          </label>
          <label>
            <span>时段结束</span>
            <input v-model="form.时段结束" data-testid="batch-end" placeholder="2026-12-01" required />
          </label>
          <label>
            <span>请求编号（重提补排用）</span>
            <input v-model="form.请求编号" data-testid="batch-request-no" placeholder="留空自动生成" />
          </label>
          <button class="btn" type="submit" data-testid="batch-load-candidates">刷新待转蜂群</button>
        </form>

        <p class="hint">
          车辆本时段剩余箱位：<strong data-testid="remaining-capacity">{{ candidates?.剩余容量 ?? '—' }}</strong>
          。只列出出发蜂场管辖的蜂群，未确认或已被别的清单在重叠时段装走的会标注原因。
        </p>

        <table class="data-table">
          <thead>
            <tr>
              <th>选择</th>
              <th>蜂群 ID</th>
              <th>登记编号</th>
              <th>蜂种品系</th>
              <th>群势框数</th>
              <th>状态</th>
              <th>排车说明</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="colony in candidateRows"
              :key="colony.id"
              :data-testid="`candidate-${colony.id}`"
              :data-loadable="colony.可排车 ? 'yes' : 'no'"
            >
              <td>
                <input
                  v-model="selectedColonies"
                  type="checkbox"
                  :value="colony.id"
                  :disabled="!colony.可排车"
                  :data-testid="`select-colony-${colony.id}`"
                />
              </td>
              <td>{{ colony.id }}</td>
              <td>{{ colony.登记编号 }}</td>
              <td>{{ colony.蜂种品系 }}</td>
              <td>{{ colony.群势框数 }}</td>
              <td>{{ colony.status }}</td>
              <td :class="colony.可排车 ? '' : 'warn-text'">{{ colony.状态说明 }}</td>
            </tr>
            <tr v-if="!candidateRows.length">
              <td colspan="7" class="empty-state">该出发蜂场暂无可排车蜂群</td>
            </tr>
          </tbody>
        </table>

        <div class="modal-actions">
          <button class="btn primary" type="button" data-testid="submit-manifest" :disabled="submitting" @click="submitBatch">
            {{ submitting ? '提交中…' : '提交装载清单' }}
          </button>
        </div>

        <section v-if="submitResult" class="manifest-result" data-testid="manifest-result">
          <h4>{{ submitResult.manifest?.登记编号 }} · {{ submitResult.manifest?.状态 }}</h4>
          <p>{{ submitResult.message }}</p>
          <div class="manifest-grid">
            <div>
              <span class="stat-label">已装车</span>
              <p data-testid="accepted-ids">{{ (submitResult.accepted_colony_ids || []).join('、') || '—' }}</p>
            </div>
            <div>
              <span class="stat-label">未装成（可补排）</span>
              <p data-testid="remaining-ids">{{ (submitResult.remaining_colony_ids || []).join('、') || '—' }}</p>
            </div>
            <div>
              <span class="stat-label">剩余箱位</span>
              <p data-testid="result-capacity">{{ submitResult.remaining_capacity ?? '—' }}</p>
            </div>
          </div>
          <table class="data-table">
            <thead>
              <tr><th>蜂群</th><th>登记编号</th><th>结果</th><th>原因</th></tr>
            </thead>
            <tbody>
              <tr v-for="line in submitResult.manifest?.装载行 || []" :key="line.id">
                <td>{{ line.蜂群ID }}</td>
                <td>{{ line.登记编号 }}</td>
                <td>{{ line.结果 }}</td>
                <td>{{ line.原因 || '—' }}</td>
              </tr>
            </tbody>
          </table>
          <div class="modal-actions">
            <button
              class="btn primary"
              type="button"
              data-testid="dispatch-manifest"
              :disabled="dispatching || !(submitResult.accepted_colony_ids || []).length"
              @click="dispatchCurrent"
            >
              {{ dispatching ? '办理中…' : '按名单排定转场并发车' }}
            </button>
          </div>
        </section>
      </div>
    </div>

    <!-- 装载清单回查 -->
    <div v-if="inspect" class="modal-backdrop" data-testid="manifest-modal">
      <div class="modal wide">
        <header class="modal-head">
          <h3>装载清单 {{ inspect.登记编号 }} · {{ inspect.状态 }}</h3>
          <button class="btn ghost" type="button" @click="inspect = null">关闭</button>
        </header>
        <div class="manifest-grid">
          <div><span class="stat-label">车辆</span><p>{{ inspect.车牌号 }} {{ inspect.车辆名称 }}</p></div>
          <div><span class="stat-label">班次</span><p>{{ inspect.班次 }}</p></div>
          <div><span class="stat-label">时段</span><p>{{ inspect.时段开始 }} ~ {{ inspect.时段结束 }}</p></div>
          <div><span class="stat-label">箱数 / 剩余</span><p>{{ inspect.箱数 }} / {{ inspect.剩余容量 }}</p></div>
          <div><span class="stat-label">已装车蜂群</span><p data-testid="inspect-accepted">{{ inspect.已装车蜂群.join('、') || '—' }}</p></div>
          <div><span class="stat-label">还要调度</span><p data-testid="inspect-remaining">{{ inspect.剩余待排蜂群.join('、') || '—' }}</p></div>
        </div>
        <p v-if="inspect.关联转场计划" class="hint">已关联转场计划 #{{ inspect.关联转场计划 }}</p>
        <table class="data-table">
          <thead><tr><th>蜂群</th><th>登记编号</th><th>结果</th><th>原因</th></tr></thead>
          <tbody>
            <tr v-for="line in inspect.装载行" :key="line.id">
              <td>{{ line.蜂群ID }}</td>
              <td>{{ line.登记编号 }}</td>
              <td>{{ line.结果 }}</td>
              <td>{{ line.原因 || '—' }}</td>
            </tr>
          </tbody>
        </table>
        <div class="modal-actions">
          <button
            v-if="inspect.状态 !== '已发车' && inspect.状态 !== '已取消'"
            class="btn primary"
            type="button"
            @click="dispatchManifestById(inspect.id)"
          >
            按此清单发车
          </button>
          <button
            v-if="inspect.状态 === '待装车'"
            class="btn"
            type="button"
            @click="cancelManifestById(inspect.id)"
          >
            取消清单并释放箱位
          </button>
          <button
            v-if="inspect.剩余待排蜂群.length"
            class="btn"
            type="button"
            data-testid="backfill-remaining"
            @click="backfillRemaining(inspect)"
          >
            对剩余 {{ inspect.剩余待排蜂群.length }} 群补排
          </button>
        </div>
      </div>
    </div>

    <!-- 通用登记弹窗，保持和其他模块一致 -->
    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记转场计划</h3>
        <label v-for="field in createFields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input
            v-model="createValues[field]"
            :data-testid="`create-${field}`"
            :required="requiredFields.includes(field)"
          />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条转场计划记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  cancelManifest,
  createEntry,
  dispatchManifest,
  getManifest,
  listCandidates,
  listEntries,
  listManifests,
  listVehicles,
  moduleMeta,
  runAction as applyAction,
  submitManifest,
} from '@/api/backend-service'
import type {
  CandidateResult,
  EntryRow,
  LoadingManifest,
  ManifestSubmitResult,
  PendingColony,
  TransportVehicle,
} from '@/data/types'

defineProps<{ moduleKey?: string }>()
const meta = moduleMeta('migration')
const createFields = [
  '出发蜂场', '目标蜜源', '转运日期', '运输车辆', '关联蜂场', '关联蜂群',
  '登记编号', '负责人', '生效版本', '备注说明',
]
const requiredFields = ['出发蜂场', '目标蜜源', '转运日期', '关联蜂场', '关联蜂群']

const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})

const pendingCount = computed(() => rows.value.filter((row) => row.status === meta.statuses[1]).length)
const confirmedCount = computed(() => rows.value.filter((row) => row.status === meta.statuses[2]).length)
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

// 批量排车
const showBatch = ref(false)
const vehicles = ref<TransportVehicle[]>([])
const candidates = ref<CandidateResult | null>(null)
const selectedColonies = ref<number[]>([])
const submitting = ref(false)
const dispatching = ref(false)
const submitResult = ref<ManifestSubmitResult | null>(null)
const plans = ref<LoadingManifest[]>([])
const inspect = ref<LoadingManifest | null>(null)
const form = ref({
  出发蜂场: '1',
  目的蜂场: '2',
  车辆ID: '1',
  班次: '早班',
  时段开始: '',
  时段结束: '',
  请求编号: '',
})

const pendingManifests = computed(
  () => plans.value.filter((item) => item.状态 !== '已发车' && item.状态 !== '已取消').length,
)
const candidateRows = computed<PendingColony[]>(() => candidates.value?.items ?? [])

function defaultWindow() {
  const today = new Date()
  const next = new Date(today.getTime() + 24 * 3600 * 1000)
  return {
    start: today.toISOString().slice(0, 10),
    end: next.toISOString().slice(0, 10),
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
    plans.value = (await listManifests()).items
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

function resetFilters() {
  filters.value = {}
  void reload()
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function openBatch() {
  const window = defaultWindow()
  showBatch.value = true
  submitResult.value = null
  selectedColonies.value = []
  errorMessage.value = ''
  if (!form.value.时段开始) form.value.时段开始 = window.start
  if (!form.value.时段结束) form.value.时段结束 = window.end
  try {
    if (!vehicles.value.length) vehicles.value = await listVehicles()
    await loadCandidates()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '装载清单读取失败'
  }
}

async function loadCandidates() {
  errorMessage.value = ''
  try {
    candidates.value = await listCandidates({
      出发蜂场: form.value.出发蜂场,
      目的蜂场: form.value.目的蜂场,
      时段开始: form.value.时段开始,
      时段结束: form.value.时段结束,
      车辆ID: form.value.车辆ID,
    })
    const loadable = new Set(
      candidates.value.items.filter((item) => item.可排车).map((item) => item.id),
    )
    selectedColonies.value = selectedColonies.value.filter((id) => loadable.has(id))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '待转蜂群读取失败'
  }
}

async function submitBatch() {
  submitting.value = true
  errorMessage.value = ''
  try {
    const result = await submitManifest({
      车辆ID: form.value.车辆ID,
      出发蜂场: form.value.出发蜂场,
      目的蜂场: form.value.目的蜂场,
      蜂群: selectedColonies.value,
      时段开始: form.value.时段开始,
      时段结束: form.value.时段结束,
      班次: form.value.班次,
      请求编号: form.value.请求编号,
    })
    submitResult.value = result
    if (!result.ok && !result.manifest) throw new Error(result.message)
    await loadCandidates()
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '装载清单提交失败'
  } finally {
    submitting.value = false
  }
}

async function dispatchCurrent() {
  const manifestId = submitResult.value?.manifest?.id
  if (!manifestId) return
  await dispatchManifestById(manifestId)
}

async function dispatchManifestById(id: number) {
  dispatching.value = true
  errorMessage.value = ''
  try {
    const result = await dispatchManifest(id)
    if (!result.ok) throw new Error(result.message)
    const refreshed = await getManifest(id)
    if (submitResult.value && submitResult.value.manifest?.id === id) {
      submitResult.value = {
        ...submitResult.value,
        ok: refreshed.状态 === '已发车',
        message: result.message,
        manifest: refreshed,
        accepted_colony_ids: refreshed.已装车蜂群,
        remaining_colony_ids: refreshed.剩余待排蜂群,
        remaining_capacity: refreshed.剩余容量,
      }
    }
    inspect.value = refreshed
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '发车失败'
  } finally {
    dispatching.value = false
  }
}

async function cancelManifestById(id: number) {
  errorMessage.value = ''
  try {
    const result = await cancelManifest(id)
    if (!result.ok) throw new Error(result.message)
    inspect.value = result.manifest ?? null
    await loadCandidates()
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '取消失败'
  }
}

async function inspectManifest(id: number) {
  errorMessage.value = ''
  try {
    inspect.value = await getManifest(id)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '装载清单读取失败'
  }
}

async function backfillRemaining(manifest: LoadingManifest) {
  inspect.value = null
  showBatch.value = true
  submitResult.value = null
  errorMessage.value = ''
  form.value.出发蜂场 = String(manifest.出发蜂场)
  form.value.目的蜂场 = String(manifest.目的蜂场)
  form.value.时段开始 = manifest.时段开始
  form.value.时段结束 = manifest.时段结束
  form.value.班次 = `${manifest.班次}-补排`
  form.value.请求编号 = ''
  selectedColonies.value = []
  try {
    if (!vehicles.value.length) vehicles.value = await listVehicles()
    await loadCandidates()
    const remaining = new Set(manifest.剩余待排蜂群)
    selectedColonies.value = candidateRows.value
      .filter((item) => item.可排车 && remaining.has(item.id))
      .map((item) => item.id)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '补排数据读取失败'
  }
}

onMounted(reload)
</script>

<style scoped>
.modal.wide { width: min(980px, 100%); }
.modal-head { display: flex; justify-content: space-between; align-items: center; }
.batch-form { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin: 12px 0; }
.batch-form label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.batch-form input, .batch-form select { padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; font-size: 13px; }
.hint { font-size: 13px; color: var(--muted); }
.warn-text { color: #b42318; }
.modal-actions { display: flex; gap: 8px; justify-content: flex-end; margin: 12px 0; }
.manifest-result { border-top: 1px solid var(--border); margin-top: 12px; padding-top: 12px; }
.manifest-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 10px; margin: 10px 0; }
.manifest-grid p { margin: 2px 0 0; font-size: 13px; }
</style>
