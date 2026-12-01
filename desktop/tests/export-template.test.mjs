import assert from "node:assert/strict";
import { test } from "node:test";
import { document } from "./export-fixture.mjs";
const template = await import("../dist-electron/export-template.js").catch(() => ({}));
test("PDF 模板转义所有作者文本并保留统计、画幅、状态和情节节拍", () => {
  assert.equal(typeof template.exportHtml, "function");
  const doc = document(); doc.projectName = '<img src="https://evil.invalid/x" onerror="alert(1)">';
  doc.episodes[0].scenes[0].shots[0].action = '</p><script>坏内容</script><p>&结束';
  const html = template.exportHtml(doc);
  assert.ok(html.includes('<title>镜书 · 分镜脚本</title>'));
  assert.ok(html.includes('&lt;script&gt;坏内容&lt;/script&gt;')); assert.ok(html.includes('&amp;结束'));
  assert.equal(/<img|<script|<iframe/i.test(html), false);
  for (const text of ["1 镜 · 3 秒", "画幅 16:9", "旧车站", "夜晚", "揭示", "未确认", "需人工处理（保底）", "第 1 章 · 第 2 段：旧信。", "PingFang SC"]) assert.ok(html.includes(text), text);
  const options = template.printOptions(doc);
  assert.ok(options.headerTemplate.includes("镜书 · 分镜脚本")); assert.equal(options.headerTemplate.includes("<img"), false);
  assert.ok(options.headerTemplate.includes("含未确认内容"));
  assert.ok(options.footerTemplate.includes('class="pageNumber"')); assert.ok(options.footerTemplate.includes('class="totalPages"'));
});
