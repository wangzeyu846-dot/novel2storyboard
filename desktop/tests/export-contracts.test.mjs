import assert from "node:assert/strict";
import { mkdtemp, rm, writeFile, readFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";
import { runInNewContext } from "node:vm";
import { test } from "node:test";

test("M4 合同区分目标能力与已实现接口，保存结果只传不透明标识", async () => {
  const dir = await mkdtemp(join(tmpdir(), "jingshu-m4-contract-"));
  try {
    const contract = fileURLToPath(new URL("../shared/contracts.js", import.meta.url));
    await writeFile(join(dir, "contract.mts"), `
import type { M0API,M1API,M2API,M3API,M4API,JingshuAPI,ExportResult,RevealExportResult,
  ExportSelection,ExportRequest,ExportPreview,EvaluationReport,ApiResult,ExportDocument } from ${JSON.stringify(contract)};
type Equal<A,B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;
const methods: Equal<keyof M4API,"getExportPreview"|"exportProject"|"revealExport"|"getEvaluationReport"> = true;
const all: Equal<JingshuAPI,M0API & M1API & M2API & M3API & M4API> = true;
const prior: Equal<Omit<JingshuAPI,keyof M4API>,M0API & M1API & M2API & M3API> = true;
const preview: Equal<M4API["getExportPreview"],(id:string,s:ExportSelection)=>Promise<ApiResult<ExportPreview>>> = true;
const exportCall: Equal<M4API["exportProject"],(id:string,r:ExportRequest)=>Promise<ApiResult<ExportResult>>> = true;
const reveal: Equal<M4API["revealExport"],(id:string)=>Promise<ApiResult<RevealExportResult>>> = true;
const report: Equal<M4API["getEvaluationReport"],()=>Promise<ApiResult<EvaluationReport>>> = true;
const ratio: Equal<ExportDocument["aspectRatio"],"9:16"|"16:9"> = true;
const saved = {status:"saved",exportId:"opaque-id",fileName:"雨夜.xlsx",saveLocationLabel:"桌面",
  format:"xlsx",episodeCount:1,warnings:[]} satisfies ExportResult;
const cancelled = {status:"cancelled"} satisfies ExportResult;
const requested = {status:"requested"} satisfies RevealExportResult;
// @ts-expect-error 主进程不能把实际路径加到页面结果。
const path: ExportResult = {...saved,filePath:"/private/虚构"};
// @ts-expect-error 取消没有保存标识。
const cancelledId: ExportResult = {...cancelled,exportId:"fake"};
// @ts-expect-error 不能把异步任务进度当作单次结果。
const progress: ExportResult = {status:"running",jobId:"fake",progress:0.5};
declare const api: M4API;
// @ts-expect-error 访达定位不接受第二个路径参数。
api.revealExport("opaque-id","/private/虚构");
// @ts-expect-error 报告方法不接受路径。
api.getEvaluationReport("/private/虚构");
`);
    const result = spawnSync(fileURLToPath(new URL("../node_modules/.bin/tsc", import.meta.url)),
      ["--noEmit", "--strict", "--module", "NodeNext", "--moduleResolution", "NodeNext",
        "--lib", "ES2022,DOM", join(dir, "contract.mts")], { cwd: dir, encoding: "utf8", timeout: 30_000 });
    assert.equal(result.status, 0, `${result.stdout}\n${result.stderr}`);
  } finally { await rm(dir, { recursive: true, force: true }); }
});

test("完整 preload 暴露 M4 方法且读取 API 本身不发送请求", async () => {
  let api;
  runInNewContext(await readFile(new URL("../dist-electron/preload.cjs", import.meta.url), "utf8"), {
    exports: {}, require: () => ({
      contextBridge: { exposeInMainWorld: (_name, value) => { api = value; } },
      ipcRenderer: { invoke() { assert.fail("读取合同不应发送请求"); } }, webUtils: {},
    }),
  });
  for (const key of ["getExportPreview", "exportProject", "revealExport", "getEvaluationReport"]) {
    assert.equal(typeof api[key], "function");
  }
  assert.equal(typeof api.approveEpisode, "function");
});
