export { projectId } from "./review1-fixture.mjs";
export const episodeId = "E01";
export const shotId = "E01-S01-K02";
export const values = {
  summary: "作者修改的镜头", shotSize: "medium", cameraAngle: "eye_level",
  cameraMovement: "static", beat: "setup", keyframe: "林生站在车站", action: "抬头望向大门",
  durationSec: 3, characters: [{ characterId: "C01", expression: "平静", posePosition: "画面左侧" }],
  dialogues: ["我回来了。"],
};
export const fieldIssue = {
  code: "placeholder", where: shotId, message: "这里还是【待人工补充】，请补充内容后再确认",
  target: { section: "shot", episodeId, shotId, field: "keyframe" },
};
export const operations = [
  ["editEpisodeShot", [episodeId, shotId, values], `shots/${shotId}/edit`, values],
  ["markShotHandled", [episodeId, shotId], `shots/${shotId}/handled`, undefined],
  ["deleteEpisodeShot", [episodeId, shotId], `shots/${shotId}/delete`, undefined],
  ["approveEpisode", [episodeId], "approve", undefined],
];
export function episodeSnapshot() {
  return {
    available: true, characterNames: { C00: "路人", C01: "林生" }, readOnly: false,
    episodeId, title: "归来", totalSec: 3, shotCount: 1, dialogueChars: 5,
    warnings: ["分镜里的台词和剧本不一致，请核对。"], deleted: ["E01-S01-K01"], legacyWarnings: ["旧作品的提示。"],
    shots: [{
      shot: { ...structuredClone(values), shotId, order: 2, sourceRef: { chapter: 1, paragraphs: [1, 2] },
        lineIds: ["E01-S01-L01"], characters: [{ ...values.characters[0], outfitId: "O01" }],
        dialogues: [{ type: "dialogue", speakerId: "C01", text: values.dialogues[0], emotion: "平静" }],
        status: "draft", issues: [], editedByHuman: true },
      sceneNo: 1, edited: true, needsHuman: false, issues: [], warnings: ["作者修改过台词。"], placeholders: [],
      trace: { lines: [{ lineId: "E01-S01-L01", text: "回来了" }],
        plotPoints: [{ plotPointId: "P01-01", summary: "归来" }],
        paragraphs: [{ chapter: 1, index: 1, text: "车站无人。" }], approximate: false },
    }],
  };
}
