/**
 * ECharts 统一主题配置
 * 基于项目的设计系统，提供一致的图表样式
 */
// 主题色板
export const chartColors = {
  primary: '#0ea5e9',
  success: '#10b981',
  warning: '#f59e0b',
  danger: '#ef4444',
  info: '#3b82f6',
  purple: '#a855f7',
  pink: '#ec4899',
  slate: '#64748b',
  gray: '#94a3b8',
  lightGreen: '#4ade80',
  cyan: '#22d3ee',
  emerald: '#34d399',
}

// 模型图表专用色板，参考 new-api 的固定 palette 思路，保持明亮、干净、稳定。
export const modelColorPalette = [
  '#5B8FF9',
  '#5AD8A6',
  '#F6BD16',
  '#6DC8EC',
  '#269A99',
  '#5D7092',
  '#73C0DE',
  '#3BA272',
  '#91CC75',
  '#2F80ED',
]

// 当前实际模型显式绑定，避免主力模型在不同图表中颜色漂移。
export const modelColors: Record<string, string> = {
  auto: '#64748B',
  'gpt-5.5': modelColorPalette[0],
  'gpt-5-5': modelColorPalette[0],
  'gpt-5-5-thinking': modelColorPalette[9],
  'gpt-5.5-mini': modelColorPalette[6],
  'gpt-5': modelColorPalette[3],
  'gpt-5-1': modelColorPalette[4],
  'gpt-5-2': modelColorPalette[5],
  'gpt-5-3': modelColorPalette[6],
  'gpt-5-3-mini': modelColorPalette[8],
  'gpt-5-mini': modelColorPalette[7],
  'gpt-image-2': modelColorPalette[1],
  'codex-gpt-image-2': modelColorPalette[2],
  'plus-codex-gpt-image-2': modelColorPalette[4],
  'team-codex-gpt-image-2': modelColorPalette[6],
  'pro-codex-gpt-image-2': modelColorPalette[5],
  'gpt-4o': modelColorPalette[7],
  'o3': modelColorPalette[9],
  'gpt-image-1': modelColorPalette[8],
}

const nonModelKeys = new Set([
  '',
  '-',
  'default',
  'unknown',
  'null',
  'none',
  'low',
  'medium',
  'high',
  'standard',
  'hd',
  'portrait',
  'landscape',
  'square',
  'vertical',
  'horizontal',
  'image',
  'images',
  'text',
  'chat',
  'generation',
  'generations',
  'edit',
  'edits',
])

function looksLikeSizeOrRatioLabel(value: string): boolean {
  return /^\d+$/.test(value) || /^\d+k$/i.test(value) || /^\d{1,5}x\d{1,5}$/i.test(value) || /^\d{1,3}:\d{1,3}$/.test(value)
}

function normalizeModelKey(value: string): string {
  return value.trim().toLowerCase()
}

function looksLikeModelLabel(value: string): boolean {
  const key = normalizeModelKey(value)
  if (nonModelKeys.has(key) || key.startsWith('/') || looksLikeSizeOrRatioLabel(key)) return false
  return true
}

function getStablePaletteIndex(value: string): number {
  let hash = 0
  for (let index = 0; index < value.length; index += 1) {
    hash = (hash * 31 + value.charCodeAt(index)) >>> 0
  }
  return hash % modelColorPalette.length
}

// Signal console palette: a cool, colour-blind-friendly spread that reads on
// both the mist canvas and the ink dark surface.
const signalModelPalette = [
  '#3b82f6',
  '#14b8a6',
  '#f59e0b',
  '#84cc16',
  '#ec4899',
  '#64748b',
  '#06b6d4',
  '#22c55e',
  '#ea580c',
  '#6366f1',
]

function isSignalPalette(): boolean {
  return typeof document !== 'undefined'
    && document.documentElement.dataset.palette === 'default'
}

function cssVar(name: string, fallback: string): string {
  if (typeof document === 'undefined') return fallback
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback
}

function getSignalTextStyle() {
  return {
    fontFamily: '"IBM Plex Sans", "Noto Sans SC", "PingFang SC", "Microsoft YaHei", sans-serif',
    color: cssVar('--chart-axis', '#64748b'),
    fontSize: 11,
  }
}

function getSignalTooltipConfig() {
  return {
    backgroundColor: cssVar('--chart-tooltip-bg', '#ffffff'),
    borderColor: cssVar('--chart-tooltip-border', '#dbe2ec'),
    borderWidth: 1,
    textStyle: {
      color: cssVar('--chart-tooltip-fg', '#0f172a'),
      fontFamily: '"IBM Plex Sans", "Noto Sans SC", "PingFang SC", "Microsoft YaHei", sans-serif',
      fontSize: 12,
    },
    padding: [8, 12],
    extraCssText: 'border-radius: 8px; box-shadow: 0 8px 24px -12px rgba(15, 23, 42, 0.28);',
  }
}

// 获取模型颜色：已知模型固定颜色，未知模型按名称稳定映射到 palette，避免全部回退成灰色。
// Signal skin switches to its own cool, accessible series palette.
export function getModelColor(model: string): string {
  const key = normalizeModelKey(model)
  if (!key || !looksLikeModelLabel(key)) {
    return isSignalPalette() ? cssVar('--chart-axis', '#64748b') : chartColors.gray
  }
  if (isSignalPalette()) {
    // Keep known-model colours distinct by remapping their original palette
    // index (modelColors already stores that index) onto the Signal palette;
    // only unknown models fall back to name hashing.
    const knownColor = modelColors[key]
    const knownIndex = knownColor ? modelColorPalette.indexOf(knownColor) : -1
    const index = knownIndex >= 0 ? knownIndex : getStablePaletteIndex(key)
    return signalModelPalette[index % signalModelPalette.length]
  }
  return modelColors[key] || modelColorPalette[getStablePaletteIndex(key)]
}

// 过滤有效模型
export function filterValidModels(modelRequests: Record<string, number[]>): Record<string, number[]> {
  const filtered: Record<string, number[]> = {}
  Object.entries(modelRequests || {}).forEach(([model, data]) => {
    if (!Array.isArray(data)) return
    if (looksLikeModelLabel(model)) {
      filtered[model] = data
    }
  })
  return filtered
}

// 文本样式
const textStyle = {
  fontFamily: 'Noto Sans SC, -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif',
  color: '#6b6b6b',      // text-muted-foreground
  fontSize: 11,
}

// 网格配置
const gridConfig = {
  left: 24,
  right: 16,
  top: 44,
  bottom: 24,
  containLabel: true,
}

// 工具提示配置
const tooltipConfig = {
  backgroundColor: 'rgba(255, 255, 255, 0.95)',
  borderColor: '#e5e5e5',
  borderWidth: 1,
  textStyle: {
    color: '#1a1a1a',
    fontSize: 12,
  },
  padding: [8, 12],
  extraCssText: 'border-radius: 8px; box-shadow: 0 4px 12px rgba(0, 0, 0, 0.08);',
}

// 图例配置
const legendConfig = {
  textStyle: {
    ...textStyle,
    fontSize: 11,
  },
  itemWidth: 14,
  itemHeight: 14,
  itemGap: 16,
}

/**
 * 折线图主题配置
 */
export function getLineChartTheme() {
  const signal = isSignalPalette()
  const text = signal ? getSignalTextStyle() : textStyle
  const tooltip = signal ? getSignalTooltipConfig() : tooltipConfig
  const legend = signal
    ? { ...legendConfig, textStyle: { ...getSignalTextStyle(), fontSize: 11 } }
    : legendConfig
  const axisLineColor = signal ? cssVar('--chart-grid', '#e5eaf1') : '#d4d4d4'
  const splitLineColor = signal ? cssVar('--chart-grid', '#e5eaf1') : '#e5e5e5'
  return {
    animation: true,
    animationThreshold: 4000,
    animationDuration: 700,
    animationEasing: 'cubicOut',
    animationDurationUpdate: 420,
    animationEasingUpdate: 'cubicOut',
    tooltip: {
      ...tooltip,
      trigger: 'axis',
      axisPointer: {
        type: 'line',
        lineStyle: {
          color: axisLineColor,
          type: 'dashed',
        },
      },
    },
    legend: {
      ...legend,
      right: 0,
      top: 0,
    },
    grid: gridConfig,
    xAxis: {
      type: 'category',
      boundaryGap: false,
      axisLine: {
        lineStyle: {
          color: axisLineColor,
        },
      },
      axisTick: {
        show: false,
      },
      axisLabel: {
        ...text,
        fontSize: 10,
      },
    },
    yAxis: {
      type: 'value',
      axisLine: {
        show: false,
      },
      axisTick: {
        show: false,
      },
      axisLabel: {
        ...text,
        fontSize: 10,
      },
      splitLine: {
        lineStyle: {
          color: splitLineColor,
          type: 'solid',
        },
      },
    },
  }
}

/**
 * 饼图主题配置
 */
export function getPieChartTheme(isMobile = false) {
  const signal = isSignalPalette()
  const tooltip = signal ? getSignalTooltipConfig() : tooltipConfig
  const legend = signal
    ? { ...legendConfig, textStyle: { ...getSignalTextStyle(), fontSize: 11 } }
    : legendConfig
  const labelColor = signal ? cssVar('--chart-axis', '#64748b') : '#6b6b6b'
  const labelLineColor = signal ? cssVar('--chart-grid', '#e5eaf1') : '#d4d4d4'
  const pieBorderColor = signal ? cssVar('--card', '#ffffff') : '#fff'
  const legendPosition = isMobile
    ? {
      left: 'center',
      bottom: 0,
      orient: 'horizontal' as const,
    }
    : {
      left: 0,
      top: 'middle',
      orient: 'vertical' as const,
    }

  const pieCenter = isMobile ? ['50%', '42%'] : ['60%', '50%']
  const pieRadius = isMobile ? ['35%', '55%'] : ['45%', '70%']

  return {
    animation: true,
    animationDuration: 600,
    animationEasing: 'cubicOut',
    animationDurationUpdate: 300,
    animationEasingUpdate: 'cubicOut',
    tooltip: {
      ...tooltip,
      trigger: 'item',
    },
    legend: {
      ...legend,
      ...legendPosition,
      type: isMobile ? 'scroll' : 'plain',
      pageIconSize: 10,
    },
    series: {
      type: 'pie',
      radius: pieRadius,
      center: pieCenter,
      startAngle: 90,
      animationType: 'scale',
      animationEasing: 'cubicOut',
      avoidLabelOverlap: true,
      label: {
        show: true,
        fontSize: 11,
        color: labelColor,
      },
      labelLine: {
        show: true,
        length: 12,
        length2: 10,
        lineStyle: {
          color: labelLineColor,
        },
      },
      itemStyle: {
        borderWidth: 2,
        borderColor: pieBorderColor,
        borderRadius: signal ? 4 : 8,
      },
      emphasis: {
        label: {
          show: true,
          fontSize: 13,
          fontWeight: 'bold',
        },
      },
    },
  }
}

/**
 * 创建折线图系列配置
 */
export function createLineSeries(
  name: string,
  data: Array<number | null>,
  color: string,
  options?: {
    smooth?: boolean
    showSymbol?: boolean
    areaOpacity?: number
    lineWidth?: number
    zIndex?: number
    lineStyle?: {
      type?: 'solid' | 'dashed' | 'dotted'
      width?: number
    }
  }
) {
  const {
    smooth = true,
    showSymbol = false,
    areaOpacity = 0.25,
    lineWidth = 2,
    zIndex = 1,
    lineStyle,
  } = options || {}

  return {
    name,
    type: 'line',
    data,
    smooth,
    showSymbol,
    lineStyle: {
      width: lineStyle?.width ?? lineWidth,
      ...(lineStyle?.type && { type: lineStyle.type }),
    },
    areaStyle: {
      opacity: areaOpacity,
    },
    itemStyle: {
      color,
    },
    emphasis: {
      disabled: true,
    },
    z: zIndex,
  }
}

/**
 * 创建饼图数据项配置
 */
export function createPieDataItem(
  name: string,
  value: number,
  color: string
) {
  return {
    name,
    value,
    itemStyle: {
      color,
      borderRadius: 8,
    },
  }
}
