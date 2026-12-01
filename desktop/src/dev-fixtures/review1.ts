import type { ProjectSummary, Review1Snapshot, SourceSnapshot } from "../../shared/contracts";
import type { PointCard } from "../../shared/read-models";

const chapterTitles = ["停航通告", "没有寄件人的信", "旧灯塔", "修表匠", "逆行的渡船", "海图背面"];

export function fixtureSource(project: ProjectSummary): SourceSnapshot {
  return { chapters: Array.from({ length: project.chapterCount }, (_, index) => ({
    chapter: index + 1, title: chapterTitles[index % chapterTitles.length],
    paragraphs: [
      `港务局的通告贴在售票厅侧面，第 ${index + 1} 次潮汐记录被人用红笔圈起。`,
      "岑雾站在告示前读完最后一行，身后那班去往北屿的客轮没有拉响汽笛。",
      "她把没有寄出的船票折回信封，听见有人叫出了父亲失踪前用过的名字。",
      "修表铺的灯光从雨幕里透出来，阿铎低头擦拭一把旧钥匙。",
    ].map((text, paragraph) => ({ index: paragraph + 1, text })),
  })) };
}

export function fixtureReview1(project: ProjectSummary): Review1Snapshot {
  const source = fixtureSource(project);
  const chapters = source.chapters.map(chapter => {
    const makePoint = (suffix: string, summary: string, decisionStatus: PointCard["decisionStatus"]): PointCard => ({
      plotPointId: `P${String(chapter.chapter).padStart(2, "0")}-${suffix}`, summary, paragraphs: [1, 2],
      paragraphText: chapter.paragraphs.slice(0, 2).map(item => `第 ${item.index} 段　${item.text}`).join("\n"),
      importance: chapter.chapter % 3 === 0 ? "supporting" : "core", characters: ["岑雾"],
      location: chapter.chapter % 2 ? "雾港售票厅" : "旧灯塔", decisionStatus,
    });
    const main = makePoint("01", chapter.chapter === 1 ? "停航与旧名字同时出现" : `${chapter.title}留下新的线索`,
      chapter.chapter === 2 ? "missing" : "keep");
    if (chapter.chapter === 2) return { chapter: chapter.chapter, title: chapter.title,
      summary: `${chapter.title}引出新的潮汐线索，岑雾继续追查父亲留下的往事。`,
      points: [main, makePoint("02", "重复寻找修表铺的过程", "merge")] };
    if (chapter.chapter === 3) return { chapter: chapter.chapter, title: chapter.title,
      summary: `${chapter.title}引出新的潮汐线索，岑雾继续追查父亲留下的往事。`,
      points: [main, makePoint("02", "与主线无关的天气闲笔", "ambiguous")] };
    return { chapter: chapter.chapter, title: chapter.title,
      summary: chapter.chapter === 1 ? "北屿航线突然停航，岑雾被迫留在雾港，并听见父亲失踪前的旧名字。"
        : `${chapter.title}引出新的潮汐线索，岑雾继续追查父亲留下的往事。`, points: [main] };
  });
  const episodeTitles = ["停航", "无名来信", "灯塔回声", "修表匠", "逆行", "海图背面"];
  return {
    readOnly: project.readOnly, chapters,
    characters: [
      { card: { characterId: "C01", name: "岑雾", aliases: ["小岑"], role: "protagonist",
        appearance: "二十七八岁，短发常被海风吹乱；右手虎口有一道旧灼伤，眼睛颜色很深。", appearanceBasis: "from_text",
        defaultOutfit: "洗旧的黑灰雨衣，袖口磨白，帆布挎包，一条酒红色羊毛围巾。", outfitBasis: "from_text",
        personality: "克制，观察细致；面对父亲的话题会回避。" },
        unsupported: { appearance: ["眼睛颜色很深"], defaultOutfit: ["酒红色羊毛围巾"] },
        excerpts: ["第 1 章第 2 段：她抬手压住短发，虎口那道疤在灯下泛白。"] },
      { card: { characterId: "C02", name: "阿铎", aliases: [], role: "supporting",
        appearance: "身形清瘦，总爱低头擦手表。", appearanceBasis: "from_text",
        defaultOutfit: "深色工作服，胸前插着两把精密螺丝刀。", outfitBasis: "from_text", personality: "耐心，话少。" },
        unsupported: {}, excerpts: ["第 1 章第 4 段：阿铎低头擦拭一把旧钥匙。"] },
    ],
    locations: [{ card: { locationId: "L01", name: "雾港售票厅", aliases: ["旧售票厅"],
      description: "临海的老旧售票厅，墙面受潮，停航通告常被海风掀起。", descriptionBasis: "from_text" },
      unsupported: {}, excerpts: ["第 1 章第 1 段：港务局的通告贴在售票厅侧面。"] }],
    episodes: Array.from({ length: project.episodeCount ?? 3 }, (_, index) => ({
      episodeId: `E${String(index + 1).padStart(2, "0")}`, title: episodeTitles[index % episodeTitles.length],
      synopsis: "岑雾沿着潮汐记录追查旧名字的来历，新的线索把她引向父亲曾经停留的地方。",
      hook: index % 2 ? "灯塔里传来父亲的口哨。" : "信中封着一小段会呼吸的海。",
      plotPointIds: [chapters[index % chapters.length].points[0].plotPointId], estimatedSec: 78 + index % 3 * 4,
    })),
    dropped: [
      { plotPointId: "P02-02", summary: "重复寻找修表铺的过程", decision: "merge", mergedInto: "P01-01",
        reason: "与已有的寻找过程合并，避免重复铺垫。" },
      { plotPointId: "P03-02", summary: "与主线无关的天气闲笔", decision: "drop", mergedInto: null, reason: "不影响后续线索。" },
    ],
    issues: [
      { code: "unsupported", where: "characters.C01.defaultOutfit", message: "岑雾的默认服饰中，“酒红色羊毛围巾”没有原文出处。",
        target: { section: "characters", characterId: "C01", field: "defaultOutfit" } },
      { code: "unsupported", where: "characters.C01.appearance", message: "岑雾的外貌中，“眼睛颜色很深”没有原文出处。",
        target: { section: "characters", characterId: "C01", field: "appearance" } },
    ],
    warnings: ["部分剧集的预计时长接近目标范围上限，请结合分集节奏复核。"],
  };
}
