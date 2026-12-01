import { EventEmitter } from "node:events";
import { registerProjectIPC } from "../dist-electron/project-ipc.js";

export function fixture(register = registerProjectIPC, overrides = {}) {
  const handlers = new Map();
  const listeners = new Map();
  const calls = [];
  const mainFrame = { url: "file:///应用/index.html" };
  const sender = Object.assign(new EventEmitter(), {
    mainFrame, getURL: () => mainFrame.url, isDestroyed: () => false,
    send: (...args) => calls.push(["send", ...args]),
  });
  const window = { webContents: sender, isDestroyed: () => false };
  const connection = { port: 1234, token: "虚构令牌", signal: new AbortController().signal };
  const deps = {
    connection: () => connection,
    request: async (...args) => { calls.push(args); return { status: 200, body: [] }; },
    selectFile: async () => null,
    ...overrides,
  };
  const registered = register({ handle: (name, fn) => handlers.set(name, fn), on: (name, fn) => listeners.set(name, fn) }, () => window, deps);
  return { registered, handlers, listeners, calls, sender, connection, event: { sender, senderFrame: mainFrame },
    invoke: (method, ...args) => handlers.get(`jingshu:${method}`)({ sender, senderFrame: mainFrame }, ...args) };
}
