import { execFileSync } from "node:child_process";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

export default function signMac({ appOutDir, electronPlatformName, packager }) {
  if (electronPlatformName !== "darwin") return;

  const app = join(appOutDir, `${packager.appInfo.productFilename}.app`);
  const frameworks = join(app, "Contents/Frameworks");
  const manifest = new URL("../packaging/licenses/manifest.json", import.meta.url);
  const { frameworkBinaries } = JSON.parse(readFileSync(manifest, "utf8"));
  const bundles = readdirSync(frameworks, { withFileTypes: true })
    .filter(entry => entry.isDirectory() && /\.(app|framework)$/.test(entry.name))
    .map(entry => join(frameworks, entry.name));

  // 必须先签二进制，再签内嵌包和外层应用，避免重签内层时破坏资源封印。
  for (const path of [join(app, "Contents/Resources/backend/jingshu-server"),
    ...frameworkBinaries.map(name => join(frameworks, name)), ...bundles, app]) {
    execFileSync("/usr/bin/codesign", ["--force", "--sign", "-", path], { stdio: "inherit" });
  }
  execFileSync("/usr/bin/codesign", ["--verify", "--deep", "--strict", app], { stdio: "inherit" });
}
