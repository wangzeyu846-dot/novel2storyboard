import { useEffect, useRef, useState, type FormEvent } from "react";
import type { JingshuAPI, SecretProvider, SecretStatus } from "../../shared/contracts";
import Icon from "../components/Icon";

function getAPI(): JingshuAPI {
  if (!window.jingshu) throw new Error("密钥设置接口不可用，请重新打开应用。");
  return window.jingshu;
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "密钥操作失败，请稍后重试。";
}

type Props = {
  provider: SecretProvider;
  name: string;
  mark: string;
  description: string;
  editing: boolean;
  blocked: boolean;
  onEdit(provider: SecretProvider | null): void;
  onPendingChange(pending: boolean): void;
};

export default function SecretRow({ provider, name, mark, description, editing, blocked, onEdit, onPendingChange }: Props) {
  const [status, setStatus] = useState<SecretStatus | null>(null);
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState<"loading" | "saving" | "removing" | null>("loading");
  const [confirming, setConfirming] = useState(false);
  const [feedback, setFeedback] = useState<{ message: string; failed: boolean } | null>(null);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let active = true;
    // 页面只查询尾号和是否配置，不把已保存的密钥回填到输入框。
    void (async () => {
      try {
        const result = await getAPI().getSecretStatus(provider);
        if (active) setStatus(result);
      } catch (error) {
        if (active) setFeedback({ message: errorMessage(error), failed: true });
      } finally {
        if (active) setBusy(null);
      }
    })();
    return () => { active = false; };
  }, [provider]);

  useEffect(() => {
    if (editing) {
      setConfirming(false);
      input.current?.focus();
    } else setValue("");
  }, [editing]);

  useEffect(() => {
    if (!feedback || feedback.failed) return;
    const timer = window.setTimeout(() => setFeedback(null), 2000);
    return () => window.clearTimeout(timer);
  }, [feedback]);

  async function update(action: "saving" | "removing"): Promise<void> {
    if (busy || blocked) return;
    setBusy(action);
    onPendingChange(true);
    setFeedback(null);
    try {
      const api = getAPI();
      const result = action === "saving" ? await api.saveSecret(provider, value) : await api.removeSecret(provider);
      setStatus(result);
      setValue("");
      setConfirming(false);
      onEdit(null);
      setFeedback({ message: action === "saving" ? "已保存" : "已移除", failed: false });
    } catch (error) {
      setFeedback({ message: errorMessage(error), failed: true });
    } finally {
      setBusy(null);
      onPendingChange(false);
    }
  }

  function save(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();
    if (value.trim()) void update("saving");
  }

  function cancelEdit(): void {
    setFeedback(null);
    setValue("");
    onEdit(null);
  }

  const disabled = busy !== null || blocked;
  const error = feedback?.failed ? (
    <p className="secret-feedback failed" role="alert"><Icon name="alert" />{feedback.message}</p>
  ) : null;

  return <section className="secret-item" aria-labelledby={`${provider}-title`}>
    <div className="secret-row secret-row-heading">
      <div className="secret-name">
        <span className="secret-mark" aria-hidden="true">{mark}</span>
        <div><h3 className="name" id={`${provider}-title`}>{name}</h3><small>{description}</small></div>
      </div>
      {/* 为短暂反馈保留行内位置，出现和消失都不改变行高。 */}
      <span className="secret-feedback success" role="status" aria-hidden={!feedback || feedback.failed}>
        <Icon name="check" />{feedback && !feedback.failed ? feedback.message : "已保存"}
      </span>
      {busy === "loading" ? <span className="unset">正在读取设置…</span>
        : status?.configured ? <span className="key" aria-label={`已保存，尾号 ${status.lastFour}`}>
          尾号 <span className="tail">{status.lastFour}</span>
        </span> : <span className="unset">{status ? "未设置" : "无法读取设置"}</span>}
      {!editing && !confirming && <div className="secret-actions">
        <button className="btn btn-small" type="button" disabled={disabled}
          onClick={() => { setFeedback(null); onEdit(provider); }}>{status?.configured ? "更换" : "添加"}</button>
        {status?.configured !== false && <button className="btn btn-quiet btn-small" type="button" disabled={disabled}
          onClick={() => { setFeedback(null); setConfirming(true); }}>移除</button>}
      </div>}
    </div>
    <div className="secret-editor" data-expanded={editing} aria-hidden={!editing} inert={!editing}>
      <div className="secret-editor-inner">
        <form onSubmit={save}>
          <div className="secret-editor-row">
            <div className="field">
              <label htmlFor={`${provider}-key`}>{status?.configured ? `新的 ${name} 密钥` : `${name} 密钥`}</label>
              <input ref={input} id={`${provider}-key`} className="input" aria-label={`${name} 密钥`}
                type="password" value={value} onChange={event => setValue(event.target.value)}
                placeholder={status?.configured ? "输入新密钥以替换" : "输入密钥"}
                autoComplete="new-password" autoCapitalize="none" spellCheck={false} maxLength={4096} disabled={disabled} />
            </div>
            <button className="btn btn-primary btn-small" type="submit" disabled={disabled || !value.trim()}>
              {busy === "saving" ? "正在保存…" : "保存"}
            </button>
            <button className="btn btn-quiet btn-small" type="button" disabled={disabled} onClick={cancelEdit}>取消</button>
          </div>
          <p className="secret-help">粘贴时多出的空格和换行会自动去掉；保存后不会显示完整密钥。</p>
          {editing && error}
        </form>
      </div>
    </div>
    {confirming && <div className="remove-confirm" role="group" aria-label={`移除 ${name} 密钥`}>
      <p>确认移除 {name} 密钥？下次打开镜书时将不再使用它。</p>
      <div className="remove-confirm-actions">
        <button className="btn btn-primary btn-small" type="button" disabled={disabled} onClick={() => void update("removing")}>
          {busy === "removing" ? "正在移除…" : "确认移除"}
        </button>
        <button className="btn btn-quiet btn-small" type="button" disabled={disabled}
          onClick={() => { setConfirming(false); setFeedback(null); }}>取消</button>
      </div>
      {error}
    </div>}
    {!editing && !confirming && error}
  </section>;
}
