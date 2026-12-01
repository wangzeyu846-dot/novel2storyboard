import { useState } from "react";
import type { SecretProvider, Theme } from "../../shared/contracts";
import type { useAppearance } from "../useAppearance";
import Icon from "../components/Icon";
import SecretRow from "./SecretRow";
import "../settings.css";

const themes: { value: Theme; label: string }[] = [
  { value: "system", label: "跟随系统" },
  { value: "light", label: "浅色" },
  { value: "dark", label: "深色" },
];

export default function SettingsPage({ appearance }: { appearance: ReturnType<typeof useAppearance> }) {
  const [editing, setEditing] = useState<SecretProvider | null>(null);
  const [operationBusy, setOperationBusy] = useState(false);

  return <div className="settings-wrap">
    <section className="settings-title" aria-labelledby="settings-title">
      <h2 id="settings-title">让工具适应你的工作方式。</h2>
      <p>模型密钥、外观与应用信息集中在这里；不改变作品的改编参数。</p>
    </section>
    <section className="settings-section" aria-labelledby="model-settings-title">
      <div className="settings-section-head">
        <h3 id="model-settings-title">模型密钥</h3>
        <p>密钥由 macOS 系统保护，界面只显示末四位。更换或移除后，下次打开应用时生效。</p>
      </div>
      <div className="secret-list">
        <SecretRow provider="deepseek" name="DeepSeek" mark="DS" description="用于章节理解与改编生成"
          editing={editing === "deepseek"} blocked={operationBusy} onEdit={setEditing} onPendingChange={setOperationBusy} />
        <SecretRow provider="qwen" name="通义千问" mark="Q" description="用于交叉评测与模型对比"
          editing={editing === "qwen"} blocked={operationBusy} onEdit={setEditing} onPendingChange={setOperationBusy} />
      </div>
    </section>
    <section className="settings-section" aria-labelledby="appearance-settings-title">
      <div className="settings-section-head">
        <h3 id="appearance-settings-title">外观</h3>
        <p>跟随系统会在 macOS 切换深浅外观时自动更新；选择后会保存在本机。</p>
      </div>
      <div className="appearance-control" role="group" aria-label="主题">
        {themes.map(theme => <button key={theme.value} type="button"
          className={appearance.theme === theme.value ? "active" : undefined}
          aria-pressed={appearance.theme === theme.value} disabled={appearance.busy}
          onClick={() => void appearance.choose(theme.value)}>{theme.label}</button>)}
      </div>
      {appearance.error && <p className="settings-error" role="alert"><Icon name="alert" />{appearance.error}</p>}
    </section>
    <section className="settings-section" aria-labelledby="about-settings-title">
      <div className="settings-section-head">
        <h3 id="about-settings-title">关于</h3><p>镜书 · 小说分镜工作台</p>
      </div>
      <ul className="about-list">
        <li><span>版本</span><strong className="num">0.1.0</strong></li>
        <li><span>数据位置</span><code>~/Library/Application Support/镜书/</code></li>
        <li><span>存储说明</span><span className="about-value">作品与设置仅保存在本机，不同步到云端。</span></li>
      </ul>
    </section>
  </div>;
}
