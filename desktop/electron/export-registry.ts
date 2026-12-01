import { randomUUID } from "node:crypto";
import { basename, dirname, isAbsolute, relative, resolve, sep } from "node:path";
import { capturePath, type ExportTarget } from "./export-file.js";
import { ExportError } from "./export-error.js";
const guidance = "无法定位这次导出，请按保存位置自行查找，或重新导出后再试。";
export class ExportRegistry {
  private readonly records = new Map<string, { owner: object; target: ExportTarget }>();
  register(owner: object, path: string): string {
    const target = capturePath(path);
    if (!target.file) throw new ExportError("export_file_missing", guidance);
    const id = randomUUID(); this.records.set(id, { owner, target }); return id;
  }
  resolve(owner: object, id: string): string {
    const saved = this.records.get(id);
    if (!saved || saved.owner !== owner) throw new ExportError("export_unavailable", guidance);
    try {
      const current = capturePath(saved.target.path), original = saved.target.file;
      // 访达标签、权限或原地编辑不会换文件；定位只核对目录及稳定身份。
      if (!current.file || !original || JSON.stringify(current.parents) !== JSON.stringify(saved.target.parents)
        || current.file.dev !== original.dev || current.file.ino !== original.ino
        || current.file.birthtimeMs !== original.birthtimeMs) throw new Error();
    }
    catch { this.records.delete(id); throw new ExportError("export_file_missing", guidance); }
    return saved.target.path;
  }
  clear(owner?: object): void {
    for (const [id, saved] of this.records) if (!owner || saved.owner === owner) this.records.delete(id);
  }
}
export function saveLocationLabel(path: string, locations: { home: string; desktop: string; downloads: string }): string {
  const parent = dirname(resolve(path));
  if (parent === resolve(locations.desktop)) return "桌面";
  if (parent === resolve(locations.downloads)) return "下载";
  const part = relative(resolve(locations.home), parent);
  if (part === "") return "~";
  if (!isAbsolute(part) && part !== ".." && !part.startsWith(`..${sep}`)) return `~/${part}`;
  return `文件夹「${basename(parent)}」`;
}
