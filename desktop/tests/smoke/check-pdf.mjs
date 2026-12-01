// 在 macOS 上先运行 inspect-pdf.swift，再核对真实长镜校样；不随应用分发。
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
const result = JSON.parse(await readFile(new URL("../../test-results/m4-pdf/PDF核对.json", import.meta.url), "utf8"));
assert.equal(result.pageCount, 4);
assert.equal(result.title, "镜书 · 分镜脚本");
const text = result.pages.map(page => page.text).join("\n");
for (let i = 1; i <= 100; i++) {
  assert.equal(text.split(`长镜正文第${String(i).padStart(3, "0")}行`).length - 1, 1);
}
assert.ok(text.includes("最后一行：她合上信封。"));
// PDFKit 会在不同字体段间插入换行；只在这条转义文本断言中忽略空白。
assert.ok(text.replace(/\s/g, "").includes('<imgsrc="https://example.invalid/图片"onerror="globalThis.injection=true">'));
assert.ok(result.fonts.length > 0);
assert.ok(result.fonts.every(font => font.embedded && font.name.includes("PingFang")));
for (const page of result.pages) {
  assert.ok(page.text.includes("镜书 · 分镜脚本"));
  assert.ok(page.text.includes("含未确认内容，各集状态见标题"));
  assert.ok(page.text.includes(`第 ${page.number} 页 / 共 ${result.pageCount} 页`));
  for (const line of page.lines) {
    assert.ok(line.x >= 0 && line.x + line.width <= page.width);
    assert.ok(line.y >= 0 && line.y + line.height <= page.height);
    if (/^第 \d+ [集场]|^镜 01/.test(line.text)) {
      assert.ok(page.lines.some(next => next.y < line.y - 5 && next.y > 50), "标题必须与后续正文同页");
    }
  }
}
assert.ok(result.pages[0].text.includes("画幅 16:9 · 未确认"));
assert.ok(result.pages[0].text.includes("需人工处理（保底）"));
assert.ok(result.pages[3].text.includes("第 2 集 · 天亮"));
assert.ok(result.pages[3].text.includes("画幅 16:9 · 已确认"));
console.log("四页中文、100 行长镜、完整结尾、逐页页眉页脚、标题与正文同页、字形自包含和文档标题全部通过。");
