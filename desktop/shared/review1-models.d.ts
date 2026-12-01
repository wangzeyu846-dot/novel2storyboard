import type { Basis, CharacterRole, Importance } from "./read-models.js";

/** 一次只提交目标项；省略 reason 保留旧值，null 明确清空。 */
export type Review1Change =
  | { kind: "upsertPlotPoint"; chapter: number; plotPointId: string | null;
      values: { summary: string; paragraphs: [number, number]; importance: Importance;
        characters: string[]; location: string | null } }
  | { kind: "deletePlotPoint"; chapter: number; plotPointId: string }
  | { kind: "updateCharacter"; characterId: string;
      values: { name: string; aliases: string[]; role: CharacterRole;
        appearance: string; appearanceBasis: Basis; defaultOutfit: string;
        outfitBasis: Basis; personality: string | null } }
  | { kind: "updateLocation"; locationId: string;
      values: { name: string; aliases: string[]; description: string; descriptionBasis: Basis } }
  | { kind: "updateEpisode"; episodeId: string;
      values: { title: string; synopsis: string; hook: string; plotPointIds: string[] } }
  | { kind: "updateDecision"; plotPointId: string; decision: "keep" | "merge" | "drop";
      mergedInto: string | null; reason?: string | null };

/** ID/字段省略表示只能定位列表；未知位置由 Issue.target=null 表示。 */
export type Review1Target =
  | { section: "chapters"; chapter?: number; plotPointId?: string;
      field?: "summary" | "paragraphs" | "importance" | "characters" | "location" }
  | { section: "characters"; characterId?: string;
      field?: "name" | "aliases" | "role" | "appearance" | "appearanceBasis"
        | "defaultOutfit" | "outfitBasis" | "personality" }
  | { section: "locations"; locationId?: string;
      field?: "name" | "aliases" | "description" | "descriptionBasis" }
  | { section: "episodes"; episodeId?: string;
      field?: "title" | "synopsis" | "hook" | "plotPointIds" }
  | { section: "dropped"; plotPointId?: string;
      field?: "decision" | "mergedInto" | "reason" };

/** 表达草稿记录状态，确认是否通过仍以 Python 的 issues 为准。 */
export type Review1DecisionStatus = "missing" | "keep" | "merge" | "drop" | "ambiguous";
