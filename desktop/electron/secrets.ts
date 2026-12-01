import { randomUUID } from "node:crypto";
import { chmod, mkdir, readFile, rename, unlink, writeFile } from "node:fs/promises";
import { join } from "node:path";

export type SecretProvider = "deepseek" | "qwen";
export type SecretStatus = { configured: boolean; lastFour: string };
export type BackendSecrets = { DEEPSEEK_API_KEY?: string; DASHSCOPE_API_KEY?: string };

export interface Encryption {
  isAsyncEncryptionAvailable(): Promise<boolean>;
  encryptStringAsync(value: string): Promise<Buffer>;
  decryptStringAsync(bytes: Buffer): Promise<{ result: string; shouldReEncrypt: boolean }>;
}

export interface SecretStore {
  saveSecret(provider: unknown, value: unknown): Promise<SecretStatus>;
  removeSecret(provider: unknown): Promise<SecretStatus>;
  getSecretStatus(provider: unknown): Promise<SecretStatus>;
  loadForBackend(): Promise<BackendSecrets>;
}

type StoredSecret = { ciphertext: string; lastFour: string };
type FileOperations = { writeFile: typeof writeFile; rename: typeof rename };
const providers: SecretProvider[] = ["deepseek", "qwen"];
const absent: SecretStatus = { configured: false, lastFour: "" };
const damagedMessage = "已保存的密钥无法读取，请在设置中重新设置。";

function requireProvider(value: unknown): SecretProvider {
  if (value !== "deepseek" && value !== "qwen") throw new Error("不支持的模型服务商。");
  return value;
}

function validSecret(value: unknown): value is string {
  return typeof value === "string" && value.trim().length > 0
    && value.length > 4 && value.length <= 4096 && !value.includes("\0");
}

function isMissing(error: unknown): boolean {
  return typeof error === "object" && error !== null && "code" in error && error.code === "ENOENT";
}

function decodeRecord(text: string): StoredSecret {
  try {
    const record: unknown = JSON.parse(text);
    if (typeof record !== "object" || record === null || !("ciphertext" in record)
      || !("lastFour" in record) || Object.keys(record).length !== 2
      || typeof record.ciphertext !== "string" || record.ciphertext.length === 0
      || record.ciphertext.length > 65536 || typeof record.lastFour !== "string"
      || record.lastFour.length !== 4 || record.lastFour.includes("\0")) throw new Error();
    // Node 的 base64 解码会容忍坏字符，必须核对规范形式才能识别损坏文件。
    if (Buffer.from(record.ciphertext, "base64").toString("base64") !== record.ciphertext) throw new Error();
    return { ciphertext: record.ciphertext, lastFour: record.lastFour };
  } catch {
    throw new Error(damagedMessage);
  }
}

export function createSecretStore(
  directory: string,
  encryption: Encryption,
  fileOperations: Partial<FileOperations> = {},
): SecretStore {
  const files = { writeFile, rename, ...fileOperations };
  let pending: Promise<void> = Promise.resolve();

  // 防止异步加密完成顺序改变用户最后一次保存或移除的结果。
  function serial<T>(operation: () => Promise<T>): Promise<T> {
    const result = pending.then(operation);
    pending = result.then(() => undefined, () => undefined);
    return result;
  }

  async function requireEncryption(): Promise<void> {
    let available = false;
    try { available = await encryption.isAsyncEncryptionAvailable(); } catch { /* 拒绝明文降级。 */ }
    if (!available) throw new Error("系统加密能力不可用，请解锁系统钥匙串后重试。");
  }

  async function readRecord(provider: SecretProvider): Promise<StoredSecret | undefined> {
    let text: string;
    try {
      text = await readFile(join(directory, `${provider}.json`), "utf8");
    } catch (error) {
      if (isMissing(error)) return undefined;
      throw new Error(damagedMessage);
    }
    return decodeRecord(text);
  }

  async function persist(provider: SecretProvider, record: StoredSecret): Promise<void> {
    const temporary = join(directory, `.${provider}-${randomUUID()}.tmp`);
    try {
      await mkdir(directory, { recursive: true, mode: 0o700 });
      await chmod(directory, 0o700);
      await files.writeFile(temporary, JSON.stringify(record), { encoding: "utf8", flag: "wx", mode: 0o600 });
      // 同目录替换在完整写入后才发生，失败前旧文件始终保持完整。
      await files.rename(temporary, join(directory, `${provider}.json`));
    } catch {
      throw new Error("密钥保存失败，原有设置未更改，请重试。");
    } finally {
      // 临时文件从始至终只含密文，清理异常不能泄露底层路径或覆盖原错误。
      await unlink(temporary).catch(() => undefined);
    }
  }

  return {
    async saveSecret(provider, value) {
      const name = requireProvider(provider);
      const secret = typeof value === "string" ? value.trim() : value;
      if (!validSecret(secret)) throw new Error("请输入 5～4096 个字符的有效密钥，且不能含空字符。");
      return serial(async () => {
        await requireEncryption();
        let ciphertext: Buffer;
        try {
          ciphertext = await encryption.encryptStringAsync(secret);
          if (!Buffer.isBuffer(ciphertext) || ciphertext.length === 0) throw new Error();
        } catch {
          throw new Error("密钥加密失败，原有设置未更改，请重试。");
        }
        const lastFour = secret.slice(-4);
        await persist(name, { ciphertext: ciphertext.toString("base64"), lastFour });
        return { configured: true, lastFour };
      });
    },

    async removeSecret(provider) {
      const name = requireProvider(provider);
      return serial(async () => {
        try { await unlink(join(directory, `${name}.json`)); } catch (error) {
          if (!isMissing(error)) throw new Error("密钥移除失败，请重试。");
        }
        return { ...absent };
      });
    },

    async getSecretStatus(provider) {
      const name = requireProvider(provider);
      return serial(async () => {
        const record = await readRecord(name);
        return record ? { configured: true, lastFour: record.lastFour } : { ...absent };
      });
    },

    async loadForBackend() {
      return serial(async () => {
        const records = await Promise.all(providers.map(readRecord));
        if (records.every(record => record === undefined)) return {};
        await requireEncryption();
        const values: BackendSecrets = {};
        for (let index = 0; index < records.length; index++) {
          const record = records[index];
          if (!record) continue;
          try {
            // 仅供主进程取得密钥快照；读取时不根据重加密建议自动改写文件。
            const { result } = await encryption.decryptStringAsync(Buffer.from(record.ciphertext, "base64"));
            if (!validSecret(result) || result.slice(-4) !== record.lastFour) throw new Error();
            values[index === 0 ? "DEEPSEEK_API_KEY" : "DASHSCOPE_API_KEY"] = result;
          } catch {
            throw new Error(damagedMessage);
          }
        }
        return values;
      });
    },
  };
}
