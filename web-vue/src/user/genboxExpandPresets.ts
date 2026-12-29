/**
 * GenBox image-expand presets (from the README preset table at commit
 * 1ff26be1203cd2a93d221a1846af10d9d5a80fe2). Widths/heights are the exact
 * table values; the app must verify the model result against these pixels.
 */
export type ExpandPresetTier = '1K' | '2K' | '4K'
export type ExpandPresetKey = '1:1' | '16:9' | '9:16' | '4:3' | '3:4' | '3:2' | '2:3' | '21:9' | '9:21'

export interface ExpandPresetSize {
  width: number
  height: number
}

export interface ExpandPreset {
  key: ExpandPresetKey
  label: string
  sizes: Record<ExpandPresetTier, ExpandPresetSize>
}

export const EXPAND_PRESET_TIERS: ExpandPresetTier[] = ['1K', '2K', '4K']

export const EXPAND_PRESETS: ExpandPreset[] = [
  { key: '1:1', label: '1:1 方图', sizes: { '1K': { width: 1024, height: 1024 }, '2K': { width: 2048, height: 2048 }, '4K': { width: 2880, height: 2880 } } },
  { key: '16:9', label: '16:9 横屏', sizes: { '1K': { width: 1168, height: 656 }, '2K': { width: 2048, height: 1152 }, '4K': { width: 3840, height: 2160 } } },
  { key: '9:16', label: '9:16 竖屏', sizes: { '1K': { width: 656, height: 1168 }, '2K': { width: 1152, height: 2048 }, '4K': { width: 2160, height: 3840 } } },
  { key: '4:3', label: '4:3 横图', sizes: { '1K': { width: 1024, height: 768 }, '2K': { width: 2048, height: 1536 }, '4K': { width: 3328, height: 2480 } } },
  { key: '3:4', label: '3:4 竖图', sizes: { '1K': { width: 768, height: 1024 }, '2K': { width: 1536, height: 2048 }, '4K': { width: 2480, height: 3328 } } },
  { key: '3:2', label: '3:2 横图', sizes: { '1K': { width: 1008, height: 672 }, '2K': { width: 2016, height: 1344 }, '4K': { width: 3520, height: 2352 } } },
  { key: '2:3', label: '2:3 竖图', sizes: { '1K': { width: 672, height: 1008 }, '2K': { width: 1344, height: 2016 }, '4K': { width: 2352, height: 3520 } } },
  { key: '21:9', label: '21:9 超宽', sizes: { '1K': { width: 1344, height: 576 }, '2K': { width: 2544, height: 1088 }, '4K': { width: 3840, height: 1648 } } },
  { key: '9:21', label: '9:21 长竖图', sizes: { '1K': { width: 576, height: 1344 }, '2K': { width: 1088, height: 2544 }, '4K': { width: 1648, height: 3840 } } },
]

export function expandPresetSize(key: ExpandPresetKey, tier: ExpandPresetTier): ExpandPresetSize {
  const preset = EXPAND_PRESETS.find((item) => item.key === key) || EXPAND_PRESETS[0]
  return preset.sizes[tier] || preset.sizes['1K']
}
