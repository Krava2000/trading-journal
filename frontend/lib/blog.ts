import fs from "fs";
import path from "path";
import matter from "gray-matter";

const CONTENT_DIR = path.join(process.cwd(), "..", "content", "blog");

export interface BlogPost {
  slug: string;
  title: string;
  description: string;
  category: string;
  readingTime: number;
  keywords: string[];
  relatedPosts: string[];
  tldr?: string;
  content: string;
  faqs: FaqItem[];
}

export interface FaqItem {
  question: string;
  answer: string;
}

// Controls display order (newest concept first). Add new slugs at the top.
const POST_ORDER: string[] = [
  "dnevnik-kriptotreidera",
  "dnevnik-na-zolote-xauusd",
  "ai-mentor",
  "simulyator-torgovli",
  "oshibki-na-prop-chellendzhe",
  "sravnenie-prop-firm",
  "dnevnik-dlya-ftmo-challenge",
  "excel-vs-torgovyj-dnevnik",
  "dnevniktrade-vs-tradezella",
  "torgovyj-zhurnal-zachem-nuzhen",
  "ii-v-torgovle-prakticheskoe-rukovodstvo",
  "ii-dnevnik-trejdera-trend-2026",
  "eksport-sdelok-iz-ctrader",
  "luchshij-zhurnal-sdelok-2026",
  "zagruzka-csv-xlsx",
  "ai-analiz-sdelok",
  "eksport-sdelok-iz-mt5",
  "kak-vesti-torgovyj-dnevnik",
];

function stripMarkdown(s: string): string {
  return s
    .replace(/\*\*(.+?)\*\*/g, "$1")
    .replace(/\*(.+?)\*/g, "$1")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/>\s+/g, "")
    .replace(/\n+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function extractFaqs(content: string): FaqItem[] {
  // Split at FAQ section header
  const parts = content.split(
    /^##\s+(?:Частые вопросы|FAQ|Часто задаваемые вопросы|Вопросы и ответы)[ \t]*\n/m
  );
  if (parts.length < 2) return [];

  // Take everything after the FAQ header, then trim at the next H2
  let faqContent = parts[1];
  const nextH2 = faqContent.match(/^##\s+[^#]/m);
  if (nextH2 && nextH2.index !== undefined) {
    faqContent = faqContent.substring(0, nextH2.index);
  }

  // Append a sentinel so the last Q&A is bounded
  faqContent += "\n### __END__\n";

  const qaRegex = /^###\s+(.+?)[ \t]*\n+([\s\S]*?)(?=^###\s+)/gm;
  const items: FaqItem[] = [];
  let m: RegExpExecArray | null;
  while ((m = qaRegex.exec(faqContent)) !== null) {
    const question = m[1].trim();
    if (question === "__END__") continue;
    const answer = stripMarkdown(m[2]);
    if (question && answer) items.push({ question, answer });
  }
  return items;
}

export function getAllPosts(): Omit<BlogPost, "content" | "faqs">[] {
  return POST_ORDER
    .map((slug) => {
      const filePath = path.join(CONTENT_DIR, `${slug}.mdx`);
      if (!fs.existsSync(filePath)) return null;
      const raw = fs.readFileSync(filePath, "utf-8");
      const { data } = matter(raw);
      return {
        slug,
        title: data.title ?? "",
        description: data.description ?? "",
        category: data.category ?? "",
        readingTime: data.readingTime ?? 5,
        keywords: data.keywords ?? [],
        relatedPosts: data.relatedPosts ?? [],
        tldr: data.tldr ?? undefined,
      };
    })
    .filter(Boolean) as Omit<BlogPost, "content" | "faqs">[];
}

export function getPostBySlug(slug: string): BlogPost | null {
  const filePath = path.join(CONTENT_DIR, `${slug}.mdx`);
  if (!fs.existsSync(filePath)) return null;
  const raw = fs.readFileSync(filePath, "utf-8");
  const { data, content } = matter(raw);
  return {
    slug,
    title: data.title ?? "",
    description: data.description ?? "",
    category: data.category ?? "",
    readingTime: data.readingTime ?? 5,
    keywords: data.keywords ?? [],
    relatedPosts: data.relatedPosts ?? [],
    tldr: data.tldr ?? undefined,
    content,
    faqs: extractFaqs(content),
  };
}

export function getAllSlugs(): string[] {
  return POST_ORDER.filter((slug) =>
    fs.existsSync(path.join(CONTENT_DIR, `${slug}.mdx`))
  );
}
