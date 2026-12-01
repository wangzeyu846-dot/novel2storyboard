import {
  closeSync, constants, fchmodSync, fstatSync, ftruncateSync, lstatSync, mkdirSync,
  openSync, renameSync, writeFileSync,
} from "node:fs";
import { join } from "node:path";
import type { BackendSecrets } from "./secrets.js";

const stages = {
  backend_start_failed: "启动", missing_token: "启动", backend_exited: "运行",
  model_failed: "模型调用", job_failed: "任务", runtime_failed: "本地服务",
  stderr_discarded: "已丢弃未知诊断", stderr_oversize: "已丢弃超长诊断",
} as const;
type Code = keyof typeof stages;

const messages = new Map<string, Code>([
  ["缺少本地服务启动令牌，无法启动。", "missing_token"],
  ["无法启动本地服务，请重新打开应用。", "backend_start_failed"],
  ...(["model_failed", "job_failed", "runtime_failed"] as const)
    .map(code => [`JINGSHU_DIAG ${code}`, code] as [string, Code]),
]);

const maxBytes = 1024 * 1024;
const flags = constants.O_CREAT | constants.O_WRONLY | constants.O_APPEND
  | constants.O_NOFOLLOW | constants.O_NONBLOCK;

function append(dir: string, line: string): void {
  mkdirSync(dir, { recursive: true, mode: 0o700 });
  if (!lstatSync(dir).isDirectory()) return;
  const file = join(dir, "backend-error.log");
  let fd = openSync(file, flags, 0o600);
  try {
    const info = fstatSync(fd);
    if (!info.isFile() || info.nlink !== 1) return;
    fchmodSync(fd, 0o600);
    if (info.size > maxBytes) {
      // 已超限的文件不是本写入器产生的有效日志，不把它复制到备份。
      ftruncateSync(fd, 0);
    } else if (info.size + Buffer.byteLength(line) > maxBytes) {
      // 新旧文件都在应用的私有日志目录，先收紧旧文件权限，再原子替换备份。
      renameSync(file, file + ".1");
      closeSync(fd);
      fd = -1;
      fd = openSync(file, flags | constants.O_EXCL, 0o600);
    }
    writeFileSync(fd, line);
  } finally {
    if (fd !== -1) closeSync(fd);
  }
}

function parts(token: string, keys: BackendSecrets): string[] {
  // 即便密钥的某一行恰好等于合法错误码，也不能把这一行用作诊断。
  return [token, keys.DEEPSEEK_API_KEY ?? "", keys.DASHSCOPE_API_KEY ?? ""]
    .flatMap(value => value.split(/[\r\n]+/)).filter(Boolean);
}

export function createErrorLog(appDataDir: string) {
  const dir = join(appDataDir, "logs");
  const active = new Set<string[]>();
  let latest: string[] = [];

  function record(code: Code): void {
    const line = `${new Date().toISOString()} ${stages[code]} ${code}\n`;
    if (latest.some(part => line.includes(part))) return;
    for (const keys of active) if (keys.some(part => line.includes(part))) return;
    try { append(dir, line); } catch { /* 日志不可写时继续任务，不把路径或异常转发到控制台。 */ }
  }

  function forProcess(token: string, keys: BackendSecrets) {
    const protectedValues = parts(token, keys);
    active.add(protectedValues);
    // 只保存一行协议的有限前缀，超过上限一直跳到下一个换行，不解释残余后缀。
    const buffer = Buffer.alloc(256);
    let length = 0;
    let oversize = false;
    let ended = false;
    function finishLine(): Code | undefined {
      const size = length;
      length = 0;
      if (oversize) {
        oversize = false;
        return "stderr_oversize";
      }
      if (size === 0) return;
      const line = buffer.toString("utf8", 0, size).replace(/\r$/, "");
      return messages.get(line) ?? "stderr_discarded";
    }

    return {
      write(chunk: Buffer): void {
        if (ended) return;
        // 一次读取里大量重复的第三方错误只记同类一次，避免每条都阻塞主进程写盘。
        const seen = new Set<Code>();
        let offset = 0;
        while (offset < chunk.length) {
          const newline = chunk.indexOf(10, offset);
          const end = newline < 0 ? chunk.length : newline;
          if (end - offset > buffer.length - length) oversize = true;
          if (!oversize) length += chunk.copy(buffer, length, offset, end);
          if (newline < 0) break;
          const code = finishLine();
          if (code) seen.add(code);
          offset = newline + 1;
        }
        for (const code of seen) record(code);
      },
      end(): void {
        if (ended) return;
        ended = true;
        const code = finishLine();
        if (code) record(code);
        active.delete(protectedValues);
        buffer.fill(0);
      },
    };
  }
  return { forProcess, record, setLatest(keys: BackendSecrets) { latest = parts("", keys); } };
}

export type BackendErrorLog = ReturnType<typeof createErrorLog>;
