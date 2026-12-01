import type { Issue } from "./contracts.js";
import type { Review1DecisionStatus } from "./review1-models.js";

/** 这些值与 Python 枚举一致；字段名用 camelCase，枚举值保持原样。 */
export type ShotSize = "extreme_long" | "long" | "medium" | "close" | "close_up";
export type CameraAngle = "eye_level" | "high" | "low" | "over_shoulder" | "pov";
export type CameraMovement = "static" | "push_in" | "pull_out" | "pan" | "track" | "follow" | "crane";
export type Beat = "setup" | "buildup" | "conflict" | "twist" | "emotion" | "transition";
export type TimeOfDay = "dawn" | "day" | "dusk" | "night";
export type DialogueType = "dialogue" | "inner" | "narration" | "off_screen";
export type ShotStatus = "draft" | "approved" | "needs_human";
export type CharacterRole = "protagonist" | "supporting" | "minor" | "extra";
export type Importance = "core" | "supporting" | "color";
export type Basis = "from_text" | "inferred";
export type LineType = "action" | DialogueType;

export interface Paragraph { index: number; text: string }
export interface Chapter { chapter: number; title: string; paragraphs: Paragraph[] }
export interface SourceSnapshot { chapters: Chapter[] }
export interface PointCard {
  plotPointId: string;
  summary: string;
  paragraphs: [number, number];
  paragraphText: string;
  importance: Importance;
  characters: string[];
  location: string | null;
  /** Python 新快照始终提供；旧素材缺省表示未提供，不能当作 keep。 */
  decisionStatus?: Review1DecisionStatus;
}
export interface ChapterCard {
  chapter: number; title: string; summary: string; points: PointCard[];
}
export interface CharacterCard {
  characterId: string;
  name: string;
  aliases: string[];
  role: CharacterRole;
  appearance: string;
  appearanceBasis: Basis;
  defaultOutfit: string;
  outfitBasis: Basis;
  personality: string | null;
}
export interface LocationCard {
  locationId: string; name: string; aliases: string[]; description: string; descriptionBasis: Basis;
}
export interface BibleCardView {
  card: CharacterCard | LocationCard;
  /** 字段名到缺乏原文依据的句子；键也为 camelCase，如 defaultOutfit。 */
  unsupported: Record<string, string[]>;
  excerpts: string[];
}
export interface EpisodeCardView {
  episodeId: string; title: string; synopsis: string; hook: string;
  plotPointIds: string[]; estimatedSec: number;
}
export interface DroppedPoint {
  plotPointId: string; summary: string; decision: "merge" | "drop";
  mergedInto: string | null; reason: string | null;
}
/** M1 只提供读取，不含保存或审核确认方法。 */
export interface Review1Snapshot {
  readOnly: boolean;
  chapters: ChapterCard[];
  characters: BibleCardView[];
  locations: BibleCardView[];
  episodes: EpisodeCardView[];
  dropped: DroppedPoint[];
  issues: Issue[];
  warnings: string[];
}
export interface SourceRef { chapter: number; paragraphs: [number, number] }
export interface ShotCharacter {
  characterId: string; outfitId: string | null; expression: string; posePosition: string;
}
export interface Dialogue {
  type: DialogueType; speakerId: string | null; text: string; emotion: string | null;
}
export interface Shot {
  shotId: string;
  order: number;
  sourceRef: SourceRef;
  /** 旧作品没有剧本行引用时为 null，追溯改用段落重叠。 */
  lineIds: string[] | null;
  beat: Beat;
  summary: string;
  shotSize: ShotSize;
  cameraAngle: CameraAngle;
  characters: ShotCharacter[];
  keyframe: string;
  cameraMovement: CameraMovement;
  action: string;
  dialogues: Dialogue[];
  durationSec: number;
  status: ShotStatus;
  issues: string[];
  editedByHuman: boolean;
}
export interface TraceLine { lineId: string; text: string }
export interface TracePoint { plotPointId: string; summary: string }
export interface TraceParagraph { chapter: number; index: number; text: string }
export interface Trace {
  lines: TraceLine[]; plotPoints: TracePoint[]; paragraphs: TraceParagraph[]; approximate: boolean;
}
export interface ShotCard {
  shot: Shot;
  /** 集内场次，从 1 开始。shot.order 在每场重新编号。 */
  sceneNo: number;
  edited: boolean;
  needsHuman: boolean;
  issues: string[];
  trace: Trace;
  warnings: string[];
  /** 未补全字段位置也用 camelCase，如 characters[0].posePosition。 */
  placeholders: string[];
}
/** 未生成是正常状态，不用一份伪造的空剧集代替。 */
export interface UnavailableSnapshot { available: false; message: string }
export interface AvailableEpisode {
  available: true;
  /** 已确认角色的编号到显示名，包含内置路人 C00。 */
  characterNames: Record<string, string>;
  readOnly: boolean;
  episodeId: string;
  title: string;
  totalSec: number;
  shotCount: number;
  dialogueChars: number;
  warnings: string[];
  shots: ShotCard[];
  deleted: string[];
  legacyWarnings: string[];
}
export type EpisodeSnapshot = AvailableEpisode | UnavailableSnapshot;
export interface ScriptLine {
  lineId: string; type: LineType; speakerId: string | null;
  text: string; emotion: string | null; plotPointId: string;
}
export interface ScriptScene {
  sceneId: string; locationId: string; timeOfDay: TimeOfDay;
  weatherLighting: string | null; summary: string; lines: ScriptLine[];
}
export interface Script {
  formatVersion: "0.1"; episodeId: string; scenes: ScriptScene[]; degraded: boolean; issues: string[];
}
export interface AvailableScript {
  available: true;
  characterNames: Record<string, string>;
  script: Script;
}
export type ScriptSnapshot = AvailableScript | UnavailableSnapshot;
