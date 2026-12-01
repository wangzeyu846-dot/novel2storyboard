import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { registerAppearanceIPC } from "../dist-electron/appearance.js";

test("外观默认跟随系统，兼容深浅偏好，只接受可信主框架和三种选项", async () => {
  const directory = await mkdtemp(join(tmpdir(), "jingshu-appearance-"));
  const file = join(directory, "appearance.json");
  const frame = { url: "file:///应用/index.html" };
  const contents = { mainFrame: frame, getURL: () => frame.url };
  const current = { webContents: contents, isDestroyed: () => false };
  const event = { sender: contents, senderFrame: frame };
  function handlers() {
    const map = new Map();
    registerAppearanceIPC({ handle: (name, handler) => map.set(name, handler) }, () => current, file);
    return map;
  }
  try {
    const api = handlers();
    assert.deepEqual(await api.get("jingshu:appearance-get")(event), { ok: true, theme: "system" });
    for (const theme of ["dark", "light"]) {
      await writeFile(file, JSON.stringify({ theme }));
      assert.deepEqual(await handlers().get("jingshu:appearance-get")(event), { ok: true, theme });
    }
    assert.deepEqual(await api.get("jingshu:appearance-set")(event, "system"), { ok: true, theme: "system" });
    assert.deepEqual(JSON.parse(await readFile(file, "utf8")), { theme: "system" });
    assert.deepEqual(await handlers().get("jingshu:appearance-get")(event), { ok: true, theme: "system" });
    assert.deepEqual(await api.get("jingshu:appearance-set")(event, "light"), { ok: true, theme: "light" });
    for (const invalid of ["../其他文件", null, {}, "自动"]) {
      assert.equal((await api.get("jingshu:appearance-set")(event, invalid)).ok, false);
    }
    for (const handler of api.values()) {
      assert.equal((await handler({ ...event, sender: {} }, "dark")).ok, false);
      assert.equal((await handler({ ...event, senderFrame: { url: frame.url } }, "dark")).ok, false);
    }
    assert.deepEqual(JSON.parse(await readFile(file, "utf8")), { theme: "light" });
    assert.deepEqual(await handlers().get("jingshu:appearance-get")(event), { ok: true, theme: "light" });
  } finally { await rm(directory, { recursive: true, force: true }); }
});
