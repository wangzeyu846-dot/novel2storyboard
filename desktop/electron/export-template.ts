import type { PrintToPDFOptions } from "electron";
import type { ExportDocument, ExportEpisode, ExportScene, ExportShot } from "../shared/contracts.js";
const escape = (value: string): string => value.replace(/[&<>"']/g, char => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;" })[char]!);
const line = (label: string, content: string): string => `<p><b>${escape(label)}</b>${escape(content)}</p>`;
const lines = (label: string, content: string[]): string => content.length ? line(label, content.join("\n")) : "";
function shotHtml(shot: ExportShot, confirmed: boolean): string {
  return `<section class="shot"><h3>${escape(shot.label)}${confirmed ? "" : " · 未确认"} ${escape(shot.markers.join(" · "))}</h3>
    <p class="parameters">${escape(`${shot.durationSeconds} 秒 · ${shot.shotSize} · ${shot.cameraAngle} · ${shot.cameraMove} · ${shot.beat}`)}</p>
    ${line("画面　", shot.image)}${line("动作　", shot.action)}${lines("出镜　", shot.characters)}
    <div class="dialogue">${lines("台词　", shot.dialogue)}</div>${lines("原文　", shot.sourceParagraphs)}
    ${shot.traceNotice ? line("追溯　", shot.traceNotice) : ""}</section>`;
}
function sceneHtml(scene: ExportScene, confirmed: boolean): string {
  return `<section class="scene"><h2>${escape([scene.label, scene.locationName, scene.timeOfDayLabel].filter(Boolean).join(" · "))}</h2>
    ${scene.shots.map(shot => shotHtml(shot, confirmed)).join("")}</section>`;
}
function episodeHtml(episode: ExportEpisode, ratio: string): string {
  return `<article><h1>${escape(`${episode.label} · ${episode.title}`)}</h1>
    <p class="episode-info">${escape(`${episode.summaryLabel} · 画幅 ${ratio} · ${episode.statusLabel}`)}</p>
    ${episode.warnings.map(warning => line("提示　", warning)).join("")}${episode.scenes.map(scene => sceneHtml(scene, episode.confirmed)).join("")}</article>`;
}
export function exportHtml(document: ExportDocument): string {
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>镜书 · 分镜脚本</title>
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'none'; connect-src 'none'; img-src 'none'; style-src 'unsafe-inline'; font-src 'none'; base-uri 'none'; form-action 'none'">
    <style>
    *{box-sizing:border-box}body{margin:0;color:#202632;font-family:"PingFang SC","Heiti SC",sans-serif;font-size:11px;line-height:1.7}
    article+article{break-before:page}h1,h2,h3{break-after:avoid;white-space:pre-wrap;overflow-wrap:anywhere}
    h1{font-size:22px;margin:0 0 8px}h2{font-size:13px;background:#edf2fc;color:#2f5fd0;padding:7px 10px;margin:20px 0 12px}
    h3{font-size:13px;margin:16px 0 5px;border-top:1px solid #d6dce6;padding-top:10px}
    p{margin:5px 0;white-space:pre-wrap;overflow-wrap:anywhere;orphans:2;widows:2}
    .parameters,.episode-info{color:#596477;break-after:avoid}.dialogue{border-left:2px solid #b9c9ed;padding-left:10px}
    b{font-weight:600}section{break-inside:auto}
    </style></head><body>${document.episodes.map(episode => episodeHtml(episode, document.aspectRatio)).join("")}</body></html>`;
}
export function printOptions(document: ExportDocument): PrintToPDFOptions {
  const style = 'width:100%;padding:0 16mm;font-family:"PingFang SC","Heiti SC",sans-serif;font-size:8px;color:#596477;';
  return { pageSize: "A4", landscape: false, printBackground: true, displayHeaderFooter: true,
    margins: { top: 0.8, bottom: 0.65, left: 0.65, right: 0.65 },
    headerTemplate: `<div style='${style}'>镜书 · 分镜脚本　${escape(document.projectName)}${document.hasUnconfirmed ? "<br>含未确认内容，各集状态见标题" : ""}</div>`,
    footerTemplate: `<div style='${style}text-align:center'>第 <span class="pageNumber"></span> 页 / 共 <span class="totalPages"></span> 页</div>` };
}
