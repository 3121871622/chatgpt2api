<template>
  <div class="up-cwork" :class="{ 'is-mobile-sidebar': sidebarOpen }">
    <aside class="up-cwork__side" :class="{ 'is-open': sidebarOpen }" aria-label="画布节点">
      <div class="up-cwork__sidehead">
        <div>
          <strong>画布</strong>
          <small v-if="doc">{{ doc.nodes.length }} 个节点 · {{ doc.connections.length }} 条连线</small>
        </div>
        <button type="button" class="up-iconbtn up-cwork__sideclose" aria-label="收起侧栏" @click="sidebarOpen = false">×</button>
      </div>
      <div class="up-cwork__tabs" role="tablist" aria-label="侧栏内容">
        <button type="button" role="tab" :aria-selected="sideTab === 'nodes'" :class="{ 'is-active': sideTab === 'nodes' }" @click="setSideTab('nodes')">画布</button>
        <button type="button" role="tab" :aria-selected="sideTab === 'assets'" :class="{ 'is-active': sideTab === 'assets' }" @click="setSideTab('assets')">资产</button>
        <button type="button" role="tab" :aria-selected="sideTab === 'prompts'" :class="{ 'is-active': sideTab === 'prompts' }" @click="setSideTab('prompts')">提示词库</button>
      </div>
      <label class="up-cwork__search">
        <span aria-hidden="true">⌕</span>
        <input v-model="nodeQuery" type="search" :placeholder="sideSearchPlaceholder" :aria-label="sideSearchPlaceholder" />
      </label>
      <template v-if="sideTab === 'nodes'">
      <div v-if="doc && filteredNodes.length" class="up-cwork__nodes">
        <button
          v-for="node in filteredNodes"
          :key="node.id"
          type="button"
          class="up-cwork__nodeitem"
          :class="{ 'is-active': selectedIds.includes(node.id) }"
          @click="focusNode(node)"
        >
          <span class="up-cwork__nodeicon">{{ nodeIcon(node.type) }}</span>
          <span class="up-cwork__nodetext">
            <strong>{{ node.title }}</strong>
            <small>{{ nodeLabel(node.type) }} · {{ Math.round(node.width) }}×{{ Math.round(node.height) }}</small>
          </span>
        </button>
      </div>
      <div v-else-if="doc" class="up-cwork__sidenote">
        {{ nodeQuery.trim() ? '没有匹配的节点' : '当前画布还没有节点。用底部工具栏添加文本或图片。' }}
      </div>
      </template>
      <template v-else-if="sideTab === 'assets'">
        <div v-if="assetLoading" class="up-cwork__sidenote">正在读取资产…</div>
        <div v-else-if="assetError" class="up-cwork__sidenote">{{ assetError }}</div>
        <div v-else-if="filteredAssets.length" class="up-cwork__assetlist">
          <div v-for="asset in filteredAssets" :key="asset.id" class="up-cwork__assetitem">
            <img :src="asset.thumb_url || asset.url" :alt="asset.prompt || '资产图片'" loading="lazy" />
            <div>
              <strong>{{ asset.prompt || '资产图片' }}</strong>
              <small>{{ asset.model || asset.source || '资产' }}</small>
            </div>
            <button type="button" class="up-btn up-btn--sm" @click="insertAsset(asset)">插入</button>
          </div>
        </div>
        <div v-else class="up-cwork__sidenote">{{ nodeQuery.trim() ? '没有匹配的资产' : '还没有资产。可在图像工坊保存资产后从画布插入。' }}</div>
      </template>
      <template v-else>
        <div v-if="promptLoading" class="up-cwork__sidenote">正在读取提示词库…</div>
        <div v-else-if="promptError" class="up-cwork__sidenote">{{ promptError }}</div>
        <div v-else-if="filteredPrompts.length" class="up-cwork__assetlist">
          <div v-for="item in filteredPrompts" :key="item.id" class="up-cwork__assetitem up-cwork__promptitem">
            <div>
              <strong>{{ item.title }}</strong>
              <small>{{ item.category || (item.tags || []).join(' · ') || '提示词' }}</small>
            </div>
            <button type="button" class="up-btn up-btn--sm" @click="insertPrompt(item)">插入</button>
          </div>
        </div>
        <div v-else class="up-cwork__sidenote">{{ nodeQuery.trim() ? '没有匹配的提示词' : '提示词库暂无作品。' }}</div>
      </template>
      <div class="up-cwork__sidefoot">
        <span>{{ doc ? doc.nodes.length : 0 }} 节点</span>
        <span>{{ doc ? doc.connections.length : 0 }} 连线</span>
      </div>
    </aside>
    <div v-if="sidebarOpen" class="up-cwork__scrim" aria-hidden="true" @click="sidebarOpen = false" />

    <section v-if="doc" class="up-cwork__stage">
      <div class="up-cwork__topbar">
        <div class="up-cwork__top-left">
          <button type="button" class="up-iconbtn up-cwork__menubtn" aria-label="打开侧栏" @click="sidebarOpen = !sidebarOpen">☰</button>
          <RouterLink :to="{ name: 'canvas-library' }" class="up-btn up-btn--sm">← 画布库</RouterLink>
          <input class="up-cwork__doctitle" :value="doc.title" aria-label="画布名称" @change="onTitleChange" />
        </div>
        <div v-if="selectedIds.length" class="up-cwork__selectedbar" role="toolbar" aria-label="选中节点操作">
          <button
            v-if="selectedActionNode && (selectedActionNode.type === 'text' || selectedActionNode.type === 'image')"
            type="button"
            class="up-btn up-btn--sm up-btn--primary"
            @click="openSelectedGenerator"
          >{{ selectedImageUrl ? '✦ 编辑' : '✦ 生成' }}</button>
          <button
            v-if="selectedActionNode?.type === 'text'"
            type="button"
            class="up-btn up-btn--sm"
            :disabled="genBusy"
            title="用文本模型生成或改写当前文本节点，按 token 计费"
            @click="openSelectedTextAI"
          >AI 文本</button>
          <button v-if="canGroupSelection" type="button" class="up-btn up-btn--sm" title="打组 (Ctrl+G)" @click="groupSelected">分组</button>
          <button v-if="selectedGroups.length" type="button" class="up-btn up-btn--sm" title="解组 (Ctrl+Shift+G)" @click="ungroupSelected">解组</button>
          <span class="up-cwork__arrangeentry" :title="arrangeTriggerTitle">
            <button
              ref="arrangeButtonRef"
              type="button"
              class="up-btn up-btn--sm up-cwork__arrange-trigger"
              :disabled="!canAlignSelection"
              :title="arrangeTriggerTitle"
              :aria-label="arrangeTriggerAriaLabel"
              :aria-expanded="arrangeOpen"
              aria-controls="canvas-arrange-panel"
              @click="toggleArrangePanel"
            >对齐 <span aria-hidden="true">▾</span></button>
          </span>
          <button v-if="selectedImageUrl" type="button" class="up-btn up-btn--sm" @click="openSelectedExpand">扩图</button>
          <button v-if="selectedImageUrl" type="button" class="up-btn up-btn--sm" title="本地 2×/4× 超分，不扣费" @click="openSelectedUpscale">超分</button>
          <button v-if="selectedImageUrl" type="button" class="up-btn up-btn--sm" :disabled="cutoutOpening" title="本地纯色背景抠图，不扣费" @click="openSelectedCutout">{{ cutoutOpening ? '打开中…' : '抠图' }}</button>
          <button v-if="selectedImageUrl" type="button" class="up-btn up-btn--sm" title="本地矩形裁剪，不扣费" @click="openSelectedCrop">裁剪</button>
          <button v-if="selectedImageUrl" type="button" class="up-btn up-btn--sm" title="按网格切成多张图片并新建节点，不扣费" @click="openSelectedSlice">切图</button>
          <button v-if="selectedImageUrl" type="button" class="up-btn up-btn--sm" :disabled="genBusy" title="基于当前主图重新生成新视角，按次计费" @click="openSelectedAngle">多角度</button>
          <button v-if="selectedImageUrl" type="button" class="up-btn up-btn--sm" :disabled="genBusy || maskOpening" title="涂抹需要重绘的区域，仅支持蒙版的模型可用" @click="openSelectedMaskEditor">{{ maskOpening ? '读取图片…' : '局部重绘' }}</button>
          <button v-if="selectedImageUrl" type="button" class="up-btn up-btn--sm" @click="openPromptReverseFromSelection">反推提示词</button>
          <button
            v-if="compareCandidateNode"
            type="button"
            class="up-btn up-btn--sm"
            :disabled="!selectedCompare.available"
            :title="selectedCompare.message"
            @click="openSelectedCompare"
          >前后对比</button>
          <button v-if="selectedImageUrl" type="button" class="up-btn up-btn--sm" title="查看当前主图的只读信息" @click="openSelectedImageInfo">图片信息</button>
          <a v-if="selectedImageUrl" class="up-btn up-btn--sm" :href="selectedImageUrl" :download="selectedImageDownloadName">下载</a>
          <button type="button" class="up-btn up-btn--sm" @click="copySelected">复制</button>
          <a v-if="selectedImageUrl" class="up-btn up-btn--sm" :href="selectedImageUrl" target="_blank" rel="noopener noreferrer">查看原图</a>
          <button type="button" class="up-btn up-btn--sm" @click="deleteSelection">删除</button>
        </div>
        <div class="up-cwork__top-right">
          <button type="button" class="up-cwork__save" :class="`is-${canvasDocumentsStatus}`" @click="retrySave">{{ saveLabel }}</button>
          <button type="button" class="up-btn up-btn--sm" @click="resetView">重置视图</button>
        </div>
      </div>

      <div
        ref="surfaceRef"
        class="up-cwork__surface"
        :class="`is-bg-${doc.backgroundMode}`"
        :style="surfaceStyle"
        @pointerdown="onSurfacePointerDown"
        @wheel="onWheel"
        @dblclick="onSurfaceDblClick"
        @dragover.prevent
        @drop.prevent="onDropFiles"
      >
        <div class="up-cwork__world" :style="worldStyle">
          <svg class="up-cwork__edges" aria-hidden="true">
            <template v-for="edge in renderedEdges" :key="edge.id">
              <path
                :data-connection-id="edge.id"
                class="up-cwork__edge-hit"
                :d="edge.path"
                @pointerdown.stop="selectEdge(edge)"
              />
              <path
                class="up-cwork__edge"
                :class="{ 'is-active': selectedEdgeId === edge.id }"
                :d="edge.path"
              />
            </template>
            <path v-if="connectionDraftPath" class="up-cwork__edge is-draft" :d="connectionDraftPath" />
          </svg>
          <div
            v-for="(guide, index) in snapGuides"
            :key="`${guide.axis}-${index}`"
            class="up-cwork__snapguide"
            :class="guide.axis === 'x' ? 'is-x' : 'is-y'"
            :style="guide.axis === 'x' ? { left: `${guide.value}px` } : { top: `${guide.value}px` }"
            aria-hidden="true"
          />
          <article
            v-for="node in doc.nodes"
            :key="node.id"
            class="up-cwork__node"
            :class="[`is-${node.type}`, { 'is-selected': selectedIds.includes(node.id), 'is-image': node.type === 'image' }]"
            :style="nodeStyle(node)"
            :data-canvas-node="node.id"
            :data-node-id="node.id"
            :data-node-type="node.type"
            tabindex="0"
            @pointerdown="onNodePointerDown($event, node)"
            @contextmenu.prevent.stop="onNodeContextMenu($event, node)"
            @keydown.enter="onNodeEnter(node, $event)"
          >
            <div
              v-if="node.type !== 'group'"
              class="up-cwork__hovertoolbar"
              :class="toolbarPlacements[node.id]"
              role="toolbar"
              :aria-label="`${node.title} 快捷操作`"
              @pointerdown.stop
            >
              <button
                v-if="node.type === 'text' || node.type === 'image'"
                type="button"
                class="up-btn up-btn--sm up-btn--primary"
                :title="node.type === 'image' && primaryImage(node) ? '打开当前图片的编辑参数' : '打开生成面板'"
                @click.stop="openToolbarGenerator(node)"
              >{{ node.type === 'image' && primaryImage(node) ? '✦ 编辑' : '✦ 生成' }}</button>
              <button type="button" class="up-btn up-btn--sm" title="复制节点" @click.stop="copySingleNode(node)">复制</button>
              <button type="button" class="up-btn up-btn--sm" aria-label="更多节点操作" title="更多操作" @click.stop="openToolbarMenu($event, node)">⋯</button>
              <button type="button" class="up-btn up-btn--sm up-cwork__hovertoolbar-del" title="删除节点" @click.stop="deleteNodeFromToolbar(node)">删除</button>
            </div>
            <header class="up-cwork__nodehead" title="拖动移动节点" @pointerdown.stop="onNodeHeadPointerDown($event, node)" @dblclick.stop="renameNode(node)">
              <span class="up-cwork__nodetype">{{ nodeIcon(node.type) }}</span>
              <strong>{{ node.title }}</strong>
              <span v-if="node.metadata.status === 'loading'" class="up-cwork__nodestatus">生成中…</span>
              <span class="up-cwork__nodebadge">{{ nodeLabel(node.type) }}</span>
            </header>
            <div v-if="node.type === 'group'" class="up-cwork__groupbody" />
            <div v-else-if="node.type === 'text'" class="up-cwork__nodebody">
              <textarea
                class="up-cwork__text"
                :value="String(node.metadata.content || '')"
                placeholder="输入文字、想法，或作为后续生图的描述…"
                aria-label="节点文字"
                @focus="remember()"
                @input="onNodeTextInput(node, $event)"
                @pointerdown.stop
              />
            </div>
            <div v-else-if="node.type === 'image'" class="up-cwork__nodebody up-cwork__imagebody">
              <div class="up-cwork__imageview">
                <img v-if="primaryImage(node)" :src="primaryImage(node)" alt="节点图片" draggable="false" @pointerdown.stop />
                <div v-else class="up-cwork__imageplaceholder">
                  <span>▧</span>
                  <p>{{ node.metadata.status === 'loading' ? '正在生成…' : node.metadata.status === 'error' ? '生成失败' : '图片节点' }}</p>
                  <small v-if="node.metadata.status === 'error'">可在下方重试</small>
                  <small v-else-if="node.metadata.status !== 'loading'">选中节点后，用顶部操作栏「生成 / 编辑」开始；也可先点「上传图片」</small>
                </div>
              </div>
              <div v-if="nodeImages(node).length > 1" class="up-cwork__imagethumbs" role="group" aria-label="图片结果列表">
                <button
                  v-for="(image, index) in nodeImages(node)"
                  :key="image.id"
                  type="button"
                  class="up-cwork__imagethumb"
                  :class="{ 'is-active': image.id === activeImageId(node) }"
                  :aria-label="`查看第 ${index + 1} 张图片`"
                  @pointerdown.stop
                  @click.stop="setPrimaryImage(node, image.id)"
                >
                  <img :src="image.url" alt="" loading="lazy" />
                  <span>{{ index + 1 }}</span>
                </button>
              </div>
              <p v-if="node.metadata.prompt" class="up-cwork__prompt">{{ node.metadata.prompt }}</p>
            </div>
            <div v-else class="up-cwork__nodebody up-cwork__nodeplaceholder">
              <span>{{ nodeIcon(node.type) }}</span>
              <small>{{ nodeLabel(node.type) }}节点 · 后续批次开放</small>
            </div>
            <div
              v-if="(node.type === 'text' || node.type === 'image') && node.metadata.status === 'error'"
              class="up-cwork__nodeerror"
              role="status"
            >
              <span class="up-cwork__nodeerrortext" :title="node.metadata.errorDetails || '生成失败'">{{ node.metadata.errorDetails || '生成失败，请重试' }}</span>
              <button
                type="button"
                class="up-cwork__nodeerror-retry"
                :disabled="genBusy || genLoadingModels || retryingNodeId !== ''"
                :title="genBusy || genLoadingModels || retryingNodeId ? '正在准备，请稍候' : '使用当前提示词、模型和参数重试这一张'"
                :aria-label="`重试生成：${node.title}`"
                @pointerdown.stop
                @dblclick.stop
                @click.stop="retryGenerationForNode(node)"
              >{{ retryButtonLabel(node) }}</button>
            </div>
            <span class="up-cwork__port is-out" :data-port-out="node.id" title="拖到另一个节点创建连线" @pointerdown.stop="startConnection($event, node)" />
            <span class="up-cwork__port is-in" title="连线入口" />
            <template v-if="selectedIds.includes(node.id)">
              <span
                v-for="handle in RESIZE_HANDLES"
                :key="handle"
                class="up-cwork__resize"
                :class="`is-${handle}`"
                :data-resize="handle"
                @pointerdown.stop="startResize($event, node, handle)"
              />
            </template>
          </article>
        </div>

        <div v-if="marqueeBox" class="up-cwork__marquee" :style="marqueeBox" aria-hidden="true" />

        <div v-if="!doc.nodes.length" class="up-cwork__empty">
          <div class="up-cwork__empty-mark">◇</div>
          <h2>还没有节点</h2>
          <p>从底部工具栏添加文本或图片节点；拖动空白处平移，滚轮缩放。</p>
          <div class="up-cwork__empty-actions">
            <button type="button" class="up-btn up-btn--primary" @click="addNode('text')">添加文本</button>
            <button type="button" class="up-btn" @click="addNode('image')">添加图片</button>
          </div>
          <small>双击空白新建节点 · 拖动标题移动 · 四角缩放 · Shift/Ctrl 拖空白框选 · 从右侧圆点拖线</small>
        </div>

        <div class="up-cwork__zoom">
          <button type="button" class="up-btn up-btn--sm" aria-label="缩小" @click="zoomBy(0.85)">−</button>
          <input
            type="range"
            min="5"
            max="500"
            step="1"
            :value="Math.round((doc.viewport.k || 1) * 100)"
            aria-label="画布缩放"
            @input="onZoomInput"
          />
          <span class="up-cwork__zoomnum">{{ Math.round((doc.viewport.k || 1) * 100) }}%</span>
          <button type="button" class="up-btn up-btn--sm" aria-label="放大" @click="zoomBy(1.18)">＋</button>
          <button type="button" class="up-btn up-btn--sm" :aria-pressed="showMinimap" @click="showMinimap = !showMinimap">小地图</button>
          <button type="button" class="up-btn up-btn--sm" @click="shortcutsOpen = true">快捷键</button>
          <button type="button" class="up-btn up-btn--sm" title="生成偏好：记住上次成功参数并用于新节点" @click="openGenerationPrefsDialog">偏好</button>
          <button type="button" class="up-btn up-btn--sm" @click="mcpGuideOpen = true">MCP 接入</button>
        </div>

        <div v-if="showMinimap && doc.nodes.length" ref="minimapRef" class="up-cwork__minimap" aria-label="画布缩略图（点击定位，拖动视口框平移）" @pointerdown.stop="startMinimapPan">
          <i
            v-for="box in minimapBoxes"
            :key="box.id"
            :style="{ left: box.left, top: box.top, width: box.width, height: box.height }"
          />
          <div v-if="minimapViewport" class="up-cwork__minimapviewport" :style="minimapViewport" aria-hidden="true" />
        </div>

        <div
          v-if="contextMenu && contextNode"
          class="up-cwork__contextmenu"
          role="menu"
          aria-label="节点右键菜单"
          :style="{ left: `${contextMenu.x}px`, top: `${contextMenu.y}px` }"
          @pointerdown.stop
          @contextmenu.prevent
        >
          <div class="up-cwork__contexttitle">{{ contextNode.title }}</div>
          <button v-if="contextNode.type === 'text' || contextNode.type === 'image'" type="button" role="menuitem" @click="closeContextMenu(); openSelectedGenerator()">{{ selectedImageUrl ? '✦ 编辑' : '✦ 生成' }}</button>
          <button v-if="contextNode.type === 'text'" type="button" role="menuitem" :disabled="genBusy" @click="closeContextMenu(); openSelectedTextAI()">AI 文本</button>
          <button v-if="contextNode.metadata.status === 'error'" type="button" role="menuitem" @click="retryGenerationForNode(contextNode); closeContextMenu()">↻ 重试生成</button>
          <button v-if="selectedImageUrl" type="button" role="menuitem" @click="closeContextMenu(); openSelectedExpand()">扩图</button>
          <button v-if="selectedImageUrl" type="button" role="menuitem" @click="closeContextMenu(); openSelectedUpscale()">超分</button>
          <button v-if="selectedImageUrl" type="button" role="menuitem" :disabled="cutoutOpening" @click="closeContextMenu(); openSelectedCutout()">抠图</button>
          <button v-if="selectedImageUrl" type="button" role="menuitem" @click="closeContextMenu(); openSelectedCrop()">裁剪</button>
          <button v-if="selectedImageUrl" type="button" role="menuitem" @click="closeContextMenu(); openSelectedSlice()">切图</button>
          <button v-if="selectedImageUrl" type="button" role="menuitem" :disabled="genBusy" @click="closeContextMenu(); openSelectedAngle()">多角度</button>
          <button v-if="selectedImageUrl" type="button" role="menuitem" :disabled="genBusy || maskOpening" @click="closeContextMenu(); openSelectedMaskEditor()">局部重绘</button>
          <button v-if="selectedImageUrl" type="button" role="menuitem" @click="closeContextMenu(); openPromptReverseFromSelection()">反推提示词</button>
          <button
            v-if="contextCompareNode"
            type="button"
            role="menuitem"
            :disabled="!contextCompare.available"
            :title="contextCompare.message"
            @click="closeContextMenu(); openSelectedCompare()"
          >前后对比</button>
          <button v-if="selectedImageUrl" type="button" role="menuitem" @click="closeContextMenu(); openSelectedImageInfo()">图片信息</button>
          <a v-if="selectedImageUrl" :href="selectedImageUrl" target="_blank" rel="noopener noreferrer" role="menuitem" @click="closeContextMenu">查看原图</a>
          <a v-if="selectedImageUrl" :href="selectedImageUrl" :download="selectedImageDownloadName" role="menuitem" @click="closeContextMenu">下载</a>
          <button type="button" role="menuitem" @click="closeContextMenu(); copySelected()">复制</button>
          <button type="button" role="menuitem" @click="renameNode(contextNode); closeContextMenu()">重命名</button>
          <button v-if="contextNode.type === 'group'" type="button" role="menuitem" @click="closeContextMenu(); ungroupSelected()">解组</button>
          <button type="button" role="menuitem" @click="focusNode(contextNode); closeContextMenu()">居中显示</button>
          <button type="button" role="menuitem" class="is-danger" @click="closeContextMenu(); deleteSelection()">删除</button>
        </div>

        <div v-if="generatorNode" class="up-cwork__gen" aria-label="节点生成面板">
          <div class="up-cwork__genhead">
            <strong>{{ generatorReferenceUrl ? '编辑图片' : '生成图片' }}</strong>
            <span>{{ generatorNode.title }}</span>
            <button type="button" class="up-iconbtn" aria-label="关闭生成面板" @pointerdown.stop @click="closeGenerator">×</button>
          </div>
          <div class="up-cwork__genrefs">
            <div class="up-cwork__genrefshead">
              <strong>参考图 {{ generatorReferenceUrls.length }}/10</strong>
              <small>{{ generatorReferenceHint }}</small>
            </div>
            <div class="up-cwork__genrefgrid">
              <span v-for="(url, index) in generatorReferenceUrls" :key="`${url}-${index}`" class="up-cwork__genrefthumb">
                <img :src="url" :alt="`参考图 ${index + 1}`" />
                <button v-if="isUploadedReference(url)" type="button" aria-label="移除上传的参考图" @pointerdown.stop @click="removeGeneratorReference(url)">×</button>
              </span>
              <button v-if="generatorReferenceUrls.length < 10" type="button" class="up-cwork__genrefadd" :disabled="uploadingReference" @pointerdown.stop @click="openGenRefPicker">
                <span>＋</span><small>{{ uploadingReference ? '上传中…' : '添加参考图' }}</small>
              </button>
            </div>
            <input ref="genRefInput" class="up-cwork__file" type="file" accept="image/png,image/jpeg,image/webp,image/gif" multiple @change="onGenRefPick" />
          </div>
          <div class="up-cwork__genpromptwrap">
            <div class="up-cwork__genprompttools">
              <button
                type="button"
                class="up-cwork__mentiontrigger"
                :aria-expanded="mentionOpen"
                aria-haspopup="listbox"
                aria-controls="canvas-gen-mention-list"
                title="引用当前画布的其他文本或图片节点"
                @mousedown.prevent
                @click="openMentionPickerFromButton"
              >@ 引用节点</button>
              <small>输入 @ 可直接过滤节点</small>
            </div>
            <textarea
              ref="genPromptInput"
              v-model="genPrompt"
              class="up-cwork__genprompt"
              rows="4"
              :placeholder="generatorReferenceUrl ? '描述你想怎样修改参考图…' : '描述你想生成的画面…'"
              aria-label="生成提示词"
              aria-autocomplete="list"
              aria-haspopup="listbox"
              aria-controls="canvas-gen-mention-list"
              :aria-activedescendant="mentionActiveOptionId"
              @input="onGenPromptInput"
              @click="onGenPromptClick"
              @keyup="onGenPromptKeyup"
              @keydown="onGenPromptKeydown"
              @compositionstart="onGenPromptCompositionStart"
              @compositionend="onGenPromptCompositionEnd"
              @blur="onGenPromptBlur"
            ></textarea>
            <div v-if="mentionOpen" id="canvas-gen-mention-list" ref="mentionListRef" class="up-cwork__mentionlist" role="listbox" aria-label="引用画布节点">
              <p v-if="!mentionCandidates.length" class="up-cwork__mentionempty">没有匹配的文本或图片节点</p>
              <button
                v-for="(candidate, index) in mentionCandidates"
                :id="`canvas-gen-mention-option-${index}`"
                :key="candidate.id"
                type="button"
                role="option"
                class="up-cwork__mentionoption"
                :class="{ 'is-active': index === mentionActiveIndex }"
                :aria-selected="index === mentionActiveIndex"
                :data-mention-index="index"
                @mousedown.prevent
                @mouseenter="mentionIndex = index"
                @click="pickMentionCandidate(candidate)"
              >
                <span class="up-cwork__mentionicon" aria-hidden="true">{{ candidate.type === 'image' ? '▧' : 'T' }}</span>
                <span class="up-cwork__mentiontext">
                  <strong>{{ candidate.token }}</strong>
                  <small>{{ candidate.excerpt }}</small>
                </span>
                <span class="up-cwork__mentionkind">{{ candidate.type === 'image' ? '参考图' : '文本' }}{{ candidate.ambiguous ? ' · 带ID' : '' }}</span>
              </button>
            </div>
            <p class="up-cwork__genhint">发送时 @ 文本节点会替换为节点内容（单条 {{ CANVAS_MENTION_PER_REFERENCE_LIMIT }} 字、合计 {{ CANVAS_MENTION_TOTAL_LIMIT }} 字）；@ 图片节点会加入参考图。同名或冲突节点自动加 #短ID 精确引用。</p>
          </div>
          <div v-if="hasPendingMask" class="up-cwork__maskready" role="status">
            <img :src="maskPreviewUrl" alt="局部重绘蒙版预览" />
            <div class="up-cwork__maskreadytext">
              <strong>局部重绘蒙版已就绪</strong>
              <small>已涂抹的区域会重绘，本地会锁定未涂抹区域像素（只使用当前主图与蒙版）；点击下方按钮前不会发起请求或扣费。</small>
            </div>
            <button type="button" class="up-btn up-btn--sm" :disabled="genBusy" @click="clearCanvasMask">清除蒙版</button>
          </div>
          <p v-if="maskTargetIssue" class="up-cwork__generror" role="alert">{{ maskTargetIssue }}</p>
          <p v-if="genLoadingModels" class="up-cwork__genhint">正在读取图像模型…</p>
          <p v-else-if="!genModels.length" class="up-cwork__genhint">{{ genError || creativeCatalogEmptyMessage(genOperation) }}</p>
          <template v-else>
            <label class="up-cwork__genfield">模型
              <select v-model="genModel">
                <option v-if="genModel && !genModels.some((item) => item.model === genModel)" :value="genModel" disabled>{{ genModel }}（当前不可用）</option>
                <option v-for="item in genModels" :key="item.model" :value="item.model">{{ item.display_name || item.model }}</option>
              </select>
            </label>
            <div class="up-cwork__genrow">
              <label class="up-cwork__genfield">尺寸
                <select v-model="genSize">
                  <option v-if="genSize && !genSizeOptions.some((option) => option.value === genSize)" :value="genSize" disabled>{{ genSize }}（当前不可用）</option>
                  <option v-for="option in genSizeOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
                </select>
              </label>
              <label class="up-cwork__genfield">张数
                <select v-model.number="genCount">
                  <option v-if="!genCountOptions.includes(genCount)" :value="genCount" disabled>{{ genCount }} 张（当前不可用）</option>
                  <option v-for="count in genCountOptions" :key="count" :value="count">{{ count }} 张</option>
                </select>
              </label>
              <label class="up-cwork__genfield">质量
                <select v-model="genQuality">
                  <option value="auto">自动</option><option value="high">高</option><option value="medium">标准</option><option value="low">快速</option>
                </select>
              </label>
            </div>
            <p v-if="genError" class="up-cwork__generror">{{ genError }}</p>
            <div class="up-cwork__genactions">
              <small>使用当前账号余额，按次计费；失败不扣费。</small>
              <button type="button" class="up-btn up-btn--primary" :disabled="genBusy || !!maskTargetIssue" @click="generateForNode">{{ genBusy ? '处理中…' : generatorReferenceUrl ? '开始编辑' : '生成图片' }}</button>
            </div>
          </template>
        </div>

        <div v-if="assistantOpen" class="up-cwork__gen up-cwork__assistant" aria-label="画布助手">
          <div class="up-cwork__genhead">
            <strong>画布助手</strong>
            <span>{{ assistantScopeLabel }}</span>
            <button type="button" class="up-iconbtn" aria-label="关闭画布助手" @pointerdown.stop @click="assistantOpen = false">×</button>
          </div>
          <p v-if="assistantLoadingModels" class="up-cwork__genhint">正在读取文本模型…</p>
          <p v-else-if="!assistantModels.length" class="up-cwork__genhint">{{ assistantError || '当前没有可用文本模型' }}</p>
          <template v-else>
            <textarea v-model="assistantInput" class="up-cwork__genprompt" rows="3" placeholder="说说想怎么改、想画什么；助手会读取选中节点和上游节点…" aria-label="画布助手输入"></textarea>
            <p v-if="assistantError" class="up-cwork__generror">{{ assistantError }}</p>
            <div v-if="assistantReply" class="up-cwork__assistreply">
              <p>{{ assistantReply }}</p>
              <pre v-if="assistantPrompt">{{ assistantPrompt }}</pre>
              <button v-if="assistantPrompt" type="button" class="up-btn up-btn--sm" @click="insertAssistantPrompt">插入为文本节点</button>
            </div>
            <div class="up-cwork__genactions">
              <select v-model="assistantModel" aria-label="文本模型" class="up-cwork__assistmodel">
                <option v-for="item in assistantModels" :key="item.model" :value="item.model">{{ item.display_name || item.model }}</option>
              </select>
              <button type="button" class="up-btn up-btn--primary" :disabled="assistantBusy || !assistantInput.trim()" @click="askCanvasAssistant">{{ assistantBusy ? '思考中…' : '问助手' }}</button>
            </div>
            <small class="up-cwork__genhint">按文本模型 token 用量计费；助手只读取当前选区与上游节点。</small>
          </template>
        </div>

        <div class="up-cwork__dock" role="toolbar" aria-label="画布工具">
          <button type="button" class="up-btn up-btn--sm" @click="addNode('text')">＋ 文本</button>
          <button type="button" class="up-btn up-btn--sm" @click="addNode('image')">＋ 图片</button>
          <button type="button" class="up-btn up-btn--sm" :disabled="uploadingImage" @click="openImagePicker">{{ uploadingImage ? '上传中…' : '上传图片' }}</button>
          <input ref="uploadInput" class="up-cwork__file" type="file" accept="image/png,image/jpeg,image/webp,image/gif" multiple @change="onUploadPick" />
          <span class="up-cwork__docksep" aria-hidden="true"></span>
          <button type="button" class="up-btn up-btn--sm" :disabled="!selectedIds.length" title="复制选中节点 (Ctrl+C)" @click="copySelected">复制</button>
          <button type="button" class="up-btn up-btn--sm" :disabled="!clipboardNodeCount" title="粘贴节点 (Ctrl+V)" @click="pasteCopied">粘贴</button>
          <button type="button" class="up-btn up-btn--sm" :disabled="!undoStack.length" @click="undo">↶ 撤销</button>
          <button type="button" class="up-btn up-btn--sm" :disabled="!redoStack.length" @click="redo">↷ 重做</button>
          <button type="button" class="up-btn up-btn--sm" @click="cycleBackground">外观：{{ backgroundLabel }}</button>
          <button type="button" class="up-btn up-btn--sm" :aria-pressed="assistantOpen" @click="toggleAssistant">✦ 助手</button>
          <button type="button" class="up-btn up-btn--sm" :disabled="!selectedIds.length && !selectedEdgeId" @click="deleteSelection">删除</button>
        </div>
      </div>
    </section>

    <div v-else-if="loading" class="up-cwork__state">正在打开画布…</div>
    <div v-else class="up-cwork__state">
      <p>没有找到这张画布。</p>
      <RouterLink :to="{ name: 'canvas-library' }" class="up-btn">返回画布库</RouterLink>
    </div>
    <Teleport to="body">
      <div
        v-if="arrangeOpen"
        id="canvas-arrange-panel"
        ref="arrangePanelRef"
        class="up-cwork__arrange"
        role="group"
        aria-label="对齐与等距分布"
        :style="{ left: `${arrangePanelPosition.left}px`, top: `${arrangePanelPosition.top}px` }"
        @pointerdown.stop
        @keydown="onArrangePanelKeydown"
        @focusout="onArrangeFocusOut"
      >
        <div class="up-cwork__arrangehead">
          <strong>对齐</strong>
          <small>至少 2 个顶层节点</small>
        </div>
        <div class="up-cwork__arrangegrid is-align" role="group" aria-label="对齐方式">
          <span v-for="option in ALIGN_OPTIONS" :key="option.mode" class="up-cwork__arrangecell" :title="alignActionTitle(option)">
            <button
              type="button"
              class="up-cwork__arrangeitem"
              :disabled="!canAlignSelection"
              :title="alignActionTitle(option)"
              @click="applySelectionAlign(option.mode)"
            >{{ option.label }}</button>
          </span>
        </div>
        <div class="up-cwork__arrangehead">
          <strong>等距分布</strong>
          <small>至少 3 个，首尾不动</small>
        </div>
        <div class="up-cwork__arrangegrid is-distribute" role="group" aria-label="等距分布方式">
          <span v-for="option in DISTRIBUTE_OPTIONS" :key="option.axis" class="up-cwork__arrangecell" :title="distributeActionTitle(option)">
            <button
              type="button"
              class="up-cwork__arrangeitem"
              :disabled="!canDistributeSelection"
              :title="distributeActionTitle(option)"
              @click="applySelectionDistribute(option.axis)"
            >{{ option.label }}</button>
          </span>
        </div>
        <p class="up-cwork__arrangehint">分组随组移动，组内相对位置、连线与内容不变；仅改选中节点坐标，可撤销。</p>
      </div>
    </Teleport>
    <AppDialog :open="shortcutsOpen" title="画布快捷键" eyebrow="CANVAS SHORTCUTS" width="580px" @close="shortcutsOpen = false">
      <div class="up-cwork__shortcuts">
        <p>画布获得焦点时生效；在输入框/文本域内不会触发。拖动节点时按住 <kbd>Alt</kbd> 可临时关闭吸附。</p>
        <div class="up-cwork__shortcutgrid">
          <span><kbd>Ctrl/Cmd</kbd> + <kbd>C</kbd> / <kbd>V</kbd></span><span>复制 / 粘贴选中节点与连线（V 优先粘贴剪贴板图片）</span>
          <span><kbd>Ctrl/Cmd</kbd> + <kbd>A</kbd></span><span>全选所有节点</span>
          <span><kbd>Ctrl/Cmd</kbd> + <kbd>G</kbd></span><span>分组选中节点（加 Shift 解组）</span>
          <span><kbd>Ctrl/Cmd</kbd> + <kbd>Z</kbd></span><span>撤销（加 Shift 为重做）</span>
          <span><kbd>Ctrl/Cmd</kbd> + <kbd>Y</kbd></span><span>重做</span>
          <span><kbd>Delete</kbd> / <kbd>Backspace</kbd></span><span>删除选中节点或连线</span>
          <span><kbd>Esc</kbd></span><span>取消选择 / 退出当前连接或框选</span>
          <span><kbd>Shift</kbd>/<kbd>Ctrl</kbd>/<kbd>Cmd</kbd> + 拖动空白</span><span>框选节点（可追加）</span>
          <span>滚轮</span><span>以指针位置为中心缩放画布</span>
          <span>拖动节点 / 小地图</span><span>对齐参考线与吸附；小地图点击/拖动可定位视口</span>
          <span>右键节点</span><span>节点操作菜单（生成/编辑、局部重绘、扩图、裁剪、切图、多角度、图片信息、复制、重命名、删除…）</span>
          <span>悬停 / Tab 聚焦节点</span><span>节点上方快捷工具条（生成/编辑、复制、更多、删除）；鼠标移出或焦点离开后收起</span>
          <span>双击空白</span><span>在指针位置添加文本节点</span>
        </div>
      </div>
    </AppDialog>

    <CanvasGenerationPrefsDialog
      :open="prefsDialogOpen"
      :prefs="generationPrefs"
      @close="prefsDialogOpen = false"
      @update:prefs="saveGenerationPrefs"
    />

    <AppDialog :open="mcpGuideOpen" title="MCP 接入：让外部 Agent 读写画布" eyebrow="CANVAS MCP" width="680px" @close="mcpGuideOpen = false">
      <div class="up-cwork__mcpguide">
        <p>在支持 <strong>Streamable HTTP</strong> 的 MCP 客户端（如 Claude Code / Codex 等）中配置下面的服务器，即可让 Agent 查看画布、添加文本/图片节点、连线、上传参考图，并在用户明确确认后按账号钱包生成图片。</p>
        <ol>
          <li>打开 <RouterLink :to="{ name: 'keys' }" class="up-link" @click="mcpGuideOpen = false">用户端 → API 密钥</RouterLink>，新建一条专用密钥（必须是绑定你账号的用户 key；管理员/旧无 owner key 会被拒绝）。</li>
          <li>在 MCP 客户端里使用以下 URL，并把 <code>Authorization: Bearer &lt;用户端 API 密钥&gt;</code> 放进请求头。</li>
          <li>先让 Agent 调 <code>list_canvases</code> → <code>read_canvas</code>；所有节点 id 都来自读回结果，不要手编。</li>
        </ol>
        <div class="up-cwork__mcprow">
          <span>MCP URL</span>
          <code>{{ mcpEndpoint }}</code>
          <button type="button" class="up-btn up-btn--sm" @click="copyMcpText(mcpEndpoint, 'url')">{{ mcpCopied === 'url' ? '已复制' : '复制' }}</button>
        </div>
        <div class="up-cwork__mcprow">
          <span>配置示例（mcpServers）</span>
          <button type="button" class="up-btn up-btn--sm" @click="copyMcpText(mcpConfigText, 'config')">{{ mcpCopied === 'config' ? '已复制' : '复制配置' }}</button>
        </div>
        <pre>{{ mcpConfigText }}</pre>
        <p><strong>可用工具（20 个）：</strong>list_canvases、read_canvas、create_canvas、create_node（text / image）、update_node、duplicate_node（复制节点，新 id/主图）、connect_nodes、delete_connection、delete_node、delete_canvas（必须 base_revision + confirm=true）、upload_reference、update_canvas（改标题/背景/视口）、group_nodes、ungroup_nodes、list_image_models（只读目录/价格）、generate_image（必须 confirm=true，真实计费）、get_generation_task（轮询任务）、list_generation_tasks（只读列出/筛选自己的生图任务）、apply_generation_result（成功任务回填已有 image 节点，需 base_revision，按 task_id 幂等，不扣费）、get_wallet（只读余额/冻结/近30天用量/最近5条消费，单位分）。</p>
        <p class="up-field__hint">安全边界：画布读写只限自己的 canvas_documents；写入带 revision 冲突保护（update_canvas / apply_generation_result / duplicate_node / delete_connection / delete_canvas 需 base_revision，冲突返回 state_conflict 后先 read_canvas 再重试；delete_canvas 还必须 confirm=true）；调用方传入的 image_url / reference_url 只接受本站 /images/（任务结果 URL 除外）；上传走本地校验（≤50MB）。<strong>生成计费</strong>：先 list_image_models 看模型与价格（generate_image 会按目录 capabilities 校验张数/尺寸），仅在用户明确同意后调用 generate_image(confirm=true)——它走现有任务队列 / LoggedCall / 内容审核，按当前账号钱包计费，失败不扣费；用 get_generation_task 轮询，成功后用 apply_generation_result 回填。重试同一次生成请带同一个 client_request_id：同账号同 id 无论 queued/running/succeeded/failed 都返回原任务、不重复计费；换新 id 或省略 id 时，任务终态后再调用才会新计费。可用 list_generation_tasks 查看任务，不要重复提交。每用户 120 次/分钟并写审计 user.canvas_mcp.*。完整说明见仓库 docs/canvas-mcp.md。</p>
      </div>
    </AppDialog>

    <AppDialog :open="promptReverseOpen" title="图片反推提示词" eyebrow="IMAGE → PROMPT" width="660px" @close="promptReverseOpen = false">
      <div class="up-cwork__reverse">
        <div class="up-cwork__reversesource">
          <img :src="promptReverseSource" alt="待反推的图片" />
        </div>
        <p class="up-field__hint">用文本/视觉模型观察这张图片，反推一段可直接用于生图的提示词。按所选模型的 token 用量计费；失败不扣费。</p>
        <label class="up-cwork__reversemodel">文本 / 视觉模型
          <select v-model="assistantModel" class="up-input" aria-label="反推提示词所用的文本模型" :disabled="promptReverseBusy || promptReverseLoadingModels">
            <option v-for="item in assistantModels" :key="item.model" :value="item.model">{{ item.display_name || item.model }}</option>
          </select>
        </label>
        <p v-if="promptReverseLoadingModels" class="up-field__hint">正在读取文本模型…</p>
        <p v-if="promptReverseError" class="up-cwork__reverseerror" role="alert">{{ promptReverseError }}</p>
        <div v-if="promptReversePrompt" class="up-cwork__reverseresult">
          <label for="canvas-reverse-prompt">反推提示词（可编辑）</label>
          <textarea id="canvas-reverse-prompt" v-model="promptReversePrompt" class="up-textarea" rows="6" />
          <p v-if="promptReverseReply" class="up-field__hint">{{ promptReverseReply }}</p>
        </div>
      </div>
      <template #footer>
        <button type="button" class="up-btn" @click="promptReverseOpen = false">关闭</button>
        <button v-if="promptReversePrompt" type="button" class="up-btn" @click="copyPromptReverse">复制提示词</button>
        <button v-if="promptReversePrompt" type="button" class="up-btn up-btn--primary" @click="applyPromptReverse">用此提示词编辑</button>
        <button type="button" class="up-btn up-btn--primary" :disabled="promptReverseBusy || promptReverseLoadingModels || !assistantModel" @click="runPromptReverse">{{ promptReverseBusy ? '正在反推…' : '开始反推' }}</button>
      </template>
    </AppDialog>

    <AppDialog :open="conflictDialogOpen" title="画布保存冲突" eyebrow="CANVAS CONFLICT" width="540px" @close="closeConflictDialog">
      <div class="up-cwork__conflict">
        <p>云端画布已被另一标签页或 MCP 更新，本次修改暂未覆盖云端，但已保存在本机冲突草稿中。</p>
        <p>「载入云端最新」会丢弃本机冲突草稿并读取云端版本；「用本机覆盖云端」会用你当前的画布覆盖云端最新修改（包括其他标签页或 MCP 刚写入的改动）。</p>
      </div>
      <template #footer>
        <button type="button" class="up-btn" :disabled="conflictBusy" @click="closeConflictDialog">取消</button>
        <button type="button" class="up-btn" :disabled="conflictBusy" @click="resolveConflict('cloud')">载入云端最新</button>
        <button type="button" class="up-btn up-btn--primary" :disabled="conflictBusy" @click="resolveConflict('local')">用本机覆盖云端</button>
      </template>
    </AppDialog>

    <GenBoxUpscaleDialog
      v-if="upscaleOpen"
      :source="upscaleSource"
      apply-label="用于当前画布"
      @close="upscaleOpen = false"
      @apply="applyUpscaleResult"
    />
    <CanvasCropDialog
      v-if="cropOpen"
      :source="cropSource"
      @close="cropOpen = false"
      @apply="applyCropResult"
    />
    <CanvasSliceDialog
      v-if="sliceOpen"
      :source="sliceSource"
      :title="sliceSourceTitle"
      @close="sliceOpen = false"
      @apply="applySliceResult"
    />
    <CanvasAngleDialog
      v-if="angleOpen"
      :source="angleSource"
      :title="angleSourceTitle"
      @close="angleOpen = false"
      @apply="applyAngleResult"
    />
    <CanvasTextDialog
      v-if="textDialogOpen"
      :title="textTargetTitle"
      :content="textTargetContent"
      @close="closeCanvasTextDialog"
      @apply="applyCanvasTextResult"
    />
    <CanvasImageInfoDialog
      v-if="imageInfoOpen && imageInfoNode"
      :node="imageInfoNode"
      :canvas-updated-at="doc?.updatedAt || ''"
      @close="imageInfoOpen = false"
    />
    <CanvasCompareDialog
      :open="compareOpen"
      :node="compareTargetNode"
      @close="closeCompareDialog"
    />
    <KlongMaskEditor
      :open="maskEditorOpen"
      :reference-file="maskEditor?.sourceFile || null"
      :existing-mask="maskEditorExistingMask"
      title="画布局部重绘蒙版"
      eyebrow="CANVAS · 局部重绘"
      @close="closeMaskEditor"
      @apply="applyCanvasMask"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { toastError, toastInfo, toastSuccess } from '../toast'
import AppDialog from '../components/AppDialog.vue'
import CanvasAngleDialog from '../components/canvas/CanvasAngleDialog.vue'
import CanvasCompareDialog from '../components/canvas/CanvasCompareDialog.vue'
import CanvasCropDialog from '../components/canvas/CanvasCropDialog.vue'
import CanvasGenerationPrefsDialog from '../components/canvas/CanvasGenerationPrefsDialog.vue'
import CanvasImageInfoDialog from '../components/canvas/CanvasImageInfoDialog.vue'
import CanvasSliceDialog from '../components/canvas/CanvasSliceDialog.vue'
import CanvasTextDialog from '../components/canvas/CanvasTextDialog.vue'
import GenBoxUpscaleDialog from '../components/genbox/GenBoxUpscaleDialog.vue'
import KlongMaskEditor from '../components/KlongMaskEditor.vue'
import { assetsApi, billingApi, errorMessage, workshopApi } from '../api'
import { creativeCatalogEmptyMessage, ensureCreativeCatalog } from '../composables/useCreativeCatalog'
import { normalizeModelCapabilities } from '../composables/useModelCapabilities'
import {
  cloneCanvasDocument,
  createCanvasNode,
  makeCanvasId,
  nodeSpec,
} from '../canvas/document'
import { fitNodesViewport, screenToWorld, wheelZoomScale, zoomViewportAt } from '../canvas/viewport'
import { minimapBoxPixels, minimapNodeBox, minimapViewportBox, minimapWorldPoint } from '../canvas/minimap'
import {
  CANVAS_MENTION_MAX_IMAGES,
  CANVAS_MENTION_PER_REFERENCE_LIMIT,
  CANVAS_MENTION_TOTAL_LIMIT,
  appendMentionReferenceUrls,
  canvasMentionCandidates,
  insertMentionToken,
  mentionReplaceEnd,
  mentionTokenAt,
  resolveMentionPrompt,
  type CanvasMentionCandidate,
} from '../canvas/mentions'
import {
  CANVAS_CUTOUT_HANDOFF_KEY,
  applyImageToolToNode,
  canvasCutoutQuery,
  canvasMaskBlockReason,
  canvasMaskPrompt,
  canvasMaskSourceMatches,
  parseCanvasCutoutHandoff,
} from '../canvas/imageTools'
import type { CropPixelRect } from '../canvas/imageTools'
import { buildSliceNodes } from '../canvas/slice'
import type { CanvasSliceResult } from '../canvas/slice'
import { applyAngleResultToNode, angleSourceProblem } from '../canvas/angle'
import type { CanvasAngleResult } from '../canvas/angle'
import { selectCanvasCompare } from '../canvas/compareImages'
import { CANVAS_ALIGN_MIN_NODES, CANVAS_DISTRIBUTE_MIN_NODES, alignNodes, arrangeableNodeIds, distributeNodes } from '../canvas/arrange'
import type { CanvasAlignMode, CanvasArrangePlan, CanvasDistributeAxis } from '../canvas/arrange'
import { buildMaskCompositeAudit } from '../canvas/maskComposite'
import type { CanvasMaskCompositeAudit } from '../canvas/maskComposite'
import { compositeMaskedResults } from '../canvas/maskCompositeClient'
import { applyCanvasTextToNode } from '../canvas/textNode'
import type { CanvasTextResult } from '../canvas/textNode'
import {
  normalizeCanvasGenerationPreferences,
  preferenceDefaultsForOpen,
  readCanvasGenerationPreferences,
  rememberCanvasGenerationSuccess,
  writeCanvasGenerationPreferences,
} from '../canvas/generationPreferences'
import type { CanvasGenerationPreferences } from '../canvas/generationPreferences'
import { useUserAuthStore } from '../stores/auth'
import {
  canvasDocuments,
  canvasDocumentsError,
  canvasDocumentsStatus,
  ensureCanvasDocumentsLoaded,
  resolveCanvasConflict,
  saveCanvasDocuments,
} from '../canvas/store'
import type { CanvasConnection, CanvasDocument, CanvasNodeData } from '../canvas/types'
import type { CreativeCatalogItem, UserAsset, WorkshopGenerateResult, WorkshopItem } from '../types'

interface DragState {
  id: string
  pointerId: number
  startX: number
  startY: number
  originX: number
  originY: number
  moved: boolean
  memberOrigins?: Record<string, { x: number; y: number }>
}
interface PanState {
  pointerId: number
  startX: number
  startY: number
  originX: number
  originY: number
}
interface ResizeState {
  id: string
  handle: 'nw' | 'ne' | 'sw' | 'se'
  pointerId: number
  startX: number
  startY: number
  originX: number
  originY: number
  originW: number
  originH: number
  moved: boolean
}
interface ConnectState {
  fromId: string
  pointerId: number
  clientX: number
  clientY: number
}
interface MarqueeState {
  pointerId: number
  startX: number
  startY: number
  currentX: number
  currentY: number
  additive: boolean
}

/**
 * In-memory state for one Canvas 局部重绘 (mask) round trip. Mask bytes are
 * intentionally NOT part of the saved canvas document: the File + preview
 * object URL live only while the generator panel is open for this node and
 * its current primary image, and are revoked on node switch / panel close.
 */
interface CanvasMaskDraft {
  nodeId: string
  sourceImageId: string
  sourceUrl: string
  /** Primary image bytes, uploaded as the edit request's `images` field. */
  sourceFile: File
  /** PNG exported by the mask editor (transparent = repaint). */
  mask: File
  /** Object URL for the small preview in the generator panel. */
  previewUrl: string
}
/** Transient source data while the mask editor dialog is open. */
interface MaskEditorDraft {
  nodeId: string
  sourceImageId: string
  sourceUrl: string
  sourceFile: File
}

const RESIZE_HANDLES = ['nw', 'ne', 'sw', 'se'] as const
type ResizeHandle = (typeof RESIZE_HANDLES)[number]

const route = useRoute()
const router = useRouter()
const auth = useUserAuthStore()
const surfaceRef = ref<HTMLDivElement | null>(null)
const minimapRef = ref<HTMLDivElement | null>(null)
const doc = ref<CanvasDocument | null>(null)
const loading = ref(true)
const nodeQuery = ref('')
const sidebarOpen = ref(false)
const showMinimap = ref(true)
const shortcutsOpen = ref(false)
const prefsDialogOpen = ref(false)
const generationPrefs = ref<CanvasGenerationPreferences>({ useLast: false })
const mcpGuideOpen = ref(false)
const mcpCopied = ref('')
const snapGuides = ref<Array<{ axis: 'x' | 'y'; value: number }>>([])
const contextMenu = ref<{ nodeId: string; x: number; y: number } | null>(null)
const arrangeOpen = ref(false)
const arrangeButtonRef = ref<HTMLButtonElement | null>(null)
const arrangePanelRef = ref<HTMLDivElement | null>(null)
const arrangePanelPosition = ref({ left: 8, top: 8 })
let minimapPointerId: number | null = null
let minimapGrab: { x: number; y: number } | null = null
const mcpEndpoint = computed(() => `${window.location.origin}/api/user/canvas/mcp`)
const mcpConfigText = computed(() => JSON.stringify({
  mcpServers: {
    'qingmeng-canvas': {
      type: 'http',
      url: mcpEndpoint.value,
      headers: { Authorization: 'Bearer 用户端API密钥' },
    },
  },
}, null, 2))
async function copyMcpText(value: string, key: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(value)
    mcpCopied.value = key
    window.setTimeout(() => { if (mcpCopied.value === key) mcpCopied.value = '' }, 1800)
  } catch {
    toastError('复制失败，请手动选择并复制')
  }
}
const selectedIds = ref<string[]>([])
const selectedEdgeId = ref('')
const undoStack = ref<string[]>([])
const redoStack = ref<string[]>([])
let dragState: DragState | null = null
let panState: PanState | null = null
let resizeState: ResizeState | null = null
const connectState = ref<ConnectState | null>(null)
const marqueeState = ref<MarqueeState | null>(null)
const generatorNodeId = ref('')
const generatorReferenceUrl = ref('')
const generatorReferenceUrls = ref<string[]>([])
const genOperation = ref<'image.generate' | 'image.edit'>('image.generate')
const genPrompt = ref('')
const genPromptInput = ref<HTMLTextAreaElement | null>(null)
const mentionListRef = ref<HTMLDivElement | null>(null)
const mentionOpen = ref(false)
const mentionQuery = ref('')
const mentionStart = ref(0)
const mentionEnd = ref(0)
const mentionIndex = ref(0)
let mentionComposing = false
let mentionDismissed = false
let mentionBlurTimer: number | null = null
const genModel = ref('')
const genSize = ref('')
const genCount = ref(1)
const genQuality = ref('auto')
const genModels = ref<CreativeCatalogItem[]>([])
const genLoadingModels = ref(false)
const genBusy = ref(false)
const genError = ref('')
const retryingNodeId = ref('')
const sideTab = ref<'nodes' | 'assets' | 'prompts'>('nodes')
const assetItems = ref<UserAsset[]>([])
const promptItems = ref<WorkshopItem[]>([])
const assetLoading = ref(false)
const promptLoading = ref(false)
const assetError = ref('')
const promptError = ref('')
const assistantOpen = ref(false)
const assistantInput = ref('')
const assistantBusy = ref(false)
const assistantError = ref('')
const assistantReply = ref('')
const assistantPrompt = ref('')
const assistantModels = ref<CreativeCatalogItem[]>([])
const assistantModel = ref('')
const assistantLoadingModels = ref(false)
const assistantHistory = ref<Array<{ role: 'user' | 'assistant'; content: string }>>([])
const promptReverseOpen = ref(false)
const promptReverseSource = ref('')
const promptReverseNodeId = ref('')
const promptReversePrompt = ref('')
const promptReverseReply = ref('')
const promptReverseError = ref('')
const promptReverseBusy = ref(false)
const promptReverseLoadingModels = ref(false)
const conflictDialogOpen = ref(false)
const conflictBusy = ref(false)
const upscaleOpen = ref(false)
const upscaleSource = ref('')
const upscaleSourceImageId = ref('')
const upscaleTargetNodeId = ref('')
const cropOpen = ref(false)
const cropSource = ref('')
const cropSourceImageId = ref('')
const cropTargetNodeId = ref('')
const sliceOpen = ref(false)
const sliceSource = ref('')
const sliceSourceImageId = ref('')
const sliceSourceTitle = ref('')
const sliceTargetNodeId = ref('')
const angleOpen = ref(false)
const angleSource = ref('')
const angleSourceRaw = ref('')
const angleSourceImageId = ref('')
const angleSourceTitle = ref('')
const angleTargetNodeId = ref('')
const imageInfoOpen = ref(false)
const imageInfoTargetNodeId = ref('')
const compareOpen = ref(false)
const compareTargetNodeId = ref('')
const textDialogOpen = ref(false)
const textTargetNodeId = ref('')
const textTargetTitle = ref('')
const textTargetContent = ref('')
const cutoutOpening = ref(false)
const canvasMask = ref<CanvasMaskDraft | null>(null)
const maskEditorOpen = ref(false)
const maskEditor = ref<MaskEditorDraft | null>(null)
const maskOpening = ref(false)
const uploadInput = ref<HTMLInputElement | null>(null)
const genRefInput = ref<HTMLInputElement | null>(null)
const uploadingImage = ref(false)
const uploadingReference = ref(false)
const clipboardNodeCount = ref(0)
let canvasClipboard: { nodes: CanvasNodeData[]; edges: CanvasConnection[]; pasteCount: number } | null = null
let saveTimer: number | null = null
let ready = false
let lastSaved = ''
let applyingGeneratorDefaults = false
let generatorOpenRun = 0
let staleLoadingTimer: number | null = null
let saving = false
let saveQueued = false

const workspaceId = computed(() => String(route.params.id || ''))
/** Preferences are per portal user; an empty uid disables read/write. */
const generationPrefsUid = computed(() => String(auth.user?.id || '').trim())
const filteredNodes = computed(() => {
  const q = nodeQuery.value.trim().toLowerCase()
  return (doc.value?.nodes || []).filter((node) => !q || `${node.title}\n${node.type}`.toLowerCase().includes(q))
})
const sideSearchPlaceholder = computed(() => sideTab.value === 'assets' ? '搜索资产…' : sideTab.value === 'prompts' ? '搜索提示词…' : '搜索节点…')
const filteredAssets = computed(() => {
  const q = nodeQuery.value.trim().toLowerCase()
  return assetItems.value.filter((asset) => !q || `${asset.prompt}\n${asset.model}\n${asset.source}`.toLowerCase().includes(q))
})
const filteredPrompts = computed(() => {
  const q = nodeQuery.value.trim().toLowerCase()
  return promptItems.value.filter((item) => !q || `${item.title}\n${item.description || ''}\n${item.category || ''}\n${(item.tags || []).join(' ')}`.toLowerCase().includes(q))
})
const backgroundLabel = computed(() => doc.value?.backgroundMode === 'lines' ? '网格' : doc.value?.backgroundMode === 'blank' ? '空白' : '点阵')
const selectedActionNode = computed(() => selectedIds.value.length === 1
  ? doc.value?.nodes.find((node) => node.id === selectedIds.value[0]) || null
  : null)
const selectedNodes = computed(() => {
  const ids = new Set(selectedIds.value)
  return (doc.value?.nodes || []).filter((node) => ids.has(node.id))
})
const selectedGroups = computed(() => selectedNodes.value.filter((node) => node.type === 'group'))
const contextNode = computed(() => contextMenu.value
  ? doc.value?.nodes.find((node) => node.id === contextMenu.value?.nodeId) || null
  : null)
const canGroupSelection = computed(() =>
  selectedNodes.value.length >= 2 && selectedNodes.value.every((node) => node.type !== 'group'))
const arrangeableCount = computed(() => arrangeableNodeIds(doc.value?.nodes || [], selectedIds.value).length)
const canAlignSelection = computed(() => arrangeableCount.value >= CANVAS_ALIGN_MIN_NODES)
const canDistributeSelection = computed(() => arrangeableCount.value >= CANVAS_DISTRIBUTE_MIN_NODES)
const arrangeTriggerTitle = computed(() => {
  if (canDistributeSelection.value) return '对齐或等距分布选中的顶层节点（分组随组移动，可撤销）'
  if (canAlignSelection.value) return '对齐选中的 2 个顶层节点（再选 1 个顶层节点可等距分布；可撤销）'
  return '至少选中 2 个顶层节点后可对齐；分组内的子节点随组移动，不单独参与对齐'
})
const arrangeTriggerAriaLabel = computed(() => `对齐与等距分布，可调整 ${arrangeableCount.value} 个顶层节点`)
const selectedImageUrl = computed(() => selectedActionNode.value ? primaryImage(selectedActionNode.value) : '')
const selectedImageDownloadName = computed(() => {
  const node = selectedActionNode.value
  const url = selectedImageUrl.value
  if (!node || !url) return 'canvas-image.png'
  const match = url.split('?')[0].match(/\.([a-z0-9]+)$/i)
  return `${(node.title || 'canvas-image').replace(/[\\/:*?"<>|]/g, '_')}.${match?.[1] || 'png'}`
})
const imageInfoNode = computed(() => doc.value?.nodes.find((node) => node.id === imageInfoTargetNodeId.value) || null)
const compareTargetNode = computed(() => doc.value?.nodes.find((node) => node.id === compareTargetNodeId.value) || null)
// 「前后对比」 only reads metadata.images: the button appears for every image
// node that has at least one image, and is disabled (with an explanatory
// title / dialog message) when only one image exists or all URLs are the same.
const compareCandidateNode = computed(() => {
  const node = selectedActionNode.value
  if (!node || node.type !== 'image' || !nodeImages(node).length) return null
  return node
})
const selectedCompare = computed(() => selectCanvasCompare(compareCandidateNode.value, absoluteImageUrl))
const contextCompareNode = computed(() => {
  const node = contextNode.value
  if (!node || node.type !== 'image' || !nodeImages(node).length) return null
  return node
})
const contextCompare = computed(() => selectCanvasCompare(contextCompareNode.value, absoluteImageUrl))
const angleStillMatches = computed(() => {
  if (!angleOpen.value) return true
  const node = selectedActionNode.value
  if (!node || node.type !== 'image' || node.id !== angleTargetNodeId.value) return false
  return activeImageId(node) === angleSourceImageId.value
    && absoluteImageUrl(primaryImage(node)) === angleSource.value
})
const saveLabel = computed(() => {
  if (canvasDocumentsStatus.value === 'saving') return '正在保存…'
  if (canvasDocumentsStatus.value === 'error') return '保存失败，点击重试'
  if (canvasDocumentsStatus.value === 'conflict') return '画布冲突，点击处理'
  return '已保存'
})
const surfaceStyle = computed(() => ({
  background: doc.value?.backgroundMode === 'blank' ? 'transparent' : undefined,
}))
const worldStyle = computed(() => {
  const viewport = doc.value?.viewport || { x: 0, y: 0, k: 1 }
  return {
    transform: `translate3d(${viewport.x}px, ${viewport.y}px, 0) scale(${viewport.k})`,
    transformOrigin: '0 0',
  }
})
const renderedEdges = computed(() => {
  const current = doc.value
  if (!current) return [] as Array<{ id: string; path: string }>
  const byId = new Map(current.nodes.map((node) => [node.id, node]))
  return current.connections.flatMap((edge) => {
    const from = byId.get(edge.fromNodeId)
    const to = byId.get(edge.toNodeId)
    if (!from || !to) return []
    const x1 = from.position.x + from.width
    const y1 = from.position.y + from.height / 2
    const x2 = to.position.x
    const y2 = to.position.y + to.height / 2
    const c = Math.max(Math.abs(x2 - x1) * 0.5, 50)
    return [{ id: edge.id, path: `M ${x1} ${y1} C ${x1 + c} ${y1}, ${x2 - c} ${y2}, ${x2} ${y2}` }]
  })
})
const minimapGeometry = computed(() => {
  const current = doc.value
  if (!current || !current.nodes.length) return null
  const k = current.viewport.k || 1
  const rect = surfaceRef.value?.getBoundingClientRect()
  const screenWidth = rect?.width || 800
  const screenHeight = rect?.height || 600
  const viewLeft = -current.viewport.x / k
  const viewTop = -current.viewport.y / k
  const viewRight = viewLeft + screenWidth / k
  const viewBottom = viewTop + screenHeight / k
  let minX = Math.min(viewLeft, ...current.nodes.map((node) => node.position.x))
  let minY = Math.min(viewTop, ...current.nodes.map((node) => node.position.y))
  let maxX = Math.max(viewRight, ...current.nodes.map((node) => node.position.x + node.width))
  let maxY = Math.max(viewBottom, ...current.nodes.map((node) => node.position.y + node.height))
  const padX = Math.max(20, (maxX - minX) * 0.04)
  const padY = Math.max(20, (maxY - minY) * 0.04)
  minX -= padX
  minY -= padY
  maxX += padX
  maxY += padY
  return { minX, minY, maxX, maxY, w: Math.max(1, maxX - minX), h: Math.max(1, maxY - minY) }
})
const minimapBoxes = computed(() => {
  const current = doc.value
  const geometry = minimapGeometry.value
  if (!current || !geometry) return []
  return current.nodes.map((node) => {
    const box = minimapNodeBox(node, geometry)
    return {
      id: node.id,
      left: `${box.left}%`,
      top: `${box.top}%`,
      width: `${box.width}%`,
      height: `${box.height}%`,
    }
  })
})
const minimapViewport = computed(() => {
  const current = doc.value
  const geometry = minimapGeometry.value
  if (!current || !geometry) return null
  const rect = surfaceRef.value?.getBoundingClientRect()
  const box = minimapViewportBox(current.viewport, { width: rect?.width || 800, height: rect?.height || 600 }, geometry)
  return {
    left: `${box.left}%`,
    top: `${box.top}%`,
    width: `${box.width}%`,
    height: `${box.height}%`,
  }
})
/** Keep hover toolbars in the viewport and clear of the node itself. */
const toolbarPlacements = computed<Record<string, Record<string, boolean>>>(() => {
  const current = doc.value
  const surface = surfaceRef.value
  const placements: Record<string, Record<string, boolean>> = {}
  if (!current || !surface) return placements
  const rect = surface.getBoundingClientRect()
  const k = current.viewport.k || 1
  for (const node of current.nodes) {
    const left = current.viewport.x + node.position.x * k
    const top = current.viewport.y + node.position.y * k
    const right = left + node.width * k
    const bottom = top + node.height * k
    placements[node.id] = {
      'is-below': top < 96 && bottom + 44 <= rect.height - 72,
      'is-start': left < 110,
      'is-end': left >= 110 && right > rect.width - 110,
    }
  }
  return placements
})

const connectionDraftPath = computed(() => {
  const current = doc.value
  const state = connectState.value
  const surface = surfaceRef.value
  if (!current || !state || !surface) return ''
  const from = current.nodes.find((node) => node.id === state.fromId)
  if (!from) return ''
  const world = screenToWorld(state.clientX, state.clientY, surface.getBoundingClientRect(), current.viewport)
  const x1 = from.position.x + from.width
  const y1 = from.position.y + from.height / 2
  const c = Math.max(Math.abs(world.x - x1) * 0.5, 50)
  return `M ${x1} ${y1} C ${x1 + c} ${y1}, ${world.x - c} ${world.y}, ${world.x} ${world.y}`
})

const marqueeBox = computed<Record<string, string> | null>(() => {
  const state = marqueeState.value
  const surface = surfaceRef.value
  if (!state || !surface) return null
  const rect = surface.getBoundingClientRect()
  const left = Math.min(state.startX, state.currentX) - rect.left
  const top = Math.min(state.startY, state.currentY) - rect.top
  return {
    left: `${left}px`,
    top: `${top}px`,
    width: `${Math.abs(state.currentX - state.startX)}px`,
    height: `${Math.abs(state.currentY - state.startY)}px`,
  }
})
const generatorNode = computed(() => doc.value?.nodes.find((node) => node.id === generatorNodeId.value) || null)
const generatorReferenceHint = computed(() => {
  const node = generatorNode.value
  if (!node) return ''
  const count = generatorReferenceUrls.value.length
  if (canvasMask.value && canvasMask.value.nodeId === node.id) return '局部重绘仅上传当前主图与蒙版；其他参考图本次不会使用'
  if (!count) return '可选：连接图片节点，或点「添加参考图」；最多 10 张'
  const cap = count >= 10 ? '（已达上限，超出 10 张的部分不会使用）' : ''
  return node.type === 'image'
    ? `将使用当前图片${count > 1 ? `及 ${count - 1} 张连线参考图` : ''}编辑；结果会追加到本节点${cap}`
    : `已找到 ${count} 张连线/上传参考图；生成结果会新建图片节点并连线${cap}`
})
const genCapabilities = computed(() => normalizeModelCapabilities(genModels.value.find((item) => item.model === genModel.value)?.capabilities))
const genSizeOptions = computed(() => genCapabilities.value.size_options)
const genCountOptions = computed(() => Array.from({ length: genCapabilities.value.max_n }, (_, index) => index + 1))
const hasPendingMask = computed(() => !!canvasMask.value && canvasMask.value.nodeId === generatorNodeId.value)
const maskPreviewUrl = computed(() => canvasMask.value?.previewUrl || '')
const maskTargetIssue = computed(() => {
  const mask = canvasMask.value
  const node = generatorNode.value
  if (!mask || !node) return ''
  return canvasMaskBlockReason({
    nodeType: node.type,
    nodeId: node.id,
    imageId: activeImageId(node),
    imageUrl: absoluteImageUrl(primaryImage(node)),
    mask,
    supportsMask: genCapabilities.value.supports_mask,
  })
})
const maskEditorExistingMask = computed<File | null>(() => {
  const editor = maskEditor.value
  const mask = canvasMask.value
  if (!editor || !mask) return null
  return canvasMaskSourceMatches(mask, {
    nodeId: editor.nodeId,
    imageId: editor.sourceImageId,
    imageUrl: editor.sourceUrl,
  }) ? mask.mask : null
})
/**
 * True while the pending mask still belongs to the generator node's current
 * primary image. Becomes false on thumbnail switch / upscale / crop / undo,
 * which clears the mask instead of sending stale bytes.
 */
const maskSourceValid = computed(() => {
  const mask = canvasMask.value
  if (!mask) return true
  const node = generatorNode.value
  // Node switches and panel closes are handled by the generatorNodeId watcher.
  if (!node || node.id !== mask.nodeId) return true
  return canvasMaskSourceMatches(mask, {
    nodeId: node.id,
    imageId: activeImageId(node),
    imageUrl: absoluteImageUrl(primaryImage(node)),
  })
})
const mentionCandidates = computed(() => canvasMentionCandidates(doc.value?.nodes || [], {
  excludeId: generatorNodeId.value,
  query: mentionQuery.value,
}))
const mentionActiveIndex = computed(() => {
  const total = mentionCandidates.value.length
  return total ? Math.min(Math.max(mentionIndex.value, 0), total - 1) : 0
})
const mentionActiveOptionId = computed(() => mentionOpen.value && mentionCandidates.value.length
  ? `canvas-gen-mention-option-${mentionActiveIndex.value}`
  : undefined)
function closeMentionList(): void {
  mentionOpen.value = false
  mentionQuery.value = ''
  mentionIndex.value = 0
}
function resetMentionState(): void {
  closeMentionList()
  mentionStart.value = 0
  mentionEnd.value = 0
  mentionComposing = false
  mentionDismissed = false
  if (mentionBlurTimer !== null) {
    window.clearTimeout(mentionBlurTimer)
    mentionBlurTimer = null
  }
}
function revealMentionOption(index: number): void {
  void nextTick(() => {
    const option = mentionListRef.value?.querySelector<HTMLElement>(`[data-mention-index="${index}"]`)
    option?.scrollIntoView({ block: 'nearest' })
  })
}
/**
 * Recompute the mention token from the real textarea value/caret rather than
 * genPrompt: v-model updates arrive in the same input event and reading the
 * element keeps the two in lockstep during IME composition and pastes.
 */
function refreshMentionFromTextarea(input: HTMLTextAreaElement | null): void {
  if (!input || !generatorNode.value || mentionDismissed) {
    if (mentionOpen.value) closeMentionList()
    return
  }
  if (input.selectionStart !== input.selectionEnd) {
    if (mentionOpen.value) closeMentionList()
    return
  }
  const token = mentionTokenAt(input.value, input.selectionStart)
  if (!token) {
    if (mentionOpen.value) closeMentionList()
    return
  }
  const changed = !mentionOpen.value || token.query !== mentionQuery.value || token.start !== mentionStart.value
  mentionStart.value = token.start
  mentionEnd.value = token.end
  mentionQuery.value = token.query
  mentionOpen.value = true
  if (changed) mentionIndex.value = 0
}
function onGenPromptInput(event: Event): void {
  // IME composition text is provisional: do not filter on pinyin and never
  // intercept Enter/arrow keys until compositionend delivers the final text.
  if (mentionComposing || (event as InputEvent).isComposing) return
  mentionDismissed = false
  refreshMentionFromTextarea(event.target as HTMLTextAreaElement)
}
function onGenPromptClick(event: MouseEvent): void {
  if (mentionComposing) return
  mentionDismissed = false
  refreshMentionFromTextarea(event.target as HTMLTextAreaElement)
}
function onGenPromptKeyup(event: KeyboardEvent): void {
  if (mentionComposing || event.isComposing) return
  if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return
  refreshMentionFromTextarea(event.target as HTMLTextAreaElement)
}
function onGenPromptCompositionStart(): void {
  mentionComposing = true
}
function onGenPromptCompositionEnd(event: CompositionEvent): void {
  mentionComposing = false
  mentionDismissed = false
  const input = event.target as HTMLTextAreaElement
  void nextTick(() => refreshMentionFromTextarea(input))
}
function onGenPromptBlur(): void {
  if (!mentionOpen.value) return
  if (mentionBlurTimer !== null) window.clearTimeout(mentionBlurTimer)
  mentionBlurTimer = window.setTimeout(() => {
    mentionBlurTimer = null
    const active = document.activeElement as HTMLElement | null
    if (active === genPromptInput.value || (active && mentionListRef.value?.contains(active))) return
    closeMentionList()
  }, 0)
}
function onGenPromptKeydown(event: KeyboardEvent): void {
  if (mentionComposing || event.isComposing || event.keyCode === 229) return
  if (!mentionOpen.value) return
  if (event.key === 'Escape') {
    event.preventDefault()
    event.stopPropagation()
    mentionDismissed = true
    closeMentionList()
    return
  }
  const total = mentionCandidates.value.length
  if (!total) return
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault()
    const delta = event.key === 'ArrowDown' ? 1 : -1
    mentionIndex.value = (mentionActiveIndex.value + delta + total) % total
    revealMentionOption(mentionIndex.value)
    return
  }
  if (event.key === 'Enter') {
    event.preventDefault()
    const candidate = mentionCandidates.value[mentionActiveIndex.value]
    if (candidate) pickMentionCandidate(candidate)
  }
}
function openMentionPickerFromButton(): void {
  const input = genPromptInput.value
  if (!input || !generatorNode.value) return
  const value = genPrompt.value
  // The trigger uses mousedown.prevent so an unfocused textarea keeps its
  // stale caret at 0; append at the end in that case instead of the start.
  const focused = document.activeElement === input
  const selectionStart = focused ? Math.max(0, Math.min(value.length, input.selectionStart ?? value.length)) : value.length
  const selectionEnd = focused ? Math.max(selectionStart, Math.min(value.length, input.selectionEnd ?? selectionStart)) : value.length
  let start = selectionStart
  let end = selectionEnd
  let query = ''
  if (start === end) {
    const token = mentionTokenAt(value, start)
    if (token) {
      start = token.start
      end = token.end
      query = token.query
    }
  }
  mentionStart.value = start
  mentionEnd.value = end
  mentionQuery.value = query.trim()
  mentionIndex.value = 0
  mentionDismissed = false
  mentionOpen.value = true
  void nextTick(() => {
    input.focus()
    revealMentionOption(0)
  })
}
/**
 * The image node's primary image joins the existing reference list without
 * reordering uploaded references. A text node contributes its `@标题` token
 * only; its content is expanded at send time.
 */
function pickMentionCandidate(candidate: CanvasMentionCandidate): void {
  const node = generatorNode.value
  if (!node) return
  const value = genPrompt.value
  const start = Math.max(0, Math.min(value.length, mentionStart.value))
  const caretEnd = Math.max(start, Math.min(value.length, mentionEnd.value))
  // A caret parked in the middle of an existing token must replace its whole
  // tail (including #suffix / spaced titles), not leave "@new token oldtail".
  const knownTokens = canvasMentionCandidates(doc.value?.nodes || [], { excludeId: generatorNodeId.value })
    .map((item) => item.token)
  const end = Math.max(start, mentionReplaceEnd(value, caretEnd, knownTokens))
  if (candidate.type === 'image') {
    if (!candidate.previewUrl) {
      toastError(`「${candidate.title}」还没有可用的图片，未添加参考图`)
      return
    }
    const currentRefs = generatorReferenceUrls.value
    const nextRefs = appendMentionReferenceUrls(currentRefs, [candidate.previewUrl], CANVAS_MENTION_MAX_IMAGES)
    const added = nextRefs.length > currentRefs.length
    if (!added && !currentRefs.includes(candidate.previewUrl)) {
      toastError('最多支持 10 张参考图，请先移除部分参考图再引用该图片节点')
      return
    }
    if (added) {
      remember()
      const storedRefs = node.metadata.referenceUrls || []
      node.metadata.referenceUrls = storedRefs.includes(candidate.previewUrl)
        ? storedRefs
        : [...storedRefs, candidate.previewUrl]
      generatorReferenceUrls.value = nextRefs
      generatorReferenceUrl.value = nextRefs[0] || candidate.previewUrl
      genError.value = ''
    }
    if (generatorReferenceUrls.value.length && genOperation.value !== 'image.edit') {
      genOperation.value = 'image.edit'
      void reloadModelsAfterMentionEdit()
    }
  }
  const tokenBody = candidate.token.startsWith('@') ? candidate.token.slice(1) : candidate.token
  const insertion = insertMentionToken(value, start, end, tokenBody)
  genPrompt.value = insertion.value
  mentionDismissed = true
  closeMentionList()
  mentionStart.value = 0
  mentionEnd.value = 0
  void nextTick(() => {
    const input = genPromptInput.value
    if (!input) return
    input.focus()
    try { input.setSelectionRange(insertion.caret, insertion.caret) } catch { /* selection API may be unavailable */ }
  })
}
/** An added reference turns a plain generation into image.edit: reload that catalog. */
async function reloadModelsAfterMentionEdit(): Promise<void> {
  const node = generatorNode.value
  if (!node || genOperation.value !== 'image.edit') return
  const run = ++generatorOpenRun
  const nodeId = node.id
  genLoadingModels.value = true
  genError.value = ''
  genModels.value = []
  try {
    const items = await ensureCreativeCatalog('image.edit')
    if (run !== generatorOpenRun || generatorNodeId.value !== nodeId) return
    genModels.value = items
    if (!items.length) {
      genError.value = creativeCatalogEmptyMessage('image.edit')
      return
    }
    const selected = items.find((item) => item.model === genModel.value)
      || items.find((item) => item.model === node.metadata.model)
      || items[0]
    genModel.value = selected.model
    const capabilities = normalizeModelCapabilities(selected.capabilities)
    if (!capabilities.size_options.some((option) => option.value === genSize.value)) {
      genSize.value = capabilities.size_options[0]?.value || ''
    }
    if (genCount.value > capabilities.max_n) genCount.value = capabilities.max_n
  } catch (err) {
    if (run !== generatorOpenRun || generatorNodeId.value !== nodeId) return
    genError.value = errorMessage(err, '图像模型目录加载失败')
  } finally {
    if (run === generatorOpenRun && generatorNodeId.value === nodeId) genLoadingModels.value = false
  }
}
function assistantContextNodes(): CanvasNodeData[] {
  const current = doc.value
  if (!current) return []
  const ids = new Set(selectedIds.value)
  const queue = [...ids]
  while (queue.length) {
    const id = queue.shift() as string
    for (const edge of current.connections) {
      if (edge.toNodeId === id && !ids.has(edge.fromNodeId)) {
        ids.add(edge.fromNodeId)
        queue.push(edge.fromNodeId)
      }
    }
  }
  return current.nodes.filter((node) => ids.has(node.id))
}
const assistantScopeLabel = computed(() => {
  const nodes = assistantContextNodes()
  const upstream = nodes.length - selectedIds.value.filter((id) => nodes.some((node) => node.id === id)).length
  return `读取 ${selectedIds.value.length} 个选区 + ${Math.max(0, upstream)} 个上游节点`
})
watch(genModel, () => {
  if (applyingGeneratorDefaults) return
  const capabilities = genCapabilities.value
  if (!capabilities.size_options.some((option) => option.value === genSize.value)) genSize.value = capabilities.size_options[0]?.value || ''
  if (genCount.value > capabilities.max_n) genCount.value = capabilities.max_n
})

function nodeIcon(type: string): string {
  if (type === 'image') return '▧'
  if (type === 'video') return '▶'
  if (type === 'audio') return '♪'
  if (type === 'group') return '□'
  return 'T'
}
function nodeLabel(type: string): string {
  if (type === 'image') return '图片'
  if (type === 'video') return '视频'
  if (type === 'audio') return '音频'
  if (type === 'group') return '分组'
  return '文本'
}
function nodeStyle(node: CanvasNodeData): Record<string, string> {
  return {
    left: `${node.position.x}px`,
    top: `${node.position.y}px`,
    width: `${node.width}px`,
    height: `${node.height}px`,
  }
}
function primaryImage(node: CanvasNodeData): string {
  const images = node.metadata.images || []
  const primary = images.find((image) => image.id === node.metadata.primaryImageId) || images[0]
  return primary?.url || ''
}
function nodeImages(node: CanvasNodeData): Array<{ id: string; url: string; status?: string }> {
  return (node.metadata.images || []).filter((image) => typeof image.url === 'string' && image.url)
}
function activeImageId(node: CanvasNodeData): string {
  const images = nodeImages(node)
  const primary = images.find((image) => image.id === node.metadata.primaryImageId) || images[0]
  return primary?.id || ''
}
function setPrimaryImage(node: CanvasNodeData, imageId: string): void {
  if (!doc.value || !nodeImages(node).some((image) => image.id === imageId)) return
  remember()
  node.metadata.primaryImageId = imageId
  selectedIds.value = [node.id]
  selectedEdgeId.value = ''
}
function absoluteImageUrl(url: string): string {
  try { return new URL(url, window.location.origin).href } catch { return url }
}
function referenceUrlsForNode(node: CanvasNodeData): string[] {
  const current = doc.value
  if (!current) return []
  const urls: string[] = []
  const add = (value: unknown) => {
    const url = String(value || '').trim()
    if (url && !urls.includes(url) && urls.length < 10) urls.push(url)
  }
  if (node.type === 'image') add(primaryImage(node))
  const seen = new Set([node.id])
  const queue = [node.id]
  while (queue.length && urls.length < 10) {
    const id = queue.shift() as string
    for (const edge of current.connections) {
      const otherId = edge.fromNodeId === id ? edge.toNodeId : edge.toNodeId === id ? edge.fromNodeId : ''
      if (!otherId || seen.has(otherId)) continue
      seen.add(otherId)
      const other = current.nodes.find((item) => item.id === otherId)
      if (!other) continue
      if (other.type === 'image') {
        for (const image of nodeImages(other)) add(image.url)
      }
      queue.push(other.id)
      if (urls.length >= 10) break
    }
  }
  for (const url of node.metadata.referenceUrls || []) add(url)
  return urls
}
function promptForNode(node: CanvasNodeData): string {
  if (node.type === 'text') return String(node.metadata.content || '')
  const current = doc.value
  if (current) {
    const seen = new Set([node.id])
    const queue = [node.id]
    while (queue.length) {
      const id = queue.shift() as string
      for (const edge of current.connections) {
        const otherId = edge.fromNodeId === id ? edge.toNodeId : edge.toNodeId === id ? edge.fromNodeId : ''
        if (!otherId || seen.has(otherId)) continue
        seen.add(otherId)
        const other = current.nodes.find((item) => item.id === otherId)
        if (!other) continue
        if (other.type === 'text' && String(other.metadata.content || '').trim()) return String(other.metadata.content)
        queue.push(other.id)
      }
    }
  }
  return String(node.metadata.prompt || '')
}
function snapNodePosition(node: CanvasNodeData, x: number, y: number): { x: number; y: number; guides: Array<{ axis: 'x' | 'y'; value: number }> } {
  const current = doc.value
  const guides: Array<{ axis: 'x' | 'y'; value: number }> = []
  if (!current) return { x, y, guides }
  const threshold = 8 / (current.viewport.k || 1)
  const others = current.nodes.filter((item) => item.id !== node.id)
  const xTargets: number[] = []
  const yTargets: number[] = []
  for (const other of others) {
    xTargets.push(other.position.x, other.position.x + other.width / 2, other.position.x + other.width)
    yTargets.push(other.position.y, other.position.y + other.height / 2, other.position.y + other.height)
  }
  let bestX: { diff: number; value: number } | null = null
  for (const offset of [0, node.width / 2, node.width]) {
    for (const target of xTargets) {
      const diff = target - (x + offset)
      if (Math.abs(diff) <= threshold && (!bestX || Math.abs(diff) < Math.abs(bestX.diff))) {
        bestX = { diff, value: target }
      }
    }
  }
  if (bestX) {
    x += bestX.diff
    guides.push({ axis: 'x', value: bestX.value })
  }
  let bestY: { diff: number; value: number } | null = null
  for (const offset of [0, node.height / 2, node.height]) {
    for (const target of yTargets) {
      const diff = target - (y + offset)
      if (Math.abs(diff) <= threshold && (!bestY || Math.abs(diff) < Math.abs(bestY.diff))) {
        bestY = { diff, value: target }
      }
    }
  }
  if (bestY) {
    y += bestY.diff
    guides.push({ axis: 'y', value: bestY.value })
  }
  return { x, y, guides }
}

function takeSnapshot(): string {
  return doc.value ? JSON.stringify(doc.value) : ''
}
function rememberSnapshot(snapshot: string): void {
  if (!snapshot) return
  undoStack.value.push(snapshot)
  if (undoStack.value.length > 50) undoStack.value.shift()
  redoStack.value = []
}
function remember(): void {
  rememberSnapshot(takeSnapshot())
}
function applySnapshot(snapshot: string): void {
  doc.value = JSON.parse(snapshot) as CanvasDocument
  selectedIds.value = selectedIds.value.filter((id) => doc.value?.nodes.some((node) => node.id === id))
  selectedEdgeId.value = ''
  scheduleSave()
}

function selectNode(node: CanvasNodeData, event?: Event): void {
  const keyboard = event instanceof KeyboardEvent
  const multi = keyboard ? false : !!(event?.shiftKey || event?.ctrlKey || event?.metaKey)
  selectedEdgeId.value = ''
  if (multi) selectedIds.value = selectedIds.value.includes(node.id) ? selectedIds.value.filter((id) => id !== node.id) : [...selectedIds.value, node.id]
  else selectedIds.value = [node.id]
}
function onNodePointerDown(event: PointerEvent, node: CanvasNodeData): void {
  if (event.pointerType === 'mouse' && event.button !== 0) return
  selectNode(node, event)
}
function onNodeEnter(node: CanvasNodeData, event: KeyboardEvent): void {
  if (event.target !== event.currentTarget) return
  selectNode(node, event)
}
function closeContextMenu(): void {
  contextMenu.value = null
}
function openContextMenuAt(node: CanvasNodeData, clientX: number, clientY: number): void {
  if (!doc.value) return
  selectedEdgeId.value = ''
  selectedIds.value = [node.id]
  const rect = surfaceRef.value?.getBoundingClientRect()
  let x = clientX - (rect?.left || 0)
  let y = clientY - (rect?.top || 0)
  if (rect) {
    x = Math.min(Math.max(8, x), Math.max(8, rect.width - 228))
    y = Math.min(Math.max(8, y), Math.max(8, rect.height - 430))
  }
  contextMenu.value = { nodeId: node.id, x, y }
}
function onNodeContextMenu(event: MouseEvent, node: CanvasNodeData): void {
  openContextMenuAt(node, event.clientX, event.clientY)
}
function openToolbarMenu(event: MouseEvent, node: CanvasNodeData): void {
  const anchor = (event.currentTarget as HTMLElement).getBoundingClientRect()
  openContextMenuAt(node, anchor.right - 4, anchor.bottom + 4)
}
function onNodeHeadPointerDown(event: PointerEvent, node: CanvasNodeData): void {
  if (event.pointerType === 'mouse' && event.button !== 0) return
  selectNode(node, event)
  const memberOrigins = node.type === 'group' && doc.value
    ? Object.fromEntries(
        doc.value.nodes
          .filter((item) => item.id !== node.id && item.metadata.groupId === node.id)
          .map((item) => [item.id, { x: item.position.x, y: item.position.y }]),
      )
    : undefined
  dragState = {
    id: node.id,
    pointerId: event.pointerId,
    startX: event.clientX,
    startY: event.clientY,
    originX: node.position.x,
    originY: node.position.y,
    moved: false,
    memberOrigins,
  }
  try { (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId) } catch { /* pointer capture optional */ }
}
function startResize(event: PointerEvent, node: CanvasNodeData, handle: ResizeHandle): void {
  if (event.pointerType === 'mouse' && event.button !== 0) return
  resizeState = {
    id: node.id,
    handle,
    pointerId: event.pointerId,
    startX: event.clientX,
    startY: event.clientY,
    originX: node.position.x,
    originY: node.position.y,
    originW: node.width,
    originH: node.height,
    moved: false,
  }
  try { (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId) } catch { /* pointer capture optional */ }
}
function startConnection(event: PointerEvent, node: CanvasNodeData): void {
  if (event.pointerType === 'mouse' && event.button !== 0) return
  selectedIds.value = [node.id]
  selectedEdgeId.value = ''
  connectState.value = { fromId: node.id, pointerId: event.pointerId, clientX: event.clientX, clientY: event.clientY }
  try { (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId) } catch { /* pointer capture optional */ }
}
function finishConnection(event: PointerEvent): void {
  const current = doc.value
  const state = connectState.value
  connectState.value = null
  if (!current || !state) return
  const targetEl = document.elementFromPoint(event.clientX, event.clientY)?.closest('[data-canvas-node]') as HTMLElement | null
  const targetId = targetEl?.dataset.canvasNode || ''
  if (!targetId || targetId === state.fromId) return
  if (current.connections.some((edge) => edge.fromNodeId === state.fromId && edge.toNodeId === targetId)) return
  remember()
  const edge = { id: makeCanvasId('edge'), fromNodeId: state.fromId, toNodeId: targetId }
  current.connections.push(edge)
  selectedIds.value = []
  selectedEdgeId.value = edge.id
}
function onSurfacePointerDown(event: PointerEvent): void {
  const current = doc.value
  if (!current) return
  contextMenu.value = null
  if (event.pointerType === 'mouse' && event.button !== 0) return
  if ((event.target as HTMLElement).closest('[data-canvas-node], button, input, textarea, .up-cwork__dock, .up-cwork__zoom, .up-cwork__minimap, .up-cwork__gen')) return
  if (event.shiftKey || event.ctrlKey || event.metaKey) {
    marqueeState.value = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      currentX: event.clientX,
      currentY: event.clientY,
      additive: true,
    }
    try { surfaceRef.value?.setPointerCapture(event.pointerId) } catch { /* pointer capture optional */ }
    return
  }
  selectedIds.value = []
  selectedEdgeId.value = ''
  panState = {
    pointerId: event.pointerId,
    startX: event.clientX,
    startY: event.clientY,
    originX: current.viewport.x,
    originY: current.viewport.y,
  }
  try { surfaceRef.value?.setPointerCapture(event.pointerId) } catch { /* pointer capture optional */ }
}
function onPointerMove(event: PointerEvent): void {
  const current = doc.value
  if (!current) return
  if (minimapPointerId === event.pointerId) {
    centerMinimapAt(event.clientX, event.clientY)
    return
  }
  if (resizeState && resizeState.pointerId === event.pointerId) {
    snapGuides.value = []
    if (!resizeState.moved && Math.hypot(event.clientX - resizeState.startX, event.clientY - resizeState.startY) < 2) return
    if (!resizeState.moved) {
      resizeState.moved = true
      remember()
    }
    const node = current.nodes.find((item) => item.id === resizeState?.id)
    if (!node) return
    const k = current.viewport.k || 1
    const dx = (event.clientX - resizeState.startX) / k
    const dy = (event.clientY - resizeState.startY) / k
    let width = resizeState.handle === 'nw' || resizeState.handle === 'sw'
      ? Math.max(180, resizeState.originW - dx)
      : Math.max(180, resizeState.originW + dx)
    let height = resizeState.handle === 'nw' || resizeState.handle === 'ne'
      ? Math.max(100, resizeState.originH - dy)
      : Math.max(100, resizeState.originH + dy)
    if (event.shiftKey && resizeState.originW > 0) {
      const ratio = resizeState.originH / resizeState.originW
      height = Math.max(100, width * ratio)
      if (resizeState.handle === 'nw' || resizeState.handle === 'ne') {
        width = Math.max(180, height / ratio)
        height = width * ratio
      }
    }
    node.width = width
    node.height = height
    node.position.x = resizeState.handle === 'nw' || resizeState.handle === 'sw' ? resizeState.originX + resizeState.originW - width : resizeState.originX
    node.position.y = resizeState.handle === 'nw' || resizeState.handle === 'ne' ? resizeState.originY + resizeState.originH - height : resizeState.originY
    return
  }
  if (connectState.value && connectState.value.pointerId === event.pointerId) {
    connectState.value = { ...connectState.value, clientX: event.clientX, clientY: event.clientY }
    return
  }
  if (marqueeState.value && marqueeState.value.pointerId === event.pointerId) {
    marqueeState.value = { ...marqueeState.value, currentX: event.clientX, currentY: event.clientY }
    return
  }
  if (dragState && dragState.pointerId === event.pointerId) {
    if (!dragState.moved && Math.hypot(event.clientX - dragState.startX, event.clientY - dragState.startY) < 2) return
    if (!dragState.moved) {
      dragState.moved = true
      remember()
    }
    const node = current.nodes.find((item) => item.id === dragState?.id)
    if (!node) return
    const k = current.viewport.k || 1
    const reachX = dragState.originX + (event.clientX - dragState.startX) / k
    const reachY = dragState.originY + (event.clientY - dragState.startY) / k
    let nextX = reachX
    let nextY = reachY
    if (!event.altKey) {
      const snapped = snapNodePosition(node, reachX, reachY)
      nextX = snapped.x
      nextY = snapped.y
      snapGuides.value = snapped.guides
    } else {
      snapGuides.value = []
    }
    node.position.x = nextX
    node.position.y = nextY
    if (dragState.memberOrigins) {
      const dx = nextX - dragState.originX
      const dy = nextY - dragState.originY
      for (const [id, origin] of Object.entries(dragState.memberOrigins)) {
        const member = current.nodes.find((item) => item.id === id)
        if (!member) continue
        member.position.x = origin.x + dx
        member.position.y = origin.y + dy
      }
    }
    return
  }
  if (panState && panState.pointerId === event.pointerId) {
    current.viewport.x = panState.originX + (event.clientX - panState.startX)
    current.viewport.y = panState.originY + (event.clientY - panState.startY)
  }
}
function onPointerEnd(event: PointerEvent): void {
  snapGuides.value = []
  if (minimapPointerId !== null && minimapPointerId === event.pointerId) {
    minimapPointerId = null
    minimapGrab = null
    try { minimapRef.value?.releasePointerCapture(event.pointerId) } catch { /* already released */ }
    return
  }
  if (resizeState && resizeState.pointerId === event.pointerId) resizeState = null
  if (connectState.value && connectState.value.pointerId === event.pointerId) finishConnection(event)
  if (marqueeState.value && marqueeState.value.pointerId === event.pointerId) {
    const state = marqueeState.value
    marqueeState.value = null
    const current = doc.value
    const surface = surfaceRef.value
    if (current && surface) {
      const rect = surface.getBoundingClientRect()
      const a = screenToWorld(Math.min(state.startX, state.currentX), Math.min(state.startY, state.currentY), rect, current.viewport)
      const b = screenToWorld(Math.max(state.startX, state.currentX), Math.max(state.startY, state.currentY), rect, current.viewport)
      const hits = current.nodes.filter((node) =>
        node.position.x < b.x && node.position.x + node.width > a.x &&
        node.position.y < b.y && node.position.y + node.height > a.y,
      ).map((node) => node.id)
      selectedIds.value = state.additive ? [...new Set([...selectedIds.value, ...hits])] : hits
    }
    try { surface?.releasePointerCapture(event.pointerId) } catch { /* already released */ }
    return
  }
  if (dragState && dragState.pointerId === event.pointerId) dragState = null
  if (panState && panState.pointerId === event.pointerId) {
    panState = null
    try { surfaceRef.value?.releasePointerCapture(event.pointerId) } catch { /* already released */ }
  }
}
function onWheel(event: WheelEvent): void {
  const current = doc.value
  const surface = surfaceRef.value
  if (!current || !surface) return
  contextMenu.value = null
  event.preventDefault()
  const rect = surface.getBoundingClientRect()
  const cx = event.clientX - rect.left
  const cy = event.clientY - rect.top
  current.viewport = zoomViewportAt(current.viewport, cx, cy, wheelZoomScale(current.viewport.k, event.deltaY))
}
function zoomBy(factor: number): void {
  const current = doc.value
  const surface = surfaceRef.value
  if (!current || !surface) return
  const rect = surface.getBoundingClientRect()
  current.viewport = zoomViewportAt(current.viewport, rect.width / 2, rect.height / 2, current.viewport.k * factor)
}
function onZoomInput(event: Event): void {
  const current = doc.value
  const surface = surfaceRef.value
  if (!current || !surface) return
  const value = Number((event.target as HTMLInputElement).value) / 100
  const rect = surface.getBoundingClientRect()
  current.viewport = zoomViewportAt(current.viewport, rect.width / 2, rect.height / 2, value)
}
function resetView(): void {
  const current = doc.value
  const surface = surfaceRef.value
  if (!current || !surface) return
  const rect = surface.getBoundingClientRect()
  current.viewport = fitNodesViewport(current.nodes, rect.width, rect.height, 80)
  selectedIds.value = []
  selectedEdgeId.value = ''
}
function centerMinimapAt(clientX: number, clientY: number): void {
  const current = doc.value
  const geometry = minimapGeometry.value
  const minimap = minimapRef.value
  const surface = surfaceRef.value
  if (!current || !geometry || !minimap || !surface) return
  const rect = minimap.getBoundingClientRect()
  if (rect.width <= 0 || rect.height <= 0) return
  const point = minimapWorldPoint(
    clientX - (minimapGrab?.x || 0),
    clientY - (minimapGrab?.y || 0),
    rect,
    geometry,
  )
  const surfaceRect = surface.getBoundingClientRect()
  current.viewport.x = surfaceRect.width / 2 - point.x * current.viewport.k
  current.viewport.y = surfaceRect.height / 2 - point.y * current.viewport.k
}
function startMinimapPan(event: PointerEvent): void {
  if (event.pointerType === 'mouse' && event.button !== 0) return
  const current = doc.value
  const geometry = minimapGeometry.value
  const minimap = minimapRef.value
  const surfaceRect = surfaceRef.value?.getBoundingClientRect()
  if (!current || !geometry || !minimap) return
  event.preventDefault()
  minimapPointerId = event.pointerId
  const rect = minimap.getBoundingClientRect()
  const viewportPx = minimapBoxPixels(
    minimapViewportBox(current.viewport, { width: surfaceRect?.width || 800, height: surfaceRect?.height || 600 }, geometry),
    rect,
  )
  const onViewport = event.clientX >= viewportPx.left - 4 && event.clientX <= viewportPx.right + 4 &&
    event.clientY >= viewportPx.top - 4 && event.clientY <= viewportPx.bottom + 4
  // Grabbing the viewport frame keeps the pointer's offset inside it; a click
  // elsewhere jumps the viewport center to that point, then the drag continues.
  minimapGrab = onViewport
    ? { x: event.clientX - viewportPx.centerX, y: event.clientY - viewportPx.centerY }
    : null
  try { minimapRef.value?.setPointerCapture(event.pointerId) } catch { /* pointer capture optional */ }
  if (!onViewport) centerMinimapAt(event.clientX, event.clientY)
}
function addNode(type: 'text' | 'image', world?: { x: number; y: number }): CanvasNodeData | null {
  const current = doc.value
  const surface = surfaceRef.value
  if (!current) return null
  remember()
  let point = world
  if (!point) {
    const rect = surface?.getBoundingClientRect()
    point = screenToWorld((rect?.left || 0) + (rect?.width || 800) / 2, (rect?.top || 0) + (rect?.height || 600) / 2, rect || { left: 0, top: 0 }, current.viewport)
  }
  const size = nodeSpec(type)
  let x = point.x - size.width / 2
  let y = point.y - size.height / 2
  for (let step = 0; step < 20; step += 1) {
    const overlaps = current.nodes.some((other) =>
      Math.abs(other.position.x - x) < Math.min(other.width, size.width) * 0.65 &&
      Math.abs(other.position.y - y) < Math.min(other.height, size.height) * 0.65,
    )
    if (!overlaps) break
    x += 36
    y += 28
  }
  const node = createCanvasNode(type, x, y)
  current.nodes.push(node)
  selectedIds.value = [node.id]
  selectedEdgeId.value = ''
  sidebarOpen.value = false
  return node
}
function openImagePicker(): void {
  uploadInput.value?.click()
}
async function uploadOneImage(file: File, point?: { x: number; y: number }): Promise<CanvasNodeData | null> {
  if (!file) return null
  if (!/^image\//i.test(file.type) && !/\.(png|jpe?g|webp|gif)$/i.test(file.name)) {
    throw new Error('只支持 PNG、JPG、WebP、GIF 图片')
  }
  if (file.size > 50 * 1024 * 1024) throw new Error('图片超过 50MB 大小限制')
  const form = new FormData()
  form.append('image', file, file.name || 'upload.png')
  const uploaded = await workshopApi.uploadImage(form)
  if (!uploaded?.url) throw new Error('上传完成但没有返回图片地址')
  const node = addNode('image', point)
  if (!node) return null
  const title = (file.name || '参考图').replace(/\.[^.]+$/, '').trim().slice(0, 24) || '参考图'
  node.title = title
  node.metadata.status = 'success'
  node.metadata.images = [{
    id: makeCanvasId('img'),
    url: uploaded.url,
    naturalWidth: Number(uploaded.width) || undefined,
    naturalHeight: Number(uploaded.height) || undefined,
  }]
  node.metadata.primaryImageId = node.metadata.images[0].id
  node.metadata.source = 'upload'
  node.metadata.sourceName = file.name || ''
  return node
}
async function uploadFiles(files: File[], point?: { x: number; y: number }): Promise<void> {
  if (!files.length || uploadingImage.value) return
  uploadingImage.value = true
  let last: CanvasNodeData | null = null
  let uploaded = 0
  let failure = ''
  for (const file of files.slice(0, 8)) {
    try {
      const node = await uploadOneImage(file, point)
      if (node) { last = node; uploaded += 1 }
    } catch (err) {
      failure = errorMessage(err, '图片上传失败，请稍后重试')
    }
  }
  uploadingImage.value = false
  if (uploaded) {
    toastSuccess(`已上传 ${uploaded} 张图片${uploaded > 1 ? '，可点节点上的「生成」继续编辑' : ''}`)
    if (last) await openGenerator(last)
  } else if (failure) {
    toastError(failure)
  }
}
function openGenRefPicker(): void {
  genRefInput.value?.click()
}
async function uploadReferenceFile(file: File): Promise<string> {
  const form = new FormData()
  form.append('image', file, file.name || 'reference.png')
  const uploaded = await workshopApi.uploadImage(form)
  if (!uploaded?.url) throw new Error('参考图上传后没有返回图片地址')
  return uploaded.url
}
async function addGeneratorReferences(files: File[]): Promise<void> {
  const node = generatorNode.value
  if (!node || !files.length || uploadingReference.value) return
  const remaining = 10 - generatorReferenceUrls.value.length
  if (remaining <= 0) {
    toastError('最多支持 10 张参考图，请断开或移除多余参考图')
    return
  }
  uploadingReference.value = true
  let added = 0
  let failure = ''
  for (const file of files.slice(0, remaining)) {
    try {
      const url = await uploadReferenceFile(file)
      remember()
      node.metadata.referenceUrls = [...(node.metadata.referenceUrls || []), url]
      added += 1
    } catch (err) {
      failure = errorMessage(err, '参考图上传失败，请稍后重试')
    }
  }
  uploadingReference.value = false
  if (files.length > remaining) toastError(`最多支持 10 张参考图，本次只添加前 ${remaining} 张`)
  if (added) {
    const draft = genPrompt.value
    await openGenerator(node)
    genPrompt.value = draft
    toastSuccess(`已添加 ${added} 张参考图（${generatorReferenceUrls.value.length}/10）`)
  } else if (failure) {
    toastError(failure)
  }
}
function onGenRefPick(event: Event): void {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files || [])
  input.value = ''
  void addGeneratorReferences(files)
}
function isUploadedReference(url: string): boolean {
  return !!generatorNode.value?.metadata.referenceUrls?.includes(url)
}
function removeGeneratorReference(url: string): void {
  const node = generatorNode.value
  const refs = node?.metadata.referenceUrls || []
  if (!node || !refs.includes(url)) return
  remember()
  node.metadata.referenceUrls = refs.filter((item) => item !== url)
  const draft = genPrompt.value
  void openGenerator(node).then(() => { genPrompt.value = draft })
  toastSuccess('已移除上传的参考图')
}
function onUploadPick(event: Event): void {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files || [])
  input.value = ''
  void uploadFiles(files)
}
function onDropFiles(event: DragEvent): void {
  const files = Array.from(event.dataTransfer?.files || []).filter((file) => file.type.startsWith('image/'))
  if (!files.length) return
  const current = doc.value
  const surface = surfaceRef.value
  let point: { x: number; y: number } | undefined
  if (current && surface) {
    point = screenToWorld(event.clientX, event.clientY, surface.getBoundingClientRect(), current.viewport)
  }
  void uploadFiles(files, point)
}
function clipboardImageFiles(data: DataTransfer | null): File[] {
  if (!data) return []
  const files: File[] = []
  for (const item of Array.from(data.items || [])) {
    if (item.kind !== 'file') continue
    const file = item.getAsFile()
    if (file && file.type.startsWith('image/')) files.push(file)
  }
  if (!files.length) {
    for (const file of Array.from(data.files || [])) {
      if (file.type.startsWith('image/')) files.push(file)
    }
  }
  return files
}
let lastPasteEventAt = 0
function onPaste(event: ClipboardEvent): void {
  lastPasteEventAt = Date.now()
  const target = event.target as HTMLElement | null
  if (target?.closest('input, textarea, select, [contenteditable="true"]')) return
  const files = clipboardImageFiles(event.clipboardData)
  if (files.length) {
    event.preventDefault()
    void uploadFiles(files)
    return
  }
  if (canvasClipboard?.nodes.length) {
    event.preventDefault()
    pasteCopied()
  }
}
function copyNodesToClipboard(ids: string[]): number {
  const current = doc.value
  if (!current) return 0
  const idSet = new Set(ids)
  const nodes = current.nodes.filter((node) => idSet.has(node.id))
  if (!nodes.length) return 0
  canvasClipboard = {
    nodes: JSON.parse(JSON.stringify(nodes)) as CanvasNodeData[],
    edges: current.connections
      .filter((edge) => idSet.has(edge.fromNodeId) && idSet.has(edge.toNodeId))
      .map((edge) => ({ ...edge })),
    pasteCount: 0,
  }
  clipboardNodeCount.value = nodes.length
  return nodes.length
}
function copySelected(): void {
  const count = copyNodesToClipboard(selectedIds.value)
  if (count) toastSuccess(`已复制 ${count} 个节点，按 Ctrl+V 粘贴`)
}
function copySingleNode(node: CanvasNodeData): void {
  if (!copyNodesToClipboard([node.id])) return
  toastSuccess(`已复制「${node.title}」，按 Ctrl+V 粘贴`)
}
function pasteCopied(): void {
  const current = doc.value
  const clipboard = canvasClipboard
  if (!current || !clipboard?.nodes.length) return
  remember()
  clipboard.pasteCount += 1
  const offset = 36 * clipboard.pasteCount
  const idMap = new Map<string, string>()
  const nodes = clipboard.nodes.map((source) => {
    const node = JSON.parse(JSON.stringify(source)) as CanvasNodeData
    const nextId = makeCanvasId('node')
    idMap.set(source.id, nextId)
    node.id = nextId
    node.position.x += offset
    node.position.y += offset
    if (node.metadata.images?.length) {
      const imageMap = new Map<string, string>()
      node.metadata.images = node.metadata.images.map((image) => {
        const nextImageId = makeCanvasId('img')
        imageMap.set(image.id, nextImageId)
        return { ...image, id: nextImageId }
      })
      if (node.metadata.primaryImageId) {
        node.metadata.primaryImageId = imageMap.get(node.metadata.primaryImageId) || node.metadata.images[0]?.id
      }
    }
    return node
  })
  const edges = clipboard.edges.flatMap((edge) => {
    const fromNodeId = idMap.get(edge.fromNodeId)
    const toNodeId = idMap.get(edge.toNodeId)
    return fromNodeId && toNodeId ? [{ id: makeCanvasId('edge'), fromNodeId, toNodeId }] : []
  })
  current.nodes.push(...nodes)
  current.connections.push(...edges)
  selectedIds.value = nodes.map((node) => node.id)
  selectedEdgeId.value = ''
  toastSuccess(`已粘贴 ${nodes.length} 个节点${edges.length ? ` + ${edges.length} 条连线` : ''}`)
}
function setSideTab(tab: 'nodes' | 'assets' | 'prompts'): void {
  sideTab.value = tab
  nodeQuery.value = ''
  if (tab === 'assets') void loadAssets()
  else if (tab === 'prompts') void loadPrompts()
}
async function loadAssets(): Promise<void> {
  if (assetLoading.value) return
  assetLoading.value = true
  assetError.value = ''
  try {
    const result = await assetsApi.list({ limit: 50, offset: 0 })
    assetItems.value = result.items || []
  } catch (err) {
    assetError.value = errorMessage(err, '资产加载失败')
  } finally {
    assetLoading.value = false
  }
}
async function loadPrompts(): Promise<void> {
  if (promptLoading.value) return
  promptLoading.value = true
  promptError.value = ''
  try {
    const result = await workshopApi.itemsCompact({ limit: 120, offset: 0 })
    promptItems.value = result.items || []
  } catch (err) {
    promptError.value = errorMessage(err, '提示词库加载失败')
  } finally {
    promptLoading.value = false
  }
}
function insertAsset(asset: UserAsset): void {
  const current = doc.value
  if (!current) return
  const before = current.nodes.length
  addNode('image')
  const node = current.nodes[before]
  if (!node) return
  node.title = (asset.prompt || '资产图片').slice(0, 24)
  node.metadata.prompt = asset.prompt || ''
  node.metadata.model = asset.model || ''
  node.metadata.status = 'success'
  node.metadata.images = [{ id: makeCanvasId('img'), url: asset.url }]
  node.metadata.primaryImageId = node.metadata.images[0]?.id
  selectedIds.value = [node.id]
  toastSuccess('已插入资产图片节点')
}
async function insertPrompt(item: WorkshopItem): Promise<void> {
  try {
    const full = (await workshopApi.item(item.id)).item
    const current = doc.value
    if (!current) return
    const before = current.nodes.length
    addNode('text')
    const node = current.nodes[before]
    if (!node) return
    node.title = item.title || '提示词节点'
    node.metadata.content = full?.prompt || ''
    node.metadata.prompt = full?.prompt || ''
    node.metadata.fontSize = 14
    selectedIds.value = [node.id]
    toastSuccess('已插入提示词文本节点')
  } catch (err) {
    toastError(errorMessage(err, '提示词加载失败，请稍后重试'))
  }
}
function onSurfaceDblClick(event: MouseEvent): void {
  if ((event.target as HTMLElement).closest('[data-canvas-node], button, input, textarea, .up-cwork__gen')) return
  const current = doc.value
  const surface = surfaceRef.value
  if (!current || !surface) return
  const rect = surface.getBoundingClientRect()
  addNode('text', screenToWorld(event.clientX, event.clientY, rect, current.viewport))
}
function onNodeTextInput(node: CanvasNodeData, event: Event): void {
  if (!doc.value) return
  node.metadata.content = (event.target as HTMLTextAreaElement).value
}
function onTitleChange(event: Event): void {
  if (!doc.value) return
  const next = (event.target as HTMLInputElement).value.trim()
  if (!next) {
    (event.target as HTMLInputElement).value = doc.value.title
    return
  }
  if (next === doc.value.title) return
  remember()
  doc.value.title = next
}
function renameNode(node: CanvasNodeData): void {
  toFocusTitle(node)
}
function toFocusTitle(node: CanvasNodeData): void {
  const title = window.prompt('节点标题', node.title)?.trim()
  if (!title || title === node.title) return
  remember()
  node.title = title
}
function selectEdge(edge: { id: string }): void {
  selectedIds.value = []
  selectedEdgeId.value = selectedEdgeId.value === edge.id ? '' : edge.id
}
const ALIGN_OPTIONS: ReadonlyArray<{ mode: CanvasAlignMode; label: string; hint: string }> = [
  { mode: 'left', label: '左对齐', hint: '左边线对齐到选区最左' },
  { mode: 'center-x', label: '水平居中', hint: '水平中心对齐到选区中线' },
  { mode: 'right', label: '右对齐', hint: '右边线对齐到选区最右' },
  { mode: 'top', label: '上对齐', hint: '上边线对齐到选区最上' },
  { mode: 'center-y', label: '垂直居中', hint: '垂直中心对齐到选区中线' },
  { mode: 'bottom', label: '下对齐', hint: '下边线对齐到选区最下' },
]
const DISTRIBUTE_OPTIONS: ReadonlyArray<{ axis: CanvasDistributeAxis; label: string; hint: string }> = [
  { axis: 'horizontal', label: '水平等距', hint: '左右间隙相等，首尾保持不动' },
  { axis: 'vertical', label: '垂直等距', hint: '上下间隙相等，首尾保持不动' },
]
function alignActionTitle(option: { label: string; hint: string }): string {
  if (!canAlignSelection.value) return '至少选中 2 个顶层节点后可对齐；分组内的子节点随组移动，不单独参与对齐'
  return `${option.label}：${option.hint}（分组随组移动，组内相对位置不变；可撤销）`
}
function distributeActionTitle(option: { label: string; hint: string }): string {
  if (!canDistributeSelection.value) return '至少选中 3 个顶层节点后可等距分布，首尾节点保持不动'
  return `${option.label}：${option.hint}（分组随组移动，组内相对位置不变；可撤销）`
}
/** Anchor the popover inside the visual viewport so 390px layouts never scroll sideways. */
function updateArrangePanelPosition(): void {
  const trigger = arrangeButtonRef.value
  if (!trigger) return
  const rect = trigger.getBoundingClientRect()
  const viewportWidth = window.innerWidth || document.documentElement.clientWidth || 0
  const viewportHeight = window.innerHeight || document.documentElement.clientHeight || 0
  const panelWidth = Math.min(232, Math.max(120, viewportWidth - 16))
  const panelHeight = arrangePanelRef.value?.offsetHeight || 236
  const left = Math.min(Math.max(8, rect.right - panelWidth), Math.max(8, viewportWidth - panelWidth - 8))
  let top = rect.bottom + 6
  if (top + panelHeight > viewportHeight - 8) top = Math.max(8, rect.top - panelHeight - 6)
  arrangePanelPosition.value = { left: Math.round(left), top: Math.round(top) }
}
function restoreArrangeFocus(): void {
  void nextTick(() => {
    const trigger = arrangeButtonRef.value
    if (!arrangeOpen.value && trigger && !trigger.disabled) trigger.focus()
  })
}
function closeArrangePanel(restoreFocus = false): void {
  if (arrangeOpen.value) arrangeOpen.value = false
  if (restoreFocus) restoreArrangeFocus()
}
async function toggleArrangePanel(): Promise<void> {
  if (arrangeOpen.value) {
    closeArrangePanel(true)
    return
  }
  if (!canAlignSelection.value) return
  updateArrangePanelPosition()
  arrangeOpen.value = true
  await nextTick()
  updateArrangePanelPosition()
  const first = arrangePanelRef.value?.querySelector<HTMLButtonElement>('button:not(:disabled)')
  first?.focus()
}
function onArrangePanelKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') {
    event.preventDefault()
    event.stopPropagation()
    closeArrangePanel(true)
    return
  }
  if (!['ArrowRight', 'ArrowDown', 'ArrowLeft', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
  const panel = arrangePanelRef.value
  if (!panel) return
  const buttons = Array.from(panel.querySelectorAll<HTMLButtonElement>('button:not(:disabled)'))
  if (!buttons.length) return
  const currentIndex = buttons.findIndex((button) => button === document.activeElement)
  let nextIndex = currentIndex
  if (event.key === 'Home') nextIndex = 0
  else if (event.key === 'End') nextIndex = buttons.length - 1
  else if (event.key === 'ArrowRight' || event.key === 'ArrowDown') nextIndex = currentIndex < 0 ? 0 : (currentIndex + 1) % buttons.length
  else nextIndex = currentIndex < 0 ? buttons.length - 1 : (currentIndex - 1 + buttons.length) % buttons.length
  event.preventDefault()
  buttons[nextIndex]?.focus()
}
function onCanvasOutsidePointerDown(event: PointerEvent): void {
  if (!arrangeOpen.value) return
  const target = event.target as Node | null
  if (!target) return
  if (arrangePanelRef.value?.contains(target) || arrangeButtonRef.value?.contains(target)) return
  arrangeOpen.value = false
}
function onArrangeFocusOut(event: FocusEvent): void {
  if (!arrangeOpen.value) return
  const next = event.relatedTarget as Node | null
  if (next && (arrangePanelRef.value?.contains(next) || arrangeButtonRef.value?.contains(next))) return
  arrangeOpen.value = false
}
function onCanvasWindowResize(): void {
  if (arrangeOpen.value) closeArrangePanel(true)
}
function commitArrangePlan(plan: CanvasArrangePlan, message: string): void {
  const current = doc.value
  if (!current) return
  const byId = new Map(current.nodes.map((node) => [node.id, node]))
  const moves = plan.moves.filter((move) => {
    const node = byId.get(move.id)
    return !!node && (node.position.x !== move.x || node.position.y !== move.y)
  })
  closeArrangePanel()
  if (!moves.length) {
    // Selection was already arranged (or changed meanwhile): no document
    // write, no undo snapshot, no save.
    restoreArrangeFocus()
    toastInfo('所选节点已是该排列，未改动画布')
    return
  }
  // One undo snapshot for the whole batch, before any node is touched. The
  // existing deep watcher on `doc` schedules the regular debounced save.
  remember()
  for (const move of moves) {
    const node = byId.get(move.id)
    if (!node) continue
    node.position.x = move.x
    node.position.y = move.y
  }
  // Selection, edges, groupId/parentId, content and viewport stay untouched.
  restoreArrangeFocus()
  toastSuccess(message)
}
function applySelectionAlign(mode: CanvasAlignMode): void {
  const current = doc.value
  if (!current || !canAlignSelection.value) return
  const plan = alignNodes(current.nodes, selectedIds.value, mode)
  const label = ALIGN_OPTIONS.find((option) => option.mode === mode)?.label || '对齐'
  commitArrangePlan(plan, `已${label} ${plan.unitIds.length} 个顶层节点`)
}
function applySelectionDistribute(axis: CanvasDistributeAxis): void {
  const current = doc.value
  if (!current || !canDistributeSelection.value) return
  const plan = distributeNodes(current.nodes, selectedIds.value, axis)
  const label = DISTRIBUTE_OPTIONS.find((option) => option.axis === axis)?.label || '等距'
  if (plan.blockedReason === 'insufficient-space') {
    // Overlapping boxes have negative free space: leave the document, undo
    // stack and save flow untouched and explain why the batch was refused.
    closeArrangePanel()
    restoreArrangeFocus()
    toastError('所选节点在该方向重叠，无法等距分布；请先拉开首尾节点')
    return
  }
  commitArrangePlan(plan, `已${label}分布 ${plan.unitIds.length} 个顶层节点（首尾保持不动）`)
}
function groupSelected(): void {
  const current = doc.value
  if (!current) return
  if (!canGroupSelection.value) {
    toastError('请先选择至少 2 个非分组节点')
    return
  }
  const nodes = selectedNodes.value.filter((node) => node.type !== 'group')
  const minX = Math.min(...nodes.map((node) => node.position.x))
  const minY = Math.min(...nodes.map((node) => node.position.y))
  const maxX = Math.max(...nodes.map((node) => node.position.x + node.width))
  const maxY = Math.max(...nodes.map((node) => node.position.y + node.height))
  // Leave enough room above the first child for the group's own title bar.
  const group = createCanvasNode('group', minX - 20, minY - 56)
  group.title = `分组 ${current.nodes.filter((node) => node.type === 'group').length + 1}`
  group.width = maxX - minX + 40
  group.height = maxY - minY + 76
  remember()
  for (const node of nodes) node.metadata.groupId = group.id
  current.nodes.unshift(group)
  selectedIds.value = [group.id]
  selectedEdgeId.value = ''
  toastSuccess(`已分组 ${nodes.length} 个节点`)
}
function ungroupSelected(): void {
  const current = doc.value
  if (!current) return
  const groups = selectedGroups.value
  if (!groups.length) return
  const groupIds = new Set(groups.map((group) => group.id))
  const released = current.nodes
    .filter((node) => node.metadata.groupId && groupIds.has(node.metadata.groupId))
    .map((node) => node.id)
  remember()
  for (const node of current.nodes) {
    if (node.metadata.groupId && groupIds.has(node.metadata.groupId)) delete node.metadata.groupId
  }
  current.nodes = current.nodes.filter((node) => !groupIds.has(node.id))
  current.connections = current.connections.filter((edge) => !groupIds.has(edge.fromNodeId) && !groupIds.has(edge.toNodeId))
  selectedIds.value = released
  selectedEdgeId.value = ''
  toastSuccess(`已解组 ${groups.length} 个分组`)
}
function deleteSelection(): void {
  const current = doc.value
  if (!current) return
  if (selectedEdgeId.value) {
    remember()
    current.connections = current.connections.filter((edge) => edge.id !== selectedEdgeId.value)
    selectedEdgeId.value = ''
    return
  }
  const ids = new Set(selectedIds.value)
  if (!ids.size) return
  remember()
  const removedGroupIds = new Set(current.nodes.filter((node) => node.type === 'group' && ids.has(node.id)).map((node) => node.id))
  current.nodes = current.nodes.filter((node) => !ids.has(node.id))
  for (const node of current.nodes) {
    if (node.metadata.groupId && removedGroupIds.has(node.metadata.groupId)) delete node.metadata.groupId
  }
  current.connections = current.connections.filter((edge) => !ids.has(edge.fromNodeId) && !ids.has(edge.toNodeId))
  selectedIds.value = []
}
function openToolbarGenerator(node: CanvasNodeData): void {
  if (node.type !== 'text' && node.type !== 'image') return
  selectedEdgeId.value = ''
  selectedIds.value = [node.id]
  if (generatorNodeId.value === node.id) return
  void openGenerator(node)
}
function deleteNodeFromToolbar(node: CanvasNodeData): void {
  const current = doc.value
  if (!current || !current.nodes.some((item) => item.id === node.id)) return
  remember()
  if (node.type === 'group') {
    for (const item of current.nodes) {
      if (item.metadata.groupId === node.id) delete item.metadata.groupId
    }
  }
  current.nodes = current.nodes.filter((item) => item.id !== node.id)
  current.connections = current.connections.filter((edge) => edge.fromNodeId !== node.id && edge.toNodeId !== node.id)
  selectedIds.value = selectedIds.value.filter((id) => id !== node.id)
  if (selectedEdgeId.value && !current.connections.some((edge) => edge.id === selectedEdgeId.value)) selectedEdgeId.value = ''
  if (generatorNodeId.value === node.id) closeGenerator()
  if (contextMenu.value?.nodeId === node.id) contextMenu.value = null
}
function cycleBackground(): void {
  const current = doc.value
  if (!current) return
  remember()
  current.backgroundMode = current.backgroundMode === 'dots' ? 'lines' : current.backgroundMode === 'lines' ? 'blank' : 'dots'
}
function undo(): void {
  const snapshot = undoStack.value.pop()
  if (!snapshot) return
  redoStack.value.push(takeSnapshot())
  applySnapshot(snapshot)
}
function redo(): void {
  const snapshot = redoStack.value.pop()
  if (!snapshot) return
  undoStack.value.push(takeSnapshot())
  applySnapshot(snapshot)
}
function focusNode(node: CanvasNodeData): void {
  const current = doc.value
  const surface = surfaceRef.value
  if (!current || !surface) return
  const rect = surface.getBoundingClientRect()
  current.viewport.x = rect.width / 2 - (node.position.x + node.width / 2) * current.viewport.k
  current.viewport.y = rect.height / 2 - (node.position.y + node.height / 2) * current.viewport.k
  selectedIds.value = [node.id]
  sidebarOpen.value = false
}

function closeGenerator(): void {
  generatorOpenRun += 1
  generatorNodeId.value = ''
  generatorReferenceUrl.value = ''
  generatorReferenceUrls.value = []
  genError.value = ''
  genLoadingModels.value = false
  angleOpen.value = false
  imageInfoOpen.value = false
  closeCompareDialog()
  closeCanvasTextDialog()
  resetMaskState()
  resetMentionState()
}
async function openSelectedGenerator(): Promise<void> {
  const node = selectedActionNode.value
  if (node) await openGenerator(node)
}
function openSelectedExpand(): void {
  const url = selectedImageUrl.value
  if (!url) return
  void router.push({ path: '/genbox/expand', query: { from: absoluteImageUrl(url) } })
}

// --------------------------------------- image tools: upscale / cutout / crop

function openSelectedUpscale(): void {
  const node = selectedActionNode.value
  const url = selectedImageUrl.value
  if (!node || !url || node.type !== 'image') return
  upscaleTargetNodeId.value = node.id
  upscaleSourceImageId.value = activeImageId(node)
  upscaleSource.value = absoluteImageUrl(url)
  upscaleOpen.value = true
}

/** Called only from the upscale dialog's explicit 「用于当前画布」 click. */
function applyUpscaleResult(result: { url: string; width: number; height: number; source: string; factor: 2 | 4 }): void {
  upscaleOpen.value = false
  const node = doc.value?.nodes.find((item) => item.id === upscaleTargetNodeId.value)
  if (!node || node.type !== 'image') {
    toastError('目标图片节点已不存在，超分结果未写入画布')
    return
  }
  // Normalize the recorded source so a chained result (relative /images/ URL)
  // and a later reopen (absolute URL) share the same dedupe key.
  const sourceUrl = absoluteImageUrl(result.source || upscaleSource.value)
  const before = takeSnapshot()
  const outcome = applyImageToolToNode(node, {
    tool: 'upscale',
    resultUrl: result.url,
    sourceUrl,
    sourceImageId: sourceUrl === upscaleSource.value ? upscaleSourceImageId.value : undefined,
    naturalWidth: result.width || undefined,
    naturalHeight: result.height || undefined,
    prompt: String(node.metadata.prompt || ''),
    factor: result.factor,
  })
  if (!outcome.applied) {
    toastSuccess('这张超分结果已在当前节点里，未重复追加')
    return
  }
  rememberSnapshot(before)
  selectedIds.value = [node.id]
  selectedEdgeId.value = ''
  toastSuccess(`已把超分结果加入当前节点${result.width && result.height ? `（${result.width} × ${result.height}）` : ''}`)
}

function openSelectedCrop(): void {
  const node = selectedActionNode.value
  const url = selectedImageUrl.value
  if (!node || !url || node.type !== 'image') return
  cropTargetNodeId.value = node.id
  cropSourceImageId.value = activeImageId(node)
  cropSource.value = absoluteImageUrl(url)
  cropOpen.value = true
}

/** Called only after the crop dialog has uploaded the PNG the user confirmed. */
function applyCropResult(result: { url: string; width: number; height: number; sourceUrl: string; rect: CropPixelRect }): void {
  cropOpen.value = false
  const node = doc.value?.nodes.find((item) => item.id === cropTargetNodeId.value)
  if (!node || node.type !== 'image') {
    toastError('目标图片节点已不存在，裁剪结果未写入画布')
    return
  }
  const before = takeSnapshot()
  const outcome = applyImageToolToNode(node, {
    tool: 'crop',
    resultUrl: result.url,
    sourceUrl: result.sourceUrl || cropSource.value,
    sourceImageId: cropSourceImageId.value,
    naturalWidth: result.width || undefined,
    naturalHeight: result.height || undefined,
    prompt: String(node.metadata.prompt || ''),
    rect: result.rect,
  })
  if (!outcome.applied) {
    toastSuccess('相同选区的裁剪结果已在当前节点里，未重复追加')
    return
  }
  rememberSnapshot(before)
  selectedIds.value = [node.id]
  selectedEdgeId.value = ''
  toastSuccess(`已把裁剪结果加入当前节点（${result.width} × ${result.height}）`)
}

// ------------------------------------------------------- image tools: grid slice

function openSelectedSlice(): void {
  const node = selectedActionNode.value
  const url = selectedImageUrl.value
  if (!node || !url || node.type !== 'image') return
  sliceTargetNodeId.value = node.id
  sliceSourceImageId.value = activeImageId(node)
  sliceSourceTitle.value = node.title
  sliceSource.value = absoluteImageUrl(url)
  sliceOpen.value = true
}

/**
 * Called only after the slice dialog has uploaded EVERY tile. All new nodes go
 * into one undo snapshot; the source node is kept untouched.
 */
function applySliceResult(result: CanvasSliceResult): void {
  sliceOpen.value = false
  const current = doc.value
  const node = current?.nodes.find((item) => item.id === sliceTargetNodeId.value)
  if (!current || !node || node.type !== 'image') {
    toastError('目标图片节点已不存在，切图结果未写入画布')
    return
  }
  // The dialog may have been open while something else (undo / remote sync)
  // changed the primary image. Never mix slices of a stale image into the canvas.
  if (activeImageId(node) !== sliceSourceImageId.value || absoluteImageUrl(primaryImage(node)) !== sliceSource.value) {
    toastError('当前主图已变化，切图结果未写入画布，请重新打开切图')
    return
  }
  const nodes = buildSliceNodes({
    source: node,
    grid: result.grid,
    tiles: result.tiles,
    sourceImageId: sliceSourceImageId.value,
    sourceUrl: sliceSource.value,
  })
  if (!nodes.length) {
    toastError('切图结果不完整，未写入画布，请重新切图')
    return
  }
  const before = takeSnapshot()
  current.nodes.push(...nodes)
  rememberSnapshot(before)
  selectedIds.value = nodes.map((item) => item.id)
  selectedEdgeId.value = ''
  toastSuccess(`已切为 ${nodes.length} 张图片并新建节点，可一次撤销`)
}

// ------------------------------------------------------- image tools: AI 多角度

/**
 * 「AI 多角度」is a PAID image.edit. Opening this dialog never sends a request;
 * only the dialog's explicit 「AI 生成」 click calls workshopApi.editByUrl once.
 * It only ever references the current primary image (absolute, same-origin).
 */
function openSelectedAngle(): void {
  const node = selectedActionNode.value
  const url = selectedImageUrl.value
  if (!node || !url || node.type !== 'image' || angleOpen.value || genBusy.value) return
  const sourceUrl = absoluteImageUrl(url)
  const issue = angleSourceProblem(sourceUrl, window.location.origin)
  if (issue) { toastError(issue); return }
  angleTargetNodeId.value = node.id
  angleSourceImageId.value = activeImageId(node)
  angleSourceRaw.value = url
  angleSourceTitle.value = node.title
  angleSource.value = sourceUrl
  angleOpen.value = true
}

/**
 * Called only after the dialog's paid edit request succeeded. One undo snapshot
 * wraps the whole append; a stale primary image (undo / remote sync / switch)
 * rejects the result and leaves the document untouched. The emit path never
 * mutates the node on failure.
 */
function applyAngleResult(result: CanvasAngleResult): void {
  angleOpen.value = false
  const node = doc.value?.nodes.find((item) => item.id === angleTargetNodeId.value)
  if (!node || node.type !== 'image') {
    toastError('目标图片节点已不存在，多角度结果未写入画布')
    return
  }
  const before = takeSnapshot()
  const outcome = applyAngleResultToNode(node, {
    expectedImageId: angleSourceImageId.value,
    expectedImageUrl: angleSourceRaw.value,
    prompt: result.prompt,
    model: result.model,
    size: result.size,
    quality: result.quality,
    params: result.params,
    sourceUrl: angleSource.value,
    images: result.images,
  })
  if (!outcome.applied) {
    toastError(outcome.reason === 'stale'
      ? '当前主图已变化，多角度结果未写入画布，请重新打开多角度'
      : '多角度结果不完整，未写入画布，请稍后重试')
    return
  }
  rememberSnapshot(before)
  selectedIds.value = [node.id]
  selectedEdgeId.value = ''
  toastSuccess(`已把多角度结果加入当前节点（${outcome.imageIds.length} 张）`)
}

// ------------------------------------------------------------ text node: AI 文本

/**
 * 「AI 文本」is a token-billed chat.complete helper for one text node.
 * Opening only snapshots the node; the request is sent by the dialog's
 * explicit 「开始生成」 click and nothing is mutated until an apply event.
 */
function openSelectedTextAI(): void {
  const node = selectedActionNode.value
  if (!node || node.type !== 'text' || textDialogOpen.value || genBusy.value) return
  textTargetNodeId.value = node.id
  textTargetTitle.value = node.title
  textTargetContent.value = String(node.metadata.content || '')
  textDialogOpen.value = true
}

function closeCanvasTextDialog(): void {
  textDialogOpen.value = false
  textTargetNodeId.value = ''
  textTargetTitle.value = ''
  textTargetContent.value = ''
}

/**
 * Called only after the dialog's explicit 「替换节点正文」/「追加到结尾」 click.
 * One undo snapshot wraps one write through the tested pure helper; a missing
 * or non-text target leaves the document untouched.
 */
function applyCanvasTextResult(result: CanvasTextResult): void {
  const targetNodeId = textTargetNodeId.value
  closeCanvasTextDialog()
  const node = doc.value?.nodes.find((item) => item.id === targetNodeId)
  if (!node || node.type !== 'text') {
    toastError('目标文本节点已不存在，AI 文本结果未写入画布')
    return
  }
  const before = takeSnapshot()
  const outcome = applyCanvasTextToNode(node, result.text, result.action)
  if (!outcome.applied) {
    toastError('生成内容为空或与原文相同，未写入画布')
    return
  }
  rememberSnapshot(before)
  selectedIds.value = [node.id]
  selectedEdgeId.value = ''
  toastSuccess(result.action === 'append'
    ? '已把 AI 文本追加到节点结尾，可撤销'
    : '已用 AI 文本替换节点正文，可撤销')
}

// ---------------------------------------- image tools: before / after compare

/**
 * 「前后对比」 opens a read-only local dialog for one image node. The view only
 * records which node is being compared: nothing is written to the document,
 * no save is scheduled and no API request is made. Opening is refused (with the
 * helper's reason) when there is only one image or every image URL is the same.
 */
function openSelectedCompare(): void {
  const node = selectedActionNode.value
  if (!node || node.type !== 'image') return
  const comparison = selectCanvasCompare(node, absoluteImageUrl)
  if (!comparison.available) {
    toastError(comparison.message)
    return
  }
  compareTargetNodeId.value = node.id
  compareOpen.value = true
}

function closeCompareDialog(): void {
  compareOpen.value = false
  compareTargetNodeId.value = ''
}

// ------------------------------------------------ image tools: read-only info

function openSelectedImageInfo(): void {
  const node = selectedActionNode.value
  if (!node || !selectedImageUrl.value || node.type !== 'image') return
  imageInfoTargetNodeId.value = node.id
  imageInfoOpen.value = true
}

/**
 * Cutout is a separate page, so a blob:/data: source has to become a durable
 * same-origin URL first (the in-memory blob would not survive a reload there).
 */
async function prepareCutoutSource(url: string): Promise<string> {
  if (!/^(blob:|data:)/i.test(url)) return absoluteImageUrl(url)
  const response = await fetch(url)
  if (!response.ok) throw new Error('无法读取当前图片，请重新上传后再试')
  const blob = await response.blob()
  if (!blob.type.startsWith('image/')) throw new Error('当前内容不是可读取的图片文件')
  if (blob.size > 50 * 1024 * 1024) throw new Error('图片不能超过 50MB')
  const extension = blob.type === 'image/jpeg' ? 'jpg' : blob.type === 'image/webp' ? 'webp' : 'png'
  const form = new FormData()
  form.append('image', new File([blob], `canvas-source.${extension}`, { type: blob.type }))
  const uploaded = await workshopApi.uploadImage(form)
  if (!uploaded?.url) throw new Error('图片上传后没有返回可用的地址')
  return absoluteImageUrl(uploaded.url)
}

async function openSelectedCutout(): Promise<void> {
  const node = selectedActionNode.value
  const url = selectedImageUrl.value
  if (!node || !url || node.type !== 'image' || cutoutOpening.value) return
  const startedWorkspace = workspaceId.value
  cutoutOpening.value = true
  try {
    const source = await prepareCutoutSource(url)
    if (workspaceId.value !== startedWorkspace) return
    await router.push({ path: '/genbox/cutout', query: canvasCutoutQuery(startedWorkspace, source) })
  } catch (err) {
    toastError(errorMessage(err, '无法打开抠图页，请稍后重试'))
  } finally {
    cutoutOpening.value = false
  }
}

/**
 * Consume the one-shot cutout → canvas handoff written by GenBoxCutoutView.
 * Only the original canvas consumes it; the entry is removed before insertion
 * so a later reload can never insert the same result twice.
 */
function consumeCutoutHandoff(): void {
  const current = doc.value
  if (!current) return
  let raw: string | null = null
  try { raw = sessionStorage.getItem(CANVAS_CUTOUT_HANDOFF_KEY) } catch { return }
  if (!raw) return
  const handoff = parseCanvasCutoutHandoff(raw)
  if (!handoff) {
    try { sessionStorage.removeItem(CANVAS_CUTOUT_HANDOFF_KEY) } catch { /* storage may be unavailable */ }
    return
  }
  if (handoff.canvasId !== current.id) return
  try { sessionStorage.removeItem(CANVAS_CUTOUT_HANDOFF_KEY) } catch { /* storage may be unavailable */ }
  const node = addNode('image')
  if (!node) return
  node.title = '抠图结果'
  node.metadata.status = 'success'
  node.metadata.images = [{
    id: makeCanvasId('img'),
    url: handoff.url,
    ...(handoff.width ? { naturalWidth: handoff.width } : {}),
    ...(handoff.height ? { naturalHeight: handoff.height } : {}),
  }]
  node.metadata.primaryImageId = node.metadata.images[0].id
  node.metadata.source = 'cutout'
  if (handoff.sourceUrl) node.metadata.cutoutSourceUrl = handoff.sourceUrl
  selectedIds.value = [node.id]
  selectedEdgeId.value = ''
  toastSuccess('已把抠图结果插入当前画布，可继续编辑或撤销')
}

// ------------------------------------------- image tools: local mask repaint

/** Fetch the primary image as bytes: the mask editor and the edit upload need a File. */
async function fetchCanvasMaskSource(url: string): Promise<File> {
  const response = await fetch(absoluteImageUrl(url), { credentials: 'same-origin' })
  if (!response.ok) throw new Error(`图片读取失败（${response.status}），请重新上传后再试`)
  const blob = await response.blob()
  if (!blob.type.startsWith('image/')) throw new Error('当前内容不是可读取的图片文件')
  if (blob.size > 50 * 1024 * 1024) throw new Error('图片不能超过 50MB')
  const extension = blob.type === 'image/jpeg' ? 'jpg' : blob.type === 'image/webp' ? 'webp' : blob.type === 'image/gif' ? 'gif' : 'png'
  return new File([blob], `canvas-mask-source.${extension}`, { type: blob.type || 'image/png' })
}

async function openSelectedMaskEditor(): Promise<void> {
  const node = selectedActionNode.value
  const url = selectedImageUrl.value
  if (!node || !url || node.type !== 'image' || maskOpening.value || genBusy.value) return
  const startedWorkspace = workspaceId.value
  const nodeId = node.id
  const sourceImageId = activeImageId(node)
  const sourceUrl = absoluteImageUrl(url)
  maskOpening.value = true
  try {
    const file = await fetchCanvasMaskSource(url)
    // The user may switch workspace / node while the image loads: never pop
    // the editor for a node that is no longer the single selection.
    // resetMaskState() (panel close / document reload) also voids this fetch.
    if (!maskOpening.value || genBusy.value || workspaceId.value !== startedWorkspace || selectedActionNode.value?.id !== nodeId) return
    const target = doc.value?.nodes.find((item) => item.id === nodeId)
    if (!target || target.type !== 'image') return
    if (activeImageId(target) !== sourceImageId || absoluteImageUrl(primaryImage(target)) !== sourceUrl) return
    maskEditor.value = { nodeId, sourceImageId, sourceUrl, sourceFile: file }
    maskEditorOpen.value = true
  } catch (err) {
    toastError(errorMessage(err, '无法读取当前图片，局部重绘未能打开'))
  } finally {
    maskOpening.value = false
  }
}

function closeMaskEditor(): void {
  // A cancel only closes the dialog: the previously applied mask (if any) stays.
  maskEditorOpen.value = false
  maskEditor.value = null
}

function clearCanvasMask(): void {
  if (canvasMask.value?.previewUrl) URL.revokeObjectURL(canvasMask.value.previewUrl)
  canvasMask.value = null
}

function resetMaskState(): void {
  maskEditorOpen.value = false
  maskEditor.value = null
  maskOpening.value = false
  clearCanvasMask()
}

/**
 * QA 2.8.53 P2-3: after a masked attempt the panel may close, which runs
 * resetMaskState(). The error retry button must then refuse to auto-send the
 * stored prompt as a mask-less paid edit the user did not ask for.
 */
const CANVAS_MASK_RETRY_BLOCKED = '蒙版已清除，请重新绘制蒙版后再生成；本次不会自动重试'

/** True while the in-memory mask still belongs to this node + its current primary image. */
function hasPendingMaskForNode(node: CanvasNodeData): boolean {
  const mask = canvasMask.value
  if (!mask || mask.nodeId !== node.id) return false
  return canvasMaskSourceMatches(mask, {
    nodeId: node.id,
    imageId: activeImageId(node),
    imageUrl: absoluteImageUrl(primaryImage(node)),
  })
}

/** Called only by the mask editor's 「应用为蒙版」 button (a deliberate user action). */
function applyCanvasMask(file: File): void {
  const editor = maskEditor.value
  const node = editor ? doc.value?.nodes.find((item) => item.id === editor.nodeId) : undefined
  if (!editor || !node || node.type !== 'image') {
    toastError('目标图片节点已不存在，局部重绘蒙版未应用')
    closeMaskEditor()
    return
  }
  if (activeImageId(node) !== editor.sourceImageId || absoluteImageUrl(primaryImage(node)) !== editor.sourceUrl) {
    toastError('当前主图已变化，请重新打开局部重绘')
    closeMaskEditor()
    return
  }
  const mask = new File([file], 'canvas-mask-online.png', { type: file.type || 'image/png' })
  if (canvasMask.value?.previewUrl) URL.revokeObjectURL(canvasMask.value.previewUrl)
  canvasMask.value = {
    nodeId: node.id,
    sourceImageId: editor.sourceImageId,
    sourceUrl: editor.sourceUrl,
    sourceFile: editor.sourceFile,
    mask,
    previewUrl: URL.createObjectURL(mask),
  }
  closeMaskEditor()
  selectedEdgeId.value = ''
  selectedIds.value = [node.id]
  // Applying only readies the mask: no request and no charge until 生成 is clicked.
  if (generatorNodeId.value !== node.id) void openGenerator(node)
  toastSuccess('局部重绘蒙版已就绪，填写提示词后点击生成')
}

// Drop a mask as soon as its source image stops being the node's primary image
// (thumbnail switch, upscale, crop, undo…), so stale bytes can never be sent.
watch(maskSourceValid, (valid) => {
  if (valid || !canvasMask.value) return
  clearCanvasMask()
  toastSuccess('主图已变化，局部重绘蒙版已清除')
})

function retryReferenceUrlsForNode(node: CanvasNodeData): string[] {
  if (node.metadata.generationType === 'generation') return []
  const refs = (node.metadata.references || []).map((reference) => reference.url).filter(Boolean)
  if (refs.length) return Array.from(new Set(refs)).slice(0, 10)
  return referenceUrlsForNode(node)
}
function refreshGenerationPrefs(): void {
  generationPrefs.value = readCanvasGenerationPreferences(generationPrefsUid.value)
}
function openGenerationPrefsDialog(): void {
  // Re-read on open so a change made in another tab is reflected.
  refreshGenerationPrefs()
  prefsDialogOpen.value = true
}
/** Instant save from the prefs dialog; closing/Esc never writes anything. */
function saveGenerationPrefs(next: CanvasGenerationPreferences): void {
  const uid = generationPrefsUid.value
  if (!uid) return
  const normalized = normalizeCanvasGenerationPreferences(next)
  if (!writeCanvasGenerationPreferences(normalized, uid)) {
    toastError('生成偏好保存失败，请检查浏览器存储权限')
    return
  }
  generationPrefs.value = normalized
}
/**
 * Remember the parameters of a successful request as the global "last" value.
 * The uid is snapshotted when the request starts so a mid-flight account
 * switch can never write A's paid result into B's bucket.
 */
function rememberSuccessfulGeneration(uid: string, params: { model: string; size: string; count: number; quality: string }): void {
  if (!uid) return
  // Re-read to preserve a toggle/clear made while the request was in flight;
  // only `last` is replaced by this success.
  const current = readCanvasGenerationPreferences(uid)
  const next = rememberCanvasGenerationSuccess(current, params)
  if (!writeCanvasGenerationPreferences(next, uid)) return
  if (uid === generationPrefsUid.value) generationPrefs.value = next
}
async function openGenerator(node: CanvasNodeData, options: { retry?: boolean } = {}): Promise<void> {
  const retry = options.retry === true
  const run = ++generatorOpenRun
  assistantOpen.value = false
  resetMentionState()
  generatorNodeId.value = node.id
  genError.value = ''
  generatorReferenceUrls.value = retry ? retryReferenceUrlsForNode(node) : referenceUrlsForNode(node)
  generatorReferenceUrl.value = generatorReferenceUrls.value[0] || ''
  genOperation.value = generatorReferenceUrls.value.length ? 'image.edit' : 'image.generate'
  genPrompt.value = retry && node.metadata.prompt ? String(node.metadata.prompt) : promptForNode(node)
  genModels.value = []
  genLoadingModels.value = true
  try {
    const items = await ensureCreativeCatalog(genOperation.value)
    if (run !== generatorOpenRun || generatorNodeId.value !== node.id) return
    genModels.value = items
    if (!items.length) {
      genError.value = creativeCatalogEmptyMessage(genOperation.value)
      return
    }
    if (retry) {
      // A retry must reuse the failed attempt's parameters. Only fall back to
      // another model after telling the user; never swap it out silently.
      const storedModel = String(node.metadata.model || '')
      const selected = items.find((item) => item.model === storedModel) || (!storedModel ? items[0] : undefined)
      if (!selected) {
        genModel.value = storedModel
        genSize.value = String(node.metadata.size || '')
        genCount.value = Math.max(1, Number(node.metadata.count) || 1)
        genQuality.value = String(node.metadata.quality || 'auto')
        genError.value = `原模型「${storedModel}」当前不可用，已保留原提示词与参数；请更换模型后重试`
        return
      }
      applyingGeneratorDefaults = true
      genModel.value = selected.model
      const capabilities = normalizeModelCapabilities(selected.capabilities)
      const storedSize = String(node.metadata.size || '')
      genSize.value = storedSize || capabilities.size_options[0]?.value || ''
      genCount.value = Math.max(1, Number(node.metadata.count) || 1)
      genQuality.value = String(node.metadata.quality || 'auto')
      await nextTick()
      applyingGeneratorDefaults = false
      if (!capabilities.size_options.some((option) => option.value === genSize.value)) {
        genError.value = '原尺寸不再被当前模型支持，已保留原参数；请重新选择尺寸后重试'
      } else if (genCount.value > capabilities.max_n) {
        genError.value = '原张数超过当前模型上限，已保留原参数；请重新选择张数后重试'
      }
      return
    }
    // GN-11: existing node metadata always wins; the remembered preferences
    // only fill missing fields (a brand-new node has none of the four). The
    // retry branch above is intentionally untouched.
    const defaults = preferenceDefaultsForOpen({
      prefs: readCanvasGenerationPreferences(generationPrefsUid.value),
      items,
      nodeMeta: node.metadata,
    })
    if (!defaults) {
      genError.value = creativeCatalogEmptyMessage(genOperation.value)
      return
    }
    applyingGeneratorDefaults = true
    genModel.value = defaults.model
    genSize.value = defaults.size
    genCount.value = defaults.count
    genQuality.value = defaults.quality
    await nextTick()
    applyingGeneratorDefaults = false
  } catch (err) {
    if (run !== generatorOpenRun || generatorNodeId.value !== node.id) return
    genError.value = errorMessage(err, '图像模型目录加载失败')
  } finally {
    if (run === generatorOpenRun) {
      genLoadingModels.value = false
      applyingGeneratorDefaults = false
    }
  }
}
async function generateForNode(expectedNodeId?: string): Promise<void> {
  const current = doc.value
  const node = generatorNode.value
  if (!current || !node || genBusy.value) return
  // The template calls this with a MouseEvent; only a string (from retry)
  // narrows the target. Treat any non-string argument as "current node".
  const expectedId = typeof expectedNodeId === 'string' ? expectedNodeId : ''
  if (expectedId && node.id !== expectedId) return
  const visiblePrompt = genPrompt.value.trim()
  if (!visiblePrompt) { genError.value = '请先输入提示词'; return }
  if (!genModel.value) { genError.value = '当前没有可用的图像模型'; return }
  if (!genModels.value.some((item) => item.model === genModel.value)) {
    genError.value = '当前模型不可用，请重新选择模型'
    return
  }
  const capabilities = normalizeModelCapabilities(genModels.value.find((item) => item.model === genModel.value)?.capabilities)
  if (!capabilities.size_options.some((option) => option.value === genSize.value)) {
    genError.value = '当前尺寸不被所选模型支持，请重新选择'
    return
  }
  if (genCount.value > capabilities.max_n) {
    genError.value = '当前张数超过所选模型的支持上限，请重新选择'
    return
  }
  // 局部重绘蒙版：只允许用于绘制它的节点 + 当前主图，且模型必须 supports_mask。
  // The generate button is disabled for the same reasons; this is the second
  // guard because a paid request must never be built from a stale/unsupported mask.
  const maskDraft = canvasMask.value && canvasMask.value.nodeId === node.id ? canvasMask.value : null
  if (maskDraft) {
    const maskIssue = canvasMaskBlockReason({
      nodeType: node.type,
      nodeId: node.id,
      imageId: activeImageId(node),
      imageUrl: absoluteImageUrl(primaryImage(node)),
      mask: maskDraft,
      supportsMask: capabilities.supports_mask,
    })
    if (maskIssue) { genError.value = maskIssue; return }
    if (!maskDraft.sourceFile || !maskDraft.mask) { genError.value = '局部重绘蒙版数据不完整，请重新绘制'; return }
  }
  // Keep `@标题` visible while editing; a text-node token becomes its content
  // only in the request payload. Image tokens stay in the prompt because the
  // image itself was already added to the reference list.
  const prompt = resolveMentionPrompt(visiblePrompt, current.nodes, {
    excludeId: node.id,
    perReferenceLimit: CANVAS_MENTION_PER_REFERENCE_LIMIT,
    totalLimit: CANVAS_MENTION_TOTAL_LIMIT,
  }).text
  closeMentionList()
  genBusy.value = true
  genError.value = ''
  remember()
  const referenceUrls = [...generatorReferenceUrls.value]
  const referenceUrl = referenceUrls[0] || ''
  const isEdit = !!maskDraft || referenceUrls.length > 0
  // These fields can change when the user selects another node while the
  // request is in flight. Snapshot everything that the completed result
  // needs so A's result can never inherit B's settings.
  const requestModel = genModel.value
  const requestSize = genSize.value
  const requestQuality = genQuality.value
  const requestCount = genCount.value
  // The success is remembered in the bucket of the account that paid for it.
  const requestUid = generationPrefsUid.value
  node.metadata.prompt = visiblePrompt
  node.metadata.model = requestModel
  node.metadata.size = requestSize
  node.metadata.quality = requestQuality
  node.metadata.count = requestCount
  node.metadata.generationType = isEdit ? 'edit' : 'generation'
  if (maskDraft) {
    // The mask request only uploads this primary image (plus the mask). Do not
    // record connected/referenceUrls that were never sent: besides being
    // accurate provenance, this keeps a later retry from restoring them.
    node.metadata.references = [{ kind: 'image' as const, url: maskDraft.sourceUrl }]
  } else if (isEdit) {
    node.metadata.references = referenceUrls.map((url) => ({ kind: 'image' as const, url }))
  }
  if (maskDraft) node.metadata.imageEditMode = 'mask'
  else if (node.metadata.imageEditMode === 'mask') delete node.metadata.imageEditMode
  node.metadata.generationStartedAt = Date.now()
  node.metadata.status = 'loading'
  node.metadata.errorDetails = ''
  try {
    let result: WorkshopGenerateResult
    if (maskDraft) {
      // multipart like Klong: the painted PNG (transparent = repaint) + the
      // primary image bytes; the mask only applies to this single image.
      const form = new FormData()
      form.append('prompt', canvasMaskPrompt(prompt))
      form.append('model', requestModel)
      form.append('n', String(requestCount))
      form.append('quality', requestQuality)
      if (requestSize) form.append('size', requestSize)
      form.append('response_format', 'url')
      form.append('images', maskDraft.sourceFile, maskDraft.sourceFile.name)
      form.append('mask', maskDraft.mask, maskDraft.mask.name)
      result = await workshopApi.edit(form)
    } else if (isEdit) {
      result = await workshopApi.editByUrl({
        prompt,
        model: requestModel,
        n: requestCount,
        size: requestSize || null,
        quality: requestQuality,
        image_url: referenceUrls.length > 1
          ? referenceUrls.map(absoluteImageUrl)
          : absoluteImageUrl(referenceUrl),
      })
    } else {
      result = await workshopApi.generate({
        prompt,
        model: requestModel,
        n: requestCount,
        size: requestSize || null,
        quality: requestQuality,
      })
    }
    let urls = (result.data || []).map((item) => String(item.url || '')).filter(Boolean)
    if (!urls.length) throw new Error(result.message || '生成完成，但没有返回图片')
    let maskCompositeAudit: CanvasMaskCompositeAudit | undefined
    if (maskDraft) {
      // Strict local lock: the mask alpha is the source of truth, never the
      // model's word. alpha=255 keeps the original pixels, alpha=0 takes the
      // generated pixels and feathered alpha blends linearly. The paid request
      // already succeeded, so a failure below must not send it again.
      const rawResultUrls = [...urls]
      try {
        const composed = await compositeMaskedResults({
          originalFile: maskDraft.sourceFile,
          maskFile: maskDraft.mask,
          generatedUrls: rawResultUrls.map(absoluteImageUrl),
        })
        const uploadedUrls: string[] = []
        for (const artifact of composed.artifacts) {
          const uploadForm = new FormData()
          uploadForm.append('image', artifact.file, artifact.file.name)
          const uploaded = await workshopApi.uploadImage(uploadForm)
          const uploadedUrl = String(uploaded?.url || '').trim()
          if (!uploadedUrl) throw new Error('合成图上传后没有返回可用地址')
          uploadedUrls.push(uploadedUrl)
        }
        if (!uploadedUrls.length || !composed.artifacts.length) throw new Error('本地锁区合成没有产出可用图片')
        // The node only ever receives URLs of the locally locked PNGs.
        urls = uploadedUrls
        maskCompositeAudit = buildMaskCompositeAudit({
          at: new Date().toISOString(),
          sourceImageId: maskDraft.sourceImageId,
          sourceUrl: maskDraft.sourceUrl,
          originalWidth: composed.originalWidth,
          originalHeight: composed.originalHeight,
          maskWidth: composed.maskWidth,
          maskHeight: composed.maskHeight,
          stats: composed.artifacts[0].stats,
          outputUrls: uploadedUrls,
        })
      } catch (compositeError) {
        // The mask is one-shot per paid attempt: clear the exact draft that was
        // sent so the existing retry guard cannot resend a paid mask-less edit.
        if (canvasMask.value === maskDraft) clearCanvasMask()
        const reason = errorMessage(compositeError, '本地锁区合成失败')
        node.metadata.maskCompositeFailure = {
          at: new Date().toISOString(),
          strictComposite: false,
          source: 'canvas-mask',
          sourceImageId: maskDraft.sourceImageId,
          sourceUrl: maskDraft.sourceUrl,
          message: reason,
          rawResultUrls,
        }
        delete node.metadata.maskComposite
        throw new Error(`生成已完成，但本地锁区合成或上传失败（${reason}）；本次结果未写入画布，不会自动重新生成或再次扣费`)
      }
    }
    const images = urls.map((url) => ({ id: makeCanvasId('img'), url }))
    if (node.type === 'text') {
      const imageNode = createCanvasNode('image', node.position.x + node.width + 80, node.position.y)
      imageNode.title = '生成图片'
      imageNode.metadata = {
        prompt: visiblePrompt,
        model: requestModel,
        size: requestSize,
        quality: requestQuality,
        count: requestCount,
        generationType: isEdit ? 'edit' : 'generation',
        references: isEdit ? referenceUrls.map((url) => ({ kind: 'image' as const, url })) : [],
        status: 'success',
        images,
        primaryImageId: images[0].id,
      }
      current.nodes.push(imageNode)
      current.connections.push({ id: makeCanvasId('edge'), fromNodeId: node.id, toNodeId: imageNode.id })
      node.metadata.status = 'success'
      delete node.metadata.generationStartedAt
      if (generatorNodeId.value === node.id) {
        selectedIds.value = [imageNode.id]
        generatorNodeId.value = imageNode.id
        genPrompt.value = visiblePrompt
        void openGenerator(imageNode)
      }
      toastSuccess(`已生成 ${images.length} 张图片并创建图片节点`)
    } else {
      if (isEdit) {
        const previous = nodeImages(node).slice(-12)
        node.metadata.images = [...previous, ...images]
      } else {
        node.metadata.images = images
      }
      node.metadata.primaryImageId = images[0].id
      node.metadata.status = 'success'
      delete node.metadata.generationStartedAt
      // Mask bytes are one-shot: only a successful result clears them; a
      // failed request keeps both mask + prompt for the retry button.
      if (maskDraft && canvasMask.value === maskDraft) clearCanvasMask()
      if (maskCompositeAudit) {
        // Audit trail for troubleshooting: mask area / source / strictness.
        node.metadata.maskComposite = maskCompositeAudit
        delete node.metadata.maskCompositeFailure
      }
      if (isEdit && generatorNodeId.value === node.id) {
        const nextReferences = referenceUrlsForNode(node)
        generatorReferenceUrls.value = nextReferences
        generatorReferenceUrl.value = nextReferences[0] || images[0].url
      }
      toastSuccess(`已生成 ${images.length} 张图片${isEdit ? '，可在缩略图切换' : ''}`)
    }
    // Only a request that actually returned images reaches this point; the
    // generate / editByUrl / mask paths all share this single success write.
    rememberSuccessfulGeneration(requestUid, {
      model: requestModel,
      size: requestSize,
      count: requestCount,
      quality: requestQuality,
    })
  } catch (err) {
    const details = errorMessage(err, '生成失败，请稍后重试')
    node.metadata.status = 'error'
    delete node.metadata.generationStartedAt
    node.metadata.errorDetails = details
    if (generatorNodeId.value === node.id) genError.value = details
    toastError(details)
  } finally {
    genBusy.value = false
  }
}

function retryButtonLabel(node: CanvasNodeData): string {
  if (retryingNodeId.value === node.id) return '正在重试…'
  if (genBusy.value) return '生成中…'
  if (genLoadingModels.value) return '读取模型中…'
  return '↻ 重试'
}
/**
 * Retry exactly one failed node. The request is only sent from this click:
 * when this node's generator panel is already open its current fields are
 * reused, otherwise the failed attempt's stored prompt/model/params are
 * restored first. A pending retry blocks subsequent clicks to avoid paying twice.
 */
async function retryGenerationForNode(node: CanvasNodeData): Promise<void> {
  const current = doc.value
  if (!current || !current.nodes.some((item) => item.id === node.id)) return
  if (node.metadata.status !== 'error' || genBusy.value || genLoadingModels.value || retryingNodeId.value) return
  retryingNodeId.value = node.id
  try {
    if (generatorNodeId.value !== node.id) {
      selectedEdgeId.value = ''
      selectedIds.value = [node.id]
      await openGenerator(node, { retry: true })
      // openGenerator may have been superseded by another node selection while
      // it awaited the catalog. Never let A's retry become a paid request on B.
      if (generatorNodeId.value !== node.id || selectedActionNode.value?.id !== node.id) return
      // Missing model/catalog errors stay visible in the panel; no request is sent.
      if (genError.value) return
    }
    // QA 2.8.53 P2-3: a failed masked attempt whose mask was cleared (closing
    // the panel runs resetMaskState) must not silently become a mask-less paid
    // edit here. Reopen the panel, say why, and stop: only a fresh user click
    // after re-drawing the mask may send again.
    if (node.metadata.imageEditMode === 'mask' && !hasPendingMaskForNode(node)) {
      genError.value = CANVAS_MASK_RETRY_BLOCKED
      return
    }
    await generateForNode(node.id)
  } finally {
    if (retryingNodeId.value === node.id) retryingNodeId.value = ''
  }
}

watch(
  () => selectedActionNode.value?.id || '',
  (id) => {
    if (!generatorNodeId.value || !id || id === generatorNodeId.value) {
      if (!id && generatorNodeId.value) closeGenerator()
      return
    }
    const node = selectedActionNode.value
    if (!node) return
    if (node.type === 'text' || node.type === 'image') void openGenerator(node)
    else closeGenerator()
  },
)
// 「AI 多角度」belongs to the node + primary image it was opened for. Any
// selection change (or multi-select) closes it before a stale request is sent.
watch(
  () => selectedActionNode.value?.id || '',
  (id) => {
    if (angleOpen.value && id !== angleTargetNodeId.value) angleOpen.value = false
    if (imageInfoOpen.value && id !== imageInfoTargetNodeId.value) imageInfoOpen.value = false
    if (compareOpen.value && id !== compareTargetNodeId.value) closeCompareDialog()
    if (textDialogOpen.value && id !== textTargetNodeId.value) closeCanvasTextDialog()
  },
)
watch(imageInfoNode, (node) => {
  if (!node && imageInfoOpen.value) imageInfoOpen.value = false
})
watch(compareTargetNode, (node) => {
  if (!node && compareOpen.value) closeCompareDialog()
})
watch(angleStillMatches, (ok) => {
  if (!ok && angleOpen.value) angleOpen.value = false
})
watch(generatorNodeId, (id) => {
  // toggleAssistant clears the generator id directly; never leave a mention
  // popup (or its pending blur timer) behind when the panel closes.
  if (!id) resetMentionState()
  // A Canvas mask belongs to the panel's node only: switching nodes or
  // closing the panel drops both the File and its preview object URL.
  if (canvasMask.value && canvasMask.value.nodeId !== id) clearCanvasMask()
  if (maskEditorOpen.value && maskEditor.value?.nodeId !== id) closeMaskEditor()
})

function assistantContextText(): string {
  const nodes = assistantContextNodes()
  if (!nodes.length) return ''
  return nodes.map((node) => {
    const parts = [`[${nodeLabel(node.type)}] ${node.title}`]
    if (node.metadata.content) parts.push(`内容：${String(node.metadata.content).slice(0, 1400)}`)
    if (node.metadata.prompt) parts.push(`提示词：${String(node.metadata.prompt).slice(0, 1400)}`)
    if (node.metadata.model) parts.push(`模型：${node.metadata.model}`)
    const images = node.metadata.images || []
    if (images.length) parts.push(`图片：${images.map((image) => image.url).join(', ').slice(0, 500)}`)
    return parts.join('\n')
  }).join('\n---\n').slice(0, 7000)
}
async function toggleAssistant(): Promise<void> {
  if (assistantOpen.value) {
    assistantOpen.value = false
    return
  }
  generatorNodeId.value = ''
  assistantOpen.value = true
  assistantError.value = ''
  assistantLoadingModels.value = true
  try {
    const items = await ensureCreativeCatalog('chat.complete')
    assistantModels.value = items
    if (!assistantModel.value || !items.some((item) => item.model === assistantModel.value)) assistantModel.value = items[0]?.model || ''
    if (!items.length) assistantError.value = '当前没有可用文本模型'
  } catch (err) {
    assistantError.value = errorMessage(err, '文本模型目录加载失败')
  } finally {
    assistantLoadingModels.value = false
  }
}
async function askCanvasAssistant(): Promise<void> {
  const input = assistantInput.value.trim()
  if (!input || assistantBusy.value) return
  if (!assistantModel.value) {
    assistantError.value = '当前没有可用文本模型'
    return
  }
  assistantBusy.value = true
  assistantError.value = ''
  assistantReply.value = ''
  assistantPrompt.value = ''
  const context = assistantContextText()
  const message = context ? `【当前画布选区与上游节点】\n${context}\n\n【用户请求】\n${input}` : input
  try {
    const result = await workshopApi.assistant({ message, model: assistantModel.value, history: assistantHistory.value.slice(-8) })
    assistantReply.value = result.reply || ''
    assistantPrompt.value = result.prompt || ''
    assistantHistory.value = [
      ...assistantHistory.value,
      { role: 'user' as const, content: input },
      { role: 'assistant' as const, content: `${result.reply || ''}${result.prompt ? `\n\n【提示词】\n${result.prompt}` : ''}` },
    ].slice(-8)
    if (!assistantReply.value && !assistantPrompt.value) assistantError.value = '助手没有返回内容，请重试'
    else if (!assistantPrompt.value) assistantError.value = '助手这次没有给出可用的绘画提示词，可以再让它「整理成一段提示词」。'
  } catch (err) {
    assistantError.value = errorMessage(err, '画布助手暂时不可用，请稍后重试')
    toastError(assistantError.value)
  } finally {
    assistantBusy.value = false
  }
}

async function openPromptReverseFromSelection(): Promise<void> {
  const node = selectedActionNode.value
  const url = selectedImageUrl.value
  if (!node || !url) return
  promptReverseSource.value = url
  promptReverseNodeId.value = node.id
  promptReversePrompt.value = ''
  promptReverseReply.value = ''
  promptReverseError.value = ''
  promptReverseBusy.value = false
  promptReverseOpen.value = true
  if (assistantModels.value.length) {
    if (!assistantModel.value) assistantModel.value = assistantModels.value[0]?.model || ''
    return
  }
  promptReverseLoadingModels.value = true
  try {
    const items = await ensureCreativeCatalog('chat.complete')
    assistantModels.value = items
    if (!assistantModel.value || !items.some((item) => item.model === assistantModel.value)) assistantModel.value = items[0]?.model || ''
    if (!items.length) promptReverseError.value = '当前没有可用的文本模型，暂不能反推提示词'
  } catch (err) {
    promptReverseError.value = errorMessage(err, '文本模型目录加载失败')
  } finally {
    promptReverseLoadingModels.value = false
  }
}

async function runPromptReverse(): Promise<void> {
  if (promptReverseBusy.value) return
  if (!assistantModel.value) { promptReverseError.value = '当前没有可用的文本模型'; return }
  promptReverseBusy.value = true
  promptReverseError.value = ''
  promptReversePrompt.value = ''
  promptReverseReply.value = ''
  try {
    const result = await workshopApi.describeImage({
      model: assistantModel.value,
      image_url: absoluteImageUrl(promptReverseSource.value),
    })
    promptReversePrompt.value = result.prompt || ''
    promptReverseReply.value = result.reply || ''
    if (!promptReversePrompt.value) promptReverseError.value = '当前模型没有返回可用的反推提示词，请换一个支持图片输入的模型重试'
  } catch (err) {
    promptReverseError.value = errorMessage(err, '反推提示词失败，请稍后重试')
  } finally {
    promptReverseBusy.value = false
  }
}

async function copyPromptReverse(): Promise<void> {
  if (!promptReversePrompt.value.trim()) return
  try {
    await navigator.clipboard.writeText(promptReversePrompt.value.trim())
    toastSuccess('已复制反推提示词')
  } catch {
    toastError('复制失败，请手动选择并复制')
  }
}

async function applyPromptReverse(): Promise<void> {
  const text = promptReversePrompt.value.trim()
  const node = doc.value?.nodes.find((item) => item.id === promptReverseNodeId.value)
  if (!text || !node) return
  promptReverseOpen.value = false
  await openGenerator(node)
  genPrompt.value = text
  toastSuccess('已填入生成提示词，可继续调整后生成')
}

function insertAssistantPrompt(): void {
  const text = assistantPrompt.value.trim()
  if (!text) return
  const current = doc.value
  if (!current) return
  const before = current.nodes.length
  addNode('text')
  const node = current.nodes[before]
  if (!node) return
  node.title = '助手提示词'
  node.metadata.content = text
  node.metadata.prompt = text
  node.metadata.fontSize = 14
  selectedIds.value = [node.id]
  toastSuccess('助手提示词已插入文本节点')
}

function scheduleSave(): void {
  if (!ready) return
  if (saveTimer !== null) window.clearTimeout(saveTimer)
  saveTimer = window.setTimeout(() => { void persist() }, 600)
}
function retrySave(): void {
  if (canvasDocumentsStatus.value === 'error') void persist()
  else if (canvasDocumentsStatus.value === 'conflict') conflictDialogOpen.value = true
}
function closeConflictDialog(): void {
  if (!conflictBusy.value) conflictDialogOpen.value = false
}
async function resolveConflict(mode: 'cloud' | 'local'): Promise<void> {
  if (conflictBusy.value) return
  if (mode === 'local' && !window.confirm('这会用本机版本覆盖云端最新修改（包括其他标签页或 MCP 刚写入的改动），继续吗？')) return
  if (saveTimer !== null) {
    window.clearTimeout(saveTimer)
    saveTimer = null
  }
  if (mode === 'local' && doc.value) {
    // Flush the 600ms debounce window into canvasDocuments before the explicit
    // local overwrite. Otherwise the just-typed T2 can be lost and T1 restored.
    const copy = cloneCanvasDocument(doc.value)
    copy.updatedAt = new Date().toISOString()
    const index = canvasDocuments.value.findIndex((item) => item.id === copy.id)
    const next = [...canvasDocuments.value]
    if (index >= 0) next[index] = copy
    else next.unshift(copy)
    canvasDocuments.value = next
  }
  conflictBusy.value = true
  try {
    const ok = await resolveCanvasConflict(mode)
    if (!ok) {
      toastError(canvasDocumentsError.value || '处理画布冲突失败，请稍后重试')
      return
    }
    conflictDialogOpen.value = false
    window.location.reload()
  } finally {
    conflictBusy.value = false
  }
}
async function persist(): Promise<void> {
  if (saveTimer !== null) {
    window.clearTimeout(saveTimer)
    saveTimer = null
  }
  const current = doc.value
  if (!current) return
  if (saving) {
    saveQueued = true
    return
  }
  const snapshot = JSON.stringify(current)
  if (snapshot === lastSaved) return
  saving = true
  try {
    const now = new Date().toISOString()
    const copy = cloneCanvasDocument(current)
    copy.updatedAt = now
    const index = canvasDocuments.value.findIndex((item) => item.id === current.id)
    const next = [...canvasDocuments.value]
    if (index >= 0) next[index] = copy
    else next.unshift(copy)
    canvasDocuments.value = next
    const ok = await saveCanvasDocuments(next)
    if (ok) {
      current.updatedAt = now
      lastSaved = JSON.stringify(copy)
      if (JSON.stringify(current) !== lastSaved) scheduleSave()
    } else {
      toastError(canvasDocumentsError.value || '画布保存失败，修改仍保留在本机')
    }
  } finally {
    saving = false
    if (saveQueued) {
      saveQueued = false
      scheduleSave()
    }
  }
}

function onKeyDown(event: KeyboardEvent): void {
  const target = event.target as HTMLElement | null
  if (target?.closest('input, textarea, select, [contenteditable="true"]')) return
  if (shortcutsOpen.value || prefsDialogOpen.value || mcpGuideOpen.value || promptReverseOpen.value || upscaleOpen.value || cropOpen.value || sliceOpen.value || angleOpen.value || imageInfoOpen.value || compareOpen.value || textDialogOpen.value || conflictDialogOpen.value || maskEditorOpen.value) return
  if (arrangeOpen.value && event.key === 'Escape') {
    event.preventDefault()
    closeArrangePanel(true)
    return
  }
  if (target?.closest('#canvas-arrange-panel')) return
  const mod = event.ctrlKey || event.metaKey
  if (mod && event.key.toLowerCase() === 'a' && doc.value?.nodes.length) {
    event.preventDefault()
    selectedIds.value = doc.value.nodes.map((node) => node.id)
    selectedEdgeId.value = ''
    return
  }
  if (mod && event.key.toLowerCase() === 'g') {
    event.preventDefault()
    if (event.shiftKey) ungroupSelected()
    else groupSelected()
    return
  }
  if (mod && event.key.toLowerCase() === 'z') {
    event.preventDefault()
    if (event.shiftKey) redo(); else undo()
    return
  }
  if (mod && event.key.toLowerCase() === 'y') {
    event.preventDefault()
    redo()
    return
  }
  if (mod && event.key.toLowerCase() === 'c' && selectedIds.value.length) {
    event.preventDefault()
    copySelected()
    return
  }
  if (mod && event.key.toLowerCase() === 'v' && canvasClipboard?.nodes.length) {
    // Let the browser paste event run first: if the system clipboard holds an
    // image it uploads that; otherwise fall back to the internal node copy.
    window.setTimeout(() => {
      if (Date.now() - lastPasteEventAt > 50) pasteCopied()
    }, 80)
    return
  }
  if (event.key === 'Delete' || event.key === 'Backspace') {
    event.preventDefault()
    deleteSelection()
  }
  if (event.key === 'Escape') {
    contextMenu.value = null
    selectedIds.value = []
    selectedEdgeId.value = ''
    sidebarOpen.value = false
    connectState.value = null
    marqueeState.value = null
    resizeState = null
  }
}

const STALE_MATCH_BEFORE_MS = 5_000
const STALE_MATCH_AFTER_MS = 20 * 60_000
const STALE_RECOVERY_GRACE_MS = 10 * 60_000
const STALE_RECOVERY_RETRY_MS = 15_000

function parseUsageTime(value: unknown): number {
  const text = String(value || '').trim()
  if (!text) return NaN
  const iso = text.replace(' ', 'T')
  if (/[zZ]$|[+-]\d{2}:?\d{2}$/.test(iso)) return Date.parse(iso)
  // Usage rows are Beijing wall-clock strings without an offset. Parse them
  // explicitly as +08:00 instead of relying on the browser timezone.
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(iso)) return Date.parse(iso + '+08:00')
  return Date.parse(text)
}

function recoverNodeFromUsage(current: CanvasDocument, node: CanvasNodeData, previewUrl: string, callId: string): void {
  const image = { id: makeCanvasId('img'), url: previewUrl }
  if (node.type === 'image') {
    node.metadata.images = [...nodeImages(node), image]
    node.metadata.primaryImageId = image.id
  } else if (node.type === 'text') {
    const imageNode = createCanvasNode('image', node.position.x + node.width + 80, node.position.y)
    imageNode.title = '生成图片（已恢复）'
    imageNode.metadata = {
      prompt: String(node.metadata.prompt || ''),
      model: node.metadata.model,
      size: node.metadata.size,
      quality: node.metadata.quality,
      count: node.metadata.count,
      generationType: node.metadata.generationType || 'generation',
      references: node.metadata.references || [],
      status: 'success',
      images: [image],
      primaryImageId: image.id,
    }
    current.nodes.push(imageNode)
    current.connections.push({ id: makeCanvasId('edge'), fromNodeId: node.id, toNodeId: imageNode.id })
  }
  node.metadata.status = 'success'
  node.metadata.errorDetails = ''
  node.metadata.recoveredFromCallId = callId
  delete node.metadata.generationStartedAt
}

/**
 * After a reload, a node persisted with status=loading has no in-memory
 * request left. Reconcile it against the user's recent call log only when the
 * match is unambiguous (same model, operation, count and a tight time window
 * around generationStartedAt). Otherwise keep waiting briefly for a running
 * task, then stop the misleading spinner without guessing an image.
 */
async function settleStaleLoading(current: CanvasDocument): Promise<void> {
  const stale = current.nodes.filter((node) => node.metadata?.status === 'loading')
  if (!stale.length) return
  let usageItems: Awaited<ReturnType<typeof billingApi.usage>>['items'] = []
  let usageFailed = false
  try { usageItems = (await billingApi.usage(40)).items || [] } catch { usageFailed = true }
  if (doc.value !== current) return
  const used = new Set<string>()
  let recovered = 0
  let changed = false
  let needsRetry = false
  const now = Date.now()
  for (const node of stale) {
    if (node.metadata.status !== 'loading') continue
    const startedAt = Number(node.metadata.generationStartedAt) || parseUsageTime(current.updatedAt) || 0
    const model = String(node.metadata.model || '')
    const expectedBusiness = node.metadata.generationType === 'edit' ? 'image_edit' : 'image_generation'
    const expectedCount = Number(node.metadata.count) || 0
    const candidates = model && startedAt > 0 ? usageItems.filter((item) => {
      const callId = String(item.call_id || '')
      if (!callId || used.has(callId) || !item.preview_image_url) return false
      if (!['success', 'partial_success'].includes(String(item.outcome || ''))) return false
      if (String(item.model || '') !== model) return false
      if (String(item.business || '') !== expectedBusiness) return false
      if (expectedCount && Number(item.image_succeeded_count || 0) && Number(item.image_succeeded_count) !== expectedCount) return false
      const at = parseUsageTime(item.started_at || item.created_at)
      return Number.isFinite(at) && at >= startedAt - STALE_MATCH_BEFORE_MS && at <= startedAt + STALE_MATCH_AFTER_MS
    }) : []
    const match = candidates.length === 1 ? candidates[0] : null
    if (match?.preview_image_url && match.call_id) {
      used.add(String(match.call_id))
      recoverNodeFromUsage(current, node, match.preview_image_url, String(match.call_id))
      recovered += 1
      changed = true
    } else if (now - startedAt < STALE_RECOVERY_GRACE_MS && now - startedAt >= 0) {
      needsRetry = true
    } else {
      node.metadata.status = 'error'
      node.metadata.errorDetails = candidates.length > 1
        ? '页面刷新后有多条可能匹配的调用，无法确认属于这个节点；已停止「生成中」，请到调用日志确认后重新生成。'
        : usageFailed
          ? '调用日志暂时读取失败，已停止「生成中」；稍后可重试或在调用日志确认成功图。'
          : '页面刷新或切换后没有收到生成结果，已停止「生成中」。如果调用日志已显示成功，请重新编辑或以该结果图继续。'
      delete node.metadata.generationStartedAt
      changed = true
    }
  }
  if (recovered) toastSuccess(`已从调用日志恢复 ${recovered} 个未完成的生成节点`)
  if (changed) scheduleSave()
  if (needsRetry && staleLoadingTimer === null) {
    staleLoadingTimer = window.setTimeout(() => {
      staleLoadingTimer = null
      if (doc.value?.nodes.some((node) => node.metadata?.status === 'loading')) void settleStaleLoading(doc.value)
    }, STALE_RECOVERY_RETRY_MS)
  }
}

async function loadDoc(): Promise<void> {
  if (staleLoadingTimer !== null) {
    window.clearTimeout(staleLoadingTimer)
    staleLoadingTimer = null
  }
  if (mentionBlurTimer !== null) {
    window.clearTimeout(mentionBlurTimer)
    mentionBlurTimer = null
  }
  loading.value = true
  ready = false
  upscaleOpen.value = false
  cropOpen.value = false
  sliceOpen.value = false
  angleOpen.value = false
  imageInfoOpen.value = false
  closeCompareDialog()
  closeCanvasTextDialog()
  cutoutOpening.value = false
  resetMaskState()
  arrangeOpen.value = false
  selectedIds.value = []
  selectedEdgeId.value = ''
  undoStack.value = []
  redoStack.value = []
  await ensureCanvasDocumentsLoaded()
  const found = canvasDocuments.value.find((item) => item.id === workspaceId.value)
  if (!found) {
    doc.value = null
    loading.value = false
    return
  }
  doc.value = cloneCanvasDocument(found)
  lastSaved = JSON.stringify(doc.value)
  loading.value = false
  await nextTick()
  ready = true
  consumeCutoutHandoff()
  if (doc.value?.nodes.some((node) => node.metadata?.status === 'loading')) void settleStaleLoading(doc.value)
}
function onVisibility(): void {
  if (document.visibilityState === 'hidden' && saveTimer !== null) void persist()
}
function onBeforeUnmount(): void {
  arrangeOpen.value = false
  angleOpen.value = false
  imageInfoOpen.value = false
  closeCompareDialog()
  closeCanvasTextDialog()
  resetMaskState()
  if (staleLoadingTimer !== null) {
    window.clearTimeout(staleLoadingTimer)
    staleLoadingTimer = null
  }
  if (mentionBlurTimer !== null) {
    window.clearTimeout(mentionBlurTimer)
    mentionBlurTimer = null
  }
  window.removeEventListener('pointermove', onPointerMove)
  window.removeEventListener('pointerup', onPointerEnd)
  window.removeEventListener('pointercancel', onPointerEnd)
  window.removeEventListener('keydown', onKeyDown)
  window.removeEventListener('paste', onPaste)
  window.removeEventListener('resize', onCanvasWindowResize)
  document.removeEventListener('pointerdown', onCanvasOutsidePointerDown)
  document.removeEventListener('visibilitychange', onVisibility)
  if (saveTimer !== null) void persist()
}
onBeforeRouteLeave(async () => {
  if (saveTimer !== null) await persist()
})

watch(doc, () => { if (ready) scheduleSave() }, { deep: true })
watch(canAlignSelection, (allowed) => { if (!allowed && arrangeOpen.value) arrangeOpen.value = false })
watch(workspaceId, () => { if (ready) { void persist().then(() => loadDoc()) } else { void loadDoc() } })
watch(generationPrefsUid, () => { refreshGenerationPrefs() }, { immediate: true })

onMounted(() => {
  window.addEventListener('pointermove', onPointerMove)
  window.addEventListener('pointerup', onPointerEnd)
  window.addEventListener('pointercancel', onPointerEnd)
  window.addEventListener('keydown', onKeyDown)
  window.addEventListener('paste', onPaste)
  window.addEventListener('resize', onCanvasWindowResize)
  document.addEventListener('pointerdown', onCanvasOutsidePointerDown)
  document.addEventListener('visibilitychange', onVisibility)
  void loadDoc()
})
</script>

<style scoped>
.up-cwork { position: relative; display: flex; width: 100%; height: calc(100dvh - 64px); min-height: 420px; overflow: hidden; background: hsl(var(--background)); color: hsl(var(--foreground)); }
.up-cwork__side { display: flex; flex: none; flex-direction: column; width: 264px; min-height: 0; border-right: 1px solid hsl(var(--border)); background: hsl(var(--card)); z-index: 4; }
.up-cwork__sidehead { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; padding: 15px 14px 10px; }
.up-cwork__sidehead strong { display: block; font-size: 14px; }
.up-cwork__sidehead small { color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-cwork__sideclose { display: none; width: 32px; height: 32px; }
.up-cwork__tabs { display: flex; gap: 3px; margin: 0 12px 9px; padding: 3px; border-radius: 7px; background: hsl(var(--muted) / .55); }
.up-cwork__tabs button { flex: 1; min-height: 28px; padding: 3px 4px; border: 0; border-radius: 5px; background: transparent; color: hsl(var(--muted-foreground)); font: inherit; font-size: 11px; cursor: pointer; }
.up-cwork__tabs button.is-active { background: hsl(var(--card)); color: hsl(var(--foreground)); box-shadow: 0 1px 4px hsl(var(--foreground) / .08); }
.up-cwork__search { display: flex; align-items: center; gap: 6px; margin: 0 12px 10px; padding: 0 9px; border: 1px solid hsl(var(--border)); border-radius: 8px; color: hsl(var(--muted-foreground)); font-size: 12px; }
.up-cwork__search input { width: 100%; min-height: 34px; border: 0; outline: 0; background: transparent; color: hsl(var(--foreground)); font-size: 12px; }
.up-cwork__nodes { flex: 1; overflow: auto; padding: 0 8px; }
.up-cwork__nodeitem { display: flex; align-items: center; width: 100%; gap: 9px; padding: 8px 7px; border: 1px solid transparent; border-radius: 8px; background: transparent; color: hsl(var(--foreground)); text-align: left; cursor: pointer; }
.up-cwork__nodeitem:hover { background: hsl(var(--muted) / .6); }
.up-cwork__nodeitem.is-active { border-color: hsl(var(--primary) / .28); background: hsl(var(--primary) / .08); }
.up-cwork__nodeicon { display: inline-flex; align-items: center; justify-content: center; width: 28px; height: 28px; flex: none; border-radius: 7px; background: hsl(var(--muted)); font-size: 12px; font-weight: 700; }
.up-cwork__nodetext { min-width: 0; }
.up-cwork__nodetext strong { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 12px; }
.up-cwork__nodetext small { display: block; margin-top: 2px; color: hsl(var(--muted-foreground)); font-size: 10px; }
.up-cwork__sidenote { padding: 20px 14px; color: hsl(var(--muted-foreground)); font-size: 12px; line-height: 1.6; }
.up-cwork__assetlist { flex: 1; overflow: auto; padding: 0 8px; }
.up-cwork__assetitem { display: flex; align-items: center; gap: 7px; padding: 6px 4px; border-bottom: 1px solid hsl(var(--border) / .55); }
.up-cwork__assetitem > img { width: 42px; height: 42px; flex: none; object-fit: cover; border-radius: 6px; background: hsl(var(--muted)); }
.up-cwork__assetitem > div { flex: 1; min-width: 0; }
.up-cwork__assetitem strong { display: -webkit-box; overflow: hidden; color: hsl(var(--foreground)); font-size: 11px; line-height: 1.35; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.up-cwork__assetitem small { display: block; margin-top: 2px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: hsl(var(--muted-foreground)); font-size: 9px; }
.up-cwork__assetitem .up-btn { flex: none; min-height: 30px; padding: 0 8px; }
.up-cwork__promptitem { padding: 8px 5px; }
.up-cwork__promptitem strong { -webkit-line-clamp: 2; }
.up-cwork__sidefoot { display: flex; justify-content: space-between; padding: 10px 13px; border-top: 1px solid hsl(var(--border)); color: hsl(var(--muted-foreground)); font-size: 10px; }
.up-cwork__stage { position: relative; flex: 1; min-width: 0; min-height: 0; overflow: hidden; }
.up-cwork__topbar { position: absolute; top: 12px; left: 12px; right: 12px; z-index: 5; display: flex; align-items: center; justify-content: space-between; gap: 8px; pointer-events: none; }
.up-cwork__top-left, .up-cwork__top-right { display: flex; align-items: center; gap: 6px; min-width: 0; padding: 6px; border: 1px solid hsl(var(--border)); border-radius: 10px; background: hsl(var(--card) / .9); box-shadow: 0 4px 18px hsl(var(--foreground) / .06); pointer-events: auto; backdrop-filter: blur(10px); }
.up-cwork__selectedbar { flex: 0 1 auto; min-width: 0; display: flex; align-items: center; gap: 4px; padding: 5px; overflow-x: auto; border: 1px solid hsl(var(--border)); border-radius: 10px; background: hsl(var(--card) / .93); box-shadow: 0 4px 18px hsl(var(--foreground) / .06); pointer-events: auto; backdrop-filter: blur(10px); }
.up-cwork__top-left { min-width: 0; }
.up-cwork__menubtn { display: none; width: 34px; height: 34px; }
.up-cwork__doctitle { min-width: 80px; flex: 1; max-width: 320px; height: 32px; padding: 0 8px; border: 1px solid transparent; border-radius: 6px; background: transparent; color: hsl(var(--foreground)); font-size: 13px; font-weight: 600; }
.up-cwork__doctitle:hover, .up-cwork__doctitle:focus { border-color: hsl(var(--border)); outline: none; }
.up-cwork__save { padding: 0 5px; border: 0; background: transparent; color: hsl(var(--muted-foreground)); font: inherit; font-size: 11px; white-space: nowrap; }
.up-cwork__save.is-saving { color: hsl(var(--primary)); }
.up-cwork__save.is-error, .up-cwork__save.is-conflict { color: hsl(var(--destructive)); cursor: pointer; }
.up-cwork__surface { position: absolute; inset: 0; overflow: hidden; touch-action: none; overscroll-behavior: contain; user-select: none; }
.up-cwork__surface.is-bg-dots { background-color: hsl(var(--muted) / .22); background-image: radial-gradient(hsl(var(--muted-foreground) / .3) 1px, transparent 1px); background-size: 20px 20px; }
.up-cwork__surface.is-bg-lines { background-color: hsl(var(--muted) / .18); background-image: linear-gradient(hsl(var(--muted-foreground) / .14) 1px, transparent 1px), linear-gradient(90deg, hsl(var(--muted-foreground) / .14) 1px, transparent 1px); background-size: 28px 28px; }
.up-cwork__world { position: absolute; inset: 0; pointer-events: none; }
.up-cwork__world > * { pointer-events: auto; }
.up-cwork__edges { position: absolute; left: 0; top: 0; width: 1px; height: 1px; overflow: visible; pointer-events: none; }
.up-cwork__edge { fill: none; stroke: hsl(var(--muted-foreground) / .4); stroke-width: 2; vector-effect: non-scaling-stroke; pointer-events: none; }
.up-cwork__edge.is-active { stroke: hsl(var(--primary)); stroke-width: 3; }
.up-cwork__edge.is-draft { stroke: hsl(var(--primary) / .8); stroke-width: 2; stroke-dasharray: 6 5; }
.up-cwork__edge-hit { fill: none; stroke: transparent; stroke-width: 16; pointer-events: stroke; cursor: pointer; }
.up-cwork__node { position: absolute; display: flex; flex-direction: column; min-width: 120px; overflow: visible; border: 1px solid hsl(var(--border)); border-radius: 12px; background: hsl(var(--card)); box-shadow: 0 7px 22px hsl(var(--foreground) / .08); pointer-events: auto; }
.up-cwork__node:focus-visible { outline: 2px solid hsl(var(--primary)); outline-offset: 3px; }
.up-cwork__node.is-selected { border-color: hsl(var(--primary)); box-shadow: 0 0 0 2px hsl(var(--primary) / .17), 0 10px 30px hsl(var(--primary) / .13); }
.up-cwork__node.is-group { z-index: 0; border-style: dashed; border-color: hsl(var(--primary) / .38); background: hsl(var(--primary) / .035); box-shadow: none; pointer-events: none; }
.up-cwork__node.is-group.is-selected { border-color: hsl(var(--primary)); box-shadow: 0 0 0 1px hsl(var(--primary) / .25); }
.up-cwork__node.is-group > .up-cwork__nodehead { pointer-events: auto; border-bottom-style: dashed; background: hsl(var(--primary) / .06); }
.up-cwork__node.is-group > .up-cwork__resize, .up-cwork__node.is-group > .up-cwork__port { pointer-events: auto; }
.up-cwork__groupbody { flex: 1; min-height: 0; pointer-events: none; }
.up-cwork__nodehead { display: flex; align-items: center; gap: 7px; flex: none; min-height: 42px; padding: 6px 9px; border-bottom: 1px solid hsl(var(--border)); border-radius: 11px 11px 0 0; cursor: grab; }
.up-cwork__nodehead:active { cursor: grabbing; }
.up-cwork__nodetype { display: inline-flex; align-items: center; justify-content: center; width: 22px; height: 22px; flex: none; border-radius: 5px; background: hsl(var(--primary) / .1); color: hsl(var(--primary)); font-size: 10px; font-weight: 700; }
.up-cwork__nodehead strong { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 12px; }
.up-cwork__nodebadge { flex: none; padding: 2px 5px; border-radius: 4px; background: hsl(var(--muted)); color: hsl(var(--muted-foreground)); font-size: 9px; }
.up-cwork__nodestatus { flex: none; color: hsl(var(--primary)); font-size: 9px; }
.up-cwork__genbtn { flex: none; min-height: 26px; padding: 2px 7px; border: 1px solid hsl(var(--primary) / .36); border-radius: 5px; background: hsl(var(--primary) / .08); color: hsl(var(--primary)); font: inherit; font-size: 10px; cursor: pointer; }
.up-cwork__genbtn:hover { background: hsl(var(--primary) / .15); }
.up-cwork__nodebody { flex: 1; min-height: 0; overflow: hidden; border-radius: 0 0 11px 11px; }
.up-cwork__node:has(> .up-cwork__nodeerror) > .up-cwork__nodebody { border-radius: 0; }
.up-cwork__hovertoolbar { position: absolute; left: 50%; bottom: calc(100% + 8px); z-index: 9; display: flex; align-items: center; gap: 2px; padding: 3px; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--card) / .97); box-shadow: 0 8px 24px hsl(var(--foreground) / .16); transform: translateX(-50%); white-space: nowrap; opacity: 0; visibility: hidden; pointer-events: none; transition: opacity .12s ease, visibility .12s ease; backdrop-filter: blur(10px); }
.up-cwork__hovertoolbar::after { content: ""; position: absolute; left: 0; right: 0; top: 100%; height: 10px; }
.up-cwork__hovertoolbar.is-below { bottom: auto; top: calc(100% + 8px); }
.up-cwork__hovertoolbar.is-below::after { top: auto; bottom: 100%; }
.up-cwork__hovertoolbar.is-start { left: 0; transform: none; }
.up-cwork__hovertoolbar.is-end { right: 0; left: auto; transform: none; }
.up-cwork__node:hover > .up-cwork__hovertoolbar,
.up-cwork__node:focus-visible > .up-cwork__hovertoolbar,
.up-cwork__node:has(> .up-cwork__hovertoolbar :focus-visible) > .up-cwork__hovertoolbar { opacity: 1; visibility: visible; pointer-events: auto; }
.up-cwork__hovertoolbar .up-btn { min-height: 26px; padding: 0 8px; border-radius: 5px; font-size: 11px; }
.up-cwork__hovertoolbar-del { color: hsl(var(--destructive)); }
.up-cwork__hovertoolbar-del:hover:not(:disabled) { border-color: hsl(var(--destructive) / .4); background: hsl(var(--destructive) / .08); color: hsl(var(--destructive)); }
.up-cwork__nodeerror { display: flex; flex: none; align-items: center; gap: 6px; min-height: 30px; padding: 4px 6px 4px 9px; border-top: 1px solid hsl(var(--destructive) / .22); border-radius: 0 0 11px 11px; background: hsl(var(--destructive) / .07); color: hsl(var(--destructive)); }
.up-cwork__nodeerrortext { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 10px; line-height: 1.4; }
.up-cwork__nodeerror-retry { flex: none; min-height: 24px; padding: 0 8px; border: 1px solid hsl(var(--destructive) / .38); border-radius: 5px; background: hsl(var(--card)); color: hsl(var(--destructive)); font: inherit; font-size: 10px; font-weight: 600; white-space: nowrap; cursor: pointer; }
.up-cwork__nodeerror-retry:hover:not(:disabled) { background: hsl(var(--destructive) / .1); }
.up-cwork__nodeerror-retry:disabled { cursor: not-allowed; opacity: .55; }
.up-cwork__text { display: block; width: 100%; height: 100%; min-height: 100px; box-sizing: border-box; resize: none; padding: 12px; border: 0; outline: 0; background: transparent; color: hsl(var(--foreground)); font: inherit; font-size: 14px; line-height: 1.65; user-select: text; }
.up-cwork__imagebody { position: relative; display: flex; flex-direction: column; align-items: stretch; justify-content: flex-start; background: hsl(var(--muted) / .35); }
.up-cwork__imageview { flex: 1 1 auto; min-height: 0; display: flex; align-items: center; justify-content: center; overflow: hidden; }
.up-cwork__imageview > img { display: block; width: 100%; height: 100%; max-width: 100%; max-height: 100%; object-fit: contain; }
.up-cwork__imageplaceholder { display: flex; flex: 1; width: 100%; min-height: 0; flex-direction: column; align-items: center; justify-content: center; gap: 5px; padding: 8px; box-sizing: border-box; color: hsl(var(--muted-foreground)); text-align: center; }
.up-cwork__imageplaceholder > span { font-size: 28px; opacity: .55; }
.up-cwork__imageplaceholder p { margin: 0; font-size: 12px; font-weight: 600; }
.up-cwork__imageplaceholder small { font-size: 10px; }
.up-cwork__prompt { flex: none; width: 100%; max-height: 38px; margin: 0; overflow: hidden; padding: 4px 9px; box-sizing: border-box; border-top: 1px solid hsl(var(--border)); background: hsl(var(--background) / .84); color: hsl(var(--muted-foreground)); font-size: 10px; line-height: 1.4; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.up-cwork__imagethumbs { flex: none; display: flex; gap: 4px; padding: 5px 7px; overflow-x: auto; border-top: 1px solid hsl(var(--border)); background: hsl(var(--background) / .7); }
.up-cwork__imagethumb { position: relative; flex: none; width: 34px; height: 34px; padding: 0; overflow: hidden; border: 1px solid hsl(var(--border)); border-radius: 5px; background: hsl(var(--muted)); cursor: pointer; }
.up-cwork__imagethumb.is-active { border-color: hsl(var(--primary)); box-shadow: 0 0 0 1px hsl(var(--primary)); }
.up-cwork__imagethumb img { display: block; width: 100%; height: 100%; object-fit: cover; }
.up-cwork__imagethumb span { position: absolute; right: 1px; bottom: 1px; min-width: 13px; padding: 0 2px; border-radius: 3px; background: hsl(0 0% 0% / .66); color: #fff; font-size: 8px; line-height: 13px; text-align: center; }
.up-cwork__nodeplaceholder { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 5px; color: hsl(var(--muted-foreground)); font-size: 26px; }
.up-cwork__nodeplaceholder small { font-size: 10px; }
.up-cwork__port { position: absolute; top: 50%; z-index: 3; width: 16px; height: 16px; box-sizing: border-box; border: 2px solid hsl(var(--primary) / .8); border-radius: 50%; background: hsl(var(--card)); opacity: 0; transform: translateY(-50%); transition: opacity .14s ease, transform .14s ease; cursor: crosshair; touch-action: none; }
.up-cwork__node:hover .up-cwork__port, .up-cwork__node.is-selected .up-cwork__port { opacity: 1; }
.up-cwork__port.is-out { right: 4px; }
.up-cwork__port.is-in { left: 4px; }
.up-cwork__port:hover { transform: translateY(-50%) scale(1.25); }
.up-cwork__resize { position: absolute; z-index: 4; width: 13px; height: 13px; box-sizing: border-box; border: 2px solid hsl(var(--primary)); border-radius: 3px; background: hsl(var(--card)); touch-action: none; }
.up-cwork__resize.is-nw { left: 2px; top: 2px; cursor: nwse-resize; }
.up-cwork__resize.is-ne { right: 2px; top: 2px; cursor: nesw-resize; }
.up-cwork__resize.is-sw { left: 2px; bottom: 2px; cursor: nesw-resize; }
.up-cwork__resize.is-se { right: 2px; bottom: 2px; cursor: nwse-resize; }
.up-cwork__marquee { position: absolute; z-index: 2; border: 1px solid hsl(var(--primary) / .8); border-radius: 4px; background: hsl(var(--primary) / .1); pointer-events: none; }
.up-cwork__empty { position: absolute; left: 50%; top: 50%; z-index: 1; width: min(92%, 420px); transform: translate(-50%, -50%); padding: 28px 24px; border: 1px dashed hsl(var(--border)); border-radius: 16px; background: hsl(var(--background) / .88); text-align: center; backdrop-filter: blur(6px); }
.up-cwork__empty-mark { color: hsl(var(--primary)); font-size: 32px; }
.up-cwork__empty h2 { margin: 4px 0 8px; font-size: 20px; }
.up-cwork__empty p { margin: 0 0 15px; color: hsl(var(--muted-foreground)); font-size: 12px; line-height: 1.6; }
.up-cwork__empty-actions { display: flex; justify-content: center; gap: 8px; flex-wrap: wrap; }
.up-cwork__empty small { display: block; margin-top: 12px; color: hsl(var(--muted-foreground)); font-size: 10px; }
.up-cwork__contextmenu { position: absolute; z-index: 30; display: flex; flex-direction: column; min-width: 180px; padding: 6px; border: 1px solid hsl(var(--border)); border-radius: 10px; background: hsl(var(--card)); box-shadow: 0 16px 42px hsl(var(--foreground) / .18); }
.up-cwork__contexttitle { margin: 0 0 4px; padding: 5px 8px 7px; overflow: hidden; border-bottom: 1px solid hsl(var(--border)); color: hsl(var(--muted-foreground)); font-size: 11px; font-weight: 600; text-overflow: ellipsis; white-space: nowrap; }
.up-cwork__contextmenu button, .up-cwork__contextmenu a { display: block; width: 100%; box-sizing: border-box; padding: 6px 8px; border: 0; border-radius: 6px; background: transparent; color: hsl(var(--foreground)); font: inherit; font-size: 12px; line-height: 1.35; text-align: left; text-decoration: none; cursor: pointer; }
.up-cwork__contextmenu button:hover, .up-cwork__contextmenu a:hover { background: hsl(var(--muted)); }
.up-cwork__contextmenu .is-danger { color: hsl(var(--destructive)); }
.up-cwork__arrange { position: fixed; z-index: 40; display: flex; flex-direction: column; gap: 6px; width: min(232px, calc(100vw - 16px)); max-width: calc(100vw - 16px); max-height: calc(100vh - 16px); overflow-y: auto; box-sizing: border-box; padding: 8px; border: 1px solid hsl(var(--border)); border-radius: 10px; background: hsl(var(--card)); box-shadow: 0 16px 42px hsl(var(--foreground) / .18); pointer-events: auto; }
.up-cwork__arrangehead { display: flex; align-items: baseline; justify-content: space-between; gap: 6px; }
.up-cwork__arrangehead strong { color: hsl(var(--foreground)); font-size: 11px; }
.up-cwork__arrangehead small { color: hsl(var(--muted-foreground)); font-size: 10px; white-space: nowrap; }
.up-cwork__arrangegrid { display: grid; gap: 4px; }
.up-cwork__arrangegrid.is-align { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.up-cwork__arrangegrid.is-distribute { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.up-cwork__arrangecell { display: flex; min-width: 0; }
.up-cwork__arrangeitem { width: 100%; min-width: 0; min-height: 32px; padding: 4px 2px; border: 1px solid hsl(var(--border)); border-radius: 6px; background: hsl(var(--background)); color: hsl(var(--foreground)); font: inherit; font-size: 11px; line-height: 1.2; white-space: nowrap; cursor: pointer; }
.up-cwork__arrangeitem:hover:not(:disabled) { border-color: hsl(var(--primary) / .45); background: hsl(var(--primary) / .08); color: hsl(var(--primary)); }
.up-cwork__arrangeitem:focus-visible { outline: 2px solid hsl(var(--primary)); outline-offset: 1px; }
.up-cwork__arrangeitem:disabled { cursor: not-allowed; opacity: .45; }
.up-cwork__arrangehint { margin: 0; color: hsl(var(--muted-foreground)); font-size: 10px; line-height: 1.45; }
.up-cwork__arrangeentry { display: inline-flex; flex: none; }
.up-cwork__arrange-trigger { flex: none; white-space: nowrap; }
.up-cwork__arrange-trigger[aria-expanded="true"] { border-color: hsl(var(--primary) / .5); background: hsl(var(--primary) / .08); color: hsl(var(--primary)); }
.up-cwork__zoom { position: absolute; top: 72px; right: 16px; z-index: 4; display: flex; align-items: center; gap: 6px; padding: 6px; border: 1px solid hsl(var(--border)); border-radius: 9px; background: hsl(var(--card) / .9); box-shadow: 0 4px 18px hsl(var(--foreground) / .07); backdrop-filter: blur(10px); }
.up-cwork__zoom input[type="range"] { width: 110px; accent-color: hsl(var(--primary)); }
.up-cwork__zoomnum { width: 38px; color: hsl(var(--muted-foreground)); font-size: 11px; text-align: center; }
.up-cwork__minimap { position: absolute; right: 16px; bottom: 76px; z-index: 3; width: 170px; height: 112px; overflow: hidden; border: 1px solid hsl(var(--border)); border-radius: 9px; background: hsl(var(--card) / .88); box-shadow: 0 4px 18px hsl(var(--foreground) / .08); cursor: grab; touch-action: none; }
.up-cwork__minimap:active { cursor: grabbing; }
.up-cwork__minimap i { position: absolute; display: block; box-sizing: border-box; border: 1px solid hsl(var(--primary) / .35); border-radius: 2px; background: hsl(var(--primary) / .18); pointer-events: none; }
.up-cwork__minimapviewport { position: absolute; z-index: 2; box-sizing: border-box; border: 1.5px solid hsl(var(--primary)); border-radius: 3px; background: hsl(var(--primary) / .14); box-shadow: 0 0 0 1px hsl(var(--card) / .55); pointer-events: none; }
.up-cwork__world > .up-cwork__snapguide { position: absolute; z-index: 7; display: block; background: hsl(var(--primary) / .9); box-shadow: 0 0 0 1px hsl(var(--primary) / .2); pointer-events: none; }
.up-cwork__snapguide.is-x { top: -100000px; width: 1px; height: 200000px; }
.up-cwork__snapguide.is-y { left: -100000px; width: 200000px; height: 1px; }
.up-cwork__gen { position: absolute; right: 16px; top: 130px; z-index: 6; display: flex; flex-direction: column; gap: 8px; width: min(330px, calc(100% - 32px)); max-height: calc(100% - 220px); overflow: auto; box-sizing: border-box; padding: 11px; border: 1px solid hsl(var(--border)); border-radius: 12px; background: hsl(var(--card) / .97); box-shadow: 0 12px 36px hsl(var(--foreground) / .14); backdrop-filter: blur(12px); }
.up-cwork__genhead { display: flex; align-items: center; gap: 7px; }
.up-cwork__genhead strong { font-size: 13px; }
.up-cwork__genhead span { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-cwork__genprompt { width: 100%; min-height: 84px; box-sizing: border-box; resize: vertical; padding: 8px; border: 1px solid hsl(var(--border)); border-radius: 7px; background: hsl(var(--background)); color: hsl(var(--foreground)); font: inherit; font-size: 12px; line-height: 1.5; }
.up-cwork__genpromptwrap { display: flex; flex-direction: column; gap: 5px; }
.up-cwork__genprompttools { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.up-cwork__mentiontrigger { flex: none; min-height: 28px; padding: 3px 8px; border: 1px solid hsl(var(--primary) / .35); border-radius: 5px; background: hsl(var(--primary) / .07); color: hsl(var(--primary)); font: inherit; font-size: 10px; font-weight: 600; cursor: pointer; }
.up-cwork__mentiontrigger:hover { background: hsl(var(--primary) / .14); }
.up-cwork__mentiontrigger:focus-visible { outline: 2px solid hsl(var(--primary)); outline-offset: 2px; }
.up-cwork__genprompttools small { color: hsl(var(--muted-foreground)); font-size: 9px; line-height: 1.3; text-align: right; }
.up-cwork__mentionlist { display: flex; flex-direction: column; gap: 2px; max-height: 228px; overflow-y: auto; padding: 4px; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--background)); box-shadow: 0 8px 22px hsl(var(--foreground) / .1); }
.up-cwork__mentionoption { display: flex; align-items: center; gap: 7px; width: 100%; min-height: 38px; padding: 5px 6px; border: 0; border-radius: 6px; background: transparent; color: hsl(var(--foreground)); font: inherit; text-align: left; cursor: pointer; }
.up-cwork__mentionoption:hover, .up-cwork__mentionoption.is-active { background: hsl(var(--primary) / .1); }
.up-cwork__mentionoption:focus-visible { outline: 2px solid hsl(var(--primary)); outline-offset: -2px; }
.up-cwork__mentionicon { display: inline-flex; align-items: center; justify-content: center; flex: none; width: 24px; height: 24px; border-radius: 5px; background: hsl(var(--primary) / .12); color: hsl(var(--primary)); font-size: 10px; font-weight: 700; }
.up-cwork__mentiontext { display: flex; flex: 1; flex-direction: column; gap: 1px; min-width: 0; }
.up-cwork__mentiontext strong { overflow: hidden; color: hsl(var(--foreground)); font-size: 11px; text-overflow: ellipsis; white-space: nowrap; }
.up-cwork__mentiontext small { overflow: hidden; color: hsl(var(--muted-foreground)); font-size: 10px; text-overflow: ellipsis; white-space: nowrap; }
.up-cwork__mentionkind { flex: none; color: hsl(var(--muted-foreground)); font-size: 9px; }
.up-cwork__mentionempty { margin: 0; padding: 8px; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-cwork__genfield { display: flex; flex-direction: column; gap: 3px; flex: 1; min-width: 0; color: hsl(var(--muted-foreground)); font-size: 10px; }
.up-cwork__genfield select { width: 100%; height: 30px; padding: 0 5px; border: 1px solid hsl(var(--border)); border-radius: 5px; background: hsl(var(--background)); color: hsl(var(--foreground)); font: inherit; font-size: 11px; }
.up-cwork__genrow { display: flex; gap: 6px; }
.up-cwork__maskready { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; padding: 6px 7px; border: 1px solid hsl(var(--primary) / .3); border-radius: 8px; background: hsl(var(--primary) / .06); }
.up-cwork__maskready > img { flex: none; width: 44px; height: 44px; object-fit: contain; border: 1px solid hsl(var(--border)); border-radius: 5px; background: hsl(var(--muted) / .6); }
.up-cwork__maskreadytext { display: flex; flex: 1; flex-direction: column; gap: 2px; min-width: 100px; }
.up-cwork__maskreadytext strong { color: hsl(var(--foreground)); font-size: 11px; }
.up-cwork__maskreadytext small { color: hsl(var(--muted-foreground)); font-size: 10px; line-height: 1.4; }
.up-cwork__maskready > .up-btn { flex: none; min-height: 28px; padding: 0 8px; }
.up-cwork__genactions { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.up-cwork__genactions small { color: hsl(var(--muted-foreground)); font-size: 9px; line-height: 1.4; }
.up-cwork__genhint { margin: 0; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.5; }
.up-cwork__generror { margin: 0; padding: 6px 8px; border-radius: 5px; background: hsl(var(--destructive) / .08); color: hsl(var(--destructive)); font-size: 11px; line-height: 1.4; }
.up-cwork__genrefs { display: flex; flex-direction: column; gap: 5px; }
.up-cwork__genrefshead { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
.up-cwork__genrefshead strong { flex: none; font-size: 11px; }
.up-cwork__genrefshead small { flex: 1; color: hsl(var(--muted-foreground)); font-size: 10px; line-height: 1.4; text-align: right; }
.up-cwork__genrefgrid { display: flex; flex-wrap: wrap; gap: 5px; }
.up-cwork__genrefthumb { position: relative; width: 44px; height: 44px; flex: none; overflow: hidden; border: 1px solid hsl(var(--border)); border-radius: 6px; background: hsl(var(--muted)); }
.up-cwork__genrefthumb img { display: block; width: 100%; height: 100%; object-fit: cover; }
.up-cwork__genrefthumb button { position: absolute; right: 1px; top: 1px; width: 17px; height: 17px; padding: 0; border: 0; border-radius: 50%; background: hsl(0 0% 0% / .7); color: #fff; font-size: 12px; line-height: 17px; cursor: pointer; }
.up-cwork__genrefadd { display: flex; flex: 1; min-width: 82px; min-height: 44px; align-items: center; justify-content: center; gap: 4px; padding: 4px 7px; border: 1px dashed hsl(var(--border)); border-radius: 6px; background: hsl(var(--background)); color: hsl(var(--muted-foreground)); font: inherit; font-size: 10px; cursor: pointer; }
.up-cwork__genrefadd span { color: hsl(var(--primary)); font-size: 16px; line-height: 1; }
.up-cwork__genrefadd:disabled { cursor: not-allowed; opacity: .6; }
.up-cwork__genref { display: flex; align-items: center; gap: 8px; padding: 6px; border: 1px solid hsl(var(--primary) / .25); border-radius: 7px; background: hsl(var(--primary) / .05); }
.up-cwork__genref img { display: block; flex: none; width: 64px; height: 52px; object-fit: contain; border-radius: 4px; background: hsl(var(--muted) / .6); }
.up-cwork__genref div { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.up-cwork__genref strong { font-size: 11px; }
.up-cwork__genref small { color: hsl(var(--muted-foreground)); font-size: 10px; line-height: 1.4; }
.up-cwork__assistmodel { flex: 1; min-width: 0; height: 30px; padding: 0 5px; border: 1px solid hsl(var(--border)); border-radius: 5px; background: hsl(var(--background)); color: hsl(var(--foreground)); font: inherit; font-size: 11px; }
.up-cwork__assistreply { display: flex; flex-direction: column; gap: 6px; max-height: 220px; overflow: auto; padding: 8px; border: 1px solid hsl(var(--border)); border-radius: 7px; background: hsl(var(--muted) / .28); }
.up-cwork__assistreply p { margin: 0; white-space: pre-wrap; color: hsl(var(--foreground)); font-size: 11px; line-height: 1.55; }
.up-cwork__assistreply pre { margin: 0; padding: 7px; overflow: auto; border-radius: 5px; background: hsl(var(--background)); color: hsl(var(--foreground)); font-family: inherit; font-size: 11px; line-height: 1.55; white-space: pre-wrap; }
.up-cwork__assistreply .up-btn { align-self: flex-start; min-height: 30px; }
.up-cwork__dock { position: absolute; left: 50%; bottom: 18px; z-index: 4; display: flex; align-items: center; justify-content: center; gap: 5px; max-width: calc(100% - 24px); padding: 6px; overflow-x: auto; border: 1px solid hsl(var(--border)); border-radius: 11px; background: hsl(var(--card) / .93); box-shadow: 0 8px 28px hsl(var(--foreground) / .11); transform: translateX(-50%); backdrop-filter: blur(12px); }
.up-cwork__docksep { width: 1px; height: 22px; flex: none; background: hsl(var(--border)); }
.up-cwork__file { display: none; }
.up-cwork__state { display: flex; flex: 1; flex-direction: column; align-items: center; justify-content: center; gap: 12px; color: hsl(var(--muted-foreground)); }
.up-cwork__scrim { display: none; }
.up-cwork__shortcuts { display: flex; flex-direction: column; gap: 12px; }
.up-cwork__shortcuts > p { margin: 0; color: hsl(var(--muted-foreground)); font-size: 12px; line-height: 1.6; }
.up-cwork__shortcutgrid { display: grid; grid-template-columns: minmax(170px, auto) 1fr; gap: 8px 14px; align-items: start; font-size: 12px; line-height: 1.5; }
.up-cwork__shortcutgrid > span:nth-child(odd) { color: hsl(var(--foreground)); font-weight: 600; }
.up-cwork__shortcutgrid > span:nth-child(even) { color: hsl(var(--muted-foreground)); }
.up-cwork__shortcuts kbd { display: inline-block; padding: 1px 5px; border: 1px solid hsl(var(--border)); border-radius: 4px; background: hsl(var(--muted) / .5); box-shadow: 0 1px 0 hsl(var(--foreground) / .08); font-family: inherit; font-size: 11px; font-weight: 500; }
.up-cwork__mcpguide { display: flex; flex-direction: column; gap: 10px; font-size: 12px; line-height: 1.65; }
.up-cwork__mcpguide p { margin: 0; }
.up-cwork__mcpguide ol { display: flex; flex-direction: column; gap: 4px; margin: 0; padding-left: 20px; }
.up-cwork__mcpguide code { padding: 1px 5px; border: 1px solid hsl(var(--border)); border-radius: 4px; background: hsl(var(--muted) / .4); font-family: var(--font-mono); font-size: 11px; }
.up-cwork__mcprow { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; }
.up-cwork__mcprow > span { min-width: 100px; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-cwork__mcprow > code { flex: 1 1 260px; min-width: 0; overflow-wrap: anywhere; padding: 5px 7px; }
.up-cwork__mcpguide pre { margin: 0; padding: 10px; overflow: auto; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--muted) / .35); font-family: var(--font-mono); font-size: 11px; line-height: 1.5; }
.up-cwork__reverse { display: flex; flex-direction: column; gap: 10px; }
.up-cwork__reversesource { display: flex; justify-content: center; overflow: hidden; max-height: 180px; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--muted) / .35); }
.up-cwork__reversesource img { display: block; max-width: 100%; max-height: 180px; object-fit: contain; }
.up-cwork__reversemodel { display: flex; flex-direction: column; gap: 5px; color: hsl(var(--foreground)); font-size: 12px; font-weight: 600; }
.up-cwork__reverseerror { margin: 0; padding: 7px 9px; border-radius: 7px; background: hsl(var(--destructive) / .09); color: hsl(var(--destructive)); font-size: 12px; }
.up-cwork__reverseresult { display: flex; flex-direction: column; gap: 5px; }
.up-cwork__reverseresult > label { color: hsl(var(--foreground)); font-size: 12px; font-weight: 600; }
.up-cwork__reverseresult textarea { width: 100%; resize: vertical; }
@media (max-width: 900px) {
  .up-cwork { height: calc(100dvh - 64px); min-height: 0; }
  .up-cwork__side { position: absolute; inset: 0 auto 0 0; width: min(84vw, 300px); transform: translateX(-102%); transition: transform .18s ease; }
  .up-cwork__side.is-open { transform: translateX(0); }
  .up-cwork__sideclose, .up-cwork__menubtn { display: inline-flex; align-items: center; justify-content: center; }
  .up-cwork__scrim { display: block; position: absolute; inset: 0; z-index: 3; background: hsl(0 0% 0% / .34); }
  .up-cwork__topbar { top: 8px; left: 8px; right: 8px; }
  .up-cwork__top-right { display: none; }
  .up-cwork__topbar { flex-wrap: wrap; }
  .up-cwork__selectedbar { order: 3; flex-basis: 100%; max-width: 100%; }
  .up-cwork__zoom { top: 108px; right: 8px; max-width: calc(100% - 16px); }
  .up-cwork__zoom input[type="range"] { width: 72px; }
  .up-cwork__minimap { display: none; }
  .up-cwork__gen { top: auto; right: 8px; bottom: 68px; left: 8px; width: auto; max-height: 58%; }
  .up-cwork__mentiontrigger { min-height: 36px; }
  .up-cwork__mentionoption { min-height: 44px; }
  .up-cwork__dock { bottom: 10px; justify-content: flex-start; max-width: calc(100% - 16px); }
  .up-cwork__dock .up-btn, .up-cwork__zoom .up-btn { min-height: 40px; }
  .up-cwork__doctitle { max-width: 130px; }
  .up-cwork__top-left { flex: 1; min-width: 0; }
  .up-cwork__shortcutgrid { grid-template-columns: 1fr; gap: 2px 0; }
  .up-cwork__shortcutgrid > span:nth-child(even) { margin-bottom: 7px; }
  .up-cwork__arrange { gap: 8px; padding: 10px; }
  .up-cwork__arrangeitem { min-height: 40px; font-size: 12px; }
}
</style>
