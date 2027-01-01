// Runnable assertions for web-vue/src/user/canvas/slice.ts.
// Run from web-vue:  node src/user/canvas/slice.test.mjs
// esbuild is already a transitive dependency (same pattern as imageTools.test.mjs).
import assert from 'node:assert/strict'
import { build } from 'esbuild'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const bundle = await build({
  entryPoints: [path.join(here, 'slice.ts')],
  bundle: true,
  format: 'esm',
  platform: 'node',
  target: 'es2022',
  write: false,
  logLevel: 'silent',
})
const code = Buffer.from(bundle.outputFiles[0].text).toString('base64')
const slice = await import(`data:text/javascript;base64,${code}`)

let passed = 0
function test(name, fn) {
  fn()
  passed += 1
  console.log(`PASS ${name}`)
}

function tileArea(tiles) {
  return tiles.reduce((sum, tile) => sum + tile.width * tile.height, 0)
}

function assertTiles(tiles, grid, width, height) {
  assert.equal(tiles.length, grid.rows * grid.cols, 'one tile per grid cell')
  assert.equal(tileArea(tiles), width * height, 'tile area sums to the full image area')
  // Every pixel belongs to exactly one tile, with no gap and no overlap.
  const owner = new Int16Array(width * height)
  for (const tile of tiles) {
    assert.ok(tile.width >= 1 && tile.height >= 1, 'tile is at least 1×1 px')
    assert.ok(tile.x >= 0 && tile.y >= 0, 'tile inside image')
    assert.ok(tile.x + tile.width <= width && tile.y + tile.height <= height, 'tile never spills past image')
    for (let y = tile.y; y < tile.y + tile.height; y += 1) {
      for (let x = tile.x; x < tile.x + tile.width; x += 1) {
        const at = y * width + x
        assert.equal(owner[at], 0, `pixel ${x},${y} covered more than once`)
        owner[at] = tile.index + 1
      }
    }
  }
  assert.ok(owner.every((value) => value > 0), 'no pixel left uncovered')
  // Consecutive tiles share edges: right edge of col c == left edge of col c+1.
  for (let row = 1; row <= grid.rows; row += 1) {
    const rowTiles = tiles.filter((tile) => tile.row === row)
    assert.equal(rowTiles.length, grid.cols)
    let cursor = 0
    for (const tile of rowTiles) {
      assert.equal(tile.x, cursor, 'horizontal tiles are contiguous')
      cursor += tile.width
    }
    assert.equal(cursor, width, 'row spans the whole width')
  }
  for (let col = 1; col <= grid.cols; col += 1) {
    const colTiles = tiles.filter((tile) => tile.col === col)
    let cursor = 0
    for (const tile of colTiles) {
      assert.equal(tile.y, cursor, 'vertical tiles are contiguous')
      cursor += tile.height
    }
    assert.equal(cursor, height, 'column spans the whole height')
  }
  // Constants on the final tile are exact: its far edge is the image edge.
  const last = tiles[tiles.length - 1]
  assert.equal(last.row, grid.rows)
  assert.equal(last.col, grid.cols)
  assert.equal(last.x + last.width, width)
  assert.equal(last.y + last.height, height)
  // row-major ordering and 1-based indexes
  tiles.forEach((tile, index) => {
    assert.equal(tile.index, index)
    assert.equal(tile.row, Math.floor(index / grid.cols) + 1)
    assert.equal(tile.col, (index % grid.cols) + 1)
  })
}

// ------------------------------------------------------------- defaults / guards
test('slice: default grid is 2×2 and input is clamped to 1..6', () => {
  assert.deepEqual(slice.normalizeSliceGrid(undefined, undefined), { rows: 2, cols: 2 })
  assert.deepEqual(slice.normalizeSliceGrid(0, 99), { rows: 1, cols: 6 })
  assert.deepEqual(slice.normalizeSliceGrid(3.4, '5'), { rows: 3, cols: 5 })
  assert.deepEqual(slice.normalizeSliceGrid(-4, NaN), { rows: 1, cols: 2 })
})

test('slice: at least 2 cells are required for both the problem text and the tiles', () => {
  assert.match(slice.sliceGridProblem({ rows: 1, cols: 1 }, 100, 100), /至少需要切成 2 格/)
  assert.deepEqual(slice.sliceGridTiles({ rows: 1, cols: 1 }, 100, 100), [])
  assert.equal(slice.sliceGridProblem({ rows: 1, cols: 2 }, 100, 100), '')
  assert.equal(slice.sliceGridProblem({ rows: 2, cols: 1 }, 100, 100), '')
})

test('slice: out-of-range and non-integer grids are rejected before any tiling', () => {
  assert.match(slice.sliceGridProblem({ rows: 0, cols: 2 }, 100, 100), /范围是 1–6/)
  assert.match(slice.sliceGridProblem({ rows: 2, cols: 7 }, 100, 100), /范围是 1–6/)
  assert.match(slice.sliceGridProblem({ rows: 1.5, cols: 2 }, 100, 100), /整数/)
  assert.deepEqual(slice.sliceGridTiles({ rows: 2, cols: 7 }, 100, 100), [])
})

test('slice: a tile is never allowed to fall below 1×1 px', () => {
  assert.match(slice.sliceGridProblem({ rows: 2, cols: 2 }, 1, 100), /只有 1 像素宽/)
  assert.match(slice.sliceGridProblem({ rows: 2, cols: 2 }, 100, 1), /只有 1 像素高/)
  assert.deepEqual(slice.sliceGridTiles({ rows: 2, cols: 2 }, 1, 100), [])
  assert.deepEqual(slice.sliceGridTiles({ rows: 2, cols: 2 }, 100, 1), [])
  assert.equal(slice.sliceGridProblem({ rows: 1, cols: 6 }, 5, 100), '原图只有 5 像素宽，最多切 5 列（每格至少 1 像素）。')
  assert.equal(slice.sliceGridProblem({ rows: 6, cols: 1 }, 100, 5).includes('最多切 5 行'), true)
  assert.deepEqual(slice.sliceGridTiles({ rows: 1, cols: 6 }, 5, 100), [])
  assert.equal(slice.sliceGridProblem({ rows: 1, cols: 6 }, 6, 100), '')
  assert.equal(slice.sliceGridProblem({ rows: 6, cols: 1 }, 100, 6), '')
})

// ------------------------------------------------------------- named grids
test('slice: 2×2 on 1000×500 gives exact 500×250 quadrants', () => {
  const tiles = slice.sliceGridTiles({ rows: 2, cols: 2 }, 1000, 500)
  assert.deepEqual(tiles.map((tile) => [tile.row, tile.col, tile.x, tile.y, tile.width, tile.height]), [
    [1, 1, 0, 0, 500, 250],
    [1, 2, 500, 0, 500, 250],
    [2, 1, 0, 250, 500, 250],
    [2, 2, 500, 250, 500, 250],
  ])
  assertTiles(tiles, { rows: 2, cols: 2 }, 1000, 500)
})

test('slice: 3×5 on an odd 1003×499 image keeps every remainder pixel', () => {
  const grid = { rows: 3, cols: 5 }
  const tiles = slice.sliceGridTiles(grid, 1003, 499)
  assert.equal(tiles.length, 15)
  assertTiles(tiles, grid, 1003, 499)
  assert.deepEqual(tiles.filter((tile) => tile.row === 1).map((tile) => tile.width), [201, 200, 201, 200, 201])
  assert.deepEqual(tiles.filter((tile) => tile.col === 1).map((tile) => tile.height), [166, 167, 166])
  assert.equal(tiles[14].x + tiles[14].width, 1003)
  assert.equal(tiles[14].y + tiles[14].height, 499)
})

test('slice: 1×3 takes the full height and the last column owns the remainder', () => {
  const handle = slice.sliceGridTiles({ rows: 1, cols: 3 }, 1000, 333)
  assert.equal(handle.length, 3)
  assertTiles(handle, { rows: 1, cols: 3 }, 1000, 333)
  assert.deepEqual(handle.map((tile) => [tile.x, tile.width, tile.y, tile.height]), [
    [0, 333, 0, 333],
    [333, 334, 0, 333],
    [667, 333, 0, 333],
  ])
})

test('slice: every grid that fits a small image covers every pixel exactly once', () => {
  for (let width = 1; width <= 13; width += 1) {
    for (let height = 1; height <= 13; height += 1) {
      for (let rows = 1; rows <= Math.min(6, height); rows += 1) {
        for (let cols = 1; cols <= Math.min(6, width); cols += 1) {
          if (rows * cols < 2) continue
          const tiles = slice.sliceGridTiles({ rows, cols }, width, height)
          assertTiles(tiles, { rows, cols }, width, height)
        }
      }
    }
  }
})

test('slice: awkward large dimensions still sum to the full natural size', () => {
  for (const width of [17, 101, 1000, 1001, 4097]) {
    for (const height of [17, 101, 500, 501, 4097]) {
      for (const grid of [{ rows: 2, cols: 2 }, { rows: 6, cols: 6 }, { rows: 3, cols: 5 }, { rows: 1, cols: 3 }, { rows: 4, cols: 6 }]) {
        const tiles = slice.sliceGridTiles(grid, width, height)
        assert.equal(tileArea(tiles), width * height)
        for (const tile of tiles) {
          assert.ok(tile.width >= Math.floor(width / grid.cols), 'tile width within 1px of the ideal share')
          assert.ok(tile.height >= Math.floor(height / grid.rows), 'tile height within 1px of the ideal share')
        }
        assert.equal(tiles[tiles.length - 1].x + tiles[tiles.length - 1].width, width)
        assert.equal(tiles[tiles.length - 1].y + tiles[tiles.length - 1].height, height)
      }
    }
  }
})

test('slice: boundary helper is monotonic, starts at 0 and ends at the pixel size', () => {
  for (const [size, count] of [[1000, 3], [1003, 5], [17, 4], [5, 5], [4097, 6]]) {
    const boundaries = slice.sliceAxisBoundaries(size, count)
    assert.equal(boundaries[0], 0)
    assert.equal(boundaries[boundaries.length - 1], size)
    assert.equal(boundaries.length, count + 1)
    for (let i = 1; i < boundaries.length; i += 1) {
      assert.ok(boundaries[i] > boundaries[i - 1], 'strictly increasing for count <= size')
    }
  }
})

// ------------------------------------------------------------- labels / layout
test('slice: titles use 原图标题·r行c列 and fall back when the title is empty', () => {
  assert.equal(slice.sliceTileLabel('一只猫', 1, 2), '一只猫·1行2列')
  assert.equal(slice.sliceTileLabel('  ', 3, 3), '图片节点·3行3列')
  assert.equal(slice.sliceTileLabel('图', 6, 6), '图·6行6列')
})

test('slice: size hint collapses an even split and shows a range for remainders', () => {
  assert.equal(slice.sliceTileSizeLabel(slice.sliceGridTiles({ rows: 2, cols: 2 }, 1000, 500)), '500 × 250 px')
  assert.equal(slice.sliceTileSizeLabel(slice.sliceGridTiles({ rows: 1, cols: 3 }, 1000, 333)), '333–334 × 333 px')
})

test('slice: layout starts to the right of the source and follows the grid with a gap', () => {
  const source = { x: 100, y: 80, width: 340, height: 240 }
  const grid = { rows: 2, cols: 2 }
  const cell = slice.sliceNodeCellSize(340, 240, grid)
  assert.deepEqual(cell, { width: 170, height: 140 })
  const placements = slice.sliceNodeLayout(source, grid)
  assert.equal(placements.length, 4)
  assert.deepEqual(placements.map((item) => [item.row, item.col]), [[1, 1], [1, 2], [2, 1], [2, 2]])
  assert.deepEqual(placements[0], { row: 1, col: 1, x: 464, y: 80, width: 170, height: 140 })
  assert.equal(placements[1].x, 464 + 170 + 24)
  assert.equal(placements[2].y, 80 + 140 + 24)
  assert.equal(placements[2].x, 464)
  assert.equal(placements[3].x, placements[1].x)
  assert.equal(placements[3].y, placements[2].y)
  for (const item of placements) assert.ok(item.x > source.x + source.width, 'new node fully right of the source')
  assert.equal(placements[1].x - (placements[0].x + placements[0].width), 24)
  assert.equal(placements[2].y - (placements[0].y + placements[0].height), 24)
})

test('slice: 3×5 and 1×3 layouts have one node per cell, all right of the source', () => {
  const source = { x: 40, y: 60, width: 340, height: 240 }
  const grid = { rows: 3, cols: 5 }
  const placements = slice.sliceNodeLayout(source, grid)
  assert.equal(placements.length, 15)
  assert.deepEqual(placements.map((item) => [item.row, item.col]), slice.sliceGridTiles(grid, 1000, 600).map((tile) => [tile.row, tile.col]))
  for (const item of placements) {
    assert.ok(item.x >= source.x + source.width + 24)
    assert.ok(item.width >= slice.SLICE_NODE_MIN_WIDTH && item.height >= slice.SLICE_NODE_MIN_HEIGHT)
  }
  // 3 distinct column starts and 3 row starts; every row shares the same y.
  assert.equal(new Set(placements.filter((item) => item.row === 1).map((item) => item.x)).size, 5)
  assert.equal(new Set(placements.filter((item) => item.col === 1).map((item) => item.y)).size, 3)

  const wide = slice.sliceNodeLayout(source, { rows: 1, cols: 3 }, { gap: 16 })
  assert.equal(wide.length, 3)
  assert.equal(wide[0].x, 40 + 340 + 16)
  assert.equal(wide[1].x - (wide[0].x + wide[0].width), 16)
  assert.equal(new Set(wide.map((item) => item.y)).size, 1)
})

test('slice: layout respects an explicit gap and refuses the 1×1 grid', () => {
  const placements = slice.sliceNodeLayout({ x: 0, y: 0, width: 340, height: 240 }, { rows: 2, cols: 2 }, { gap: 0 })
  assert.equal(placements[0].x, 340)
  assert.equal(placements[1].x, placements[0].x + placements[0].width)
  assert.deepEqual(slice.sliceNodeLayout({ x: 0, y: 0, width: 340, height: 240 }, { rows: 1, cols: 1 }), [])
})

test('slice: node card size stays within readable minimums and maximums', () => {
  assert.deepEqual(slice.sliceNodeCellSize(1200, 1200, { rows: 1, cols: 1 }), { width: 340, height: 320 })
  assert.deepEqual(slice.sliceNodeCellSize(340, 240, { rows: 3, cols: 3 }), { width: 160, height: 140 })
  assert.deepEqual(slice.sliceNodeCellSize(1200, 1200, { rows: 6, cols: 6 }), { width: 200, height: 200 })
  assert.deepEqual(slice.sliceNodeCellSize(0, 0, { rows: 2, cols: 2 }), { width: 160, height: 140 })
})

// ------------------------------------------------------------- node assembly
function uploadedTiles(grid, width, height) {
  return slice.sliceGridTiles(grid, width, height).map((tile) => ({
    ...tile,
    url: `/images/slice-${tile.row}-${tile.col}.png`,
    naturalWidth: tile.width,
    naturalHeight: tile.height,
  }))
}

test('slice: buildSliceNodes creates one success image node per tile with slice provenance', () => {
  const counter = { value: 0 }
  const newId = (prefix) => `${prefix}-${++counter.value}`
  const grid = { rows: 2, cols: 2 }
  const source = { id: 'node-src', title: '一只猫', position: { x: 10, y: 20 }, width: 340, height: 240 }
  const tiles = uploadedTiles(grid, 1000, 500)
  const nodes = slice.buildSliceNodes({ source, grid, tiles, sourceImageId: 'img-src', sourceUrl: 'https://example.test/images/src.png', newId })
  assert.equal(nodes.length, 4)
  assert.equal(nodes[0].type, 'image')
  assert.equal(nodes[0].title, '一只猫·1行1列')
  assert.equal(nodes[3].title, '一只猫·2行2列')
  assert.equal(nodes[0].metadata.status, 'success')
  assert.equal(nodes[0].metadata.source, 'slice')
  assert.deepEqual(nodes[0].metadata.images, [{ id: nodes[0].metadata.primaryImageId, url: '/images/slice-1-1.png', naturalWidth: 500, naturalHeight: 250 }])
  assert.equal(nodes[0].metadata.primaryImageId, nodes[0].metadata.images[0].id)
  assert.notEqual(nodes[0].metadata.images[0].id, nodes[1].metadata.images[0].id)
  assert.notEqual(nodes[0].id, nodes[1].id)
  assert.deepEqual(nodes[0].metadata.slice, {
    sourceNodeId: 'node-src', sourceImageId: 'img-src', sourceUrl: 'https://example.test/images/src.png',
    rows: 2, cols: 2, row: 1, col: 1, x: 0, y: 0, width: 500, height: 250,
    naturalWidth: 500, naturalHeight: 250, total: 4,
  })
  assert.deepEqual(nodes.map((node) => [node.position.x, node.position.y]), slice.sliceNodeLayout({ x: source.position.x, y: source.position.y, width: source.width, height: source.height }, grid).map((item) => [item.x, item.y]))
  assert.equal(new Set(nodes.map((node) => node.id)).size, 4)
  // The undo snapshot is JSON.stringify(doc): every field must survive a round trip.
  const roundTrip = JSON.parse(JSON.stringify(nodes))
  assert.equal(roundTrip.length, 4)
  assert.equal(roundTrip[0].metadata.source, 'slice')
  assert.equal(roundTrip[0].metadata.slice.total, 4)
  assert.equal(roundTrip[3].title, '一只猫·2行2列')
  assert.equal(roundTrip[3].metadata.images[0].url, '/images/slice-2-2.png')
  assert.equal(roundTrip[0].metadata.primaryImageId, roundTrip[0].metadata.images[0].id)
})

test('slice: buildSliceNodes refuses an inconsistent batch (no half-built grid)', () => {
  const grid = { rows: 2, cols: 2 }
  const source = { id: 'node-src', title: '图', position: { x: 0, y: 0 }, width: 340, height: 240 }
  const tiles = uploadedTiles(grid, 1000, 500)
  const newId = (prefix) => `${prefix}-x`
  assert.deepEqual(slice.buildSliceNodes({ source, grid, tiles: tiles.slice(0, 3), newId }), [])
  assert.deepEqual(slice.buildSliceNodes({ source, grid: { rows: 1, cols: 1 }, tiles: [], newId }), [])
  const broken = tiles.map((tile) => ({ ...tile }))
  broken[1].url = ''
  assert.deepEqual(slice.buildSliceNodes({ source, grid, tiles: broken, newId }), [])
  const wrongOrder = tiles.map((tile) => ({ ...tile }))
  wrongOrder[1].row = 2
  wrongOrder[1].col = 1
  assert.deepEqual(slice.buildSliceNodes({ source, grid, tiles: wrongOrder, newId }), [])
  // natural dims fall back to the tile rectangle if an upload response omitted them.
  const fallback = tiles.map((tile) => ({ ...tile, naturalWidth: 0, naturalHeight: 0 }))
  const nodes = slice.buildSliceNodes({ source, grid, tiles: fallback, newId })
  assert.equal(nodes.length, 4)
  assert.equal(nodes[1].metadata.images[0].naturalWidth, 500)
  assert.equal(nodes[1].metadata.images[0].naturalHeight, 250)
})

console.log(`\nCanvas slice assertions passed (${passed} tests)`)
