// Runnable assertions for web-vue/src/user/canvas/textNode.ts.
// Run from web-vue:  node src/user/canvas/textNode.test.mjs
import assert from 'node:assert/strict'
import { build } from 'esbuild'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const bundle = await build({
  entryPoints: [path.join(here, 'textNode.ts')],
  bundle: true,
  format: 'esm',
  platform: 'node',
  target: 'es2022',
  write: false,
  logLevel: 'silent',
})
const code = Buffer.from(bundle.outputFiles[0].text).toString('base64')
const text = await import(`data:text/javascript;base64,${code}`)

let passed = 0
function test(name, fn) {
  fn()
  passed += 1
  console.log(`PASS ${name}`)
}

function node(metadata = {}, type = 'text') {
  return {
    id: 'text-1',
    type,
    title: '文本节点',
    position: { x: 0, y: 0 },
    width: 320,
    height: 180,
    metadata: { content: '原有正文', ...metadata },
  }
}

test('default instruction per mode is Chinese and editable copy', () => {
  assert.match(text.canvasTextInstructionDefault('generate'), /正文/)
  assert.match(text.canvasTextInstructionDefault('rewrite'), /原意/)
  assert.notEqual(text.canvasTextInstructionDefault('generate'), text.canvasTextInstructionDefault('rewrite'))
  assert.equal(text.CANVAS_TEXT_INSTRUCTION_MAX, 4000)
  assert.equal(text.CANVAS_TEXT_CONTENT_MAX, 50000)
})

test('normalize keeps inner newlines and trims outer whitespace / CRLF', () => {
  assert.equal(text.normalizeCanvasText('  第一行\r\n第二行  \r\n'), '第一行\n第二行')
  assert.equal(text.normalizeCanvasText(null), '')
  assert.equal(text.normalizeCanvasText(undefined), '')
})

test('excerpt collapses whitespace and truncates with an ellipsis', () => {
  assert.equal(text.canvasTextExcerpt('  第一行\n\n 第二行  '), '第一行 第二行')
  const long = text.canvasTextExcerpt('a'.repeat(30), 10)
  assert.equal(long.length, 10)
  assert.equal(long, `${'a'.repeat(9)}…`)
  assert.equal(text.canvasTextExcerpt('短句'), '短句')
})

test('replace uses the edited result as the whole body', () => {
  assert.equal(text.composeCanvasText('旧的', '  新的\n', 'replace'), '新的')
  assert.equal(text.composeCanvasText('旧的', '', 'replace'), '旧的')
})

test('append adds a new paragraph after the existing body', () => {
  assert.equal(text.composeCanvasText('旧的', '新的', 'append'), '旧的\n\n新的')
  assert.equal(text.composeCanvasText('旧的\n\n', '新的', 'append'), '旧的\n\n新的')
  assert.equal(text.composeCanvasText('', '新的', 'append'), '新的')
  assert.equal(text.composeCanvasText('  ', '新的', 'append'), '新的')
  assert.equal(text.composeCanvasText('旧的', '   ', 'append'), '旧的')
})

test('applyCanvasTextToNode replace mutates exactly metadata.content', () => {
  const target = node({ content: '旧正文', prompt: '保留', fontSize: 16 })
  const outcome = text.applyCanvasTextToNode(target, '  全新正文  ', 'replace')
  assert.deepEqual(outcome, { applied: true, content: '全新正文' })
  assert.equal(target.metadata.content, '全新正文')
  assert.equal(target.metadata.prompt, '保留')
  assert.equal(target.metadata.fontSize, 16)
  assert.equal(target.title, '文本节点')
})

test('applyCanvasTextToNode append keeps the original body and adds the result', () => {
  const target = node({ content: '第一段' })
  const outcome = text.applyCanvasTextToNode(target, '第二段', 'append')
  assert.deepEqual(outcome, { applied: true, content: '第一段\n\n第二段' })
  assert.equal(target.metadata.content, '第一段\n\n第二段')
})

test('applyCanvasTextToNode refuses empty results without touching the node', () => {
  const target = node({ content: '原正文' })
  assert.deepEqual(text.applyCanvasTextToNode(target, '   ', 'replace'), { applied: false, reason: 'empty' })
  assert.deepEqual(text.applyCanvasTextToNode(target, '', 'append'), { applied: false, reason: 'empty' })
  assert.equal(target.metadata.content, '原正文')
})

test('applyCanvasTextToNode refuses a no-op replace (so no undo snapshot is recorded)', () => {
  const target = node({ content: '相同正文' })
  assert.deepEqual(text.applyCanvasTextToNode(target, ' 相同正文 ', 'replace'), { applied: false, reason: 'unchanged' })
  assert.equal(target.metadata.content, '相同正文')
})

test('applyCanvasTextToNode refuses non-text nodes', () => {
  const target = node({ content: '图片节点文本' }, 'image')
  assert.deepEqual(text.applyCanvasTextToNode(target, '不应写入', 'replace'), { applied: false, reason: 'invalid' })
  assert.equal(target.metadata.content, '图片节点文本')
})

test('applyCanvasTextToNode can run twice with distinct results', () => {
  const target = node({ content: '' })
  const first = text.applyCanvasTextToNode(target, '第一段', 'append')
  const second = text.applyCanvasTextToNode(target, '第二段', 'append')
  assert.equal(first.applied && second.applied, true)
  assert.equal(target.metadata.content, '第一段\n\n第二段')
})

console.log(`\nCanvas text-node pure helpers: ${passed} checks passed`)
