import { constants } from "node:fs";
import { lstat, open } from "node:fs/promises";
import { basename, extname, isAbsolute } from "node:path";

export const MAX_NOVEL_BYTES = 10 * 1024 * 1024;
export function novelText(value: unknown): string {
  if (typeof value !== "string" || Buffer.byteLength(value, "utf8") > MAX_NOVEL_BYTES) {
    throw new Error("小说正文须为不超过 10 MiB 的文字。");
  }
  return value;
}

export async function readNovelFile(path: unknown, expectedSize?: unknown): Promise<{ text: string; displayName: string }> {
  if (typeof path !== "string" || !isAbsolute(path) || extname(path).toLowerCase() !== ".txt"
    || path.includes("\0") || (expectedSize !== undefined
      && (typeof expectedSize !== "number" || !Number.isSafeInteger(expectedSize) || expectedSize < 0))) {
    throw new Error("请选择真实的 UTF-8 文本文件。");
  }
  const before = await lstat(path);
  if (!before.isFile() || before.size > MAX_NOVEL_BYTES
    || (expectedSize !== undefined && before.size !== expectedSize)) throw new Error("小说文件无效或已变化。");
  // 非阻塞防止检查后被替换成管道；不跟随符号链接，也不把文件路径发给后端。
  const file = await open(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  try {
    const start = await file.stat();
    if (!start.isFile() || start.dev !== before.dev || start.ino !== before.ino || start.size !== before.size
      || start.mtimeMs !== before.mtimeMs) throw new Error("小说文件已变化，请重新选择。");
    const bytes = Buffer.alloc(Math.min(start.size + 1, MAX_NOVEL_BYTES + 1));
    let used = 0;
    while (used < bytes.length) {
      const { bytesRead } = await file.read(bytes, used, bytes.length - used, null);
      if (bytesRead === 0) break;
      used += bytesRead;
    }
    const end = await file.stat();
    if (used !== start.size || end.size !== start.size || end.mtimeMs !== start.mtimeMs
      || end.ctimeMs !== start.ctimeMs) throw new Error("小说文件已变化，请重新选择。");
    return { text: novelText(new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(0, used))), displayName: basename(path) };
  } finally { await file.close(); }
}
