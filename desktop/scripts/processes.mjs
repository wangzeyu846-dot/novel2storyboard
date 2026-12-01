import { spawn } from "node:child_process";

export function startChild(children, command, args, options = {}) {
  // 独立进程组让退出时只清理本次开发启动的进程，不影响其他应用。
  const child = spawn(command, args, { stdio: "inherit", ...options, detached: true });
  children.add(child);
  child.once("error", () => children.delete(child));
  return child;
}

function signalGroup(child, signal) {
  if (!child.pid) return;
  try {
    process.kill(-child.pid, signal);
  } catch (error) {
    if (error.code !== "ESRCH") throw error;
  }
}

async function stopChild(child) {
  const exited = child.exitCode !== null || child.signalCode !== null || !child.pid;
  if (exited) {
    signalGroup(child, "SIGTERM");
    return;
  }
  await new Promise((resolve, reject) => {
    const timeout = setTimeout(() => {
      try {
        signalGroup(child, "SIGKILL");
      } catch (error) {
        reject(error);
      }
    }, 2000);
    child.once("exit", () => {
      clearTimeout(timeout);
      resolve();
    });
    try {
      signalGroup(child, "SIGTERM");
    } catch (error) {
      clearTimeout(timeout);
      reject(error);
    }
  });
}

export async function stopChildren(children) {
  await Promise.all([...children].map(stopChild));
  children.clear();
}

export function forceStopChildren(children) {
  // exit 事件不能等待异步清理，只处理本脚本尚未收尾的进程组。
  for (const child of children) signalGroup(child, "SIGKILL");
  children.clear();
}
