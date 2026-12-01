import { useEffect, useLayoutEffect, useState } from "react";
import type { Theme } from "../shared/contracts";

type ResolvedTheme = "light" | "dark";
const systemQuery = "(prefers-color-scheme: dark)";

export function useAppearance() {
  const [theme, setTheme] = useState<Theme>("system");
  const [systemTheme, setSystemTheme] = useState<ResolvedTheme>(() => window.matchMedia(systemQuery).matches ? "dark" : "light");
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const resolvedTheme: ResolvedTheme = theme === "system" ? systemTheme : theme;
  useEffect(() => {
    const media = window.matchMedia(systemQuery);
    const update = () => setSystemTheme(media.matches ? "dark" : "light");
    // 显式浅/深仍监听系统，切回“跟随系统”时立即采用当前外观。
    media.addEventListener("change", update);
    update();
    return () => media.removeEventListener("change", update);
  }, []);
  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        if (!window.jingshu) throw new Error();
        const saved = await window.jingshu.getAppearance();
        if (active) setTheme(saved);
      } catch { if (active) setError("无法读取外观偏好，可重新选择。"); }
      finally { if (active) setBusy(false); }
    })();
    return () => { active = false; };
  }, []);
  useLayoutEffect(() => {
    document.documentElement.dataset.theme = resolvedTheme;
    document.documentElement.dataset.appearance = theme;
  }, [resolvedTheme, theme]);
  async function choose(next: Theme) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      if (!window.jingshu) throw new Error();
      setTheme(await window.jingshu.setAppearance(next));
    } catch { setError("外观偏好保存失败，请重试。"); }
    finally { setBusy(false); }
  }
  return { theme, resolvedTheme, busy, error, choose };
}
