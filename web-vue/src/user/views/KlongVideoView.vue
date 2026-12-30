<template>
  <div class="up-view up-klongvideo">
    <PageHead eyebrow="对话画师 · 视频" title="对话画师 · 视频">
      <template #actions>
        <RouterLink to="/klong/studio" class="up-btn"><UiIcon name="image" :size="15" />图片创作台</RouterLink>
        <RouterLink to="/klong" class="up-btn"><UiIcon name="arrow-left" :size="15" />对话 Agent</RouterLink>
      </template>
      视频页签本批仅提供只读占位：不提供视频生成入口，也不会提交任务或计费。
    </PageHead>

    <KlongTabs active="video" />

    <section class="up-card up-klongvideo__placeholder" aria-label="视频创作台占位说明">
      <span class="up-klongvideo__icon"><UiIcon name="video" :size="30" /></span>
      <p class="up-kicker">COMING LATER</p>
      <h2>视频创作台还没接入</h2>
      <p>原项目在这里提供文生视频、图生视频、首尾帧等能力。当前平台还没有视频任务与视频渠道，所以本页只做只读说明：这里没有提交按钮，不会产生任何费用。</p>
      <p>现在可以先用「图片创作台」生成图片，或回到 Agent 整理创作提示词；视频能力会在后续批次单独接入。</p>
      <div class="up-klongvideo__links">
        <RouterLink to="/klong/studio" class="up-btn up-btn--primary"><UiIcon name="image" :size="15" />去图片创作台</RouterLink>
        <RouterLink to="/klong/prompts" class="up-btn">提示词画廊</RouterLink>
        <RouterLink to="/klong" class="up-btn">对话 Agent</RouterLink>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import KlongTabs from '../components/KlongTabs.vue'
import PageHead from '../components/PageHead.vue'
import UiIcon from '../components/UiIcon.vue'
</script>

<style scoped>
.up-klongvideo__placeholder { display: flex; flex-direction: column; align-items: flex-start; gap: 8px; max-width: 720px; padding: 24px; }
.up-klongvideo__placeholder h2 { margin: 0; font-size: 20px; }
.up-klongvideo__placeholder p { max-width: 62ch; margin: 0; color: hsl(var(--muted-foreground)); font-size: 13px; line-height: 1.7; }
.up-klongvideo__icon { display: inline-flex; align-items: center; justify-content: center; width: 56px; height: 56px; border-radius: 14px; background: hsl(var(--muted)); color: hsl(var(--muted-foreground)); }
.up-klongvideo__links { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 6px; }
</style>
