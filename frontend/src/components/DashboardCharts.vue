<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts/core'
import { BarChart, LineChart } from 'echarts/charts'
import { AriaComponent, GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { displayName } from '../lib/format'
import { scaleDecimal, useProduct } from '../lib/product'

echarts.use([BarChart, LineChart, AriaComponent, GridComponent, LegendComponent, TooltipComponent, CanvasRenderer])
const props = defineProps({ summary: Object, trend: Object, loading: Boolean, trendError: String })
const emit = defineEmits(['navigate-stage'])
const product = useProduct()
const selection = defineModel('selection', { type: Object, required: true })
const stageElement = ref(null)
const growthElement = ref(null)
const scroller = ref(null)
const metric = ref('signed_count')
const metrics = computed(() => ({
  signed_count: '签约单数', signed_amount: '签约金额',
  ...(product.value?.features.enable_payment_tracking ? { received_amount: '已回款金额' } : {}),
}))
const grainLabels = { week: '周', month: '月', quarter: '季', year: '年' }
const scope = computed(() => {
  const config = product.value
  const role = config?.role
  if (!role) return null
  const entity = config.branding.entity_label
  const ownMoney = role.other_field_policy.finance !== 'plain' && role.own_field_policy.finance === 'plain'
  const restrictedDepartment = role.row_scope === 'department' || (config.features.enable_department_isolation && !role.company_wide)
  let visible = restrictedDepartment ? `本部门及下级部门${entity}` : `全公司${entity}`
  if (role.row_scope === 'stage_gated') {
    const names = config.stages.filter(stage => role.visible_from_stages.includes(stage.code)).map(stage => stage.name)
    if (role.include_paused_if_won) names.push('签约后转入' + config.stages.filter(stage => stage.is_paused).map(stage => stage.name).join('、'))
    visible += ` · ${names.join('、')}`
  } else if (role.row_scope === 'owner_or_collab') {
    visible += config.features.enable_collaborators ? '中的本人负责或协作记录' : '中的本人负责记录'
  }
  const trendMetrics = config.features.enable_payment_tracking ? '签约与回款' : '签约'
  const growth = ownMoney ? `本人负责${entity}` : visible
  return {
    stage: `当前可见：${role.name}｜统计范围：${visible}${ownMoney ? '（金额仅统计本人负责记录）' : ''}`,
    growth: `统计范围：${growth}的${trendMetrics}趋势`,
  }
})
let stageChart, growthChart, observer
const weekdays = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
const DAY_MS = 86400000
const countFormatter = new Intl.NumberFormat('zh-CN')
const axisFormatter = new Intl.NumberFormat('zh-CN', { notation: 'compact', maximumFractionDigits: 2 })

function shanghaiDateParts(date = new Date()) {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts(date).map(({ type, value }) => [type, value]))
  return { year: Number(parts.year), month: Number(parts.month), day: Number(parts.day), iso: `${parts.year}-${parts.month}-${parts.day}` }
}

function isoWeek(isoDate) {
  const thursday = new Date(isoDate + 'T00:00:00Z')
  thursday.setUTCDate(thursday.getUTCDate() + 3 - (thursday.getUTCDay() + 6) % 7)
  const year = thursday.toISOString().slice(0, 4)
  const week = Math.ceil(((thursday - new Date(year + '-01-01T00:00:00Z')) / DAY_MS + 1) / 7)
  return `${year}-W${String(week).padStart(2, '0')}`
}

const granularity = computed({
  get: () => selection.value.granularity,
  set: value => { selection.value = { granularity: value, period: '' } },
})
const period = computed(() => {
  if (selection.value.period) return selection.value.period
  if (props.trend?.granularity === granularity.value && props.trend.period) return props.trend.period
  const today = shanghaiDateParts()
  if (granularity.value === 'quarter') return `${String(today.year).padStart(4, '0')}-Q${Math.floor((today.month - 1) / 3) + 1}`
  if (granularity.value === 'week') return isoWeek(today.iso)
  return granularity.value === 'year' ? String(today.year).padStart(4, '0') : today.iso.slice(0, 7)
})
const quarterYear = computed(() => {
  const match = /^(\d{4})-Q([1-4])$/.exec(period.value)
  return match ? Number(match[1]) : shanghaiDateParts().year
})
const quarterNum = computed(() => {
  const match = /^(\d{4})-Q([1-4])$/.exec(period.value)
  return match ? Number(match[2]) : Math.floor((shanghaiDateParts().month - 1) / 3) + 1
})

function choosePeriod(event) {
  const value = event.target.value
  if (event.target.validity.valid && value) {
    selection.value = { granularity: granularity.value, period: value.padStart(granularity.value === 'year' ? 4 : 0, '0') }
  } else event.target.value = period.value
}

function setQuarter(year, quarter) {
  const clampedYear = Math.max(1, Math.min(9999, Number(year)))
  const clampedQuarter = Math.max(1, Math.min(4, Number(quarter)))
  selection.value = { granularity: 'quarter', period: `${String(clampedYear).padStart(4, '0')}-Q${clampedQuarter}` }
}

function stepQuarter(direction) {
  const totalQuarters = (quarterYear.value - 1) * 4 + (quarterNum.value - 1) + direction
  const nextYear = Math.floor(totalQuarters / 4) + 1
  if (nextYear < 1 || nextYear > 9999) return
  setQuarter(nextYear, (totalQuarters % 4 + 4) % 4 + 1)
}

function chooseQuarterYear(event) {
  const value = Number(event.target.value)
  if (event.target.validity.valid && Number.isInteger(value) && value >= 1 && value <= 9999) {
    setQuarter(value, quarterNum.value)
  } else event.target.value = String(quarterYear.value)
}

function chooseQuarterNum(event) {
  setQuarter(quarterYear.value, Number(event.target.value))
}

function stepWeek(direction) {
  const [year, week] = period.value.split('-W')
  const anchor = new Date(year + '-01-04T00:00:00Z')
  anchor.setUTCDate(anchor.getUTCDate() - (anchor.getUTCDay() + 6) % 7 + (Number(week) - 1 + direction) * 7)
  if (anchor.getUTCFullYear() < 1 || anchor.getUTCFullYear() > 9999) return
  selection.value = { granularity: 'week', period: isoWeek(anchor.toISOString().slice(0, 10)) }
}

const labels = computed(() => (props.trend?.periods || []).map((date, index) => {
  const month = Number(date.slice(5, 7))
  const day = Number(date.slice(8, 10))
  if (granularity.value === 'year' || granularity.value === 'quarter') return `${month}月`
  if (granularity.value === 'month') return `${day}日`
  return `${weekdays[index]}\n${month}/${day}`
}))
const chartWidth = computed(() => 104 + labels.value.length * { week: 64, month: 46, quarter: 54, year: 54 }[granularity.value])

function renderStages() {
  if (!stageChart) return
  const rows = props.summary?.by_stage || []
  const fontSize = 12
  const counts = rows.map(row => row.customer_count)
  const longestCount = countFormatter.format(Math.max(0, ...counts))
  const labelSpace = Math.ceil(echarts.format.getTextRect(longestCount, `${fontSize}px sans-serif`).width) + 20
  stageChart.setOption({
    color: ['#6A1B9A'], aria: { enabled: true },
    grid: { left: 88, right: labelSpace, top: 16, bottom: 42, outerBoundsMode: 'none' },
    tooltip: { trigger: 'axis', renderMode: 'richText', confine: true },
    xAxis: { type: 'value', minInterval: 1, axisLabel: { formatter: value => axisFormatter.format(value), hideOverlap: true },
      splitLine: { lineStyle: { color: '#EAE6F2' } } },
    yAxis: { type: 'category', inverse: true, data: rows.map(row => row.stage),
      axisLabel: { align: 'left', margin: 74, fontSize: 13, interval: 0 }, axisTick: { show: false }, axisLine: { show: false } },
    series: [{ type: 'bar', data: counts, name: '客户数', barMaxWidth: 22, cursor: 'pointer',
      emphasis: { itemStyle: { color: '#581380' } },
      label: { show: true, position: 'right', distance: 6, fontSize, formatter: ({ value }) => countFormatter.format(value) } }],
  }, true)
}

function renderTrend() {
  if (!growthChart) return
  const rows = props.trend?.items || []
  const multiplier = metric.value === 'signed_count' ? 1 : product.value?.branding.display_amount_multiplier ?? 1
  growthChart.setOption({
    color: ['#6A1B9A', '#387976', '#A26A29', '#42698C', '#974373', '#66559A'],
    aria: { enabled: true },
    grid: { left: 78, right: 26, top: 36, bottom: 82, outerBounds: { left: 12, right: 12, top: 8, bottom: 44 } },
    tooltip: { trigger: 'axis', renderMode: 'richText', confine: true },
    legend: { type: 'scroll', left: 14, right: 14, bottom: 8 },
    xAxis: { type: 'category', data: labels.value, axisLabel: { interval: 0, lineHeight: 16 } },
    yAxis: { type: 'value', name: metric.value === 'signed_count' ? '单' : product.value?.branding.amount_unit,
      minInterval: metric.value === 'signed_count' ? 1 : 0,
      axisLabel: { formatter: value => axisFormatter.format(value), hideOverlap: true },
      splitLine: { lineStyle: { color: '#EAE6F2' } } },
    series: rows.map(row => ({ name: displayName(row.owner_name), type: 'line', symbolSize: 6,
      data: row.points.map(point => metric.value === 'signed_count'
        ? Number(point[metric.value])
        : Number(scaleDecimal(point[metric.value], multiplier, { decimals: 2 }) ?? 0)) })),
  }, true)
}

watch(() => props.summary, renderStages)
watch([() => props.trend, metric], renderTrend, { flush: 'post' })
watch(selection, () => { if (scroller.value) scroller.value.scrollLeft = 0 })
onMounted(() => {
  stageChart = echarts.init(stageElement.value)
  stageChart.on('click', params => {
    if (!props.loading && params?.name) emit('navigate-stage', params.name)
  })
  growthChart = echarts.init(growthElement.value)
  observer = new ResizeObserver(() => { stageChart.resize(); growthChart.resize() })
  observer.observe(stageElement.value)
  observer.observe(growthElement.value)
  renderStages(); renderTrend()
})
onBeforeUnmount(() => { observer?.disconnect(); stageChart?.dispose(); growthChart?.dispose() })
</script>

<template>
  <div class="dashboard-charts" :aria-busy="loading">
    <section class="chart-panel">
      <header>
        <div class="chart-heading"><h2>销售阶段分布</h2><span>客户数 · 位 · 点击柱条筛选</span></div>
        <p v-if="scope" class="chart-caption">{{ scope.stage }}</p>
      </header>
      <div ref="stageElement" class="chart-surface" data-testid="stage-distribution" role="img" aria-label="销售阶段横向柱状图"></div>
    </section>
    <section class="chart-panel">
      <header>
        <div class="chart-heading">
          <h2>员工成长趋势</h2>
          <div class="chart-controls">
            <select v-model="metric" aria-label="增长指标"><option v-for="(label, key) in metrics" :key="key" :value="key">{{ label }}</option></select>
            <select v-model="granularity" aria-label="趋势粒度"><option v-for="grain in product?.dashboard.trend_granularities" :key="grain" :value="grain">{{ grainLabels[grain] }}</option></select>
          </div>
        </div>
        <p v-if="scope" class="chart-caption">{{ scope.growth }}</p>
        <div class="chart-controls period-controls">
          <template v-if="granularity === 'week'">
            <button type="button" class="btn btn-secondary" @click="stepWeek(-1)">上一周</button>
            <input type="week" aria-label="选择周" :value="period" @change="choosePeriod"/>
            <button type="button" class="btn btn-secondary" @click="stepWeek(1)">下一周</button>
          </template>
          <input v-else-if="granularity === 'month'" type="month" aria-label="选择年月" :value="period" @change="choosePeriod"/>
          <template v-else-if="granularity === 'quarter'">
            <button type="button" class="btn btn-secondary" @click="stepQuarter(-1)">上一季</button>
            <input class="year-picker" type="number" aria-label="选择季度年份" :value="quarterYear" min="1" max="9999" step="1" @change="chooseQuarterYear"/>
            <select aria-label="选择季度" :value="quarterNum" @change="chooseQuarterNum">
              <option v-for="q in [1, 2, 3, 4]" :key="q" :value="q">Q{{ q }}</option>
            </select>
            <button type="button" class="btn btn-secondary" @click="stepQuarter(1)">下一季</button>
          </template>
          <input v-else class="year-picker" type="number" aria-label="选择年份" :value="period" min="1" max="9999" step="1" @change="choosePeriod"/>
          <span class="chart-caption">北京时间</span>
        </div>
      </header>
      <div ref="scroller" class="trend-scroll" tabindex="0" aria-label="员工成长趋势图，可横向滚动">
        <div ref="growthElement" class="chart-surface" :style="{ minWidth: chartWidth + 'px' }" data-testid="growth-trends" :data-periods="labels.length" role="img" :aria-label="`员工${metrics[metric]}趋势`"></div>
      </div>
      <p v-if="trendError || !trend || !trend.items.length" class="chart-status" role="status">{{ trendError || (trend ? '当前周期暂无员工数据' : '正在加载趋势…') }}</p>
    </section>
  </div>
</template>

<style scoped>
.dashboard-charts{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.35fr);gap:16px}
.chart-panel{position:relative;background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);min-width:0;overflow:hidden}
.chart-panel header{min-height:52px;display:grid;gap:6px;padding:10px 14px;border-bottom:1px solid var(--border)}
.chart-heading{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:6px 12px;min-width:0}
.chart-panel h2{font-size:14px;font-weight:600;margin:0}
.chart-heading>span,.chart-caption{font-size:12px;line-height:1.5;color:var(--text-muted);overflow-wrap:anywhere}
.chart-controls{display:flex;align-items:center;flex-wrap:wrap;gap:6px;min-width:0}
.chart-controls :is(select,input){font:inherit;color:var(--text);background:var(--surface);border:1px solid var(--border-strong);border-radius:var(--control-radius);height:34px;padding:4px;min-width:0}
.year-picker{width:104px}
.chart-surface{height:340px;width:100%}
.trend-scroll{overflow-x:auto;scroll-behavior:smooth;overscroll-behavior-x:contain;}
.chart-status{margin:0;padding:6px 14px;color:var(--text-muted);font-size:13px}
@media(max-width:1150px){.dashboard-charts{grid-template-columns:1fr}}
</style>
