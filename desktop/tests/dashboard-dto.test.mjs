import assert from "node:assert/strict";
import { test } from "node:test";
import { parseBackendData, parseBackendIssues } from "../dist-electron/backend-dto.js";

const project = "bbbbbbbb-aaaa-4444-8888-bbbbbbbbbbbb";
const exampleId = "example-webnovel";
const date = "2026-11-28";
const stamp = `${date}T15:59:59.123456+00:00`;
const digest = "a".repeat(64);
const metric = (key = "estimated_cost") => ({
  key, label: "已记录估算费用", state: "partial", value: 1.25439, numerator: 1.25439,
  denominator: 3, unit: "yuan", source: "history", knownCount: 2, unknownCount: null,
  note: "仅展示已记录的估算费用。",
});
const empty = (key = "approval_rate", source = "current") => ({
  ...metric(key), state: "empty", value: null, numerator: 0, denominator: 0, unit: "percent",
  source, knownCount: 0,
});
const issue = () => ({ projectId: project, reason: "busy", message: "作品正在生成或保存，请稍后刷新。" });

function dashboard() {
  return {
    scope: "all", range: "last7Days", projectId: null, isExample: false, capturedAt: stamp,
    recordingSince: `${date}T00:00:00Z`, state: "partial", reason: null, message: null,
    coverage: {
      projectCount: 2, availableProjects: 1, unavailableProjects: 1, invalidRecords: null, gapEvents: null,
      simulatedResponses: null, unknownSourceResponses: null, datedResponses: null,
      earliestVisibleAt: null, latestVisibleAt: null, completeHistory: false, note: "仅显示部分已记录作品。",
    },
    dateUnknownCount: null, dateUnknownCost: metric(), historical: [metric()], selectedResponses: [metric()],
    recorded: [metric()], legacy: [metric()], current: [empty()],
    groups: [{ dimension: "model", name: "model.2", metrics: [metric()] }],
    trend: [{ date, unknownProjectCount: 1, responses: { ...metric("responses"), unit: "count", value: 2 }, estimatedCost: metric() }],
    unavailableProjects: [issue()], partialProjects: [{ ...issue(), reason: "unreadable" }],
    example: { projectId: exampleId, state: "ok", reason: null, message: null, current: [empty("approval_rate", "example")] },
  };
}

function evaluation() {
  return {
    state: "ok", reason: null, message: null, schemaVersion: 1, sources: [{ sha256: digest, sizeBytes: 811 }],
    groups: [{
      identity: {
        datasetName: "公开评测", datasetVersion: "v2", datasetFingerprint: digest, node: "n1", rubricVersion: 2,
        rubricFingerprint: null, experiment: "校准", configVersion: null, repeat: 1, judgeModel: null,
        dataDate: date, annotationSource: "ai_assisted",
      },
      variant: "frozen", judgeNode: "judge_cross", calibrationKind: "label_agreement", sampleCount: 1,
      rubricVersionLabel: "第 2 版", unknownReasons: { judgeModel: "缺少历史评委模型" },
      limitations: ["AI 助手代标注，非作者本人评分。"], sourceSha256s: [digest], program: [],
      judge: [{ ...empty("accuracy", "evaluation"), state: "partial", unit: "score", unknownCount: 1 }],
      exact: [], withinOne: [],
    }],
  };
}

test("作品看板保留状态、精度、覆盖与空值，只解码冻结的字段", () => {
  const input = dashboard();
  assert.deepEqual(parseBackendData("getDashboard", input), input);
  assert.equal(parseBackendData("getDashboard", input).current[0].value, null);
  assert.equal(parseBackendData("getDashboard", input).selectedResponses[0].value, 1.25439);
  const one = { ...input, scope: "project", projectId: project, example: null };
  assert.deepEqual(parseBackendData("getDashboard", one), one);
  const sample = { ...one, projectId: exampleId, isExample: true };
  assert.deepEqual(parseBackendData("getDashboard", sample), sample);
});

test("作品字段、嵌套枚举、数值和公开标识异常一律拒绝", () => {
  const changes = [
    data => { data.path = "/private/fixture"; },
    data => { delete data.recordingSince; },
    data => { data.coverage = Object.create(data.coverage); },
    data => { data.coverage.path = "/private/fixture"; },
    data => { data.coverage.datedResponses = 1.4; },
    data => { data.coverage.availableProjects = Number.MAX_SAFE_INTEGER + 1; },
    data => { data.scope = "book"; },
    data => { data.projectId = project; },
    data => { data.range = "last30Days"; },
    data => { data.capturedAt += "\n"; },
    data => { data.trend[0].date = "2026-02-31"; },
    data => { data.trend[0].unknownProjectCount = Infinity; },
    data => { data.trend[0].responses.value = NaN; },
    data => { data.trend[0].estimatedCost.numerator = -1; },
    data => { data.trend[0].estimatedCost.denominator = -Infinity; },
    data => { data.current[0].value = 0; },
    data => { data.recorded = new Array(1); },
    data => { data.historical[0].key = "arbitrary"; },
    data => { data.historical[0].state = "ready"; },
    data => { data.historical[0].unit = "usd"; },
    data => { data.historical[0].source = "guess"; },
    data => { data.groups[0].dimension = "user"; },
    data => { data.groups[0].name = "sk-fixture-secret"; },
    data => { data.groups[0].name += "\n"; },
    data => { data.groups[0].name = "../../fake"; },
    data => { data.dateUnknownCost.note = "详细错误位于 /Users/fixture/.env。"; },
    data => { data.unavailableProjects[0].reason = "exception"; },
    data => { data.partialProjects[0].projectId = "/tmp/fixture"; },
    data => { data.example.projectId = project; },
  ];
  for (const change of changes) {
    const input = dashboard();
    change(input);
    assert.throws(() => parseBackendData("getDashboard", input), { message: "本地服务响应无效，请重试。" });
  }
});

test("评测历史保留明确空值和无可计算均分，评测不可用独立解码", () => {
  const input = evaluation();
  assert.deepEqual(parseBackendData("getEvaluationDashboard", input), input);
  const unavailable = {
    state: "unavailable", reason: "evaluation_unavailable", message: "评测数据不可用，请检查随附资源。",
    schemaVersion: null, sources: [], groups: [],
  };
  assert.deepEqual(parseBackendData("getEvaluationDashboard", unavailable), unavailable);
});

test("评测身份、来源指纹、缺失原因和样本数逐层收窄", () => {
  const changes = [
    data => { data.schemaVersion = 2; },
    data => { data.schemaVersion = null; },
    data => { data.state = "unavailable"; },
    data => { data.sources[0].sha256 = "Z".repeat(64); },
    data => { data.sources[0].sha256 += "\n"; },
    data => { data.sources[0].sizeBytes = 812.25; },
    data => { data.groups[0].sourceSha256s[0] = "b".repeat(64); },
    data => { data.groups[0].identity.rubricVersion = 0; },
    data => { data.groups[0].identity.repeat = 1.5; },
    data => { data.groups[0].identity.node = "n9"; },
    data => { data.groups[0].identity.datasetName = "secret/fixture"; },
    data => { data.groups[0].identity.configVersion = "sk-fixture"; },
    data => { data.groups[0].identity.annotationSource = "assumed"; },
    data => { data.groups[0].judgeNode = "test"; },
    data => { data.groups[0].variant = "untracked"; },
    data => { data.groups[0].calibrationKind = "untracked"; },
    data => { data.groups[0].sampleCount = -1; },
    data => { data.groups[0].unknownReasons.rawPath = "虚构路径"; },
    data => { data.groups[0].limitations.push("完整日志见 https://fixture.invalid。"); },
    data => { data.groups[0].judge[0].extra = { token: "虚构值" }; },
    data => { delete data.groups[0].identity.judgeModel; },
  ];
  for (const change of changes) {
    const input = evaluation();
    change(input);
    assert.throws(() => parseBackendData("getEvaluationDashboard", input));
  }
});

test("看板 HTTP 错误只允许封闭代码、公开位置和安全的中文提示", () => {
  const input = { issues: [
    { code: "invalid_parameter", where: "range", message: "请选择有效的时间范围。" },
    { code: "unauthorized", where: "Authorization", message: "本地服务认证失败，请重新打开应用。" },
    { code: "storage_error", where: "projectId", message: "无法读写作品数据。" },
  ] };
  for (const operation of ["getDashboard", "getEvaluationDashboard"]) {
    assert.deepEqual(parseBackendIssues(input, operation), input.issues);
    for (const raw of [{ issues: [] }, { ...input, path: "/private/fake" }, ...[
      { code: "unknown_code" }, { where: "../secret" }, { message: "发生错误，令牌 sk-fixture" },
      { message: "发生错误 /private/fixture.env" }, { target: null },
    ].map(values => ({ issues: [{ ...input.issues[0], ...values }] }))]) {
      assert.throws(() => parseBackendIssues(raw, operation));
    }
  }
  assert.equal(parseBackendIssues({ issues: [{ ...input.issues[0], code: "old_error" }] }, "getJob")[0].code, "old_error");
});
