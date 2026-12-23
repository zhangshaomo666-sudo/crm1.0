<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts/core'
import { BarChart, FunnelChart } from 'echarts/charts'
import { AriaComponent, GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import Icon from './Icon.vue'
import { STAGES, displayName } from '../lib/format'

echarts.use([BarChart, FunnelChart, AriaComponent, GridComponent, LegendComponent, TooltipComponent, CanvasRenderer])

const props = defineProps({
  summary: { type: Object, default: null },
  loading: Boolean,
  identity: { type: String, required: true },
})
const funnelElement = ref(null)
const performanceElement = ref(null)
let funnelChart = null
let performanceChart = null
let resizeObserver = null
let mounted = false
let renderVersion = 0
const amountVisible = computed(() => Boolean(props.summary && Object.hasOwn(props.summary, 'estimated_amount_total')))
const seriesNames = computed(() => amountVisible.value ? ['跟进次数', '预计金额'] : ['跟进次数', '客户数'])
const hasData = computed(() => Number(props.summary?.total_customers) > 0)
const colors = ['#6b21a8', '#7e33b7', '#9654c7', '#ae76d4', '#c49ae0', '#d8bce9', '#e3d0ef', '#eee3f5']
const fontFamily = "'DM Sans', 'PingFang SC', 'Microsoft YaHei', sans-serif"

function disposeCharts() {
  funnelChart?.dispose()
  performanceChart?.dispose()
  funnelChart = null
  performanceChart = null
}

async function renderCharts() {
  const version = ++renderVersion
  disposeCharts()
  if (!mounted || props.loading || !hasData.value) return
  await nextTick()
  if (version !== renderVersion || !funnelElement.value || !performanceElement.value) return
  const stageCount = new Map((props.summary.by_stage || []).map(row => [row.stage, Number(row.customer_count) || 0]))
  const owners = props.summary.by_owner || []
  const names = owners.map(row => displayName(row.owner_name) || row.owner_id || '--')
  funnelChart = echarts.init(funnelElement.value, null, { renderer: 'canvas' })
  funnelChart.setOption({
    color: colors,
    textStyle: { fontFamily, fontSize: 14 },
    aria: { enabled: true, label: { description: '销售阶段客户数分布。' } },
    tooltip: { trigger: 'item', renderMode: 'richText', formatter: '{b}：{c} 位', textStyle: { fontSize: 14 } },
    series: [{
      name: '客户数', type: 'funnel', left: '12%', top: 12, bottom: 16, width: '68%',
      min: 0, max: Math.max(...stageCount.values(), 1), minSize: '18%', maxSize: '100%', sort: 'none', gap: 5,
      label: { position: 'inside', formatter: '{b}  {c}', color: '#fff', fontSize: 14, fontWeight: 500 },
      labelLine: { show: false }, itemStyle: { borderColor: '#fff', borderWidth: 1, borderRadius: 2 },
      emphasis: { label: { fontSize: 15 }, itemStyle: { shadowBlur: 10, shadowColor: '#6b21a822' } },
      data: STAGES.map((name, index) => ({
        name, value: stageCount.get(name) || 0,
        label: { color: index > 4 ? '#6e4c85' : '#fff' },
      })),
    }],
  }, true)
  const series = [{
    name: '跟进次数', type: 'bar', yAxisIndex: 0,
    barMaxWidth: 25, itemStyle: { color: '#7e22ce', borderRadius: [4, 4, 0, 0] },
    data: owners.map(row => Number(row.followup_count) || 0),
  }]
  // Never construct an amount series or amount tooltip data without the field.
  if (amountVisible.value) {
    series.push({
      name: '预计金额', type: 'bar', yAxisIndex: 1,
      barMaxWidth: 25, itemStyle: { color: '#cbb0e3', borderRadius: [4, 4, 0, 0] },
      data: owners.map(row => row.estimated_amount_total == null ? null : Number(row.estimated_amount_total)),
    })
  } else {
    series.push({
      name: '客户数', type: 'bar', yAxisIndex: 0,
      barMaxWidth: 25, itemStyle: { color: '#cbb0e3', borderRadius: [4, 4, 0, 0] },
      data: owners.map(row => Number(row.customer_count) || 0),
    })
  }
  performanceChart = echarts.init(performanceElement.value, null, { renderer: 'canvas' })
  performanceChart.setOption({
    textStyle: { fontFamily, fontSize: 14 },
    aria: { enabled: true, label: { description: `负责人${seriesNames.value.join('与')}统计。` } },
    tooltip: { trigger: 'axis', renderMode: 'richText', axisPointer: { type: 'shadow' }, textStyle: { fontSize: 14 } },
    legend: { data: seriesNames.value, bottom: 2, icon: 'roundRect', itemWidth: 11, itemHeight: 8, textStyle: { color: '#887394', fontSize: 12 } },
    grid: { left: 16, top: 38, right: amountVisible.value ? 22 : 16, bottom: 57, containLabel: true },
    xAxis: {
      type: 'category', data: names, axisTick: { show: false }, axisLine: { lineStyle: { color: '#ede5f3' } },
      axisLabel: { fontSize: 12, color: '#8e7a9b', interval: 0, rotate: names.length > 5 ? 25 : 0, width: 75, overflow: 'truncate' },
    },
    yAxis: [
      { type: 'value', name: amountVisible.value ? '跟进次数' : '数量', minInterval: 1, nameTextStyle: { fontSize: 12, color: '#9b87a8' }, axisLabel: { fontSize: 12, color: '#a28eae' }, splitLine: { lineStyle: { color: '#f0ebf5', type: 'dashed' } } },
      ...(amountVisible.value ? [{ type: 'value', name: '金额（万元）', nameTextStyle: { fontSize: 12, color: '#9b87a8' }, axisLabel: { fontSize: 12, color: '#a28eae' }, splitLine: { show: false } }] : []),
    ],
    series,
  }, true)
}

watch(() => [props.summary, props.loading, props.identity], renderCharts)
onMounted(() => {
  mounted = true
  resizeObserver = new ResizeObserver(() => { funnelChart?.resize(); performanceChart?.resize() })
  if (funnelElement.value) resizeObserver.observe(funnelElement.value)
  if (performanceElement.value) resizeObserver.observe(performanceElement.value)
  renderCharts()
})
onBeforeUnmount(() => { mounted = false; ++renderVersion; resizeObserver?.disconnect(); disposeCharts() })
</script>

<template>
  <div class="dashboard-charts" :aria-busy="loading">
    <section class="chart-panel">
      <header><div><span class="title-marker"></span><h2>销售阶段漏斗</h2></div><span class="chart-unit">客户数 · 位</span></header>
      <div ref="funnelElement" class="chart-surface" data-testid="stage-funnel" :data-identity="identity" role="img" aria-label="销售阶段客户数漏斗图"></div>
      <div v-if="loading || !hasData" class="chart-placeholder"><Icon :name="loading ? 'refresh' : 'chart'" :size="28"/><span>{{ loading ? '正在加载图表…' : '暂无符合条件的数据' }}</span></div>
    </section>
    <section class="chart-panel">
      <header><div><span class="title-marker"></span><h2>负责人业绩与跟进</h2></div><span class="chart-unit">{{ amountVisible ? '万元 / 次' : '客户数 / 次' }}</span></header>
      <div ref="performanceElement" class="chart-surface" data-testid="owner-performance" :data-identity="identity" :data-amount-visible="amountVisible" :data-series="seriesNames.join(',')" role="img" :aria-label="`负责人${seriesNames.join('与')}柱状图`"></div>
      <div v-if="loading || !hasData" class="chart-placeholder"><Icon :name="loading ? 'refresh' : 'chart'" :size="28"/><span>{{ loading ? '正在加载图表…' : '暂无符合条件的数据' }}</span></div>
    </section>
  </div>
</template>

<style scoped>
.dashboard-charts{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.35fr);gap:22px}
.chart-panel{position:relative;background:#fff;border:1px solid #edeaf2;border-radius:13px;min-width:0;overflow:hidden}
.chart-panel header{height:67px;display:flex;align-items:center;justify-content:space-between;padding:0 24px;border-bottom:1px solid #f0ebf5;gap:12px}
.chart-panel header>div{display:flex;align-items:center;gap:10px}
.chart-panel h2{font-size:16px;font-weight:600;white-space:nowrap}.chart-unit{font-size:12px;color:#a38eaf;white-space:nowrap}
.chart-surface{height:385px;width:100%}.chart-placeholder{position:absolute;inset:67px 0 0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:15px;color:#ac96bb;font-size:14px;background:#fff}
@media(max-width:1150px){.dashboard-charts{grid-template-columns:1fr}.chart-surface{height:360px}}
@media(max-width:560px){.chart-panel header{padding:0 18px}.chart-panel h2{font-size:14px}.chart-surface{height:340px}.chart-unit{font-size:12px}}
</style>
