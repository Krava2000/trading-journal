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
  content: string;
}

// Controls display order (newest concept first). Add new slugs at the top.
const POST_ORDER: string[] = [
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

export function getAllPosts(): Omit<BlogPost, "content">[] {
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
      };
    })
    .filter(Boolean) as Omit<BlogPost, "content">[];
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
    content,
  };
}

export function getAllSlugs(): string[] {
  return POST_ORDER.filter((slug) =>
    fs.existsSync(path.join(CONTENT_DIR, `${slug}.mdx`))
  );
}
