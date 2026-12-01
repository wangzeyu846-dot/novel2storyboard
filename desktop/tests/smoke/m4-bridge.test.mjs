import { test } from "node:test";
import { openM4Integration } from "./m4-fixtures.mjs";
import { verifyM4Formats, verifyM4Boundaries } from "./m4-helpers.mjs";

test("M4 真实桥接三格式覆盖默认、未确认和示例，文件完整且作品与调用记录不变", { timeout: 60000 }, async () => {
  const context = await openM4Integration();
  try { await verifyM4Formats(context); }
  finally { await context.close(); }
});

test("M4 真实桥接拒绝空范围、取消、写入失败和过期预览，报告保留历史限制与纯文字链接", { timeout: 60000 }, async () => {
  const context = await openM4Integration();
  try { await verifyM4Boundaries(context); }
  finally { await context.close(); }
});
