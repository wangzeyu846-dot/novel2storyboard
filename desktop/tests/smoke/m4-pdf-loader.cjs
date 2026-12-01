// 仅由隔离测试的 -r 装载，让测试可调用真实模块；产品入口不导入。
if (process.versions.electron && process.type === "browser") {
  require("electron").app.jingshuTestLoad = url => import(url);
}
