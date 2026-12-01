import { defineConfig } from "vite";

export default defineConfig({
  base: "./",
  // 桌面入口不加载任何 .env，防止开发环境密钥进入构建过程。
  envDir: false,
  server: {
    host: "127.0.0.1",
    port: 0,
    cors: false,
  },
  build: { outDir: "dist" },
});
