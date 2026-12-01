import assert from "node:assert/strict";
import { test } from "node:test";
import { parseBackendData, parseBackendIssues, parseJobStream } from "../dist-electron/backend-dto.js";
import { fieldIssue, overview, reviewSnapshot } from "./review1-fixture.mjs";
import { episodeId, episodeSnapshot, fieldIssue as shotIssue, operations, shotId } from "./review2-fixture.mjs";

const snapshot = {
  jobId: "job-a", projectId: "project-a", action: "run", state: "running",
  currentKey: "n1/ch01", lastSeq: 1, ran: [], skipped: [], spentYuan: 0,
  stoppedAt: null, message: "正在生成章节理解。", issues: [],
};
const event = () => ({ kind: "event", event: {
  jobId: "job-a", seq: 1, type: "start", snapshot: structuredClone(snapshot),
} });

test("任务数据只挑选合同字段，额外凭据和地址不进入页面", () => {
  const raw = event();
  raw.token = "虚构令牌";
  raw.event.url = "http://127.0.0.1:9876";
  raw.event.snapshot.path = "/tmp/虚构目录";
  assert.deepEqual(parseJobStream(raw, "job-a"), event());
  assert.deepEqual(parseBackendData("getJob", { ...snapshot, token: "虚构令牌" }), snapshot);
});

test("任务事件拒绝串流、未知状态与无效序号", () => {
  for (const change of [
    value => { value.event.jobId = "job-b"; },
    value => { value.event.snapshot.jobId = "job-b"; },
    value => { value.event.type = "arbitrary"; },
    value => { value.event.snapshot.state = "arbitrary"; },
    value => { value.event.seq = 1.5; },
    value => { value.event.snapshot.lastSeq = "1"; },
    value => { value.event.snapshot.lastSeq = 2; },
    value => { value.event.snapshot.spentYuan = Infinity; },
    value => { value.event.snapshot.currentKey = "http://127.0.0.1:9876"; },
    value => { value.event.snapshot.ran = ["/tmp/虚构目录"]; },
    value => { value.event.snapshot.stoppedAt = "file:///tmp/虚构目录"; },
    value => { value.event.snapshot.message = "错误 token=虚构令牌"; },
  ]) {
    const raw = event(); change(raw);
    assert.throws(() => parseJobStream(raw, "job-a"), /本地服务响应无效/);
  }
  assert.throws(() => parseJobStream({ kind: "snapshot", snapshot }, "job-b"));
});

test("错误只保留业务问题，原始异常和敏感文本被拒绝", () => {
  const issue = { code: "quote_changed", where: "quoteId", message: "作品已变化，请重新报价。" };
  assert.deepEqual(parseBackendIssues({ issues: [{ ...issue, token: "虚构令牌" }], raw: "异常" }), [issue]);
  for (const raw of ["<html>异常</html>", { detail: "虚构异常" }, { issues: [] },
    { issues: [{ ...issue, message: "连接失败 http://127.0.0.1:9876/?token=虚构" }] },
    { issues: [{ ...issue, where: "/Users/虚构/secret" }] },
  ]) assert.throws(() => parseBackendIssues(raw), /本地服务响应无效/);
});

test("嵌套合同验证枚举且保留作者正文", () => {
  const params = { durationSec: [60, 90], shots: [15, 25], aspectRatio: "9:16", styleNote: "雨夜", maxCostPerRun: 10 };
  assert.deepEqual(parseBackendData("getProjectDefaults", { ...params, secret: "虚构" }), params);
  assert.throws(() => parseBackendData("getProjectDefaults", { ...params, aspectRatio: "1:1" }));
  assert.throws(() => parseBackendData("getProjectDefaults", { ...params, shots: [1, 2, 3] }));
  assert.throws(() => parseBackendData("getProjectDefaults", { ...params, maxCostPerRun: NaN }));
  const source = { chapters: [{ chapter: 1, title: "第一章", paragraphs: [{ index: 1, text: "故事中的地址 https://example.org 不应被改写。" }] }] };
  assert.deepEqual(parseBackendData("getProjectSource", source), source);
  assert.deepEqual(parseBackendData("getEpisodeSnapshot", { available: false, message: "尚未生成。", path: "/tmp/虚构" }), { available: false, message: "尚未生成。" });
  assert.throws(() => parseBackendData("arbitrary", {}));
});

test("剧本与分镜都提供角色名，每张镜头卡的场次为从一开始的整数", () => {
  const characterNames = { C00: "路人", C03: "老林" };
  const script = {
    available: true, characterNames,
    script: { formatVersion: "0.1", episodeId: "E01", degraded: false, issues: [], scenes: [] },
  };
  const shot = {
    shotId: "E01-S02-001", order: 1, sourceRef: { chapter: 1, paragraphs: [1, 1] }, lineIds: null,
    beat: "setup", summary: "抵达", shotSize: "medium", cameraAngle: "eye_level", characters: [],
    keyframe: "抵达", cameraMovement: "static", action: "进站", dialogues: [],
    durationSec: 3, status: "draft", issues: [], editedByHuman: false,
  };
  const card = {
    shot, sceneNo: 2, edited: false, needsHuman: false, issues: [], warnings: [], placeholders: [],
    trace: { lines: [], plotPoints: [], paragraphs: [], approximate: false },
  };
  const episode = {
    available: true, characterNames, readOnly: true, episodeId: "E01", title: "到站",
    totalSec: 3, shotCount: 1, dialogueChars: 0, warnings: [], shots: [card], deleted: [], legacyWarnings: [],
  };
  for (const [operation, snapshot] of [["getScriptSnapshot", script], ["getEpisodeSnapshot", episode]]) {
    assert.deepEqual(parseBackendData(operation, snapshot), snapshot);
    for (const names of [undefined, [], { C03: "老林" }, { C00: "路人", C03: 3 }, { C00: "路人", "不是/编号": "老林" }]) {
      assert.throws(() => parseBackendData(operation, { ...snapshot, characterNames: names }), /本地服务响应无效/);
    }
  }
  for (const sceneNo of [undefined, 0, 1.5, "2"]) {
    assert.throws(() => parseBackendData("getEpisodeSnapshot", { ...episode, shots: [{ ...card, sceneNo }] }), /本地服务响应无效/);
  }
});

test("审核保存和读取保留五种取舍状态，旧快照缺省不猜成保留", () => {
  for (const operation of ["getReview1Snapshot", "editReview1"]) {
    for (const status of ["missing", "keep", "merge", "drop", "ambiguous", undefined]) {
      const raw = reviewSnapshot();
      const point = raw.chapters[0].points[0];
      if (status === undefined) delete point.decisionStatus;
      else point.decisionStatus = status;
      assert.deepEqual(parseBackendData(operation, raw), raw);
    }
    for (const status of ["unknown", null, 1]) {
      const raw = reviewSnapshot(); raw.chapters[0].points[0].decisionStatus = status;
      assert.throws(() => parseBackendData(operation, raw), /本地服务响应无效/);
    }
  }
  assert.deepEqual(parseBackendData("approveReview1", overview()), overview());
});

test("审核问题的列表、卡片和字段定位在成功及失败响应均原样保留", () => {
  const targets = [null,
    { section: "chapters" }, { section: "chapters", chapter: 1, field: "summary" },
    { section: "chapters", chapter: 1, plotPointId: "P01-01", field: "paragraphs" },
    { section: "characters" }, { section: "characters", characterId: "C01", field: "defaultOutfit" },
    { section: "locations" }, { section: "locations", locationId: "L01", field: "descriptionBasis" },
    { section: "episodes" }, { section: "episodes", episodeId: "E01", field: "plotPointIds" },
    { section: "dropped" }, { section: "dropped", plotPointId: "P01-01", field: "reason" },
  ];
  for (const target of targets) {
    const issue = { ...fieldIssue, target };
    assert.deepEqual(parseBackendIssues({ issues: [issue] }), [issue]);
    const raw = reviewSnapshot(); raw.issues = [issue];
    assert.deepEqual(parseBackendData("getReview1Snapshot", raw).issues, [issue]);
    const approved = overview(); approved.blockedIssues = [issue];
    assert.deepEqual(parseBackendData("approveReview1", approved).blockedIssues, [issue]);
  }
  const legacy = { code: "project_busy", where: "projectId", message: "作品正在使用中。" };
  assert.deepEqual(parseBackendIssues({ issues: [legacy] }), [legacy]);
  assert.equal(Object.hasOwn(parseBackendIssues({ issues: [legacy] })[0], "target"), false);
});

test("未知定位路径、跨区字段及不可靠编号不能穿透 IPC", () => {
  for (const target of [
    "characters", [], {}, { section: "files", path: "/tmp/作品" },
    { section: "characters", characterId: "C01", field: "appearance.secret" },
    { section: "characters", characterId: "C01", field: "summary" },
    { section: "characters", characterId: "C01", path: "/Users/虚构" },
    { section: "characters", characterId: "C01", locationId: "L01" },
    { section: "locations", locationId: "http://evil/" },
    { section: "episodes", episodeId: "../E01" },
    { section: "chapters", chapter: 1.5 }, { section: "chapters", chapter: 0 },
    { section: "chapters", chapter: 1, plotPointId: "/tmp/点" },
    { section: "dropped", plotPointId: "P01-01", field: "merged_into" },
    { section: "characters", characterId: null },
    { section: "characters", characterId: "L01" },
    { section: "characters", field: "appearance" },
    { section: "chapters", field: "summary" },
    { section: "chapters", chapter: 1, field: "paragraphs" },
    { section: "chapters", plotPointId: "P01-01" },
    { section: "episodes", episodeId: "E1" },
    { section: "dropped", plotPointId: "P" + "1".repeat(100) + "-01" },
  ]) {
    assert.throws(() => parseBackendIssues({ issues: [{ ...fieldIssue, target }] }), /本地服务响应无效/);
    const raw = reviewSnapshot(); raw.issues[0].target = target;
    assert.throws(() => parseBackendData("getReview1Snapshot", raw), /本地服务响应无效/);
  }
});

test("含负数段落或历史章节号的审核草稿仍可读取并显示核心问题", () => {
  for (const change of [
    raw => { raw.chapters[0].points[0].paragraphs = [-1, 1]; },
    raw => { raw.chapters[0].chapter = -1; },
  ]) {
    const raw = reviewSnapshot(); change(raw);
    raw.issues = [{ code: "paragraph_out_of_range", where: "n1/ch01.plotPoints[0].paragraphs",
      message: "原文段落范围无效。", target: { section: "chapters" } }];
    for (const operation of ["editReview1", "getReview1Snapshot"]) assert.deepEqual(parseBackendData(operation, raw), raw);
  }
});

test("四个分镜写方法共用完整快照解码，提示、追溯、只读与删除清单保持原样", () => {
  for (const [operation] of operations) {
    const raw = episodeSnapshot();
    raw.shots[0].shot.keyframe = "正文中的 https://example.org 与 /Users/虚构";
    assert.deepEqual(parseBackendData(operation, { ...raw, token: "虚构" }), raw);
    assert.throws(() => parseBackendData(operation, { available: false, message: "尚未生成。" }), /本地服务响应无效/);
    assert.throws(() => parseBackendData(operation, { ...raw, shots: [{}] }));
  }
});

test("M2 与 M3 问题联合保留合法层级、全部字段白名单、安全下标和中文消息", () => {
  const targets = [{ section: "episode", episodeId }, { section: "shot", episodeId },
    { section: "shot", episodeId, shotId }];
  const fields = ["summary", "shotSize", "cameraAngle", "cameraMovement", "beat", "keyframe", "action", "durationSec",
    "characters", "dialogues", "lineIds", "sourceRef", "sourceRef.chapter", "sourceRef.paragraphs"];
  for (const field of ["characterId", "outfitId", "expression", "posePosition"]) fields.push(`characters[0].${field}`);
  for (const field of ["type", "speakerId", "text", "emotion"]) fields.push(`dialogues[12].${field}`);
  fields.push("lineIds[0]", "lineIds[9007199254740991]", "characters[9007199254740991].expression");
  targets.push(...fields.map(field => ({ section: "shot", episodeId, shotId, field })));
  for (const target of targets) {
    const list = [fieldIssue, { ...shotIssue, target }, { ...shotIssue, target: null }];
    assert.deepEqual(parseBackendIssues({ issues: list }), list);
    const reviewed = reviewSnapshot(); reviewed.issues = list;
    assert.deepEqual(parseBackendData("editReview1", reviewed).issues, list);
    const approved = overview(); approved.blockedIssues = list;
    assert.deepEqual(parseBackendData("getProjectOverview", approved).blockedIssues, list);
    assert.deepEqual(parseJobStream({ kind: "error", issues: list }, "job-a").issues, list);
  }
});

test("M3 定位拒绝跨集、错层、未知字段、非法下标和不可靠编号", () => {
  const base = { section: "shot", episodeId, shotId };
  const bad = [
    { ...base, shotId: "E02-S01-K02" }, { ...base, episodeId: "E1" }, { ...base, shotId: "E01-S01-002" },
    { ...base, shotId: "E01-S01-K" + "1".repeat(100) }, { ...base, episodeId: "E" + "1".repeat(100) },
    { ...base, shotId: null }, { section: "episode", episodeId, shotId }, { section: "episode", episodeId, field: "summary" },
    { section: "shot", episodeId, field: "summary" }, { section: "shot", shotId },
    { ...base, section: "episodes" }, { ...base, path: "/tmp/作品" },
  ];
  for (const field of ["status", "summary.secret", "source_ref", "characters[-1].expression", "dialogues[1.5].text",
    "dialogues[9007199254740992].text", "lineIds[9007199254740992]", "characters[00000000000000000].expression",
    "lineIds[1].text", "sourceRef.paragraphs[0]", "characters[0].name", "dialogues[0].text.more", "constructor", null]) {
    bad.push({ ...base, field });
  }
  for (const target of bad) assert.throws(() => parseBackendIssues({ issues: [{ ...shotIssue, target }] }), /本地服务响应无效/);
});
