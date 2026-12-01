import type { ReactNode } from "react";

export default function TopBar({ title, children }: { title: string; children?: ReactNode }) {
  return <header className="toolbar"><h1>{title}</h1><div className="spacer" />{children}</header>;
}
