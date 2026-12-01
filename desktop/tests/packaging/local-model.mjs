import assert from "node:assert/strict";
import { once } from "node:events";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";

const fixtures = new URL("../../../tests/fixtures/pipeline/", import.meta.url);
const defaultReplies = ["n1_ch01", "n1_ch02", "n1_ch03", "n2", "n3"];

/** 只改隔离目录中的配置。为每个模型核对本地地址后，才允许测试确认报价。 */
export function localModelConfig(publicToml, url) {
  assert.match(url, /^http:\/\/127\.0\.0\.1:\d+\/v1$/);
  const modelCount = (publicToml.match(/^\[models\./gm) ?? []).length;
  const endpoints = /^base_url\s*=.*$/gm;
  assert.ok(modelCount > 0);
  assert.equal((publicToml.match(endpoints) ?? []).length, modelCount);
  return publicToml.replace(endpoints, `base_url = "${url}"`);
}

/** 模拟供应商的 HTTP 回包，使随包客户端、Prompt、解析、计量和存储均走生产代码。 */
export async function startLocalModel({ beforeReply, replies } = {}) {
  // 旧测试仍默认停在审核点 1；M3 可传原始回复，包含有意不合格的 N5 内容。
  const contents = replies ?? await Promise.all(defaultReplies.map(name => readFile(new URL(`${name}_reply.json`, fixtures), "utf8")));
  assert.ok(Array.isArray(contents) && contents.length > 0 && contents.every(content => typeof content === "string"));
  const calls = [];
  const server = createServer(async (request, response) => {
    try {
      assert.equal(request.method, "POST");
      assert.equal(request.url, "/v1/chat/completions");
      const chunks = [];
      for await (const chunk of request) chunks.push(chunk);
      const index = calls.length;
      calls.push(JSON.parse(Buffer.concat(chunks).toString("utf8")));
      assert.ok(index < contents.length, "本机请求不能超出预设回复数量");
      const content = contents[index];
      await beforeReply?.(index);
      response.writeHead(200, { "Content-Type": "application/json" });
      response.end(JSON.stringify({
        id: `offline-${index}`, object: "chat.completion", created: 1, model: calls[index].model,
        choices: [{ index: 0, message: { role: "assistant", content }, finish_reason: "stop" }],
        usage: { prompt_tokens: 100, completion_tokens: 40, total_tokens: 140 },
      }));
    } catch {
      response.writeHead(400).end("本机验收请求不符合约定");
    }
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  return {
    url: `http://127.0.0.1:${server.address().port}/v1`, calls,
    close() {
      const closed = new Promise((resolve, reject) => server.close(error => error ? reject(error) : resolve()));
      server.closeAllConnections();
      return closed;
    },
  };
}
