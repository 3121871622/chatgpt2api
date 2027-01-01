// SFC compile contract for the WorkshopView + its favorite toggle button.
// Run from web-vue:  node src/user/components/workshop/workshopViewSfc.test.mjs
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { compileScript, compileStyle, compileTemplate, parse } from '@vue/compiler-sfc'

const here = path.dirname(fileURLToPath(import.meta.url))
const targets = [
  path.join(here, 'WorkshopFavoriteButton.vue'),
  path.resolve(here, '../../views/WorkshopView.vue'),
]

for (const file of targets) {
  const source = await readFile(file, 'utf8')
  const { descriptor, errors } = parse(source, { filename: file })
  assert.equal(errors.length, 0, `${path.basename(file)} parse errors:\n${errors.map(String).join('\n')}`)
  assert.ok(descriptor.template, `${path.basename(file)} has a template`)

  const id = 'workshop-test'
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

// Accessibility contract for the favorite controls (static, since there is no
// DOM runner in this repo's dependency set).
const button = await readFile(targets[0], 'utf8')
const view = await readFile(targets[1], 'utf8')
assert.ok(button.includes(':aria-pressed="pressed ? \'true\' : \'false\'"'), 'favorite button exposes aria-pressed')
assert.ok(button.includes(':aria-label="ariaLabel"'), 'favorite button exposes aria-label')
assert.ok(view.includes(':aria-pressed="favoritesOnly"'), '只看收藏 toggle exposes aria-pressed')
assert.ok(view.includes('aria-label="`只看收藏（已收藏 ${favoriteIds.length} 件）`"'), '只看收藏 toggle exposes aria-label')
assert.equal((view.match(/<WorkshopFavoriteButton/g) || []).length, 2, 'card + detail modal both render the favorite button')
assert.ok(view.includes('variant="overlay"'), 'card favorite button floats on the cover')
assert.ok(view.includes(':pressed="isFavorite(item.id)"'), 'card reads the shared favorite state by item id')
assert.ok(view.includes(':pressed="isFavorite(detailItem.id)"'), 'detail modal reads the same shared favorite state by item id')
assert.ok(view.includes('useWorkshopFavorites(() => auth.user?.id)'), 'favorites are owned by the signed-in auth uid')
console.log('PASS favorite controls expose aria-pressed/aria-label in card, detail modal and filter toggle')

console.log('\nWorkshop SFC compile checks passed')
