// 手动系统界面取证入口；不替换 dialog，也不代填保存位置或点击存储/取消。
import assert from "node:assert/strict";
import { copyFile, mkdir, readFile, readdir, writeFile } from "node:fs/promises";
import { basename, join } from "node:path";
import { createInterface } from "node:readline";
import { openM4Integration, immutableSnapshot, assertUnchanged, repository, runPython } from "./m4-fixtures.mjs";
import { requireM4 } from "./m4-helpers.mjs";

const context = await openM4Integration({ native:true });
const evidence = join(repository, "desktop/test-results/m4-native", basename(context.directory));
let input;
let completed = false;
await mkdir(evidence, { recursive:true });
try {
  await requireM4(context.page);
  await context.application.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].setTitle("镜书 · M4 系统保存验证"));
  await writeFile(join(evidence, "会话.json"), JSON.stringify({ directory:context.directory, output:context.output,
    projectId:context.projectId, project:context.project, pid:context.application.process().pid,
    before:context.before, dialogInjected:false }, null, 2));
  console.log(JSON.stringify({ ready:true, output:context.output, evidence, title:"镜书 · M4 系统保存验证" }));
  input = createInterface({ input:process.stdin });
  for await (const line of input) {
    if (line.trim() === "status") console.log(JSON.stringify({ files:await readdir(context.output), modelRequests:context.modelRequests.length }));
    if (line.trim() === "finish") {
      // 文件存在不能证明系统取消；操作者必须另存本次实际界面操作及四张截图。
      const observed = JSON.parse(await readFile(join(evidence, "操作记录.json"), "utf8"));
      assert.equal(observed.output, context.output);
      assert.equal(observed.dialogInjected, false);
      assert.equal(observed.systemSaveObserved, true);
      assert.equal(observed.systemCancelObserved, true);
      const screenshots = ["01-原生存储对话框.png", "02-系统保存成功.png", "03-原生取消前.png", "04-系统取消后.png"];
      assert.deepEqual(observed.screenshots, screenshots);
      for (const name of screenshots) assert.ok((await readFile(join(evidence, name))).length > 0);
      assert.deepEqual(await readdir(context.output), ["系统保存校样.xlsx"]);
      const target = join(context.output, "系统保存校样.xlsx");
      const checked = runPython("m4_check_export.py", ["xlsx", target, context.project,
        JSON.stringify({ ids:["E01"], unconfirmed:false, example:false })]);
      await assertUnchanged(context, context.before);
      await copyFile(target, join(evidence, "系统保存校样.xlsx"));
      await writeFile(join(evidence, "结果.json"), JSON.stringify({ dialogInjected:false, file:checked,
        modelRequests:context.modelRequests.length, before:context.before,
        after:await immutableSnapshot(context.directory), observed, screenshots }, null, 2));
      console.log("系统保存产物、取消后无新增文件、作品与索引及调用记录不变已核对。");
      completed = true;
      break;
    }
  }
  assert.equal(completed, true, "原生取证尚未完成保存、取消和文件核验，不能记为成功");
} finally { input?.close(); process.stdin.pause(); await context.close(); }
