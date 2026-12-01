import assert from "node:assert/strict";
import { test } from "node:test";
import { mkdtemp, writeFile, rm, symlink, mkdir } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { MAX_NOVEL_BYTES, novelText, readNovelFile } from "../dist-electron/novel-file.js";

test("文件导入接收 UTF-8 BOM，仅发送文件名和正文", async () => {
  const directory = await mkdtemp(join(tmpdir(), "jingshu-file-"));
  try {
    const path = join(directory, "雨夜.txt");
    const bytes = Buffer.from("\uFEFF第一章 雨夜\n沈砚推开门。");
    await writeFile(path, bytes);
    assert.deepEqual(await readNovelFile(path, bytes.length), { displayName: "雨夜.txt", text: "第一章 雨夜\n沈砚推开门。" });
    await assert.rejects(readNovelFile(path, bytes.length - 1));
    await assert.rejects(readNovelFile(path, "伪造大小"));
  } finally { await rm(directory, { recursive: true, force: true }); }
});

test("文件导入拒绝非文本、目录、符号链接、非法 UTF-8 和超限原文", async () => {
  const directory = await mkdtemp(join(tmpdir(), "jingshu-file-"));
  try {
    await writeFile(join(directory, "book.md"), "小说");
    await mkdir(join(directory, "folder.txt"));
    await writeFile(join(directory, "bad.txt"), Buffer.from([0xff, 0xfe]));
    await symlink(join(directory, "bad.txt"), join(directory, "link.txt"));
    await writeFile(join(directory, "large.txt"), Buffer.alloc(MAX_NOVEL_BYTES + 1));
    for (const name of ["book.md", "folder.txt", "bad.txt", "link.txt", "large.txt"]) {
      await assert.rejects(readNovelFile(join(directory, name)));
    }
    await assert.rejects(readNovelFile("relative.txt"));
    assert.throws(() => novelText("中".repeat(Math.ceil(MAX_NOVEL_BYTES / 3))));
  } finally { await rm(directory, { recursive: true, force: true }); }
});
