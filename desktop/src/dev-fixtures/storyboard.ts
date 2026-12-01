import type { ProjectSummary } from "../../shared/contracts";
import type { AvailableEpisode, AvailableScript, EpisodeSnapshot, ScriptSnapshot, ShotCard } from "../../shared/read-models";

const titles = ["停航", "无名来信", "灯塔回声", "修表匠", "逆行", "海图背面", "回声室"];
const summaries = [
  "岑雾把蓝玻璃放在回声室中央。",
  "另一个岑雾提前替她提问。",
  "信封上的第二行字显现。",
  "灯塔在第七次潮汐中亮起。",
  "岑雾决定回头。",
];
const sizes = ["medium", "close", "close_up", "extreme_long", "close"] as const;
const movements = ["static", "push_in", "static", "pan", "follow"] as const;
const beats = ["setup", "conflict", "twist", "emotion", "conflict"] as const;
const durations = [4, 6, 8, 3.5, 5];

function trace(order: number): ShotCard["trace"] {
  return {
    lines: [{ lineId: `L${String(order).padStart(2, "0")}`, text: order === 2 ? "岑雾贴近石墙。墙内的声音先于她响起。" : "岑雾沿着潮汐留下的线索继续追问。" }],
    plotPoints: [{ plotPointId: `P07-${String(order).padStart(2, "0")}`, summary: order === 2 ? "另一个岑雾知道尚未发生的问题。" : "回声室里的线索改变了岑雾的判断。" }],
    paragraphs: [{ chapter: 7, index: 31 + order, text: order === 2 ? "岑雾把信封贴在墙上，听见另一个自己正在拆信。她没有问父亲去了哪里，而是问谁把信送了回来。" : "灯光穿过雨幕，旧灯塔与回声室隔着海湾遥遥相对。" }],
    approximate: false,
  };
}

function makeShot(order: number): ShotCard {
  const needsHuman = order === 3;
  const edited = order === 2 || order === 5;
  const card: ShotCard = {
    sceneNo: order <= 2 ? 1 : 2,
    shot: {
      shotId: `S${String(order).padStart(2, "0")}`, order,
      sourceRef: { chapter: 7, paragraphs: [31 + order, 31 + order] }, lineIds: [`L${String(order).padStart(2, "0")}`],
      beat: beats[order - 1], summary: summaries[order - 1], shotSize: sizes[order - 1], cameraAngle: order === 4 ? "low" : "eye_level",
      characters: order === 4 ? [] : [
        { characterId: "C01", outfitId: null, expression: order === 2 ? "紧张" : "克制", posePosition: order === 2 ? "画面左侧，贴近石墙" : "画面中央，手持信封" },
        ...(order === 5 ? [{ characterId: "C99", outfitId: null, expression: "模糊", posePosition: "画面远处" }] : []),
      ],
      keyframe: order === 3 ? "【待人工补充】信封显现第二行字时的特写画面。" : `${summaries[order - 1]}画面保留潮湿石墙与海面冷光。`,
      cameraMovement: movements[order - 1],
      action: order === 3 ? "【待人工补充】角色手部动作与站位。" : "岑雾放慢动作，先观察回声与灯光的变化，再作出回应。",
      dialogues: [{ type: order === 3 ? "narration" : "dialogue", speakerId: order === 3 ? null : "C01",
        text: order === 2 ? "谁把信送了回来？" : order === 3 ? "不要在此时回头。" : "我听见你了。", emotion: order === 2 ? "压低声音" : null }],
      durationSec: durations[order - 1], status: needsHuman ? "needs_human" : "draft", issues: needsHuman ? ["模型多次输出不合格，已保留为保底镜头。"] : [], editedByHuman: edited,
    },
    edited, needsHuman, issues: needsHuman ? ["动作与角色站位尚未补全。"] : [], trace: trace(order),
    warnings: order === 2 ? ["出镜角色与对应情节点的关系请结合作品上下文复核。"] : [], placeholders: needsHuman ? ["keyframe", "action"] : [],
  };
  return card;
}

function episodeNumber(episodeId: string): number {
  return Number(episodeId.replace(/^E/, ""));
}

function isAvailable(project: ProjectSummary, episodeId: string): boolean {
  const number = episodeNumber(episodeId);
  if (!Number.isInteger(number) || number < 1 || number > (project.episodeCount ?? 0)) return false;
  if (!["review2", "done"].includes(project.stage)) return false;
  return project.stage === "done" || number < (project.episodeCount ?? 0);
}

function unavailable(): { available: false; message: string } {
  return { available: false, message: "这一集尚未生成分镜，可先回到作品总览查看运行状态。" };
}

export function fixtureEpisode(project: ProjectSummary, episodeId: string): EpisodeSnapshot {
  if (!isAvailable(project, episodeId)) return unavailable();
  const shots = Array.from({ length: 5 }, (_, index) => makeShot(index + 1));
  const episode: AvailableEpisode = {
    available: true, readOnly: project.readOnly, episodeId,
    title: titles[(episodeNumber(episodeId) - 1) % titles.length], totalSec: 26.5, shotCount: shots.length,
    dialogueChars: shots.reduce((sum, card) => sum + card.shot.dialogues.reduce((count, line) => count + line.text.length, 0), 0),
    warnings: ["本集有 1 个保底镜头，请补全后再确认。"], shots, deleted: [], legacyWarnings: [],
    characterNames: { C01: "岑雾", C00: "路人" },
  };
  return episode;
}

export function fixtureScript(project: ProjectSummary, episodeId: string): ScriptSnapshot {
  if (!isAvailable(project, episodeId)) return unavailable();
  const script: AvailableScript = { available: true,
    characterNames: { C01: "岑雾", C00: "路人" }, script: {
      formatVersion: "0.1", episodeId, degraded: true, issues: ["剧本中的一处分镜衔接需要作者复核。"],
      scenes: [{ sceneId: "SC01", locationId: "L07", timeOfDay: "night", weatherLighting: "冷色灯光穿过雨幕",
        summary: "岑雾在回声室发现另一封来信，墙内的声音知道尚未发生的事。",
        lines: Array.from({ length: 5 }, (_, index) => ({ lineId: `L${String(index + 1).padStart(2, "0")}`,
          type: index === 2 ? "narration" : index % 2 ? "dialogue" : "action", speakerId: index === 2 ? null : "C01",
          text: index === 1 ? "谁把信送了回来？" : index === 2 ? "不要在此时回头。" : "岑雾贴近石墙，听见墙内传来的回声。",
          emotion: index === 1 ? "压低声音" : null, plotPointId: `P07-${String(index + 1).padStart(2, "0")}` })) }],
    } };
  return script;
}
