import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import { once } from "node:events";
import { access, mkdir, mkdtemp, readdir, readFile, realpath, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { createInterface } from "node:readline";
import test from "node:test";
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { localModelConfig, startLocalModel } from "./local-model.mjs";

// macOS 临时目录可能经过 /var 链接；与 Electron 启动器一致，先取得真实包路径。
const binary = await realpath(process.env.JINGSHU_PACKAGED_BACKEND
  ? resolve(process.env.JINGSHU_PACKAGED_BACKEND)
  : fileURLToPath(new URL("../../release/mac-arm64/镜书.app/Contents/Resources/backend/jingshu-server", import.meta.url)));
const resources = dirname(dirname(binary));
const config = join(resources, "n2s.example.toml");
const example = join(resources, "examples/webnovel");
const novel = new URL("../../../tests/fixtures/pipeline/novel_3ch.txt", import.meta.url);

function stopGroup(child) {
  if (!child.pid || child.exitCode !== null || child.signalCode !== null) return;
  try { process.kill(-child.pid, "SIGKILL"); }
  catch (error) { if (error.code !== "ESRCH") throw error; }
}

async function withBackend(directory, env, verify) {
  await access(binary);
  const token = randomBytes(32).toString("hex");
  const child = spawn(binary, ["--watch-stdin"], {
    cwd: directory,
    // 不继承开发环境、Python 路径或真实密钥。
    env: { PATH: "/usr/bin:/bin:/usr/sbin:/sbin", HOME: directory, TMPDIR: directory,
      LANG: "en_US.UTF-8", JINGSHU_SERVER_TOKEN: token, ...env },
    stdio: "pipe", detached: true,
  });
  const closed = once(child, "close");
  let stderr = "";
  child.stderr.on("data", chunk => { stderr += chunk.toString("utf8"); });
  const lines = createInterface({ input: child.stdout });
  const deadline = setTimeout(() => stopGroup(child), 35000);
  try {
    const [line] = await Promise.race([
      once(lines, "line", { signal: AbortSignal.timeout(15000) }),
      closed.then(([code]) => { throw new Error(`后端提前退出（${code}）：${stderr}`); }),
    ]);
    const ready = JSON.parse(line);
    assert.equal(ready.event, "ready");
    const origin = `http://127.0.0.1:${ready.port}`;
    const request = async (method, path, body, expectedStatus) => {
      const response = await fetch(origin + path, {
        method, redirect: "error", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify(body), signal: AbortSignal.timeout(12000),
      });
      if (expectedStatus === undefined) assert.ok(response.ok, `${method} ${path} 返回 ${response.status}`);
      else assert.equal(response.status, expectedStatus);
      return response;
    };
    assert.deepEqual(await (await request("GET", "/health")).json(), { status: "ok" });
    await verify(request);
    assert.equal(stderr, "");
    child.stdin.end();
    const [code, signal] = await closed;
    assert.equal(code, 0);
    assert.equal(signal, null);
    assert.equal(stderr, "");
    await assert.rejects(fetch(origin + "/health", { signal: AbortSignal.timeout(1000) }));
  } finally {
    clearTimeout(deadline);
    lines.close();
    stopGroup(child);
    await closed;
  }
}

test("M4 随包后端无开发环境完整读报告，缺资源只报告不可用而健康服务继续", { timeout:40000 }, async t => {
  const directory = await mkdtemp(join(tmpdir(), "镜书 M4报告-"));
  t.after(() => rm(directory, { recursive:true, force:true }));
  for (const available of [false, true]) {
    await withBackend(directory, { JINGSHU_APP_DATA_DIR:join(directory, "数据"), JINGSHU_DEFAULT_CONFIG:config,
      JINGSHU_EVAL_REPORT_PATH:available ? join(resources, "reports/report.md") : join(directory, "缺失报告.md") }, async request => {
      const value = await (await request("GET", "/eval/report", undefined, available ? 200 : 404)).json();
      if (available) {
        assert.equal(value.sourceSha256, createHash("sha256").update(await readFile(join(resources, "reports/report.md"))).digest("hex"));
        assert.equal(value.blocks.length, 96);
        assert.ok(JSON.stringify(value).includes("附：复现方式"));
      } else {
        assert.ok(value.issues.some(issue => issue.code === "report_unavailable"));
        assert.equal(JSON.stringify(value).includes(directory), false);
      }
      assert.deepEqual(await (await request("GET", "/health")).json(), { status:"ok" });
    });
  }
});

async function createThreeChapters(request) {
  const preview = await (await request("POST", "/imports/preview", { text: await readFile(novel, "utf8") })).json();
  assert.deepEqual(preview.chapters.map(chapter => chapter.title), ["第一章 雨夜的信", "第二章 书房对峙", "第三章 旧照片"]);
  const parameters = await (await request("GET", "/projects/defaults")).json();
  const project = await (await request("POST", "/projects", {
    name: "镜书三章验收", previewId: preview.previewId, parameters,
  })).json();
  assert.equal(project.chapterCount, 3);
  return project.projectId;
}

async function getQuote(request, pid) {
  const quote = await (await request("POST", `/projects/${pid}/estimate`, { action: "run" })).json();
  assert.equal(quote.scope, "review1");
  assert.ok(quote.expectedCostYuan > 0 && quote.expectedCostYuan <= quote.maxCostYuan);
  assert.deepEqual([quote.calls, quote.maxCalls], [5, 15]);
  assert.deepEqual(quote.lines.map(line => [line.node, line.model, line.calls, line.maxCalls]), [
    ["n1", "deepseek-v4-pro", 3, 9], ["n2", "deepseek-flash", 1, 3], ["n3", "deepseek-v4-pro", 1, 3],
  ]);
  return quote;
}

test("独立后端从临时目录启动、健康检查无报错，控制管道关闭后退出", { timeout: 40000 }, async t => {
  const directory = await mkdtemp(join(tmpdir(), "镜书后端 验证-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  await withBackend(directory, {}, async () => {});
});

test("随包服务无密钥浏览示例，三章作品使用默认配置报价后停下", { timeout: 40000 }, async t => {
  const directory = await mkdtemp(join(tmpdir(), "镜书 仅报价-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const data = join(directory, "隔离作品库");
  await withBackend(directory, {
    JINGSHU_APP_DATA_DIR: data, JINGSHU_DEFAULT_CONFIG: config, JINGSHU_EXAMPLE_DIR: example,
  }, async request => {
    const overview = await (await request("GET", "/examples/webnovel")).json();
    assert.equal(overview.project.readOnly, true);
    const review = await (await request("GET", "/projects/example-webnovel/review1")).json();
    assert.equal(review.chapters.length, 6);
    const episode = await (await request("GET", "/projects/example-webnovel/episodes/E01")).json();
    assert.equal(episode.characterNames.C01, "沈砚");
    assert.deepEqual(episode.shots.filter(card => card.shot.order === 1).map(card => card.sceneNo), [1, 2, 3]);
    const pid = await createThreeChapters(request);
    const quote = await getQuote(request, pid);
    assert.equal(quote.canStart, false);
    assert.ok(quote.blockedIssues.some(issue => issue.code === "missing_key"));
    await assert.rejects(access(join(data, "projects", pid, "n1/ch01.json")), { code: "ENOENT" });
    t.diagnostic(`仅报价：预计 ${quote.expectedCostYuan} 元 / ${quote.calls} 次，最多 ${quote.maxCostYuan} 元 / ${quote.maxCalls} 次。`);
  });
});

async function withLocalJob(t, beforeReply, verify) {
  const directory = await mkdtemp(join(tmpdir(), "镜书 离线流水线-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const model = await startLocalModel({ beforeReply });
  t.after(() => model.close());
  const data = join(directory, "隔离作品库");
  await mkdir(data);
  await writeFile(join(data, "n2s.toml"), localModelConfig(await readFile(config, "utf8"), model.url));
  await withBackend(directory, {
    JINGSHU_APP_DATA_DIR: data, JINGSHU_DEFAULT_CONFIG: config, DEEPSEEK_API_KEY: "fixture-offline",
  }, async request => {
    const pid = await createThreeChapters(request);
    const parametersPath = `/projects/${pid}/parameters`;
    const parameters = await (await request("GET", parametersPath)).json();
    const updated = { ...parameters, styleNote: "三章验收" };
    assert.deepEqual(await (await request("PUT", parametersPath, updated)).json(), updated);
    assert.deepEqual(await (await request("GET", parametersPath)).json(), updated);
    const project = join(data, "projects", pid);
    const saved = await readFile(join(project, "n2s.toml"), "utf8");
    assert.equal(localModelConfig(saved, model.url), saved, "开始前实际项目配置中的每个模型均须位于本机");
    const quote = await getQuote(request, pid);
    assert.equal(quote.canStart, true);
    assert.equal(model.calls.length, 0);
    const job = await (await request("POST", `/projects/${pid}/jobs`, {
      quoteId: quote.quoteId, requestId: "安装包离线验证", force: false,
    })).json();
    await verify({ request, pid, project, model, jobId: job.jobId });
  });
}

async function waitForJob(request, jobId, state) {
  const events = await (await request("GET", `/jobs/${jobId}/events?afterSeq=0`)).text();
  assert.ok(events.includes(`"type":"${state}"`), events.slice(-1000));
  const final = await (await request("GET", `/jobs/${jobId}`)).json();
  assert.equal(final.state, state);
  return final;
}

test("随包流水线使用本机模拟供应商执行五次，完整落盘并停在审核点一", { timeout: 40000 }, async t => {
  await withLocalJob(t, undefined, async ({ request, pid, project, model, jobId }) => {
    const final = await waitForJob(request, jobId, "finished");
    assert.equal(final.stoppedAt, "review1");
    assert.deepEqual(final.ran, ["n1/ch01", "n1/ch02", "n1/ch03", "n2/bible_draft", "n3/plan_draft"]);
    for (const key of final.ran) await access(join(project, key + ".json"));
    assert.deepEqual(model.calls.map(call => call.model),
      ["deepseek-v4-pro", "deepseek-v4-pro", "deepseek-v4-pro", "deepseek-flash", "deepseek-v4-pro"]);
    for (const [index, node] of ["n1", "n1", "n1", "n2", "n3"].entries()) {
      const text = await readFile(new URL(`../../../src/novel2storyboard/prompts/${node}.md`, import.meta.url), "utf8");
      assert.equal(model.calls[index].messages[0].role, "system");
      assert.equal(model.calls[index].messages[0].content, text.slice(text.indexOf("\n") + 1).trim());
    }
    const review = await (await request("GET", `/projects/${pid}/review1`)).json();
    assert.equal(review.chapters.length, 3);
    assert.ok(review.characters.length > 0 && review.episodes.length > 0);
    await assert.rejects(access(join(project, "n4/E01.json")), { code: "ENOENT" });
  });
});

test("独立后端在第一章模型请求中收到停止，首章落盘后释放端口", { timeout: 40000 }, async t => {
  const entered = Promise.withResolvers();
  const release = Promise.withResolvers();
  const pauseFirst = async index => {
    if (index === 0) {
      entered.resolve(true);
      await release.promise;
    }
  };
  await withLocalJob(t, pauseFirst, async ({ request, project, model, jobId }) => {
    try {
      assert.ok(await Promise.race([entered.promise, delay(6000, false, { ref: false })]), "须先收到第一章请求");
      const pending = await (await request("POST", `/jobs/${jobId}/cancel`)).json();
      assert.equal(pending.state, "stop_requested");
      assert.deepEqual(pending.ran, []);
    } finally {
      release.resolve();
    }
    const final = await waitForJob(request, jobId, "cancelled");
    assert.deepEqual(final.ran, ["n1/ch01"]);
    assert.equal(model.calls.length, 1);
    assert.deepEqual(await readdir(join(project, "n1")), ["ch01.json"]);
    await assert.rejects(access(join(project, "n2/bible_draft.json")), { code: "ENOENT" });
  });
});
