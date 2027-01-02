// Runnable assertions for web-vue/src/user/canvas/arrange.ts.
// Run from web-vue:  node src/user/canvas/arrange.test.mjs
// esbuild is already a transitive dependency (used by vite and the other canvas tests).
import assert from 'node:assert/strict'
import { build } from 'esbuild'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const bundle = await build({
  entryPoints: [path.join(here, 'arrange.ts')],
  bundle: true,
  format: 'esm',
  platform: 'node',
  target: 'es2022',
  write: false,
  logLevel: 'silent',
})
const code = Buffer.from(bundle.outputFiles[0].text).toString('base64')
const arrange = await import(`data:text/javascript;base64,${code}`)

const ALIGN_MODES = ['left', 'center-x', 'right', 'top', 'center-y', 'bottom']
const DISTRIBUTE_AXES = ['horizontal', 'vertical']

let passed = 0
function test(name, fn) {
  fn()
  passed += 1
  console.log(`PASS ${name}`)
}

function makeNode(id, x, y, width, height, extra = {}) {
  const { metadata, ...rest } = extra
  return {
    id,
    type: 'image',
    title: id,
    position: { x, y },
    width,
    height,
    metadata: { ...(metadata || {}) },
    ...rest,
  }
}

function groupNode(id, x, y, width, height, extra = {}) {
  return makeNode(id, x, y, width, height, { ...extra, type: 'group' })
}

function deepFreeze(value) {
  if (value && typeof value === 'object' && !Object.isFrozen(value)) {
    Object.freeze(value)
    for (const key of Object.keys(value)) deepFreeze(value[key])
  }
  return value
}

function finalPositions(nodes, plan) {
  const positions = Object.fromEntries(nodes.map((node) => [node.id, { x: node.position.x, y: node.position.y }]))
  for (const move of plan.moves) positions[move.id] = { x: move.x, y: move.y }
  return positions
}

function box(node, position) {
  return { x: position.x, y: position.y, width: node.width, height: node.height }
}

// -------------------------------------------------------------- alignment
function baseAlignNodes() {
  return [
    makeNode('a', 0, 0, 100, 40),
    makeNode('b', 250, 120, 160, 100),
    makeNode('c', 80, 300, 60, 80),
  ]
}

test('align: six modes align the correct edge/centre and leave the other axis alone', () => {
  // Bounds: x [0, 410] centre 205; y [0, 380] centre 190.
  const expected = {
    left: {
      positions: { a: { x: 0, y: 0 }, b: { x: 0, y: 120 }, c: { x: 0, y: 300 } },
      moves: [{ id: 'b', x: 0, y: 120 }, { id: 'c', x: 0, y: 300 }],
    },
    'center-x': {
      positions: { a: { x: 155, y: 0 }, b: { x: 125, y: 120 }, c: { x: 175, y: 300 } },
      moves: [{ id: 'a', x: 155, y: 0 }, { id: 'b', x: 125, y: 120 }, { id: 'c', x: 175, y: 300 }],
    },
    right: {
      positions: { a: { x: 310, y: 0 }, b: { x: 250, y: 120 }, c: { x: 350, y: 300 } },
      moves: [{ id: 'a', x: 310, y: 0 }, { id: 'c', x: 350, y: 300 }],
    },
    top: {
      positions: { a: { x: 0, y: 0 }, b: { x: 250, y: 0 }, c: { x: 80, y: 0 } },
      moves: [{ id: 'b', x: 250, y: 0 }, { id: 'c', x: 80, y: 0 }],
    },
    'center-y': {
      positions: { a: { x: 0, y: 170 }, b: { x: 250, y: 140 }, c: { x: 80, y: 150 } },
      moves: [{ id: 'a', x: 0, y: 170 }, { id: 'b', x: 250, y: 140 }, { id: 'c', x: 80, y: 150 }],
    },
    bottom: {
      positions: { a: { x: 0, y: 340 }, b: { x: 250, y: 280 }, c: { x: 80, y: 300 } },
      moves: [{ id: 'a', x: 0, y: 340 }, { id: 'b', x: 250, y: 280 }],
    },
  }
  for (const mode of ALIGN_MODES) {
    const nodes = baseAlignNodes()
    const plan = arrange.alignNodes(nodes, ['a', 'b', 'c'], mode)
    const want = expected[mode]
    assert.deepEqual(plan.unitIds, ['a', 'b', 'c'], `${mode} unitIds`)
    assert.deepEqual(finalPositions(nodes, plan), want.positions, `${mode} final positions`)
    assert.deepEqual(plan.moves, want.moves, `${mode} moves are minimal and in document order`)
    assert.equal(plan.changed, true, `${mode} changed`)
    const finals = want.positions
    if (mode === 'left') assert.deepEqual([finals.a.x, finals.b.x, finals.c.x], [0, 0, 0])
    if (mode === 'center-x') assert.deepEqual([0, 1, 2].map((i) => finals[['a', 'b', 'c'][i]].x + nodes[i].width / 2), [205, 205, 205])
    if (mode === 'right') assert.deepEqual([0, 1, 2].map((i) => finals[['a', 'b', 'c'][i]].x + nodes[i].width), [410, 410, 410])
    if (mode === 'top') assert.deepEqual([finals.a.y, finals.b.y, finals.c.y], [0, 0, 0])
    if (mode === 'center-y') assert.deepEqual([0, 1, 2].map((i) => finals[['a', 'b', 'c'][i]].y + nodes[i].height / 2), [190, 190, 190])
    if (mode === 'bottom') assert.deepEqual([0, 1, 2].map((i) => finals[['a', 'b', 'c'][i]].y + nodes[i].height), [380, 380, 380])
  }
})

test('align: already aligned nodes produce no moves and changed=false (no history)', () => {
  const sameLeft = [makeNode('a', 12, 30, 100, 40), makeNode('b', 12, 200, 60, 80)]
  const leftPlan = arrange.alignNodes(sameLeft, ['a', 'b'], 'left')
  assert.equal(leftPlan.changed, false, 'left changed')
  assert.deepEqual(leftPlan.moves, [], 'left moves')
  assert.deepEqual(leftPlan.unitIds, ['a', 'b'], 'left units still counted for the UI')
  const sameTop = [makeNode('a', 12, 30, 100, 40), makeNode('b', 200, 30, 60, 80)]
  const topPlan = arrange.alignNodes(sameTop, ['a', 'b'], 'top')
  assert.equal(topPlan.changed, false, 'top changed')
  assert.deepEqual(topPlan.moves, [], 'top moves')
  assert.deepEqual(topPlan.unitIds, ['a', 'b'], 'top units still counted for the UI')
  const sameRight = [makeNode('a', 0, 0, 100, 40), makeNode('b', 50, 80, 50, 40)]
  assert.deepEqual(arrange.alignNodes(sameRight, ['a', 'b'], 'right'), {
    unitIds: ['a', 'b'], moves: [], changed: false,
  })
  const sameBottom = [makeNode('a', 0, 0, 100, 40), makeNode('b', 200, -10, 70, 50)]
  assert.deepEqual(arrange.alignNodes(sameBottom, ['a', 'b'], 'bottom'), {
    unitIds: ['a', 'b'], moves: [], changed: false,
  })
})

test('align: fewer than two top-level units is a no-op', () => {
  const nodes = baseAlignNodes()
  for (const selection of [[], ['a'], ['missing'], ['a', 'missing'], ['a', 'a']]) {
    for (const mode of ALIGN_MODES) {
      const plan = arrange.alignNodes(nodes, selection, mode)
      assert.deepEqual(plan.moves, [], `${mode} / ${selection.join(',')} moves`)
      assert.equal(plan.changed, false, `${mode} / ${selection.join(',')} changed`)
      assert.ok(plan.unitIds.length < 2, `${mode} / ${selection.join(',')} unit count`)
    }
  }
  assert.deepEqual(arrange.alignNodes(nodes, [], 'left'), { unitIds: [], moves: [], changed: false })
  assert.deepEqual(arrange.alignNodes(nodes, ['a'], 'left'), { unitIds: ['a'], moves: [], changed: false })
  assert.deepEqual(arrange.alignNodes(nodes, ['a', 'missing'], 'left'), { unitIds: ['a'], moves: [], changed: false })
})

test('align: centres use the selection bounding box, not the first node or average centre', () => {
  const nodes = [makeNode('wide', 200, 0, 300, 50), makeNode('narrow', 0, 100, 100, 50)]
  const plan = arrange.alignNodes(nodes, ['wide', 'narrow'], 'center-x')
  // Bounds x [0, 500] -> centre 250: narrow x=200, wide x=100 (a naive
  // "align to first node" or average-centre implementation gives other values).
  assert.deepEqual(finalPositions(nodes, plan), {
    wide: { x: 100, y: 0 },
    narrow: { x: 200, y: 100 },
  })
  assert.deepEqual(plan.moves, [{ id: 'wide', x: 100, y: 0 }, { id: 'narrow', x: 200, y: 100 }])
  const vertical = arrange.alignNodes([makeNode('tall', 0, 100, 50, 300), makeNode('short', 100, 0, 50, 100)], ['tall', 'short'], 'center-y')
  // Bounds y [0, 400] -> centre 200: short y=150, tall y=50.
  assert.deepEqual(finalPositions([makeNode('tall', 0, 100, 50, 300), makeNode('short', 100, 0, 50, 100)], vertical), {
    tall: { x: 0, y: 50 },
    short: { x: 100, y: 150 },
  })
})

test('align: snaps to whole pixels and keeps negative coordinates (never clamps to 0)', () => {
  // Bounds: x [-10.4, 169.8] centre 79.7; y [-20.6, 70.2] centre 24.8.
  const nodes = [
    makeNode('a', -10.4, -20.6, 100, 50),
    makeNode('b', 49.8, 30.2, 120, 40),
    makeNode('c', 0.2, -7.2, 80, 60),
  ]
  const expected = {
    left: { a: { x: -10, y: -20.6 }, b: { x: -10, y: 30.2 }, c: { x: -10, y: -7.2 } },
    'center-x': { a: { x: 30, y: -20.6 }, b: { x: 20, y: 30.2 }, c: { x: 40, y: -7.2 } },
    right: { a: { x: 70, y: -20.6 }, b: { x: 50, y: 30.2 }, c: { x: 90, y: -7.2 } },
    top: { a: { x: -10.4, y: -21 }, b: { x: 49.8, y: -21 }, c: { x: 0.2, y: -21 } },
    'center-y': { a: { x: -10.4, y: 0 }, b: { x: 49.8, y: 5 }, c: { x: 0.2, y: -5 } },
    bottom: { a: { x: -10.4, y: 20 }, b: { x: 49.8, y: 30 }, c: { x: 0.2, y: 10 } },
  }
  for (const mode of ALIGN_MODES) {
    const plan = arrange.alignNodes(nodes, ['a', 'b', 'c'], mode)
    assert.deepEqual(finalPositions(nodes, plan), expected[mode], `${mode} rounding / negative coordinates`)
    for (const move of plan.moves) {
      const movedAxes = mode === 'left' || mode === 'center-x' || mode === 'right' ? ['x'] : ['y']
      for (const axis of movedAxes) {
        assert.ok(Number.isInteger(move[axis]), `${mode} ${move.id}.${axis} is an integer`)
        assert.equal(Object.is(move[axis], -0), false, `${mode} ${move.id}.${axis} is not -0`)
      }
    }
  }
})

// ------------------------------------------------------------- distribution
test('distribute horizontal: equal gaps for mixed widths, first and last stay pinned', () => {
  // Sorted: first(0,w100) -> a(300,w60) -> b(520,w140) -> last(900,w100).
  // Span 1000, boxes 400, free 600 -> gap 200; a stays at 300, b moves 520 -> 560.
  const nodes = [
    makeNode('b', 520, 40, 140, 80),
    makeNode('last', 900, 10, 100, 50),
    makeNode('first', 0, 0, 100, 60),
    makeNode('a', 300, 90, 60, 70),
  ]
  const plan = arrange.distributeNodes(nodes, ['last', 'b', 'first', 'a'], 'horizontal')
  assert.deepEqual(plan.unitIds, ['b', 'last', 'first', 'a'], 'unitIds keep document order')
  assert.deepEqual(plan.moves, [{ id: 'b', x: 560, y: 40 }], 'only the middle node that was out of place moves')
  assert.equal(plan.changed, true)
  assert.deepEqual(finalPositions(nodes, plan), {
    b: { x: 560, y: 40 },
    last: { x: 900, y: 10 },
    first: { x: 0, y: 0 },
    a: { x: 300, y: 90 },
  })
  const ordered = [nodes[2], nodes[3], nodes[0], nodes[1]].map((node) => box(node, finalPositions(nodes, plan)[node.id]))
  const gaps = [ordered[1].x - (ordered[0].x + ordered[0].width), ordered[2].x - (ordered[1].x + ordered[1].width), ordered[3].x - (ordered[2].x + ordered[2].width)]
  assert.deepEqual(gaps, [200, 200, 200], 'mixed widths still get identical gaps')
  assert.equal(ordered[0].x, 0, 'first stays pinned')
  assert.equal(ordered[3].x, 900, 'last stays pinned')
})

test('distribute vertical: equal gaps for mixed heights, x is untouched, first/last pinned', () => {
  // Sorted: top(0,h80) -> a(200,h120) -> b(500,h40) -> bottom(900,h60).
  // Span 960, boxes 300, free 660 -> gap 220: a 300, b 640.
  const nodes = [
    makeNode('b', 170, 500, 90, 40),
    makeNode('a', 30, 200, 60, 120),
    makeNode('bottom', 80, 900, 100, 60),
    makeNode('top', 0, 0, 50, 80),
  ]
  const plan = arrange.distributeNodes(nodes, ['top', 'bottom', 'a', 'b'], 'vertical')
  assert.deepEqual(plan.moves, [
    { id: 'b', x: 170, y: 640 },
    { id: 'a', x: 30, y: 300 },
  ], 'moves follow document order, not the selection or sorted order')
  const finals = finalPositions(nodes, plan)
  assert.deepEqual(finals, {
    b: { x: 170, y: 640 },
    a: { x: 30, y: 300 },
    bottom: { x: 80, y: 900 },
    top: { x: 0, y: 0 },
  })
  assert.deepEqual([finals.a.x, finals.b.x], [30, 170], 'orthogonal x untouched')
  // top 0..80, a 300..420, b 640..680, bottom 900..960 -> three gaps of 220.
  assert.deepEqual([
    finals.a.y - (finals.top.y + 80),
    finals.b.y - (finals.a.y + 120),
    finals.bottom.y - (finals.b.y + 40),
  ], [220, 220, 220])
})

test('distribute: fractional ideal gap snaps middle positions to whole pixels with first/last pinned', () => {
  // Sorted: first(0,w100) -> a(250,w160) -> b(600,w120) -> last(1000,w80).
  // Span 1080, boxes 460, free 620 -> ideal gap 206.666...:
  // a = round(100 + 206.666...) = 307, b = round(100 + 206.666... + 160 + 206.666...) = 673.
  const nodes = [
    makeNode('mid-b', 600, 0, 120, 50),
    makeNode('mid-a', 250, 0, 160, 50),
    makeNode('first', 0, 0, 100, 50),
    makeNode('last', 1000, 0, 80, 50),
  ]
  const plan = arrange.distributeNodes(nodes, ['mid-a', 'mid-b', 'first', 'last'], 'horizontal')
  assert.deepEqual(plan.moves, [
    { id: 'mid-b', x: 673, y: 0 },
    { id: 'mid-a', x: 307, y: 0 },
  ])
  for (const move of plan.moves) assert.ok(Number.isInteger(move.x))
  const finals = finalPositions(nodes, plan)
  assert.equal(finals.first.x, 0, 'first pinned exactly')
  assert.equal(finals.last.x, 1000, 'last pinned exactly')
  const gaps = [307 - 100, 673 - (307 + 160), 1000 - (673 + 120)]
  assert.deepEqual(gaps, [207, 206, 207], 'pixel snapping changes each gap by at most 1px')
  assert.ok(Math.max(...gaps) - Math.min(...gaps) <= 1)
})

test('distribute: tied start positions keep document order for which nodes are first/middle/last', () => {
  // All selected, document order a, b, c, d: a and b tie at x=0, c and d tie
  // at x=400. Stable order is a(first, pinned), b, c, d(last, pinned).
  const nodes = [
    makeNode('a', 0, 0, 100, 40),
    makeNode('b', 0, 60, 100, 40),
    makeNode('c', 400, 120, 100, 40),
    makeNode('d', 400, 180, 100, 40),
  ]
  const plan = arrange.distributeNodes(nodes, ['d', 'c', 'b', 'a'], 'horizontal')
  assert.deepEqual(plan.moves, [
    { id: 'b', x: 133, y: 60 },
    { id: 'c', x: 267, y: 120 },
  ])
  assert.deepEqual(finalPositions(nodes, plan), {
    a: { x: 0, y: 0 },
    b: { x: 133, y: 60 },
    c: { x: 267, y: 120 },
    d: { x: 400, y: 180 },
  })
  // Re-running with another selection order must not change the plan.
  assert.deepEqual(
    arrange.distributeNodes(nodes, ['a', 'b', 'c', 'd'], 'horizontal'),
    plan,
  )

  const vertical = [
    makeNode('p', 0, 0, 50, 100),
    makeNode('q', 60, 0, 50, 100),
    makeNode('r', 120, 300, 50, 100),
  ]
  const verticalPlan = arrange.distributeNodes(vertical, ['r', 'q', 'p'], 'vertical')
  assert.deepEqual(verticalPlan.moves, [{ id: 'q', x: 60, y: 150 }], 'vertical ties also keep document order')
  assert.deepEqual(finalPositions(vertical, verticalPlan), {
    p: { x: 0, y: 0 },
    q: { x: 60, y: 150 },
    r: { x: 120, y: 300 },
  })
})

test('distribute: fewer than three units and already-even spacing remain no-ops without a blocked reason', () => {
  const two = [makeNode('a', 0, 0, 100, 50), makeNode('b', 500, 0, 100, 50)]
  for (const axis of DISTRIBUTE_AXES) {
    const plan = arrange.distributeNodes(two, ['a', 'b'], axis)
    assert.deepEqual(plan, { unitIds: ['a', 'b'], moves: [], changed: false })
    assert.equal(Object.hasOwn(plan, 'blockedReason'), false, `${axis}: too few units never carries a blocked reason`)
    assert.deepEqual(arrange.distributeNodes(two, ['a'], axis).moves, [])
    assert.deepEqual(arrange.distributeNodes(two, [], axis).moves, [])
  }
  const even = [makeNode('a', 0, 0, 100, 50), makeNode('b', 200, 0, 100, 50), makeNode('c', 400, 0, 100, 50)]
  const evenPlan = arrange.distributeNodes(even, ['a', 'b', 'c'], 'horizontal')
  assert.deepEqual(evenPlan, {
    unitIds: ['a', 'b', 'c'], moves: [], changed: false,
  })
  assert.equal(Object.hasOwn(evenPlan, 'blockedReason'), false, 'already evenly spaced is not an error/block')
  const evenVertical = [makeNode('a', 0, 0, 50, 100), makeNode('b', 0, 200, 50, 100), makeNode('c', 0, 400, 50, 100)]
  const evenVerticalPlan = arrange.distributeNodes(evenVertical, ['a', 'b', 'c'], 'vertical')
  assert.deepEqual(evenVerticalPlan, {
    unitIds: ['a', 'b', 'c'], moves: [], changed: false,
  })
  assert.equal(Object.hasOwn(evenVerticalPlan, 'blockedReason'), false, 'already evenly spaced vertically is not blocked')
})

test('distribute: identical overlapping positions are refused with insufficient-space', () => {
  for (const axis of DISTRIBUTE_AXES) {
    const same = [makeNode('a', 50, 50, 100, 100), makeNode('b', 50, 50, 100, 100), makeNode('c', 50, 50, 100, 100)]
    const plan = arrange.distributeNodes(same, ['a', 'b', 'c'], axis)
    assert.deepEqual(plan, {
      unitIds: ['a', 'b', 'c'],
      moves: [],
      changed: false,
      blockedReason: 'insufficient-space',
    }, `${axis}: overlapping identical boxes are no longer silently treated as arranged`)
  }
})

test('distribute QA258-1: 500/50/10 overlapping widths are refused and mid never crosses last', () => {
  // QA258 reproduction: first x=0 w=500, mid x=100 w=50, last x=200 w=10.
  // Old behaviour moved mid to x=325 (beyond last at 200) with unequal gaps.
  const nodes = [
    makeNode('first', 0, 0, 500, 80),
    makeNode('mid', 100, 20, 50, 60),
    makeNode('last', 200, 40, 10, 40),
  ]
  const before = JSON.stringify(nodes)
  const plan = arrange.distributeNodes(nodes, ['first', 'mid', 'last'], 'horizontal')
  assert.deepEqual(plan, {
    unitIds: ['first', 'mid', 'last'],
    moves: [],
    changed: false,
    blockedReason: 'insufficient-space',
  })
  const finals = finalPositions(nodes, plan)
  assert.deepEqual(finals, {
    first: { x: 0, y: 0 },
    mid: { x: 100, y: 20 },
    last: { x: 200, y: 40 },
  }, 'first, middle and last stay exactly where they were')
  assert.ok(finals.mid.x <= finals.last.x, 'mid is not pushed past last')
  assert.ok(finals.mid.x + 50 <= finals.last.x, 'the old mid spans 325..375; it must now stay before last at 200')
  assert.equal(JSON.stringify(nodes), before, 'the refused batch does not mutate inputs')
})

test('distribute QA258-2: 1000/50/50 large-first overlap is a no-op (icons are not pushed to 925)', () => {
  // QA258 everyday reproduction: a large base image plus two small icons:
  // first x=0 w=1000, mid x=800 w=50, last x=900 w=50. Negative free space
  // used to move mid to x=925, beyond last at x=900.
  const nodes = [
    makeNode('first', 0, 0, 1000, 200),
    makeNode('mid', 800, 50, 50, 50),
    makeNode('last', 900, 80, 50, 50),
  ]
  const plan = arrange.distributeNodes(nodes, ['first', 'mid', 'last'], 'horizontal')
  assert.deepEqual(plan, {
    unitIds: ['first', 'mid', 'last'],
    moves: [],
    changed: false,
    blockedReason: 'insufficient-space',
  })
  const finals = finalPositions(nodes, plan)
  assert.deepEqual(finals, {
    first: { x: 0, y: 0 },
    mid: { x: 800, y: 50 },
    last: { x: 900, y: 80 },
  })
  assert.ok(finals.mid.x <= finals.last.x, 'mid stays before last (old x=925 > 900)')
  assert.ok(finals.mid.x + 50 <= finals.last.x, 'mid stays entirely before last')
})

test('distribute blocked: overlapping selections leave group children and both axes untouched', () => {
  const nodes = [
    makeNode('first', 0, 0, 300, 300),
    groupNode('gMid', 100, 100, 80, 60),
    makeNode('c1', 110, 110, 40, 30, { metadata: { groupId: 'gMid' } }),
    makeNode('last', 150, 200, 20, 20),
  ]
  const before = JSON.stringify(nodes)
  // Horizontal: x-sorted first(0,w300), gMid(100,w80), last(150,w20); span end 170, boxes 400 -> gap -115.
  const horizontal = arrange.distributeNodes(nodes, ['first', 'gMid', 'last'], 'horizontal')
  assert.deepEqual(horizontal, {
    unitIds: ['first', 'gMid', 'last'], moves: [], changed: false, blockedReason: 'insufficient-space',
  })
  // Vertical: y-sorted first(0,h300), gMid(100,h60), last(200,h20); span end 220, boxes 380 -> gap -80.
  const vertical = arrange.distributeNodes(nodes, ['first', 'gMid', 'last'], 'vertical')
  assert.deepEqual(vertical, {
    unitIds: ['first', 'gMid', 'last'], moves: [], changed: false, blockedReason: 'insufficient-space',
  })
  assert.equal(horizontal.moves.some((move) => move.id === 'c1'), false, 'horizontal block does not enqueue the group child')
  assert.equal(vertical.moves.some((move) => move.id === 'c1'), false, 'vertical block does not enqueue the group child')
  assert.equal(JSON.stringify(nodes), before, 'group child, group and both extremes stay put')
})

test('distribute boundary: zero free space (gap=0) still distributes; only negative free space is blocked', () => {
  // first x=0 w=150, mid x=50 w=75, last x=225 w=75: span end 300, boxes 300, gap=0.
  // mid target = 0 + 150 + 0 = 150; last starts at 150 + 75 + 0 = 225.
  const nodes = [
    makeNode('last', 225, 0, 75, 60),
    makeNode('mid', 50, 20, 75, 60),
    makeNode('first', 0, 0, 150, 60),
  ]
  const plan = arrange.distributeNodes(nodes, ['first', 'mid', 'last'], 'horizontal')
  assert.equal(Object.hasOwn(plan, 'blockedReason'), false, 'gap=0 is allowed and carries no blocked reason')
  assert.deepEqual(plan, {
    unitIds: ['last', 'mid', 'first'],
    moves: [{ id: 'mid', x: 150, y: 20 }],
    changed: true,
  })
  const finals = finalPositions(nodes, plan)
  assert.deepEqual(finalPositions(nodes, plan), {
    last: { x: 225, y: 0 },
    mid: { x: 150, y: 20 },
    first: { x: 0, y: 0 },
  })
  assert.equal(finals.mid.x - (finals.first.x + 150), 0, 'first gap is zero')
  assert.equal(finals.last.x - (finals.mid.x + 75), 0, 'second gap is zero')
  // Shrinking the last end edge by 1px makes the free space negative (-1/2 gap):
  // the same selection must now be refused rather than moving mid.
  const overlap = [
    makeNode('last', 224, 0, 75, 60),
    makeNode('mid', 50, 20, 75, 60),
    makeNode('first', 0, 0, 150, 60),
  ]
  assert.deepEqual(arrange.distributeNodes(overlap, ['first', 'mid', 'last'], 'horizontal'), {
    unitIds: ['last', 'mid', 'first'],
    moves: [],
    changed: false,
    blockedReason: 'insufficient-space',
  })
})

test('distribute: non-overlapping wide-first selection still distributes with equal gaps', () => {
  // first x=0 w=500, mid x=700 w=50, last x=1200 w=10:
  // span 1210, boxes 560, free 650, gap 325 -> mid = 0 + 500 + 325 = 825;
  // last starts at 825 + 50 + 325 = 1200. A wide first box alone is not a block.
  const nodes = [
    makeNode('first', 0, 0, 500, 80),
    makeNode('mid', 700, 20, 50, 60),
    makeNode('last', 1200, 40, 10, 40),
  ]
  const plan = arrange.distributeNodes(nodes, ['first', 'mid', 'last'], 'horizontal')
  assert.equal(Object.hasOwn(plan, 'blockedReason'), false)
  assert.deepEqual(plan, {
    unitIds: ['first', 'mid', 'last'],
    moves: [{ id: 'mid', x: 825, y: 20 }],
    changed: true,
  })
  const finals = finalPositions(nodes, plan)
  assert.equal(finals.first.x, 0, 'first pinned')
  assert.equal(finals.last.x, 1200, 'last pinned')
  assert.equal(finals.mid.x - (finals.first.x + 500), 325, 'gap 1')
  assert.equal(finals.last.x - (finals.mid.x + 50), 325, 'gap 2')
})

test('blocked reason is not present on align plans or normal no-op plans', () => {
  assert.equal(Object.hasOwn(arrange.alignNodes(baseAlignNodes(), ['a', 'b', 'c'], 'left'), 'blockedReason'), false)
  assert.equal(Object.hasOwn(arrange.alignNodes(baseAlignNodes(), ['a'], 'left'), 'blockedReason'), false)
  const two = [makeNode('a', 0, 0, 100, 50), makeNode('b', 500, 0, 100, 50)]
  assert.equal(Object.hasOwn(arrange.distributeNodes(two, ['a', 'b'], 'horizontal'), 'blockedReason'), false)
})

test('distribute: handles negative coordinates and does not clamp them', () => {
  const nodes = [
    makeNode('first', -400, 0, 100, 50),
    makeNode('mid', -50, 0, 100, 50),
    makeNode('last', 200, 0, 100, 50),
  ]
  // Span 700, boxes 300, free 400 -> gap 200; mid = -400 + 100 + 200 = -100.
  const plan = arrange.distributeNodes(nodes, ['first', 'mid', 'last'], 'horizontal')
  assert.deepEqual(plan.moves, [{ id: 'mid', x: -100, y: 0 }])
  assert.deepEqual(finalPositions(nodes, plan), {
    first: { x: -400, y: 0 },
    mid: { x: -100, y: 0 },
    last: { x: 200, y: 0 },
  })
})

// ------------------------------------------------------------------- groups
function groupBundle() {
  return [
    makeNode('other', 0, 0, 100, 50),
    groupNode('g', 200, 100, 340, 220),
    makeNode('c1', 220, 120, 100, 80, { metadata: { groupId: 'g', content: 'keep me' } }),
    makeNode('c2', 350, 160, 80, 60, { metadata: { groupId: 'g' }, type: 'text' }),
  ]
}

test('group: a selected group carries its children with unchanged relative coordinates', () => {
  // align left with `other`: minX=0 -> group moves -200; children move -200.
  const nodes = groupBundle()
  const before = JSON.parse(JSON.stringify(nodes))
  const plan = arrange.alignNodes(nodes, ['other', 'g'], 'left')
  assert.deepEqual(plan.unitIds, ['other', 'g'], 'only top-level selected nodes are units')
  assert.deepEqual(plan.moves, [
    { id: 'g', x: 0, y: 100 },
    { id: 'c1', x: 20, y: 120 },
    { id: 'c2', x: 150, y: 160 },
  ], 'children are appended by the group offset in document order')
  const finals = finalPositions(nodes, plan)
  assert.deepEqual(finals.other, { x: 0, y: 0 })
  assert.equal(finals.c1.x - finals.g.x, before[2].position.x - before[1].position.x)
  assert.equal(finals.c1.y - finals.g.y, before[2].position.y - before[1].position.y)
  assert.equal(finals.c2.x - finals.g.x, before[3].position.x - before[1].position.x)
  assert.equal(finals.c2.y - finals.g.y, before[3].position.y - before[1].position.y)
  assert.equal(plan.changed, true)
})

test('group: vertical alignment and centre alignment move the whole group together', () => {
  // top with `other`: minY=0 -> group dy=-100, children dy=-100.
  const nodes = groupBundle()
  const topPlan = arrange.alignNodes(nodes, ['g', 'other'], 'top')
  assert.deepEqual(topPlan.moves, [
    { id: 'g', x: 200, y: 0 },
    { id: 'c1', x: 220, y: 20 },
    { id: 'c2', x: 350, y: 60 },
  ])
  // center-x with `other`: bounds x [0, 540] -> centre 270.
  // other: x=220; group: x=round(270 - 170)=100 -> dx=-100; children dx=-100.
  const centerNodes = groupBundle()
  const centerPlan = arrange.alignNodes(centerNodes, ['g', 'other'], 'center-x')
  assert.deepEqual(centerPlan.moves, [
    { id: 'other', x: 220, y: 0 },
    { id: 'g', x: 100, y: 100 },
    { id: 'c1', x: 120, y: 120 },
    { id: 'c2', x: 250, y: 160 },
  ])
  const finals = finalPositions(centerNodes, centerPlan)
  assert.deepEqual(finals.other, { x: 220, y: 0 })
  assert.equal(finals.c1.x - finals.g.x, 20)
  assert.equal(finals.c2.x - finals.g.x, 150)
})

test('group: children are never arranged on their own, even when selected with top-level nodes', () => {
  const nodes = groupBundle()
  // Only children selected -> no eligible units.
  for (const selection of [['c1'], ['c1', 'c2'], ['c1', 'missing']]) {
    assert.deepEqual(arrange.alignNodes(nodes, selection, 'left'), { unitIds: [], moves: [], changed: false })
    assert.deepEqual(arrange.distributeNodes(nodes, selection, 'horizontal'), { unitIds: [], moves: [], changed: false })
  }
  // One top-level node + children -> still only one unit, so align is a no-op.
  assert.deepEqual(arrange.alignNodes(nodes, ['other', 'c1'], 'left'), { unitIds: ['other'], moves: [], changed: false })
  assert.deepEqual(arrange.alignNodes(nodes, ['other', 'c1', 'c2'], 'left'), { unitIds: ['other'], moves: [], changed: false })
  // Two top-level nodes + children: only the two top-level nodes move; the
  // group and its children stay exactly where they were.
  const extra = [...nodes, makeNode('other2', 600, 40, 120, 60)]
  const plan = arrange.alignNodes(extra, ['other', 'other2', 'c1', 'c2'], 'left')
  assert.deepEqual(plan.unitIds, ['other', 'other2'])
  assert.deepEqual(plan.moves, [{ id: 'other2', x: 0, y: 40 }])
  const finals = finalPositions(extra, plan)
  assert.deepEqual(finals.g, { x: 200, y: 100 })
  assert.deepEqual(finals.c1, { x: 220, y: 120 })
  assert.deepEqual(finals.c2, { x: 350, y: 160 })
  // With three top-level nodes selected, distribution ignores selected children too.
  const dist = arrange.distributeNodes(extra, ['other', 'other2', 'g', 'c1'], 'horizontal')
  assert.deepEqual(dist.unitIds, ['other', 'g', 'other2'])
})

test('group: distribution moves a middle group with its children and leaves both extremes fixed', () => {
  const nodes = [
    makeNode('left', 0, 0, 100, 100),
    groupNode('gMid', 400, 0, 200, 200),
    makeNode('c1', 420, 20, 80, 60, { metadata: { groupId: 'gMid' } }),
    groupNode('rightG', 1000, 0, 100, 100),
    makeNode('rc', 1020, 20, 60, 40, { metadata: { groupId: 'rightG' } }),
  ]
  const plan = arrange.distributeNodes(nodes, ['left', 'gMid', 'rightG'], 'horizontal')
  // Span 1100, boxes 100+200+100=400, free 700 -> gap 350; gMid x = 100+350 = 450.
  assert.deepEqual(plan.moves, [
    { id: 'gMid', x: 450, y: 0 },
    { id: 'c1', x: 470, y: 20 },
  ])
  const finals = finalPositions(nodes, plan)
  assert.deepEqual(finals.left, { x: 0, y: 0 })
  assert.deepEqual(finals.rightG, { x: 1000, y: 0 }, 'last group is pinned')
  assert.deepEqual(finals.rc, { x: 1020, y: 20 }, 'children of the pinned last group do not move')
  assert.equal(finals.c1.x - finals.gMid.x, 20)
  assert.equal(finals.c1.y - finals.gMid.y, 20)
})

test('group: vertical distribution moves the middle group and its child on y only', () => {
  const nodes = [
    makeNode('top', 0, 0, 80, 100),
    groupNode('gMid', 200, 300, 160, 100),
    makeNode('c1', 220, 320, 100, 60, { metadata: { groupId: 'gMid' } }),
    makeNode('bottom', 400, 800, 80, 100),
  ]
  // Span 900, boxes 100+100+100=300, free 600 -> gap 300; gMid y = 100+300 = 400.
  const plan = arrange.distributeNodes(nodes, ['top', 'gMid', 'bottom'], 'vertical')
  assert.deepEqual(plan.moves, [
    { id: 'gMid', x: 200, y: 400 },
    { id: 'c1', x: 220, y: 420 },
  ])
  const finals = finalPositions(nodes, plan)
  assert.deepEqual(finals.top, { x: 0, y: 0 })
  assert.deepEqual(finals.bottom, { x: 400, y: 800 })
  assert.equal(finals.c1.x - finals.gMid.x, 20)
  assert.equal(finals.c1.y - finals.gMid.y, 20)
})

test('group: nested groups follow recursively; dangling/self/cyclic groupIds cannot loop', () => {
  const nested = [
    makeNode('other', 0, 0, 50, 50),
    groupNode('outer', 100, 100, 400, 300),
    groupNode('inner', 150, 150, 200, 150, { metadata: { groupId: 'outer' } }),
    makeNode('leaf', 180, 170, 60, 40, { metadata: { groupId: 'inner' } }),
  ]
  const plan = arrange.alignNodes(nested, ['other', 'outer'], 'left')
  assert.deepEqual(plan.unitIds, ['other', 'outer'])
  assert.deepEqual(plan.moves, [
    { id: 'outer', x: 0, y: 100 },
    { id: 'inner', x: 50, y: 150 },
    { id: 'leaf', x: 80, y: 170 },
  ])
  // "leaf" is reachable through outer -> inner; each nested node moves once.
  assert.deepEqual([plan.moves.filter((move) => move.id === 'leaf').length], [1])

  // Mutual references: both groups are members of an existing group, so neither
  // is a top-level unit; arrangeableNodeIds must terminate with [].
  const cyclic = [
    groupNode('ga', 0, 0, 100, 100, { metadata: { groupId: 'gb' } }),
    groupNode('gb', 200, 0, 100, 100, { metadata: { groupId: 'ga' } }),
  ]
  assert.deepEqual(arrange.arrangeableNodeIds(cyclic, ['ga', 'gb']), [])
  assert.deepEqual(arrange.alignNodes(cyclic, ['ga', 'gb'], 'left'), { unitIds: [], moves: [], changed: false })

  // Self reference and a dangling groupId are not memberships: the node stays a
  // top-level unit and a self-referencing group never enqueues itself.
  const selfRef = [
    groupNode('selfg', 300, 300, 100, 100, { metadata: { groupId: 'selfg' } }),
    makeNode('dangling', 500, 0, 100, 50, { metadata: { groupId: 'ghost' } }),
  ]
  assert.deepEqual(arrange.arrangeableNodeIds(selfRef, ['selfg', 'dangling']), ['selfg', 'dangling'])
  assert.deepEqual(arrange.alignNodes(selfRef, ['selfg', 'dangling'], 'left').moves, [
    { id: 'dangling', x: 300, y: 0 },
  ], 'the self-referencing group aligns (already at x=300) without enqueueing itself as a child')
})

test('group: arrangeableNodeIds lists only top-level selected units in document order', () => {
  const nodes = [
    makeNode('c1', 0, 0, 50, 50, { metadata: { groupId: 'g' } }),
    makeNode('other', 0, 0, 50, 50),
    groupNode('g', 100, 100, 300, 200),
    makeNode('other2', 600, 0, 50, 50),
    makeNode('c2', 120, 120, 50, 50, { metadata: { groupId: 'g' } }),
  ]
  assert.deepEqual(arrange.arrangeableNodeIds(nodes, ['c1', 'other', 'g', 'other2', 'c2']), ['other', 'g', 'other2'])
  assert.deepEqual(arrange.arrangeableNodeIds(nodes, ['c1', 'c2']), [])
  assert.deepEqual(arrange.arrangeableNodeIds(nodes, ['g', 'g', 'missing']), ['g'])
  assert.deepEqual(arrange.arrangeableNodeIds([], ['a']), [])
})

// ------------------------------------------------------------------- purity
test('purity: inputs are never mutated and parentId/metadata/connections-facing data stay intact', () => {
  const nodes = groupBundle().map((node, index) => ({
    ...node,
    parentId: index === 0 ? 'legacy-parent' : undefined,
    metadata: { ...node.metadata, legacyRoundId: 'round-1' },
    connections: [{ id: 'edge-1', fromNodeId: 'other', toNodeId: 'g' }],
  }))
  const selection = ['other', 'g', 'c1']
  deepFreeze(nodes)
  deepFreeze(selection)
  const snapshot = JSON.stringify(nodes)
  const selectionSnapshot = JSON.stringify(selection)
  const plan = arrange.alignNodes(nodes, selection, 'left')
  assert.equal(plan.changed, true)
  assert.equal(JSON.stringify(nodes), snapshot, 'nodes JSON unchanged')
  assert.equal(JSON.stringify(selection), selectionSnapshot, 'selection unchanged')
  assert.deepEqual(arrange.alignNodes(nodes, selection, 'left'), plan, 'deterministic repeat')

  const distNodes = [
    makeNode('a', 0, 0, 100, 50, { parentId: 'p' }),
    makeNode('b', 300, 20, 120, 60),
    makeNode('c', 700, 40, 80, 40),
  ]
  deepFreeze(distNodes)
  const distSnapshot = JSON.stringify(distNodes)
  for (const mode of ALIGN_MODES) arrange.alignNodes(distNodes, ['a', 'b', 'c'], mode)
  for (const axis of DISTRIBUTE_AXES) arrange.distributeNodes(distNodes, ['a', 'b', 'c'], axis)
  assert.equal(JSON.stringify(distNodes), distSnapshot, 'alignment/distribution never write to input nodes')
  assert.equal('position' in arrange.alignNodes(distNodes, ['a', 'b', 'c'], 'left'), false, 'plan carries only ids/moves/changed')
})

test('safety: invalid geometry is ignored and never yields NaN/Infinity moves', () => {
  const nodes = [
    makeNode('a', 0, 0, 100, 50),
    makeNode('b', 200, 100, 100, 50),
    makeNode('bad-width', NaN, 0, 100, 50),
    makeNode('bad-x', Infinity, 0, 100, 50),
    makeNode('zero', 0, 0, 0, 50),
  ]
  assert.deepEqual(arrange.arrangeableNodeIds(nodes, nodes.map((node) => node.id)), ['a', 'b'])
  for (const mode of ALIGN_MODES) {
    const plan = arrange.alignNodes(nodes, nodes.map((node) => node.id), mode)
    assert.ok(plan.moves.every((move) => move.id !== 'bad-width' && move.id !== 'bad-x' && move.id !== 'zero'))
    assert.ok(plan.moves.every((move) => Number.isFinite(move.x) && Number.isFinite(move.y)))
  }
  for (const axis of DISTRIBUTE_AXES) {
    const plan = arrange.distributeNodes(nodes, nodes.map((node) => node.id), axis)
    assert.deepEqual(plan.moves, [])
    assert.equal(plan.changed, false)
  }
})

console.log(`\narrange: ${passed} tests passed`)
