import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

export async function isolatedEnvironment() {
  const directory = await mkdtemp(join(tmpdir(), "jingshu-smoke-"));
  const fixture = fileURLToPath(new URL("./isolated-app.cjs", import.meta.url));
  const devFixture = fileURLToPath(new URL("./isolated-dev.cjs", import.meta.url));
  const env = { ...process.env, JINGSHU_TEST_USER_DATA: directory, NODE_OPTIONS: `--require ${JSON.stringify(devFixture)}` };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.JINGSHU_DEV_URL;
  return { directory, env, args: ["-r", fixture, fileURLToPath(new URL("../..", import.meta.url))],
    dispose: () => rm(directory, { recursive: true, force: true }) };
}
