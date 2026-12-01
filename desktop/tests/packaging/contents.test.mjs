import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readdir, readFile, stat } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { dirname, join, relative } from "node:path";
import { test } from "node:test";
import { listPackage, extractFile } from "@electron/asar";
import { getConfig } from "app-builder-lib/out/util/config/config.js";
import { expandMacro } from "app-builder-lib/out/util/macroExpander.js";

const appPath = process.env.JINGSHU_PACKAGED_APP ?? fileURLToPath(new URL("../../release/mac-arm64/镜书.app", import.meta.url));
const resources = join(appPath, "Contents/Resources");
const root = fileURLToPath(new URL("../../../", import.meta.url));

// 2026-11-28 获准保留的唯一公开示例；替换仓库清单也不得扩大此次授权。
const approvedManifestSha256 = "e01706243de8b52f6a68fc1608d98aff88df0d1420f1446477c5824c8995d552";
const approvedSnapshotSha256 = "343fab8a8a6c60779e04a67db6e21bea9e95f3419b09bb219d96fd9a1e582e39";
const licenseRoot = join(root, "desktop/packaging/licenses");
const manifestBytes = await readFile(join(licenseRoot, "manifest.json"));
const licenseManifest = JSON.parse(manifestBytes);
const publicLicenses = Object.keys(licenseManifest.licenses);

function verifySignature(path) {
  execFileSync("/usr/bin/codesign", ["--verify", "--deep", "--strict", path], { encoding: "utf8" });
}

test("镜书应用整包通过严格签名校验", () => {
  verifySignature(appPath);
});

test("镜书应用使用完整临时签名并封印资源", () => {
  // codesign 将签名详情写入标准错误。
  const result = execFileSync("/bin/sh", ["-c", 'exec /usr/bin/codesign -dv --verbose=4 "$1" 2>&1', "codesign", appPath],
    { encoding: "utf8" });
  assert.match(result, /^Signature=adhoc$/m);
  assert.doesNotMatch(result, /\blinker-signed\b/);
  assert.match(result, /^Sealed Resources version=\d+ rules=\d+ files=[1-9]\d*$/m);
});

test("随包后端及 Frameworks 白名单内的二进制均通过签名校验", async t => {
  const binaries = [join(resources, "backend/jingshu-server"),
    ...licenseManifest.frameworkBinaries.map(name => join(appPath, "Contents/Frameworks", name))];
  for (const binary of binaries) {
    await t.test(relative(appPath, binary), () => verifySignature(binary));
  }
});

test("发布 DMG 使用约定的 ASCII 文件名，应用和卷名仍为镜书", async () => {
  const project = join(root, "desktop");
  const { version } = JSON.parse(await readFile(join(project, "package.json"), "utf8"));
  const config = await getConfig(project);
  assert.equal(config.productName, "镜书");
  assert.equal(expandMacro(config.dmg.title, "arm64", { version }), `镜书 ${version}`);
  assert.equal(expandMacro(config.mac.artifactName, "arm64", { version }, { ext: "dmg" }),
    `novel2storyboard-${version}-arm64.dmg`);
});

function deliveryPaths(exampleFiles) {
  const files = new Set([
    "app.asar", "default_app.asar", "electron.icns", "backend/jingshu-server", "n2s.example.toml",
    "reports/report.md", "reports/dashboard-summary.json", "THIRD_PARTY_NOTICES.md",
    "licenses/manifest.json", ...publicLicenses.map(name => "licenses/" + name),
    "examples/webnovel/manifest.json", ...exampleFiles.map(name => "examples/webnovel/" + name),
  ]);
  const directories = new Set();
  for (const file of files) {
    for (let dir = dirname(file); dir !== "."; dir = dirname(dir)) directories.add(dir);
  }
  return { files, directories };
}

test("单文件后端包含流水线、五份原始提示词与必需模块", () => {
  execFileSync(join(root, ".venv/bin/python"), [
    "-I", fileURLToPath(new URL("./check_backend_archive.py", import.meta.url)),
    join(resources, "backend/jingshu-server"), join(appPath, "Contents", "Frameworks"),
  ], { encoding: "utf8" });
});

test("安装包携带公开配置和与白名单逐项相符的只读示例", async () => {
  assert.deepEqual(await readFile(join(resources, "n2s.example.toml")),
    await readFile(join(root, "n2s.example.toml")));
  assert.deepEqual((await readdir(resources)).sort(), [
    "THIRD_PARTY_NOTICES.md", "app.asar", "backend", "default_app.asar", "electron.icns", "examples",
    "licenses", "n2s.example.toml", "reports",
  ]);
  const directory = join(resources, "examples/webnovel");
  assert.deepEqual(await readdir(join(resources, "examples")), ["webnovel"]);
  const manifest = await readFile(join(root, "desktop/packaging/examples/webnovel/manifest.json"));
  assert.equal(createHash("sha256").update(manifest).digest("hex"), approvedManifestSha256);
  assert.deepEqual(await readFile(join(directory, "manifest.json")), manifest);
  const hashes = JSON.parse(manifest).files;
  const allowed = deliveryPaths(Object.keys(hashes));
  for (const item of await readdir(resources, { recursive: true, withFileTypes: true })) {
    const path = relative(resources, join(item.parentPath, item.name));
    assert.ok(item.isDirectory() ? allowed.directories.has(path) : item.isFile() && allowed.files.has(path), path);
  }
  const names = await readdir(directory, { recursive: true, withFileTypes: true });
  assert.ok(names.every(item => item.isDirectory() || item.isFile()), "示例不得包含链接或设备文件");
  const files = names.filter(item => item.isFile())
    .map(item => relative(directory, join(item.parentPath, item.name))).sort();
  assert.deepEqual(files, ["manifest.json", ...Object.keys(hashes)].sort());
  for (const [name, expected] of Object.entries(hashes)) {
    assert.equal(createHash("sha256").update(await readFile(join(directory, name))).digest("hex"), expected, name);
  }
});

function assertApprovedSnapshot(bytes) {
  assert.equal(createHash("sha256").update(bytes).digest("hex"), approvedSnapshotSha256, "评测摘要必须与批准版本一致");
}

async function expectedBuildFiles() {
  const files = new Set(["dist/index.html"]);
  // tsc 不会清掉以前的输出，必须从跟踪的源码推导，而不能按 dist-electron 的现存文件放行。
  const inputs = execFileSync("git", ["ls-files", "-z", "--", "desktop/electron"], { cwd: root, encoding: "utf8" });
  for (const input of inputs.split("\0")) {
    if (!/\.(ts|cts)$/.test(input) || /\.d\.(ts|cts)$/.test(input)) continue;
    const output = input.slice("desktop/electron/".length).replace(/\.cts$/, ".cjs").replace(/\.ts$/, ".js");
    files.add("dist-electron/" + output);
  }
  // 页面只分发构建入口实际引用的脚本和样式，防止一起收录旧 bundle。
  const html = await readFile(join(root, "desktop/dist/index.html"), "utf8");
  const assets = [...html.matchAll(/<(?:script|link)\b[^>]*?\b(?:src|href)="([^"]+)"/g)].map(match => match[1]);
  assert.ok(assets.some(name => name.endsWith(".js")) && assets.some(name => name.endsWith(".css")));
  for (const asset of assets) {
    assert.match(asset, /^\.\/assets\/index-[\w-]+\.(?:js|css)$/);
    files.add("dist/" + asset.slice(2));
  }
  return files;
}

function assertAllowedAsarEntry(name, names) {
  assert.ok(names.has(name), "应用归档包含非本次构建入口：" + name);
}

test("即使放入静态资源树，也必须拒绝私有输入与评测转换材料", () => {
  const allowed = deliveryPaths(["source.json"]);
  const asar = new Set(["dist/assets/index-reviewed.js"]);
  assert.ok(allowed.files.has("examples/webnovel/source.json"));
  for (const file of ["projects/user/source.json", "examples/second/source.json", "examples/webnovel/extra.txt",
    "evalsets/private-novel/source.json", "reports/source.json", "observations/v1/events/1.json",
    "calls/n5.json", ".env", "secrets/key",
    "随意命名的小说.txt", "calibration-materials.md", "dashboard-evidence-one.json",
    "dashboard-manifest.json", "dashboard-summary-audit.md"]) {
    assert.equal(allowed.files.has(file), false, file);
    assert.throws(() => assertAllowedAsarEntry("dist/assets/" + file, asar), assert.AssertionError);
  }
});

test("编译目录中的额外脚本即使扩展名正确也不能随包", () => {
  const names = new Set(["dist-electron/main.js", "dist/assets/index-reviewed.js"]);
  for (const name of ["dist-electron/extra.js", "dist/assets/index-extra.js"]) {
    assert.throws(() => assertAllowedAsarEntry(name, names), assert.AssertionError);
  }
});

test("同名有效 JSON 也必须匹配已批准快照的冻结指纹", () => {
  const different = Buffer.from(JSON.stringify({ schemaVersion: 1, groups: [], sources: [] }));
  assert.throws(() => assertApprovedSnapshot(different), assert.AssertionError);
});

test("应用和后端资源遵守交付白名单", async () => {
  const archive = join(resources, "app.asar");
  const entries = listPackage(archive).map(name => name.replace(/^\//, ""));
  assert.ok(entries.includes("dist/index.html"));
  assert.ok(entries.includes("dist-electron/main.js"));
  assert.ok(entries.includes("dist-electron/preload.cjs"));
  assert.ok(entries.every(name => /^(dist(?:\/|$)|dist-electron(?:\/|$)|package\.json$)/.test(name)),
    "应用归档不得包含白名单以外的资源");
  const privateEntry = /(?:^|\/)(?:\.env(?:\.[^/]*)?|n2s\.toml|runs|evalruns|tests|test-results|\.venv(?:-linux)?|secrets|appearance\.json|docs|calls|observations|evalsets|dashboard-evidence-[^/]*|dashboard-manifest\.json|dashboard-summary-audit\.md|calibration-materials\.md|report-data\.md|calibration-notes\.md)(?:$|\/)/;
  const buildFiles = await expectedBuildFiles();
  const names = new Set(["package.json", ...buildFiles]);
  for (const file of buildFiles) {
    for (let path = dirname(file); path !== "."; path = dirname(path)) names.add(path);
  }
  assert.deepEqual([...entries].sort(), [...names].sort(), "实际 ASAR 清单与应交付清单不同");
  for (const name of entries) {
    assertAllowedAsarEntry(name, names);
    assert.doesNotMatch(name, privateEntry);
    assert.doesNotMatch(name, /\.(?:ts|tsx|py|map)$/);
  }
  for (const name of buildFiles) {
    assert.deepEqual(extractFile(archive, name), await readFile(join(root, "desktop", name)), name);
  }
  const manifest = JSON.parse(extractFile(archive, "package.json").toString("utf8"));
  assert.equal(manifest.main, "dist-electron/main.js");
  const sourceManifest = JSON.parse(await readFile(join(root, "desktop/package.json"), "utf8"));
  delete sourceManifest.scripts;
  delete sourceManifest.devDependencies;
  assert.deepEqual(manifest, sourceManifest);
  assert.deepEqual(await readdir(join(resources, "backend")), ["jingshu-server"]);
  assert.ok((await stat(join(resources, "backend/jingshu-server"))).mode & 0o111);
  async function scan(directory) {
    for (const item of await readdir(directory, { withFileTypes: true })) {
      assert.doesNotMatch(item.name, privateEntry);
      if (item.isDirectory()) await scan(join(directory, item.name));
    }
  }
  await scan(resources);
});

test("固定评测摘要、M4 报告与原有三份依赖许可证逐字节收录", async () => {
  assert.deepEqual((await readdir(join(resources, "reports"))).sort(), ["dashboard-summary.json", "report.md"]);
  const snapshot = await readFile(join(resources, "reports/dashboard-summary.json"));
  assertApprovedSnapshot(snapshot);
  assert.deepEqual(snapshot, await readFile(join(root, "docs/eval/dashboard-summary.json")));
  assert.deepEqual(await readFile(join(resources, "reports/report.md")), await readFile(join(root, "docs/eval/report.md")));
  for (const name of ["XlsxWriter-3.3.4-LICENSE.txt", "markdown-it-py-4.3.0-LICENSE", "mdurl-0.1.2-LICENSE"]) {
    assert.deepEqual(await readFile(join(resources, "licenses", name)), await readFile(join(licenseRoot, name)));
  }
});

test("随包第三方告知包括 Electron、Chromium 与后端许可文本", async () => {
  for (const [name, source] of [
    ["electron/LICENSE", "desktop/node_modules/electron/dist/LICENSE"],
    ["electron/LICENSES.chromium.html", "desktop/node_modules/electron/dist/LICENSES.chromium.html"],
  ]) {
    assert.deepEqual(await readFile(join(resources, "licenses", name)), await readFile(join(root, source)), name);
  }
  const notice = await readFile(join(root, "THIRD_PARTY_NOTICES.md"));
  assert.deepEqual(await readFile(join(resources, "THIRD_PARTY_NOTICES.md")), notice);
  assert.deepEqual(await readFile(join(resources, "licenses/manifest.json")), manifestBytes);
  const locked = JSON.parse(await readFile(join(root, "desktop/package-lock.json"), "utf8")).packages;
  const production = Object.fromEntries(Object.entries(locked).filter(([path, item]) => path && !item.dev)
    .map(([path, item]) => [path, item.version]));
  const npmNotices = {};
  for (const { name, version, license, source, layer, files } of licenseManifest.components) {
    assert.ok(name && version && license && files.length && source.startsWith("https:"), name);
    assert.ok(notice.includes(`| ${name} | ${version} |`), `${name} 缺少随包告知`);
    for (const file of files) assert.ok(publicLicenses.includes(file), file);
    if (layer === "npm") {
      npmNotices["node_modules/" + name] = version;
      const installed = join(root, "desktop/node_modules", name);
      assert.equal(JSON.parse(await readFile(join(installed, "package.json"), "utf8")).version, version);
      assert.deepEqual(await readFile(join(resources, "licenses", files[0])), await readFile(join(installed, "LICENSE")));
    }
    if (name === "Electron") assert.equal(locked["node_modules/electron"].version, version);
  }
  assert.deepEqual(npmNotices, production);
  assert.deepEqual(new Set(licenseManifest.components.flatMap(item => item.files)), new Set(publicLicenses));
  for (const [file, sha] of Object.entries(licenseManifest.licenses)) {
    const bytes = await readFile(join(resources, "licenses", file));
    assert.equal(createHash("sha256").update(bytes).digest("hex"), sha, file);
    assert.deepEqual(bytes, await readFile(join(licenseRoot, file)), file);
  }
});

test("两份 Rust 依赖许可汇编原样收录到应用资源", async () => {
  for (const name of ["jiter", "pydantic-core"]) {
    const file = `rust/${name}-crates.txt`;
    const bytes = await readFile(join(resources, "licenses", file));
    assert.deepEqual(bytes, await readFile(join(licenseRoot, file)), file);
    assert.ok(licenseManifest.components.find(item => item.name === name)?.files.includes(file), file);
  }
});
