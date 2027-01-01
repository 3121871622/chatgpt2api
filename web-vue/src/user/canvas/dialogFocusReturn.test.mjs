// QA256 P2-1 runnable assertions: focus returns to the opener for the Canvas
// Angle / Text / ImageInfo dialogs that are mounted with v-if and render
// AppDialog with open=true. Run from web-vue:
//   node src/user/canvas/dialogFocusReturn.test.mjs
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'
import { compileScript, compileStyle, compileTemplate, parse } from '@vue/compiler-sfc'

const here = path.dirname(fileURLToPath(import.meta.url))

const bundle = await build({
  entryPoints: [path.join(here, 'dialogFocusReturn.ts')],
  bundle: true,
  format: 'esm',
  platform: 'node',
  target: 'es2022',
  write: false,
  logLevel: 'silent',
})
const code = Buffer.from(bundle.outputFiles[0].text).toString('base64')
const { captureDialogFocusReturn, dialogFocusReturn } = await import(`data:text/javascript;base64,${code}`)

let passed = 0
async function test(name, fn) {
  await fn()
  passed += 1
  console.log(`PASS ${name}`)
}

function fakeElement(overrides = {}) {
  return {
    focused: 0,
    isConnected: true,
    tagName: 'BUTTON',
    focus() { this.focused += 1 },
    ...overrides,
  }
}

await test('without a DOM the helper is a safe no-op', async () => {
  assert.equal(typeof document, 'undefined', 'Node has no document by default')
  const handle = captureDialogFocusReturn()
  assert.equal(handle.opener, null)
  handle.restore()
  await Promise.resolve()
})

await test('capture takes the focused trigger and restore focuses it after a microtask', async () => {
  const trigger = fakeElement()
  globalThis.document = { activeElement: trigger, body: fakeElement({ tagName: 'BODY' }), querySelector: () => null }
  try {
    const handle = captureDialogFocusReturn()
    assert.equal(handle.opener, trigger)
    assert.equal(trigger.focused, 0, 'capturing does not move focus')
    handle.restore()
    assert.equal(trigger.focused, 0, 'restore is deferred until the closed modal has left the DOM')
    await Promise.resolve()
    assert.equal(trigger.focused, 1, 'opener is focused once the microtask runs')
  } finally {
    delete globalThis.document
  }
})

await test('restore is skipped when the opener was removed meanwhile', async () => {
  const trigger = fakeElement({ isConnected: false })
  globalThis.document = { activeElement: trigger, body: fakeElement({ tagName: 'BODY' }), querySelector: () => null }
  try {
    const handle = captureDialogFocusReturn()
    handle.restore()
    await Promise.resolve()
    assert.equal(trigger.focused, 0, 'a detached trigger is never focused')
  } finally {
    delete globalThis.document
  }
})

await test('restore never steals focus from another open modal', async () => {
  const trigger = fakeElement()
  globalThis.document = {
    activeElement: trigger,
    body: fakeElement({ tagName: 'BODY' }),
    querySelector: (selector) => (selector === '.up-modal' ? {} : null),
  }
  try {
    const handle = captureDialogFocusReturn()
    handle.restore()
    await Promise.resolve()
    assert.equal(trigger.focused, 0, 'another open modal keeps focus')
  } finally {
    delete globalThis.document
  }
})

await test('body / non-focusable active elements are not used as openers', async () => {
  const body = fakeElement({ tagName: 'BODY' })
  globalThis.document = { activeElement: body, body, querySelector: () => null }
  try {
    assert.equal(captureDialogFocusReturn().opener, null, 'body is ignored')
    globalThis.document.activeElement = { tagName: 'DIV' }
    assert.equal(captureDialogFocusReturn().opener, null, 'non-focusable element is ignored')
    globalThis.document.activeElement = fakeElement({ tagName: 'BUTTON' })
    assert.ok(captureDialogFocusReturn().opener, 'a real focusable trigger is captured')
  } finally {
    delete globalThis.document
  }
})

await test('dialogFocusReturn validates its opener and tolerates repeated restores', async () => {
  assert.equal(dialogFocusReturn(null).opener, null)
  assert.equal(dialogFocusReturn(undefined).opener, null)
  assert.equal(dialogFocusReturn({}).opener, null)
  const trigger = fakeElement()
  const handle = dialogFocusReturn(trigger)
  assert.equal(handle.opener, trigger)
  handle.restore()
  handle.restore()
  await Promise.resolve()
  assert.equal(trigger.focused, 2, 'each scheduled restore runs once')
})

// ---------------------------------------------------- SFC compile + contract
const componentDir = path.resolve(here, '../components/canvas')
const viewFile = path.resolve(here, '../views/CanvasWorkbenchView.vue')
const view = await readFile(viewFile, 'utf8')
const helperSource = await readFile(path.join(here, 'dialogFocusReturn.ts'), 'utf8')

assert.ok(helperSource.includes('QA256 P2-1'), 'helper documents the QA issue it fixes')
assert.ok(helperSource.includes('previousFocus') && helperSource.includes('v-if'), 'helper explains why AppDialog previousFocus never runs')
assert.equal(/from 'vue'/.test(helperSource), false, 'helper stays dependency-free')

/** Every call block of one hook signature, in source order. */
function hookBlocks(source, signature) {
  const blocks = []
  let cursor = 0
  while (true) {
    const start = source.indexOf(signature, cursor)
    if (start < 0) break
    const open = source.indexOf('{', start)
    assert.ok(open > start, `missing body for ${signature}`)
    let depth = 0
    let end = -1
    for (let index = open; index < source.length; index += 1) {
      if (source[index] === '{') depth += 1
      else if (source[index] === '}') {
        depth -= 1
        if (depth === 0) {
          end = index
          break
        }
      }
    }
    assert.ok(end > open, `unterminated ${signature}`)
    blocks.push(source.slice(start, end + 1))
    cursor = end + 1
  }
  return blocks
}

const DIALOGS = [
  {
    file: 'CanvasAngleDialog.vue',
    mount: '<CanvasAngleDialog\n      v-if="angleOpen"',
    lifecycle: ['disposed = true', 'submitRun += 1'],
    hasMounted: true,
  },
  {
    file: 'CanvasTextDialog.vue',
    mount: '<CanvasTextDialog\n      v-if="textDialogOpen"',
    lifecycle: ['disposed = true', 'submitRun += 1'],
    hasMounted: false,
  },
  {
    file: 'CanvasImageInfoDialog.vue',
    mount: '<CanvasImageInfoDialog\n      v-if="imageInfoOpen && imageInfoNode"',
    lifecycle: ['decodeRun += 1', 'copyTimer !== null'],
    hasMounted: true,
  },
]

for (const entry of DIALOGS) {
  const file = path.join(componentDir, entry.file)
  const source = await readFile(file, 'utf8')
  const { descriptor, errors } = parse(source, { filename: file })
  assert.equal(errors.length, 0, `${entry.file} parse errors:\n${errors.map(String).join('\n')}`)
  const id = 'canvas-dialog-focus-test'
  const script = compileScript(descriptor, { id })
  assert.ok(script.content.length > 0, `${entry.file} script compiles`)
  const template = compileTemplate({
    source: descriptor.template.content,
    filename: file,
    id,
    compilerOptions: { bindingMetadata: script.bindings },
  })
  assert.equal(template.errors.length, 0, `${entry.file} template errors:\n${template.errors.map(String).join('\n')}`)
  for (const style of descriptor.styles) {
    const result = compileStyle({ source: style.content, filename: file, id, scoped: style.scoped })
    assert.equal(result.errors.length, 0, `${entry.file} style errors:\n${result.errors.map(String).join('\n')}`)
  }
  console.log(`PASS ${entry.file} SFC compile`)

  assert.equal((source.match(/import \{ captureDialogFocusReturn \} from '\.\.\/\.\.\/canvas\/dialogFocusReturn'/g) || []).length, 1, `${entry.file} imports the helper once`)
  assert.equal((source.match(/captureDialogFocusReturn\(\)/g) || []).length, 1, `${entry.file} captures the opener once at setup`)
  assert.equal((source.match(/focusReturn\.restore\(\)/g) || []).length, 1, `${entry.file} restores the opener once`)
  // The wrapper keeps its existing v-if + open=true lifecycle; only focus handling is added.
  assert.ok(source.includes(':open="true"'), `${entry.file} keeps AppDialog open=true (no mount/open lifecycle rewrite)`)
  assert.ok(view.includes(entry.mount), `${entry.file} is still mounted with its original v-if condition`)

  const unmountBlocks = hookBlocks(source, 'onBeforeUnmount(')
  if (entry.file === 'CanvasImageInfoDialog.vue') {
    assert.equal(unmountBlocks.length, 2, 'ImageInfo keeps both of its unmount hooks (decode invalidation + timer cleanup)')
    assert.ok(unmountBlocks.some((body) => body.includes('decodeRun += 1')), 'decode invalidation lifecycle is untouched')
    assert.ok(unmountBlocks.some((body) => body.includes('focusReturn.restore()') && body.includes('copyTimer !== null')), 'focus restore joins the timer-cleanup unmount hook')
  } else {
    assert.equal(unmountBlocks.length, 1, `${entry.file} keeps its single unmount hook`)
    assert.ok(unmountBlocks[0].includes('focusReturn.restore()'), `${entry.file} restores focus on unmount`)
    for (const marker of entry.lifecycle) {
      assert.ok(unmountBlocks[0].includes(marker), `${entry.file} keeps existing unmount work: ${marker}`)
    }
  }
  if (entry.hasMounted) {
    assert.ok(source.includes('onMounted('), `${entry.file} keeps its onMounted work`)
    assert.ok(source.indexOf('captureDialogFocusReturn()') < source.indexOf('onMounted('), `${entry.file} captures the opener before any mount-time work runs`)
  }
  assert.ok(source.indexOf('captureDialogFocusReturn()') < source.indexOf('onBeforeUnmount('), `${entry.file} captures at setup, before unmount`)
}

console.log('PASS focus returns to the opener for Angle / Text / ImageInfo without changing their lifecycle')
console.log(`\nCanvas dialog focus-return: ${passed} helper tests + SFC contracts passed`)
