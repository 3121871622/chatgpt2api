// Runnable assertions for web-vue/src/user/canvas/mentions.ts.
// Run from web-vue:  node src/user/canvas/mentions.test.mjs
// esbuild is already a transitive dependency (used by vite and tests/*.mjs).
import assert from 'node:assert/strict'
import { build } from 'esbuild'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const bundle = await build({
  entryPoints: [path.join(here, 'mentions.ts')],
  bundle: true,
  format: 'esm',
  platform: 'node',
  target: 'es2022',
  write: false,
  logLevel: 'silent',
})
const code = Buffer.from(bundle.outputFiles[0].text).toString('base64')
const mentions = await import(`data:text/javascript;base64,${code}`)

let passed = 0
function test(name, fn) {
  fn()
  passed += 1
  console.log(`PASS ${name}`)
}

function textNode(id, title, content) {
  return {
    id,
    type: 'text',
    title,
    position: { x: 0, y: 0 },
    width: 200,
    height: 120,
    metadata: { content },
  }
}
function imageNode(id, title, urls, primaryId) {
  return {
    id,
    type: 'image',
    title,
    position: { x: 0, y: 0 },
    width: 200,
    height: 120,
    metadata: {
      ...(urls ? { images: urls.map((url, index) => ({ id: `${id}-img-${index}`, url })) } : {}),
      ...(primaryId ? { primaryImageId: primaryId } : {}),
    },
  }
}

// ------------------------------------------------------------ mentionTokenAt
test('token: @ at the start with empty query', () => {
  assert.deepEqual(mentions.mentionTokenAt('@', 1), { query: '', start: 0, end: 1 })
})
test('token: Chinese text directly before @ still triggers', () => {
  assert.deepEqual(mentions.mentionTokenAt('请参考@猫', 5), { query: '猫', start: 3, end: 5 })
})
test('token: query stops at whitespace', () => {
  assert.deepEqual(mentions.mentionTokenAt('hello @ab', 9), { query: 'ab', start: 6, end: 9 })
  assert.equal(mentions.mentionTokenAt('请 @猫 的风格', 8), null)
  assert.equal(mentions.mentionTokenAt('@猫', 0), null)
})
test('token: e-mail address must not pop the picker', () => {
  assert.equal(mentions.mentionTokenAt('name@example.com', 16), null)
  assert.deepEqual(mentions.mentionTokenAt('mail: name@example.com @猫', 25), { query: '猫', start: 23, end: 25 })
})
test('token: caret in the middle uses only text before the caret', () => {
  assert.deepEqual(mentions.mentionTokenAt('@abc', 2), { query: 'a', start: 0, end: 2 })
  assert.deepEqual(mentions.mentionTokenAt('第一行\n@猫', 8), { query: '猫', start: 4, end: 6 })
})
test('token: over-long query is ignored', () => {
  assert.equal(mentions.mentionTokenAt(`@${'a'.repeat(65)}`, 66), null)
})

// ----------------------------------------------------- canvasMentionCandidates
const cat = textNode('t-cat', '猫', '一只白猫\n坐在窗边')
const ear = textNode('t-ear', '猫耳', '尖耳朵')
const pic = imageNode('i-pic', '参考图 A', ['/images/a.png', '/images/b.png'], 'i-pic-img-1')
const emptyPic = imageNode('i-empty', '空图片')
const current = textNode('t-current', '当前节点', 'self')
const group = { id: 'g', type: 'group', title: '分组', position: { x: 0, y: 0 }, width: 10, height: 10, metadata: {} }
const video = { id: 'v', type: 'video', title: '视频', position: { x: 0, y: 0 }, width: 10, height: 10, metadata: {} }
const canopy = [cat, pic, emptyPic, current, group, video, ear]

test('candidates: text/image only, excluding the generator node', () => {
  const list = mentions.canvasMentionCandidates(canopy, { excludeId: 't-current' })
  assert.deepEqual(list.map((item) => item.id), ['t-cat', 'i-pic', 'i-empty', 't-ear'])
})
test('candidates: query filters titles and prefix matches come first', () => {
  const list = mentions.canvasMentionCandidates(canopy, { excludeId: 't-current', query: '猫' })
  assert.deepEqual(list.map((item) => item.id), ['t-cat', 't-ear'])
  assert.deepEqual(mentions.canvasMentionCandidates(canopy, { query: '参考' }).map((item) => item.id), ['i-pic'])
  assert.equal(mentions.canvasMentionCandidates(canopy, { query: '猫', limit: 1 }).length, 1)
})
test('candidates: primary image is preferred and excerpts stay single-line', () => {
  const item = mentions.canvasMentionCandidates(canopy).find((entry) => entry.id === 'i-pic')
  assert.equal(item.previewUrl, '/images/b.png')
  assert.equal(item.type, 'image')
  assert.equal(item.excerpt.includes('\n'), false)
  const catItem = mentions.canvasMentionCandidates(canopy).find((entry) => entry.id === 't-cat')
  assert.match(catItem.excerpt, /一只白猫 坐在窗边/)
  const empty = mentions.canvasMentionCandidates(canopy).find((entry) => entry.id === 'i-empty')
  assert.equal(empty.previewUrl, '')
  assert.match(empty.excerpt, /暂无可用图片/)
})

// ------------------------------------------------- appendMentionReferenceUrls
test('refs: dedupe, trim and preserve existing order', () => {
  assert.deepEqual(
    mentions.appendMentionReferenceUrls(['a', 'b'], ['b', 'c', '', ' a ']),
    ['a', 'b', 'c'],
  )
})
test('refs: never exceeds the 10-image cap', () => {
  const ten = Array.from({ length: 10 }, (_, index) => `u${index}`)
  const next = mentions.appendMentionReferenceUrls(ten, ['u-new'])
  assert.deepEqual(next, ten)
  assert.deepEqual(mentions.appendMentionReferenceUrls([], ['a', 'b', 'c'], 2), ['a', 'b'])
})

// --------------------------------------------------------- insertMentionToken
test('insert: typed query is replaced and the caret lands after the token', () => {
  assert.deepEqual(mentions.insertMentionToken('@', 0, 1, '猫'), { value: '@猫 ', caret: 3 })
  assert.deepEqual(mentions.insertMentionToken('请用@mao 画', 2, 6, '猫'), { value: '请用@猫 画', caret: 4 })
  assert.deepEqual(mentions.insertMentionToken('看@mao，好', 1, 5, '猫'), { value: '看@猫 ，好', caret: 4 })
})
test('insert: caret at a plain insertion point and empty title', () => {
  assert.deepEqual(mentions.insertMentionToken('abc', 1, 1, '图'), { value: 'a @图 bc', caret: 5 })
  assert.deepEqual(mentions.insertMentionToken('cat', 3, 3, '猫'), { value: 'cat @猫 ', caret: 7 })
  const unchanged = { value: 'abc', caret: 2 }
  assert.deepEqual(mentions.insertMentionToken('abc', 1, 2, '   '), unchanged)
})

// ------------------------------------------------------- resolveMentionPrompt
const long = textNode('t-long', '长文', '啊'.repeat(50))
const special = textNode('t-special', 'A+B (1)', '特殊标题')
const empty = textNode('t-empty', '空的', '   ')
const multi = textNode('t-multi', '多行', '第一行\n第二行')
const recursive = textNode('t-recursive', '甲', '参考 @甲')
const dupA = textNode('t-dup-a', '同名', '一')
const dupB = textNode('t-dup-b', '同名', '二')
const imgTitle = imageNode('i-title', '图片标题', ['/images/x.png'])
const nodeSet = [cat, ear, long, special, empty, multi, recursive, dupA, dupB, imgTitle]

test('resolve: expands a text reference, keeps image tokens and unknown tokens', () => {
  const result = mentions.resolveMentionPrompt('画一只@猫 在窗边，拿@图片标题 参考，再看@狗', nodeSet)
  assert.equal(result.text, '画一只【引用节点「猫」】\n一只白猫\n坐在窗边 在窗边，拿@图片标题 参考，再看@狗')
  assert.equal(result.resolved, 1)
  assert.equal(result.truncated, false)
  assert.deepEqual(result.resolvedTitles, ['猫'])
})
test('resolve: longest title first and punctuation boundaries', () => {
  const result = mentions.resolveMentionPrompt('@猫耳 和 @猫，还有@猫猫', nodeSet)
  assert.equal(
    result.text,
    '【引用节点「猫耳」】\n尖耳朵 和 【引用节点「猫」】\n一只白猫\n坐在窗边，还有@猫猫',
  )
  assert.deepEqual(result.resolvedTitles, ['猫耳', '猫'])
})
test('resolve: excludes the generator node, empty nodes and title-less tokens', () => {
  assert.equal(mentions.resolveMentionPrompt('@猫', nodeSet, { excludeId: 't-cat' }).resolved, 0)
  assert.equal(mentions.resolveMentionPrompt('@空的 呢', nodeSet).text, '@空的 呢')
  assert.equal(mentions.resolveMentionPrompt('@不存在', nodeSet).text, '@不存在')
})
test('resolve: regex-special titles, multiline content, duplicates pick the first node', () => {
  assert.equal(
    mentions.resolveMentionPrompt('看@A+B (1) 效果', nodeSet).text,
    '看【引用节点「A+B (1)」】\n特殊标题 效果',
  )
  assert.equal(mentions.resolveMentionPrompt('@多行', nodeSet).text, '【引用节点「多行」】\n第一行\n第二行')
  assert.equal(mentions.resolveMentionPrompt('@同名', [dupA, dupB]).text, '【引用节点「同名」】\n一')
})
test('resolve: inserted content is never re-scanned', () => {
  const result = mentions.resolveMentionPrompt('@甲', nodeSet)
  assert.equal(result.text, '【引用节点「甲」】\n参考 @甲')
  assert.equal(result.resolved, 1)
})
test('resolve: one reference is capped and marked with an ellipsis', () => {
  const result = mentions.resolveMentionPrompt('@长文', [long], { perReferenceLimit: 10 })
  assert.equal(result.resolved, 1)
  assert.equal(result.truncated, true)
  assert.equal(result.text, `【引用节点「长文」】\n${'啊'.repeat(9)}…`)
})
test('resolve: total budget stops further expansions and leaves tokens intact', () => {
  const nodes = ['A', 'B', 'C', 'D'].map((title) => textNode(`t-${title}`, title, 'x'.repeat(100)))
  const source = '@A @B @C @D'
  const result = mentions.resolveMentionPrompt(source, nodes, { totalLimit: 250 })
  const prefix = (title) => `【引用节点「${title}」】\n`
  assert.equal(result.resolved, 3)
  assert.equal(result.truncated, true)
  assert.deepEqual(result.resolvedTitles, ['A', 'B', 'C'])
  assert.equal(
    result.text,
    `${prefix('A')}${'x'.repeat(100)} ${prefix('B')}${'x'.repeat(100)} ${prefix('C')}${'x'.repeat(19)}… @D`,
  )
  assert.equal(result.text.length - source.length, 244)
  assert.ok(result.text.length - source.length <= 250)
})
test('resolve: maxPromptLength bounds the final request text', () => {
  const nodes = [textNode('t-a', 'A', 'x'.repeat(100))]
  const source = '@A '
  const limited = mentions.resolveMentionPrompt(source, nodes, { maxPromptLength: 23 })
  assert.equal(limited.resolved, 1)
  assert.equal(limited.truncated, true)
  assert.ok(limited.text.length <= 23)
  const noRoom = mentions.resolveMentionPrompt('@A', nodes, { maxPromptLength: 2 })
  assert.equal(noRoom.text, '@A')
  assert.equal(noRoom.resolved, 0)
  assert.equal(noRoom.truncated, true)
})
test('resolve: no nodes or no text references is a no-op', () => {
  assert.deepEqual(
    mentions.resolveMentionPrompt('@猫', []),
    { text: '@猫', resolved: 0, truncated: false, resolvedTitles: [] },
  )
})
test('resolve: repeated references expand each occurrence', () => {
  const result = mentions.resolveMentionPrompt('@猫 和 @猫', [cat])
  assert.equal(result.resolved, 2)
  assert.equal(result.text, '【引用节点「猫」】\n一只白猫\n坐在窗边 和 【引用节点「猫」】\n一只白猫\n坐在窗边')
})

// ---------------------------------------------------- selection flow helpers
test('flow: an image candidate contributes its primary image beside uploaded refs', () => {
  const candidate = mentions.canvasMentionCandidates([pic], { query: '参考' })[0]
  assert.equal(candidate.type, 'image')
  assert.deepEqual(
    mentions.appendMentionReferenceUrls(['/images/upload.png'], [candidate.previewUrl], 10),
    ['/images/upload.png', '/images/b.png'],
  )
})
test('flow: a text token stays visible when inserted and expands only at send time', () => {
  const typed = '画一只@猫'
  const token = mentions.mentionTokenAt(typed, typed.length)
  const inserted = mentions.insertMentionToken(typed, token.start, token.end, '猫')
  assert.equal(inserted.value, '画一只@猫 ')
  assert.equal(
    mentions.resolveMentionPrompt(inserted.value, [cat]).text,
    '画一只【引用节点「猫」】\n一只白猫\n坐在窗边 ',
  )
})
test('flow: an image token stays in the resolved prompt while its image is attached', () => {
  const inserted = mentions.insertMentionToken('参考 ', 3, 3, '参考图 A')
  const result = mentions.resolveMentionPrompt(inserted.value, [cat, pic])
  assert.equal(result.text, '参考 @参考图 A ')
  assert.equal(result.resolved, 0)
})

console.log(`\n${passed} assertions passed`)
