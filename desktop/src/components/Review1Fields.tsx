import { useId, type ReactNode } from "react";

interface FieldProps {
  label: string;
  field: string;
  value: string;
  disabled: boolean;
  onChange(value: string): void;
}

function Frame({ id, label, children }: { id: string; label: string; children: ReactNode }) {
  return <div className="review-form-field"><label htmlFor={id}>{label}</label>{children}</div>;
}

export function TextField({ label, field, value, disabled, onChange }: FieldProps) {
  const id = useId();
  return <Frame id={id} label={label}><input className="input" id={id} data-review-field={field}
    value={value} disabled={disabled} onChange={event => onChange(event.target.value)} /></Frame>;
}

export function AreaField({ label, field, value, disabled, onChange }: FieldProps) {
  const id = useId();
  return <Frame id={id} label={label}><textarea className="input review-textarea" id={id} rows={3}
    data-review-field={field} value={value} disabled={disabled} onChange={event => onChange(event.target.value)} /></Frame>;
}

export function SelectField({ label, field, value, disabled, options, onChange }: FieldProps & {
  options: { value: string; label: string }[];
}) {
  const id = useId();
  return <Frame id={id} label={label}><select className="input" id={id} data-review-field={field}
    value={value} disabled={disabled} onChange={event => onChange(event.target.value)}>
    {options.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
  </select></Frame>;
}

export function EditorActions({ dirty, disabled, busy, onSave, onDiscard, saveLabel = "保存修改" }: {
  dirty: boolean; disabled: boolean; busy: boolean;
  onSave(): void; onDiscard(): void; saveLabel?: string;
}) {
  return <div className="editor-actions"><span>{dirty ? "有未保存修改" : "修改会保存到当前审核快照"}</span><div className="spacer" />
    <button className="btn btn-quiet btn-small" type="button" disabled={!dirty || busy} onClick={onDiscard}>放弃修改</button>
    <button className="btn btn-primary btn-small" type="button" disabled={!dirty || disabled || busy} onClick={onSave}>
      {busy ? "正在保存…" : saveLabel}</button></div>;
}

export function parseNames(value: string): string[] {
  return value.split(/[，,、\n]/).map(item => item.trim()).filter(Boolean);
}
