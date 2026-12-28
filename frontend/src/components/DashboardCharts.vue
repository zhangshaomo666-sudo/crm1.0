<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts/core'
import { BarChart, LineChart } from 'echarts/charts'
import { AriaComponent, GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { displayName } from '../lib/format'

echarts.use([BarChart, LineChart, AriaComponent, GridComponent, LegendComponent, TooltipComponent, CanvasRenderer])
const props = defineProps({ role: String, summary: Object, trend: Object, loading: Boolean, trendError: String })
const selection = defineModel('selection', { type: Object, required: true })
const stageElement = ref(null)
const growthElement = ref(null)
const scroller = ref(null)
const metric = ref('signed_count')
const metrics = { signed_count: '签约单数', signed_amount: '签约金额', received_amount: '已回款金额' }
const scopes = {
  company_leader: {
    stage: '当前可见：总负责人｜统计范围：全公司全部客户（含商机推进中、FDE交付、搁置全部 7 个阶段）',
    growth: '统计范围：全公司人员签约与回款趋势',
  },
  ai_expert: {
    stage: '当前可见：AI专家｜统计范围：全公司三板块共享名录阶段分布（注：顶部金额指标与下方成长趋势仅统计本人负责客户）',
    growth: '统计范围：本人负责客户签约与回款趋势',
  },
  ai_generalist: {
    stage: '当前可见：AI综合专家｜统计范围：全公司已签约、FDE交付（正在交付/交付完成）及已签转搁置客户（不含未签约商机）',
    growth: '统计范围：全公司已签约、FDE交付及已签转搁置客户的签约与回款趋势',
  },
}
const scope = computed(() => scopes[props.role])
let stageChart, growthChart, observer
const weekdays = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
const DAY_MS = 86400000
const countFormatter = new Intl.NumberFormat('zh-CN')
const axisFormatter = new Intl.NumberFormat('zh-CN', { notation: 'compact', maximumFractionDigits: 2 })

function isoWeek(date) {
  const thursday = new Date(date.toISOString().slice(0, 10) + 'T00:00:00Z')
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
  const now = new Date()
  return granularity.value === 'week' ? isoWeek(now) : now.toISOString().slice(0, granularity.value === 'year' ? 4 : 7)
})

function choosePeriod(event) {
  const value = event.target.value
  if (event.target.validity.valid && value) {
    selection.value = { granularity: granularity.value, period: value.padStart(granularity.value === 'year' ? 4 : 0, '0') }
  } else event.target.value = period.value
}

function stepWeek(direction) {
  const [year, week] = period.value.split('-W')
  const anchor = new Date(year + '-01-04T00:00:00Z')
  anchor.setUTCDate(anchor.getUTCDate() - (anchor.getUTCDay() + 6) % 7 + (Number(week) - 1 + direction) * 7)
  if (anchor.getUTCFullYear() < 1 || anchor.getUTCFullYear() > 9999) return
  selection.value = { granularity: 'week', period: isoWeek(anchor) }
}

const labels = computed(() => (props.trend?.periods || []).map((date, index) => {
  const month = Number(date.slice(5, 7))
  const day = Number(date.slice(8, 10))
  if (granularity.value === 'year') return `${month}月`
  if (granularity.value === 'month') return `${day}日`
  return `${weekdays[index]}\n${month}/${day}`
}))
const chartWidth = computed(() => 104 + labels.value.length * { week: 64, month: 46, year: 54 }[granularity.value])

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
    series: [{ type: 'bar', data: counts, name: '客户数', barMaxWidth: 22,
      label: { show: true, position: 'right', distance: 6, fontSize, formatter: ({ value }) => countFormatter.format(value) } }],
  }, true)
}

function renderTrend() {
  if (!growthChart) return
  const rows = props.trend?.items || []
  growthChart.setOption({
    useUTC: true,
    color: ['#6A1B9A', '#387976', '#A26A29', '#42698C', '#974373', '#66559A'],
    aria: { enabled: true },
    grid: { left: 78, right: 26, top: 36, bottom: 82, outerBounds: { left: 12, right: 12, top: 8, bottom: 44 } },
    tooltip: { trigger: 'axis', renderMode: 'richText', confine: true },
    legend: { type: 'scroll', left: 14, right: 14, bottom: 8 },
    xAxis: { type: 'category', data: labels.value, axisLabel: { interval: 0, lineHeight: 16 } },
    yAxis: { type: 'value', name: metric.value === 'signed_count' ? '单' : '万元',
      minInterval: metric.value === 'signed_count' ? 1 : 0,
      axisLabel: { formatter: value => axisFormatter.format(value), hideOverlap: true },
      splitLine: { lineStyle: { color: '#EAE6F2' } } },
    series: rows.map(row => ({ name: displayName(row.owner_name), type: 'line', symbolSize: 6,
      data: row.points.map(point => Number(point[metric.value])) })),
  }, true)
}

watch(() => props.summary, renderStages)
watch([() => props.trend, metric], renderTrend, { flush: 'post' })
watch(selection, () => { if (scroller.value) scroller.value.scrollLeft = 0 })
onMounted(() => {
  stageChart = echarts.init(stageElement.value)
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
        <div class="chart-heading"><h2>销售阶段分布</h2><span>客户数 · 位</span></div>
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
            <select v-model="granularity" aria-label="趋势粒度"><option value="week">周</option><option value="month">月</option><option value="year">年</option></select>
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
          <input v-else class="year-picker" type="number" aria-label="选择年份" :value="period" min="1" max="9999" step="1" @change="choosePeriod"/>
          <span class="chart-caption">UTC</span>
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
