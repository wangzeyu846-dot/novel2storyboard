import assert from "node:assert/strict";
import { test } from "node:test";
import { m4Environment } from "./smoke/m4-fixtures.mjs";

test("M4 测试窗口仅继承系统运行项与隔离目录，不继承终端凭据或注入选项", () => {
  const permitted = { PATH:"/usr/bin:/bin", HOME:"/测试用户", TMPDIR:"/测试临时目录",
    LANG:"zh_CN.UTF-8", JINGSHU_TEST_USER_DATA:"/测试隔离目录" };
  assert.deepEqual(m4Environment({ ...permitted, DEEPSEEK_API_KEY:"仅测试-禁止继承",
    DASHSCOPE_API_KEY:"仅测试-禁止继承", UNKNOWN_TOKEN:"仅测试-禁止继承",
    NODE_OPTIONS:"--require /不应执行.cjs", JINGSHU_DEV_URL:"https://不应访问.invalid" }), permitted);
});
