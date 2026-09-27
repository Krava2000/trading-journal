import { parsePost } from "@/lib/blog";

// Shaped like content/blog/*.mdx: frontmatter, body, a `## Частые вопросы`
// section of `###` questions.
const FRONTMATTER = ["---", 'title: "Как побороть тильт"', "date: 2026-09-01", "---", ""];

const FAQ_SECTION = [
  "## Частые вопросы",
  "",
  "### Что такое тильт?",
  "",
  "Состояние, в котором **эмоции** управляют решениями.",
  "",
  "### Как его заметить?",
  "",
  "По [дневнику](/blog/kak-vesti-torgovyj-dnevnik): серия сделок подряд после убытка.",
];

const FAQS = [
  { question: "Что такое тильт?", answer: "Состояние, в котором эмоции управляют решениями." },
  { question: "Как его заметить?", answer: "По дневнику: серия сделок подряд после убытка." },
];

const CTA = [
  "Зарегистрируйтесь в [DnevnikTrade](https://dnevnik.trade/register) бесплатно.",
  "",
  "Если вырастете из Free — Pro за $10.75/мес.",
];

const mdx = (...blocks: string[][]) => blocks.flat().join("\n") + "\n";

describe("parsePost FAQ extraction", () => {
  const source = mdx(FRONTMATTER, ["Вступление.", ""], FAQ_SECTION, ["", "## Что в итоге", "", "Итог."]);

  it("extracts the ### Q&A pairs up to the next H2", () => {
    expect(parsePost("tilt", source).faqs).toEqual(FAQS);
  });

  it("parses a CRLF checkout (git autocrlf on Windows) exactly like LF", () => {
    const crlf = parsePost("tilt", source.replace(/\n/g, "\r\n"));
    expect(crlf.faqs).toEqual(FAQS);
    expect(crlf).toEqual(parsePost("tilt", source));
  });

  it.each(["---", "***", "___", "- - -", "-----"])(
    "ends an FAQ that closes the post at a %s break, keeping the CTA out of the last answer",
    (hr) => {
      const post = parsePost("tilt", mdx(FRONTMATTER, FAQ_SECTION, ["", hr, ""], CTA));
      expect(post.faqs).toEqual(FAQS);
    },
  );

  it("does not take a table delimiter row in an answer for a break", () => {
    const table = ["", "Метрика | Значение", "--- | ---", "Winrate | 55%"];
    const post = parsePost("tilt", mdx(FRONTMATTER, FAQ_SECTION, table));
    expect(post.faqs).toHaveLength(2);
    expect(post.faqs[1].answer).toContain("Winrate | 55%");
  });

  it("accepts an FAQ heading that goes on after the phrase", () => {
    const heading = ["## FAQ — частые вопросы про симулятор торговли"];
    const post = parsePost("tilt", mdx(heading, FAQ_SECTION.slice(1), ["", "## Что в итоге"]));
    expect(post.faqs).toEqual(FAQS);
  });

  it("ignores H2s that merely mention questions", () => {
    const h2 = ["## Какие вопросы задавать ИИ-ментору", "", "### Что спросить?", "", "Про сетапы."];
    expect(parsePost("tilt", mdx(h2)).faqs).toEqual([]);
  });

  it("reads bold `**Вопрос?**` lines as questions when the FAQ has no ###", () => {
    const bold = [
      "## FAQ",
      "",
      "**Что такое тильт?**",
      "Состояние, в котором **эмоции** управляют решениями.",
      "",
      "**Как его заметить?**",
      "",
      "По [дневнику](/blog/kak-vesti-torgovyj-dnevnik): серия сделок подряд после убытка.",
    ];
    expect(parsePost("tilt", mdx(bold, ["", "---", ""], CTA)).faqs).toEqual(FAQS);
  });

  it("keeps a bold label that is not a question inside the answer", () => {
    const bold = ["## FAQ", "", "**Что смотреть в дневнике?**", "", "**Плюсы:**", "", "Серии убытков."];
    expect(parsePost("tilt", mdx(bold)).faqs).toEqual([
      { question: "Что смотреть в дневнике?", answer: "Плюсы: Серии убытков." },
    ]);
  });

  it("keeps bold question lines inside ### answers", () => {
    const h3 = ["## Частые вопросы", "", "### Когда делать перерыв?", "", "**А если серия продолжается?**", "", "Закройте терминал."];
    expect(parsePost("tilt", mdx(h3)).faqs).toEqual([
      { question: "Когда делать перерыв?", answer: "А если серия продолжается? Закройте терминал." },
    ]);
  });
});
