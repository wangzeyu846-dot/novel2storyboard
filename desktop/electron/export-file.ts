import * as fs from "node:fs";
import { basename, dirname, extname, isAbsolute, join, parse, relative, resolve, sep } from "node:path";
import { randomUUID } from "node:crypto";
import type { ExportFormat } from "../shared/contracts.js";
import { EXPORT_LIMIT } from "./export-dto.js";
import { checkActive, ExportError } from "./export-error.js";

type Identity = { dev: number; ino: number; birthtimeMs: number; size: number; mtimeMs: number; ctimeMs: number };
export type ExportTarget = { path: string; parents: { path: string; dev: number; ino: number }[]; file: Identity | null };
const refused = () => new ExportError("export_location_invalid", "此位置不能保存导出文件，请选择作品和应用目录以外的普通文件夹，并使用正确扩展名。");
export const extension = (format: ExportFormat): string => ({ xlsx: ".xlsx", pdf: ".pdf", json: ".zip" })[format];
const inside = (path: string, root: string): boolean => {
  const part = relative(root, path);
  return part === "" || (!isAbsolute(part) && part !== ".." && !part.startsWith(`..${sep}`));
};
function identity(stat: fs.Stats): Identity {
  return { dev: stat.dev, ino: stat.ino, birthtimeMs: stat.birthtimeMs, size: stat.size, mtimeMs: stat.mtimeMs, ctimeMs: stat.ctimeMs };
}
export function capturePath(path: string): ExportTarget {
  if (!isAbsolute(path) || path.includes("\0")) throw refused();
  path = resolve(path);
  const parent = dirname(path);
  const parts = relative(parse(path).root, parent).split(sep).filter(Boolean);
  let current = parse(path).root;
  const parents: ExportTarget["parents"] = [];
  for (const part of ["", ...parts]) {
    current = join(current, part);
    const stat = fs.lstatSync(current);
    if (!stat.isDirectory() || stat.isSymbolicLink()) throw refused();
    parents.push({ path: current, dev: stat.dev, ino: stat.ino });
  }
  let file: Identity | null = null;
  try {
    const stat = fs.lstatSync(path);
    if (!stat.isFile() || stat.isSymbolicLink() || stat.nlink !== 1) throw refused();
    file = identity(stat);
  } catch (error) { if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error; }
  return { path, parents, file };
}
export function inspectExportTarget(path: string, format: ExportFormat, protectedRoots: string[]): ExportTarget {
  try {
    if (extname(path).toLowerCase() !== extension(format)) throw refused();
    const state = capturePath(path);
    const canonical = join(fs.realpathSync(dirname(path)), basename(path));
    for (const root of protectedRoots) {
      let actual = resolve(root);
      try { actual = fs.realpathSync(actual); } catch { /* 尚未创建的保护根仍按绝对路径保护。 */ }
      let protectedDirectory: fs.Stats | undefined;
      try { protectedDirectory = fs.statSync(actual); } catch (error) {
        if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
      }
      // APFS 上大小写与 Unicode 拼写可能指向同一目录，不能只比较路径文字。
      if (protectedDirectory && state.parents.some(parent =>
        parent.dev === protectedDirectory.dev && parent.ino === protectedDirectory.ino)) throw refused();
      if (inside(canonical, actual)) throw refused();
    }
    return state;
  } catch { throw refused(); }
}
export function verifyPath(target: ExportTarget): void {
  const current = capturePath(target.path);
  if (JSON.stringify(current) !== JSON.stringify(target)) throw refused();
}
type ExportIO = { open: typeof fs.promises.open; renameSync: typeof fs.renameSync };
export async function writeExportFile(
  target: ExportTarget, bytes: Buffer, signal: AbortSignal,
  io: ExportIO = { open: fs.promises.open, renameSync: fs.renameSync },
): Promise<void> {
  checkActive(signal);
  if (!Buffer.isBuffer(bytes) || bytes.length < 1 || bytes.length > EXPORT_LIMIT) {
    throw new ExportError("export_too_large", "导出文件过大，请减少选择的集数后重试。");
  }
  const temp = join(dirname(target.path), `.jingshu-export-${randomUUID()}.tmp`);
  let handle: Awaited<ReturnType<typeof fs.promises.open>> | undefined;
  let created = false;
  try {
    verifyPath(target);
    // 等待磁盘时主进程仍能处理关闭；只有最终核对、替换处于同一个同步提交段。
    handle = await io.open(temp, fs.constants.O_WRONLY | fs.constants.O_CREAT | fs.constants.O_EXCL | fs.constants.O_NOFOLLOW, 0o600);
    created = true;
    checkActive(signal);
    await handle.writeFile(bytes);
    checkActive(signal);
    await handle.sync();
    await handle.close(); handle = undefined;
    checkActive(signal);
    verifyPath(target);
    io.renameSync(temp, target.path);
    created = false;
  } catch (error) {
    if (error instanceof ExportError) throw error;
    throw new ExportError("export_save_failed", "文件未能保存，请检查保存位置和可用空间后重试。");
  } finally {
    if (handle) try { await handle.close(); } catch { /* 原始失败优先。 */ }
    if (created) {
      // 目录已被替换时不能沿新的路径删除别人的文件。
      const parentsMatch = target.parents.every(parent => {
        try { const s = fs.lstatSync(parent.path); return !s.isSymbolicLink() && s.dev === parent.dev && s.ino === parent.ino; }
        catch { return false; }
      });
      if (parentsMatch) try { await fs.promises.unlink(temp); } catch { /* 原始保存失败仍明确返回。 */ }
    }
  }
}
