import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";

async function checkTypes(source) {
  const directory = await mkdtemp(join(tmpdir(), "jingshu-dashboard-contract-"));
  try {
    const input = join(directory, "contract.mts");
    await writeFile(input, source);
    const tsc = fileURLToPath(new URL("../node_modules/.bin/tsc", import.meta.url));
    const result = spawnSync(tsc, [
      "--noEmit", "--strict", "--module", "NodeNext", "--moduleResolution", "NodeNext",
      "--lib", "ES2022,DOM", input,
    ], { cwd: directory, encoding: "utf8", timeout: 30_000 });
    const assertions = [...(result.stdout ?? "").matchAll(/contract\.mts\((\d+),\d+\)/g)]
      .map(match => source.split("\n")[Number(match[1]) - 1])
      .filter(line => line?.startsWith("const type_") || line?.startsWith("const keys_") || line?.startsWith("const enum_"));
    assert.equal(result.status, 0, `${result.error ?? ""}\n${result.stdout}\n${result.stderr}\n${assertions.join("\n")}`);
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
}

const contract = JSON.stringify(fileURLToPath(new URL("../shared/contracts.js", import.meta.url)));

function readPython(source) {
  const worktree = fileURLToPath(new URL("../../", import.meta.url));
  const python = resolve(worktree, process.env.UV_PROJECT_ENVIRONMENT ?? ".venv", "bin/python");
  const result = spawnSync(python, ["-c", source], {
    env: { PATH: process.env.PATH, PYTHONPATH: join(worktree, "src") },
    cwd: worktree, encoding: "utf8", timeout: 30_000, maxBuffer: 2 * 1024 * 1024,
  });
  assert.equal(result.status, 0, `${result.error ?? ""}\n${result.stderr}`);
  return JSON.parse(result.stdout);
}

function literalUnion(values) {
  assert(values.length > 0, "封闭枚举至少有一个值");
  return values.map(value => JSON.stringify(value)).join(" | ");
}

function schemaType(node) {
  if (node.$ref) return `Python_${node.$ref.split("/").at(-1)}`;
  if (Object.hasOwn(node, "const")) return JSON.stringify(node.const);
  if (node.enum) return literalUnion(node.enum);
  if (node.anyOf || node.oneOf) return (node.anyOf ?? node.oneOf).map(schemaType).join(" | ");
  switch (node.type) {
    case "string": case "boolean": case "null": return node.type;
    case "integer": case "number": return "number";
    case "array": return `Array<${schemaType(node.items)}>`;
    case "object": {
      if (node.additionalProperties) {
        const key = node.propertyNames ? schemaType(node.propertyNames) : "string";
        return `Partial<Record<${key}, ${schemaType(node.additionalProperties)}>>`;
      }
      const fields = Object.entries(node.properties ?? {}).map(([key, value]) => {
        const optional = node.required?.includes(key) ? "" : "?";
        return `${JSON.stringify(key)}${optional}: ${schemaType(value)}`;
      });
      return `{ ${fields.join(";")} }`;
    }
    default: assert.fail(`出现未显式比较的 Python JSON Schema 构造：${JSON.stringify(node)}`);
  }
}

test("共享看板合同只允许两个只读方法，旧桥接仍满足类型", async () => {
  await checkTypes(`
import type { DashboardAPI, DashboardRequest, DashboardResponse, DashboardResult,
  EvaluationDashboard, JingshuAPI, M0API, M1API, M2API, M3API, M4API } from ${contract};
type Equal<A,B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;
const methods: Equal<keyof DashboardAPI,"getDashboard"|"getEvaluationDashboard"> = true;
const works: Equal<DashboardAPI["getDashboard"],(request: DashboardRequest)=>Promise<DashboardResult<DashboardResponse>>> = true;
const evaluation: Equal<DashboardAPI["getEvaluationDashboard"],()=>Promise<DashboardResult<EvaluationDashboard>>> = true;
const prior: Equal<JingshuAPI,M0API & M1API & M2API & M3API & M4API> = true;
declare const api: DashboardAPI;
declare const installed: JingshuAPI;
api.getDashboard({scope:"all",range:"all"});
api.getDashboard({scope:"project",projectId:"bbbbbbbb-aaaa-4444-8888-bbbbbbbbbbbb",range:"last7Days"});
api.getDashboard({scope:"project",projectId:"example-webnovel",range:"all"});
if (installed.getDashboard) installed.getDashboard({scope:"all",range:"last7Days"});
const denied: DashboardResult<DashboardResponse> = {ok:false,issues:[{code:"unauthorized",where:"dashboard",message:"未授权"}]};
// @ts-expect-error 结构化错误代码为封闭枚举。
const badCode: DashboardResult<DashboardResponse> = {ok:false,issues:[{code:"anything",where:"dashboard",message:"无效"}]};
// @ts-expect-error 桥接尚未注册时必须检查方法是否可用。
installed.getEvaluationDashboard();
// @ts-expect-error 汇总范围不接受作品标识。
api.getDashboard({scope:"all",range:"all",projectId:"opaque-id"});
// @ts-expect-error 单部作品需要作品标识。
api.getDashboard({scope:"project",range:"all"});
// @ts-expect-error 时间范围是封闭联合。
api.getDashboard({scope:"all",range:"last30Days"});
// @ts-expect-error 作品入口只接受固定字段。
api.getDashboard({scope:"all",range:"all",path:"/private/虚构"});
// @ts-expect-error 评测入口不接受路径或作品参数。
api.getEvaluationDashboard({path:"/private/虚构"});
`);
});

test("看板各层字段、空值和封闭枚举与 Python 序列化合同双向相等", async () => {
  const schema = readPython(`
import json
from typing import get_args
from novel2storyboard.server import dashboard_contracts as dto

print(json.dumps({
    "objects": {name: getattr(dto, name).model_json_schema(by_alias=True, mode="serialization")
        for name in ("DashboardResponse", "EvaluationDashboard")},
    "enums": {name: get_args(getattr(dto, name)) for name in (
        "DashboardScope", "DashboardRange", "DashboardMetricState", "DashboardMetricKey",
        "DashboardUnit", "DashboardSource", "DashboardReason", "DashboardErrorCode",
    )},
}))
`);
  const objects = {};
  for (const [name, model] of Object.entries(schema.objects)) {
    for (const [definition, shape] of Object.entries(model.$defs ?? {})) {
      if (definition in objects) assert.deepEqual(objects[definition], shape);
      objects[definition] = shape;
    }
    objects[name] = model;
  }
  const names = Object.entries(objects)
    .filter(([, shape]) => shape.type === "object" && shape.properties)
    .map(([name]) => name);
  const declarations = Object.entries(objects)
    .map(([name, shape]) => `type Python_${name} = ${schemaType(shape)};`);
  const checks = names.map(name => `
const type_${name}: Equal<${name},Python_${name}> = true;
const keys_${name}: Equal<keyof ${name},keyof Python_${name}> = true;
`);
  const enumChecks = Object.entries(schema.enums)
    .map(([name, values]) => `const enum_${name}: Equal<${name},${literalUnion(values)}> = true;`);
  await checkTypes(`
import type { ${[...names, ...Object.keys(schema.enums)].join(",")} } from ${contract};
type Equal<A,B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;
${declarations.join("\n")}
${checks.join("\n")}
${enumChecks.join("\n")}
`);
});

test("Python 作品统计与历史评测样例能直接赋给共享合同", async () => {
  const fixtures = readPython(`
import json
from novel2storyboard.server.dashboard_dto import project_dashboard, evaluation_dashboard
from novel2storyboard.server.dashboard_evaluation import (
    EXCLUDED_SCORES, EvaluationGroup, EvaluationIdentity, EvaluationMetric,
    EvaluationRead, EvaluationSnapshot, SnapshotSource,
)
from novel2storyboard.server.dashboard_models import Metric, ProjectReport

project = ProjectReport(
    project_id="bbbbbbbb-aaaa-4444-8888-bbbbbbbbbbbb",
    captured_at="2026-11-28T12:00:00Z",
    current={"approval_rate": Metric(
        value=None, unit="比例", numerator=0, denominator=0,
        state="empty", calculation="ratio",
    )},
)
identity = EvaluationIdentity(
    dataset_name="测试集", node="n1", rubric_version=2, experiment="校准", repeat=1,
)
group = EvaluationGroup(
    identity=identity, variant="frozen", judge_node="judge", sample_count=2,
    source_sha256s=["a" * 64], program={}, exact={}, within_one={},
    judge={"accuracy": EvaluationMetric(
        state="partial", numerator=4, denominator=1, excluded_count=1,
        reason=EXCLUDED_SCORES,
    )},
)
snapshot = EvaluationSnapshot(
    schemaVersion=1, sources=[SnapshotSource(sha256="a" * 64, size_bytes=12)], groups=[group],
)
print(json.dumps({
    "project": project_dashboard(project, "all").model_dump(mode="json", by_alias=True),
    "evaluation": evaluation_dashboard(EvaluationRead("ok", snapshot)).model_dump(mode="json", by_alias=True),
}))
`);
  assert.equal(fixtures.project.current.find(item => item.key === "approval_rate").value, null);
  assert.equal(fixtures.evaluation.groups[0].identity.judgeModel, null);
  assert.equal(fixtures.evaluation.groups[0].judge[0].value, 4);
  assert.equal(fixtures.evaluation.groups[0].judge[0].unknownCount, 1);
  await checkTypes(`
import type { DashboardResponse, EvaluationDashboard } from ${contract};
const project = ${JSON.stringify(fixtures.project)} satisfies DashboardResponse;
const evaluation = ${JSON.stringify(fixtures.evaluation)} satisfies EvaluationDashboard;
`);
});
