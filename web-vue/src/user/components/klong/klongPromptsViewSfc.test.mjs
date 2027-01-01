// SFC compile contract for KlongPromptsView + its favorite toggle button.
// Run from web-vue:  node src/user/components/klong/klongPromptsViewSfc.test.mjs
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { compileScript, compileStyle, compileTemplate, parse } from '@vue/compiler-sfc'

const here = path.dirname(fileURLToPath(import.meta.url))
const buttonPath = path.join(here, 'KlongPromptFavoriteButton.vue')
const viewPath = path.resolve(here, '../../views/KlongPromptsView.vue')
const targets = [buttonPath, viewPath]

for (const file of targets) {
  const source = await readFile(file, 'utf8')
  const { descriptor, errors } = parse(source, { filename: file })
  assert.equal(errors.length, 0, `${path.basename(file)} parse errors:\n${errors.map(String).join('\n')}`)
  assert.ok(descriptor.template, `${path.basename(file)} has a template`)

  const id = 'klong-prompts-test'
  const script = compileScript(descriptor, { id })
  assert.ok(script.content.length > 0, `${path.basename(file)} script compiles`)

  const template = compileTemplate({
    source: descriptor.template.content,
    filename: file,
    id,
    compilerOptions: { bindingMetadata: script.bindings },
  })
  assert.equal(template.errors.length, 0, `${path.basename(file)} template errors:\n${template.errors.map(String).join('\n')}`)

  for (const style of descriptor.styles) {
    const result = compileStyle({ source: style.content, filename: file, id, scoped: style.scoped })
    assert.equal(result.errors.length, 0, `${path.basename(file)} style errors:\n${result.errors.map(String).join('\n')}`)
  }
  console.log(`PASS ${path.basename(file)} SFC compile (script + template + ${descriptor.styles.length} style block(s))`)
}

// Accessibility + wiring contract (static, since there is no DOM runner in this
// repo's dependency set).
const button = await readFile(buttonPath, 'utf8')
const view = await readFile(viewPath, 'utf8')
const favorites = await readFile(path.join(here, 'klongPromptFavorites.ts'), 'utf8')
const composable = await readFile(path.join(here, 'useKlongPromptFavorites.ts'), 'utf8')

assert.ok(button.includes(':aria-pressed="pressed ? \'true\' : \'false\'"'), 'favorite button exposes aria-pressed')
assert.ok(button.includes(':aria-label="ariaLabel"'), 'favorite button exposes aria-label')
assert.ok(button.includes(':title="pressed ? \'取消收藏\' : \'收藏\'"'), 'favorite button exposes a hover title')
assert.ok(view.includes(':aria-pressed="favoritesOnly"'), '只看收藏 toggle exposes aria-pressed')
assert.ok(view.includes('`只看收藏（已收藏 ${favoriteIds.length} 条提示词）`'), '只看收藏 toggle exposes aria-label with count')
assert.ok(view.includes('class="up-klongfavfilter__count"'), '只看收藏 toggle renders a count badge')
assert.equal((view.match(/<KlongPromptFavoriteButton/g) || []).length, 1, 'each card renders exactly one favorite button')
assert.ok(view.includes('variant="overlay"'), 'card favorite button floats on the cover')
assert.ok(view.includes(':pressed="isFavorite(item.id)"'), 'card reads the shared favorite state by item id')
assert.ok(view.includes('@toggle="toggleFavorite(item)"'), 'card favorite button toggles the shared state')
assert.ok(view.includes('useKlongPromptFavorites(() => auth.user?.id)'), 'favorites are owned by the signed-in auth uid')
assert.ok(view.includes('useUserAuthStore()'), 'the view reads the signed-in auth user')

assert.ok(favorites.includes("KLONG_PROMPT_FAVORITES_KEY = 'qm_klong_prompts_favorites_v1'"), 'favorites use the Klong-owned storage key')
assert.ok(favorites.includes('readCreativeItem') && favorites.includes('writeCreativeItem'), 'favorites reuse the owner-scoped creative storage helpers')
assert.ok(composable.includes("flush: 'sync'"), 'an account switch reloads the favorites bucket synchronously')
assert.ok(composable.includes('writeKlongPromptFavorites(result.ids, userId())'), 'a toggle persists against the current uid')

assert.ok(view.includes('klongPromptMatchesFilters(item, filterState.value)'), 'filtering goes through the pure AND predicate')
assert.ok(view.includes('favoritesOnly: favoritesOnly.value'), 'filter state includes 只看收藏')
assert.ok(view.includes('favoriteIds: favoriteIds.value'), 'filter state includes the stored favorite ids')
assert.ok(view.includes('klongPromptActiveFilters(filterState.value)'), 'active filter chips come from the pure helper')
assert.ok(view.includes('function clearFilters(): void'), 'filters can be cleared')
assert.ok(view.includes('function removeFilter(kind: KlongPromptFilterKind): void'), 'single filter chips can be removed')
assert.ok(view.includes('favoritesOnly.value = false'), 'clearing resets 只看收藏')
assert.ok(view.includes('watch([query, categoryFilter, sourceFilter, tagFilter, favoritesOnly]'), 'a filter change (including category/source) resets the visible page limit')
assert.ok(view.includes('limit += 24'), 'load-more still appends the next page')
assert.ok(view.includes('还没有收藏'), 'empty state for no favorites')
assert.ok(view.includes('没有符合当前筛选的收藏'), 'empty state for favorites with no match')
assert.ok(view.includes('没有匹配的提示词'), 'empty state for search with no match')
assert.ok(view.includes('本地存储不可用：收藏只在本次打开期间有效，刷新后会丢失。'), 'storage-unavailable hint is shown')

// Existing per-card actions must stay wired.
for (const fn of ['copyPrompt', 'bringToKlong', 'bringToStudio', 'bringToCanvas']) {
  assert.ok(view.includes(`function ${fn}(item: WorkshopItem): Promise<void>`), `${fn} still exists`)
}
for (const key of ['qm_klong_prefill', 'qm_klong_studio_prefill', 'qm_canvas_prefill']) {
  assert.ok(view.includes(key), `prefill key ${key} still exists`)
}
assert.ok(view.includes('router.push(\'/klong\')'), '带入对话 still navigates to /klong')
assert.ok(view.includes('router.push(\'/klong/studio\')'), '带入图片台 still navigates to /klong/studio')
assert.ok(view.includes('router.push(\'/canvas\')'), '带入画布 still navigates to /canvas')
assert.ok(view.includes('v-model="query"'), 'search input still exists')
assert.ok(view.includes('@click="tagFilter = tag"'), 'tag filter still exists')

// Category / source facets: options come from the loaded rows, controls stay
// hidden when the payload carries no such values, and both join the AND chain.
assert.ok(view.includes('klongPromptCategoryOptions(items.value)'), 'category options are derived from loaded items')
assert.ok(view.includes('klongPromptSourceOptions(items.value)'), 'source options are derived from loaded items')
assert.ok(view.includes('v-if="categoryOptions.length"'), 'category control hides when no loaded item has a category')
assert.ok(view.includes('v-if="sourceOptions.length"'), 'source control hides when no loaded item has a source')
assert.ok(view.includes('v-model="categoryFilter"'), 'category select binds the active category filter')
assert.ok(view.includes('v-model="sourceFilter"'), 'source select binds the active source filter')
assert.ok(view.includes('aria-label="按分类筛选提示词"'), 'category select exposes an aria-label')
assert.ok(view.includes('aria-label="按来源筛选提示词"'), 'source select exposes an aria-label')
assert.ok(view.includes('<option value="">全部分类</option>'), 'category select offers an explicit all-categories value')
assert.ok(view.includes('<option value="">全部来源</option>'), 'source select offers an explicit all-sources value')
assert.ok(view.includes('v-for="option in categoryOptions"'), 'category options render dynamically (no hardcoded list)')
assert.ok(view.includes('v-for="option in sourceOptions"'), 'source options render dynamically (no hardcoded list)')
assert.ok(view.includes('category: categoryFilter.value'), 'filter state includes the selected category')
assert.ok(view.includes('source: sourceFilter.value'), 'filter state includes the selected source')
assert.ok(view.includes('filtered = computed(() => items.value.filter((item) => klongPromptMatchesFilters(item, filterState.value)))'), 'counts and page slicing still read the single AND-filtered list')
assert.ok(view.includes("kind === 'category'") && view.includes("kind === 'source'"), 'category/source active-filter pills are removable')
assert.ok(view.includes('categoryFilter.value = \'\'') && view.includes('sourceFilter.value = \'\''), 'clearing resets category and source')

function functionBody(source, signature) {
  const start = source.indexOf(signature)
  assert.ok(start >= 0, `found ${signature}`)
  const end = source.indexOf('\n}', start)
  assert.ok(end > start, `closed ${signature}`)
  return source.slice(start, end)
}
const clearBody = functionBody(view, 'function clearFilters(): void {')
assert.ok(clearBody.includes("query.value = ''") && clearBody.includes("tagFilter.value = ''"), 'clearFilters still resets search and tag')
assert.ok(clearBody.includes('favoritesOnly.value = false'), 'clearFilters still resets 只看收藏')
assert.ok(!clearBody.includes('favoriteIds') && !clearBody.includes('toggleFavorite'), 'clearFilters never clears stored favorites')

console.log('PASS favorite controls expose aria-pressed/aria-label in card and filter toggle')
console.log('PASS uid ownership, AND filtering, clear/empty states and existing card actions are wired')
console.log('PASS category/source facets derive options from loaded rows, hide when absent and join the AND chain')

console.log('\nKlong prompt gallery SFC compile checks passed')
