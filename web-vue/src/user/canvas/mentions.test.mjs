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
test('resolve: regex-special titles and multiline content', () => {
  assert.equal(
    mentions.resolveMentionPrompt('看@A+B (1) 效果', nodeSet).text,
    '看【引用节点「A+B (1)」】\n特殊标题 效果',
  )
  assert.equal(mentions.resolveMentionPrompt('@多行', nodeSet).text, '【引用节点「多行」】\n第一行\n第二行')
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

// ------------------------------------------ QA 251: duplicate-title disambiguation
const dupCandidates = mentions.canvasMentionCandidates([dupA, dupB], { query: '同名' })
const crossText = textNode('t-cross-a', '同名图', '文字正文')
const crossImage = imageNode('i-cross-b', '同名图', ['/images/cross.png'])

test('disambiguate: duplicate titles get #id tokens instead of first-node wins', () => {
  assert.equal(dupCandidates.length, 2)
  assert.deepEqual(dupCandidates.map((item) => item.ambiguous), [true, true])
  assert.deepEqual(dupCandidates.map((item) => item.token), ['@同名#up-a', '@同名#up-b'])
  assert.equal(dupCandidates[0].idSuffix, 'up-a')
  assert.deepEqual(mentions.mentionTokenAt('@同名#up-b', 8), { query: '同名#up-b', start: 0, end: 8 })
  const legacy = mentions.resolveMentionPrompt('@同名', [dupA, dupB])
  assert.equal(legacy.text, '@同名')
  assert.equal(legacy.resolved, 0)
})
test('disambiguate: suffixed token picks the exact duplicate and handles punctuation', () => {
  const result = mentions.resolveMentionPrompt('看@同名#up-b，和@同名#up-a。', [dupA, dupB])
  assert.equal(result.text, '看【引用节点「同名」】\n二，和【引用节点「同名」】\n一。')
  assert.equal(result.resolved, 2)
  assert.deepEqual(result.resolvedTitles, ['同名', '同名'])
})
test('disambiguate: filtering matches title + id for duplicated candidates', () => {
  assert.deepEqual(
    mentions.canvasMentionCandidates([dupA, dupB], { query: '同名#up-b' }).map((item) => item.id),
    ['t-dup-b'],
  )
  assert.deepEqual(
    mentions.canvasMentionCandidates([dupA, dupB], { query: 'up-a' }).map((item) => item.id),
    ['t-dup-a'],
  )
})
test('disambiguate: a title shared across text/image suffixes both; image token stays literal', () => {
  const list = mentions.canvasMentionCandidates([crossText, crossImage], { query: '同名图' })
  const textItem = list.find((item) => item.type === 'text')
  const imageItem = list.find((item) => item.type === 'image')
  assert.ok(textItem && imageItem)
  assert.equal(textItem.ambiguous, true)
  assert.equal(imageItem.ambiguous, true)
  assert.notEqual(textItem.token, imageItem.token)
  assert.equal(
    mentions.resolveMentionPrompt(`${textItem.token} `, [crossText, crossImage]).text,
    '【引用节点「同名图」】\n文字正文 ',
  )
  assert.equal(mentions.resolveMentionPrompt(`${imageItem.token} `, [crossText, crossImage]).resolved, 0)
  assert.equal(mentions.resolveMentionPrompt('@同名图 ', [crossText, crossImage]).text, '@同名图 ')
})
test('disambiguate: renaming a duplicate to a unique title restores @标题; old id token still resolves', () => {
  const renamed = textNode('t-dup-b', '改名', '二')
  const list = mentions.canvasMentionCandidates([dupA, renamed])
  assert.deepEqual(list.map((item) => item.token), ['@同名', '@改名'])
  assert.equal(list.some((item) => item.ambiguous), false)
  assert.equal(mentions.resolveMentionPrompt('@同名 ', [dupA, renamed]).text, '【引用节点「同名」】\n一 ')
  const old = mentions.resolveMentionPrompt('@同名#up-b ', [dupA, renamed])
  assert.equal(old.resolved, 1)
  assert.equal(old.text, '【引用节点「改名」】\n二 ')
  assert.equal(mentions.resolveMentionPrompt('@改名 ', [dupA, renamed]).resolved, 1)
})
test('disambiguate: renaming into an existing title makes the bare token unsafe again', () => {
  const renamedEar = textNode('t-ear', '猫', '尖耳朵')
  const nodes = [cat, renamedEar]
  const list = mentions.canvasMentionCandidates(nodes)
  assert.equal(list.every((item) => item.ambiguous), true)
  assert.equal(mentions.resolveMentionPrompt('@猫 ', nodes).resolved, 0)
  const catItem = list.find((item) => item.id === 't-cat')
  const earItem = list.find((item) => item.id === 't-ear')
  assert.equal(
    mentions.resolveMentionPrompt(`${catItem.token} `, nodes).text,
    '【引用节点「猫」】\n一只白猫\n坐在窗边 ',
  )
  assert.equal(mentions.resolveMentionPrompt(`${earItem.token} `, nodes).text, '【引用节点「猫」】\n尖耳朵 ')
})
test('disambiguate: normalized titles (case/width/whitespace) count as duplicates', () => {
  const normA = textNode('t-norm-a', '文本 节点', '一')
  const normB = textNode('t-norm-b', '文本  节点 ', '二')
  const list = mentions.canvasMentionCandidates([normA, normB], { query: '文本 节点' })
  assert.equal(list.length, 2)
  assert.equal(list.every((item) => item.ambiguous), true)
  assert.ok(list.some((item) => item.token.includes('#rm-a')))
  assert.equal(mentions.canvasMentionCandidates([normA, normB], { query: 'rm-b' }).length, 1)
  assert.equal(mentions.resolveMentionPrompt('@文本 节点 ', [normA, normB]).resolved, 0)
  const full = textNode('t-full', 'ＣＡＴ', '全角')
  const half = textNode('t-half', 'cat', '半角')
  assert.equal(mentions.canvasMentionCandidates([full, half], { query: 'cat' }).length, 2)
  assert.equal(mentions.resolveMentionPrompt('@cat ', [full, half]).resolved, 0)
})
test('disambiguate: colliding short suffixes are extended; an ambiguous suffix is not resolved', () => {
  const a = textNode('id-abcd', '撞名', 'A')
  const b = textNode('x-abcd', '撞名', 'B')
  const list = mentions.canvasMentionCandidates([a, b])
  assert.deepEqual(list.map((item) => item.idSuffix), ['d-abcd', 'x-abcd'])
  assert.equal(mentions.resolveMentionPrompt('@撞名#abcd ', [a, b]).resolved, 0)
  assert.equal(mentions.resolveMentionPrompt(`${list[1].token} `, [a, b]).text, '【引用节点「撞名」】\nB ')
})
test('disambiguate: unknown or malformed suffix tokens stay literal (no title fallback)', () => {
  assert.equal(mentions.resolveMentionPrompt('@猫#zzzz ', [cat]).text, '@猫#zzzz ')
  assert.equal(mentions.resolveMentionPrompt('@同名#up-x ', [dupA, dupB]).text, '@同名#up-x ')
  assert.equal(mentions.resolveMentionPrompt('@猫#zz ', [cat]).text, '@猫#zz ')
})
test('disambiguate: legacy no-id tokens still work while the title is unique', () => {
  const result = mentions.resolveMentionPrompt('@猫 和 @猫耳 ', [cat, ear])
  assert.equal(result.resolved, 2)
  assert.equal(result.text, '【引用节点「猫」】\n一只白猫\n坐在窗边 和 【引用节点「猫耳」】\n尖耳朵 ')
})
test('disambiguate: suffixed tokens still go through per-reference and total length budgets', () => {
  const a = textNode('t-perf-a', '长同名', '甲'.repeat(30))
  const b = textNode('t-perf-b', '长同名', '乙'.repeat(30))
  const list = mentions.canvasMentionCandidates([a, b])
  const tokenB = list.find((item) => item.id === 't-perf-b').token
  const result = mentions.resolveMentionPrompt(`${tokenB} 尾`, [a, b], { perReferenceLimit: 10 })
  assert.equal(result.resolved, 1)
  assert.equal(result.truncated, true)
  assert.equal(result.text, `【引用节点「长同名」】\n${'乙'.repeat(9)}… 尾`)
  const tight = mentions.resolveMentionPrompt(`${tokenB} 尾`, [a, b], { totalLimit: 13 })
  assert.equal(tight.text, '【引用节点「长同名」】\n… 尾')
})
test('disambiguate: a suffixed token inside inserted content is not re-scanned', () => {
  const node = textNode('t-rec-a', '递归甲', '再看 @递归甲#ec-a 无效')
  const result = mentions.resolveMentionPrompt('@递归甲#ec-a', [node])
  assert.equal(result.resolved, 1)
  assert.equal(result.text, '【引用节点「递归甲」】\n再看 @递归甲#ec-a 无效')
})

// ------------------------------------------ QA 251 P2: caret inside an old token
test('p2: mentionReplaceEnd replaces the whole token when the caret sits in its middle', () => {
  const value = '前@文本节点后'
  assert.deepEqual(mentions.mentionTokenAt(value, 3), { query: '文', start: 1, end: 3 })
  const token = mentions.canvasMentionCandidates([textNode('t-node', '文本节点', '正文')])[0].token
  const replaceEnd = mentions.mentionReplaceEnd(value, 3, [token])
  assert.equal(replaceEnd, 6)
  const inserted = mentions.insertMentionToken(value, 1, replaceEnd, token.slice(1))
  assert.equal(inserted.value, '前@文本节点 后')
  assert.equal(inserted.caret, 7)
})
test('p2: suffixed/spaced token tails are covered; trailing punctuation is not eaten', () => {
  const dupTokenA = dupCandidates[0].token
  const dupTokenB = dupCandidates[1].token
  const value = '改@同名#up-a的'
  assert.deepEqual(mentions.mentionTokenAt(value, 3), { query: '同', start: 1, end: 3 })
  assert.equal(mentions.mentionReplaceEnd(value, 3, [dupTokenA, dupTokenB]), 9)
  const spaced = textNode('t-space', '参考图 A', '正文')
  const spacedToken = mentions.canvasMentionCandidates([spaced])[0].token
  assert.equal(spacedToken, '@参考图 A')
  assert.equal(mentions.mentionReplaceEnd('看@参考图 A的', 3, [spacedToken]), 7)
  assert.equal(mentions.mentionReplaceEnd('@文本节点，继续', 2, ['@文本节点']), 5)
  assert.equal(mentions.mentionReplaceEnd('hello', 2, []), 2)
})

// ------------------------------------------ QA 252 P2: '#' inside a real title
test('qa252: a # in a unique title is not mistaken for an id suffix', () => {
  const cHash = textNode('t-chash', 'C#1234', '标题带井号的正文')
  const other = textNode('node-1234', '别的节点', '别的正文')
  const token = mentions.canvasMentionCandidates([cHash, other])[0].token
  assert.equal(token, '@C#1234')
  const result = mentions.resolveMentionPrompt('@C#1234 请继续', [cHash, other])
  assert.equal(result.resolved, 1)
  assert.equal(result.text, '【引用节点「C#1234」】\n标题带井号的正文 请继续')
})
test('qa252: suffix-shaped text after a non-title must not resolve another node', () => {
  const only = textNode('node-9999', '别的节点', '错内容')
  const result = mentions.resolveMentionPrompt('@C#9999 请继续', [only])
  assert.equal(result.resolved, 0)
  assert.equal(result.text, '@C#9999 请继续')
})

// ------------------------------------------ QA 253 P2-1: title/id token collision
const qaA = textNode('node-a-5678', 'C#1234', 'A正文')
const qaB = textNode('node-b-1234', 'C', 'B正文')
const qaC = textNode('node-c-0000', 'C', 'C正文')
const qaNodes = [qaA, qaB, qaC]
const qaCandidates = mentions.canvasMentionCandidates(qaNodes)

test('qa253: colliding title/id tokens become unique and resolve to their own nodes', () => {
  assert.deepEqual(
    qaCandidates.map((item) => item.token),
    ['@C#1234#5678', '@C#-1234', '@C#0000'],
  )
  assert.equal(new Set(qaCandidates.map((item) => item.token)).size, qaCandidates.length)
  assert.equal(qaCandidates.some((item) => item.token === '@C#1234'), false)
  assert.deepEqual(qaCandidates.map((item) => item.ambiguous), [true, true, true])
  const expected = [
    ['node-a-5678', '【引用节点「C#1234」】\nA正文 请继续'],
    ['node-b-1234', '【引用节点「C」】\nB正文 请继续'],
    ['node-c-0000', '【引用节点「C」】\nC正文 请继续'],
  ]
  for (const [id, text] of expected) {
    const item = qaCandidates.find((entry) => entry.id === id)
    assert.equal(mentions.resolveMentionPrompt(`${item.token} 请继续`, qaNodes).text, text)
  }
  // Deterministic: the same canvas produces the same tokens again.
  assert.deepEqual(
    mentions.canvasMentionCandidates(qaNodes).map((item) => item.token),
    qaCandidates.map((item) => item.token),
  )
})
test('qa253: @C#1234 with two valid readings stays literal', () => {
  const result = mentions.resolveMentionPrompt('@C#1234 请继续', qaNodes)
  assert.equal(result.resolved, 0)
  assert.equal(result.text, '@C#1234 请继续')
  assert.equal(
    mentions.resolveMentionPrompt('@C#1234#zzzz 请继续', qaNodes).text,
    '@C#1234#zzzz 请继续',
  )
})
test('qa253: longer suffixed tokens still resolve to their node', () => {
  assert.equal(
    mentions.resolveMentionPrompt('@C#b-1234 请继续', qaNodes).text,
    '【引用节点「C」】\nB正文 请继续',
  )
  assert.equal(
    mentions.resolveMentionPrompt('@C#ode-b-1234 请继续', qaNodes).text,
    '【引用节点「C」】\nB正文 请继续',
  )
  assert.equal(
    mentions.resolveMentionPrompt('@C#1234#5678 请继续', qaNodes).text,
    '【引用节点「C#1234」】\nA正文 请继续',
  )
})
test('qa253: without the suffix rival a unique # title stays selectable and resolves', () => {
  const solo = textNode('node-a-5678', 'C#1234', 'A正文')
  const list = mentions.canvasMentionCandidates([solo])
  assert.equal(list.length, 1)
  assert.equal(list[0].token, '@C#1234')
  assert.equal(list[0].ambiguous, false)
  assert.equal(mentions.resolveMentionPrompt('@C#1234 请继续', [solo]).text, '【引用节点「C#1234」】\nA正文 请继续')
})

// ------------------------------------------ QA 254 P2: shorter unique-title prefix
const prefixCat = textNode('node-cat-1111', '猫', '猫正文')
const prefixA = textNode('node-a-aaaa', '猫-1', '甲正文')
const prefixB = textNode('node-b-bbbb', '猫-1', '乙正文')
const prefixNodes = [prefixCat, prefixA, prefixB]

test('qa254: a shorter unique-title prefix must not steal the suffixed duplicate token', () => {
  assert.equal(mentions.resolveMentionPrompt('@猫 ', prefixNodes).text, '【引用节点「猫」】\n猫正文 ')
  const list = mentions.canvasMentionCandidates(prefixNodes)
  assert.deepEqual(list.map((item) => item.token), ['@猫', '@猫-1#aaaa', '@猫-1#bbbb'])
  assert.equal(mentions.resolveMentionPrompt('@猫-1#aaaa ', prefixNodes).text, '【引用节点「猫-1」】\n甲正文 ')
  assert.equal(mentions.resolveMentionPrompt('@猫-1#bbbb ', prefixNodes).text, '【引用节点「猫-1」】\n乙正文 ')
  for (const item of list) {
    const result = mentions.resolveMentionPrompt(`${item.token} `, prefixNodes)
    assert.equal(result.resolved, 1)
    assert.equal(result.resolvedTitles[0], item.title)
  }
  // A longer unknown suffix still keeps the text literal instead of resolving `猫`.
  assert.equal(mentions.resolveMentionPrompt('@猫-1#zzzz ', prefixNodes).text, '@猫-1#zzzz ')
})
test('qa254: randomized duplicate/prefix title sets keep every candidate token self-resolving', () => {
  let seed = 0x51ed270b
  const next = () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0
    return seed / 0x100000000
  }
  const titles = [
    '猫', '猫-1', '猫-1-2', '猫耳', 'C', 'C#1234', 'C#1234#x', 'C#12', 'A', 'A#1234', 'A#1234#x',
    '文本 节点', '文本  节点 ', '文本节点', '同名', '同名图', 'X', 'X#abcd', 'X-abcd', '图', '图-1',
    '图-2', 'A+B (1)', 'A+B', '中#文', '中#文-1', '节点 1', '节点 10', 'D', 'D-1234', 'D#1234',
    'D#1234#x', 'E#1234', 'E-1234',
  ]
  const suffixParts = ['1234', 'abcd', 'aaaa', 'bbbb', '0000', '-1234', 'x1234', 'c-1234', 'ode-b-1234', 'zzzz', '12345']
  let checked = 0
  const failures = []
  for (let round = 0; round < 2000; round += 1) {
    const count = 2 + Math.floor(next() * 7)
    const nodes = []
    for (let index = 0; index < count; index += 1) {
      const title = titles[Math.floor(next() * titles.length)]
      const suffix = suffixParts[Math.floor(next() * suffixParts.length)]
      const id = `node-${index.toString(36)}-${suffix}`
      const content = `正文-${round}-${index}`
      const image = next() < 0.2
      nodes.push(image
        ? { id, type: 'image', title, position: { x: 0, y: 0 }, width: 100, height: 100, metadata: { images: [{ id: `img-${index}`, url: `/images/${round}-${index}.png` }], primaryImageId: `img-${index}` } }
        : textNode(id, title, content))
    }
    const candidates = mentions.canvasMentionCandidates(nodes)
    if (new Set(candidates.map((item) => item.token)).size !== candidates.length) {
      failures.push(`duplicate token @ round ${round}`)
    }
    for (const item of candidates) {
      checked += 1
      const result = mentions.resolveMentionPrompt(`${item.token} `, nodes)
      if (item.type === 'text') {
        const source = nodes.find((node) => node.id === item.id)
        const expected = `【引用节点「${item.title}」】\n${source.metadata.content} `
        if (result.text !== expected || result.resolved !== 1) {
          failures.push(`text ${item.token} -> ${result.resolved} ${JSON.stringify(result.text.slice(0, 80))}`)
        }
      } else if (result.resolved !== 0 || result.text !== `${item.token} `) {
        failures.push(`image ${item.token} -> ${result.resolved} ${JSON.stringify(result.text.slice(0, 80))}`)
      }
    }
  }
  assert.deepEqual(failures.slice(0, 8), [], failures.slice(0, 8).join('\n'))
  assert.ok(checked > 1000, `expected a meaningful random scan, checked=${checked}`)
  console.log(`PERF random scan: 2000 groups, ${checked} candidates self-resolved`)
})

// ------------------------------------------------------------ performance probe
{
  const mk = (n) => Array.from({ length: n }, (_, i) => ({
    id: `node-${i.toString(36)}-${(i * 2654435761 >>> 0).toString(36)}`,
    type: i % 3 === 0 ? 'image' : 'text',
    title: `节点 ${i}`,
    position: { x: 0, y: 0 },
    width: 100,
    height: 100,
    metadata: { content: `内容 ${i}` },
  }))
  for (const n of [100, 200, 400, 800]) {
    const nodes = mk(n)
    mentions.canvasMentionCandidates(nodes, { excludeId: 'none' })
    const t0 = performance.now()
    mentions.canvasMentionCandidates(nodes, { excludeId: 'none' })
    console.log(`PERF candidates ${n}: ${(performance.now() - t0).toFixed(1)}ms`)
  }
}

console.log(`\n${passed} assertions passed`)
