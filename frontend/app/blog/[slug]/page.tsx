import { notFound } from "next/navigation";
import { getPostBySlug, getAllSlugs, getAllPosts } from "@/lib/blog";
import { MDXRemote } from "next-mdx-remote/rsc";
import remarkGfm from "remark-gfm";
import { mdxComponents } from "@/components/MDXComponents";
import PostFooter from "./PostFooter";
import type { Metadata } from "next";

interface Props {
  params: Promise<{ slug: string }>;
}

export async function generateStaticParams() {
  return getAllSlugs().map((slug) => ({ slug }));
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { slug } = await params;
  const post = getPostBySlug(slug);
  if (!post) return {};

  const url = `https://dnevnik.trade/blog/${slug}`;
  const ogImage = "https://dnevnik.trade/og-default.png";
  return {
    title: `${post.title} | DnevnikTrade`,
    description: post.description,
    keywords: post.keywords,
    alternates: { canonical: url },
    openGraph: {
      title: post.title,
      description: post.description,
      url,
      type: "article",
      locale: "ru_RU",
      siteName: "DnevnikTrade",
      images: [ogImage],
    },
    twitter: {
      card: "summary_large_image",
      title: post.title,
      description: post.description,
      images: [ogImage],
    },
    robots: { index: true, follow: true },
  };
}

export default async function PostPage({ params }: Props) {
  const { slug } = await params;
  const post = getPostBySlug(slug);
  if (!post) notFound();

  const allPosts = getAllPosts();
  const related = post.relatedPosts
    .map((rs) => allPosts.find((p) => p.slug === rs))
    .filter(Boolean) as typeof allPosts;

  const jsonLd = {
    "@context": "https://schema.org",
    "@type": "Article",
    headline: post.title,
    description: post.description,
    inLanguage: "ru",
    url: `https://dnevnik.trade/blog/${slug}`,
    image: ["https://dnevnik.trade/og-default.png"],
    author: {
      "@type": "Organization",
      name: "DnevnikTrade",
      url: "https://dnevnik.trade",
    },
    publisher: {
      "@type": "Organization",
      name: "DnevnikTrade",
      url: "https://dnevnik.trade",
      logo: {
        "@type": "ImageObject",
        url: "https://dnevnik.trade/icon.svg",
      },
    },
    mainEntityOfPage: {
      "@type": "WebPage",
      "@id": `https://dnevnik.trade/blog/${slug}`,
    },
  };

  const breadcrumbJsonLd = {
    "@context": "https://schema.org",
    "@type": "BreadcrumbList",
    itemListElement: [
      { "@type": "ListItem", position: 1, name: "Главная", item: "https://dnevnik.trade" },
      { "@type": "ListItem", position: 2, name: "Блог", item: "https://dnevnik.trade/blog" },
      { "@type": "ListItem", position: 3, name: post.title, item: `https://dnevnik.trade/blog/${slug}` },
    ],
  };

  const faqJsonLd = post.faqs.length > 0 ? {
    "@context": "https://schema.org",
    "@type": "FAQPage",
    mainEntity: post.faqs.map((f) => ({
      "@type": "Question",
      name: f.question,
      acceptedAnswer: {
        "@type": "Answer",
        text: f.answer,
      },
    })),
  } : null;

  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd) }}
      />
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(breadcrumbJsonLd) }}
      />
      {faqJsonLd && (
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: JSON.stringify(faqJsonLd) }}
        />
      )}
      <article className="py-16 px-6">
        <div className="max-w-[720px] mx-auto">
          {/* Header */}
          <div className="mb-10">
            <div className="flex items-center gap-3 mb-4">
              <span className="text-xs font-medium px-2.5 py-0.5 rounded-full border bg-blue-500/10 text-blue-400 border-blue-500/20">
                {post.category}
              </span>
              <span className="text-xs text-gray-500">
                {post.readingTime} мин чтения
              </span>
            </div>
            <h1 className="text-3xl md:text-4xl font-bold leading-tight">
              {post.title}
            </h1>
          </div>

          {/* TL;DR callout */}
          {post.tldr && (
            <div className="mb-10 border-l-4 border-blue-500 bg-blue-500/5 pl-4 py-3 pr-4 rounded-r">
              <div className="text-xs font-semibold uppercase tracking-wider text-blue-400 mb-1.5">
                Кратко
              </div>
              <div className="text-base text-gray-200 leading-relaxed">
                {post.tldr}
              </div>
            </div>
          )}

          {/* MDX Content */}
          <div>
            <MDXRemote source={post.content} components={mdxComponents} options={{ mdxOptions: { remarkPlugins: [remarkGfm] } }} />
          </div>

          {/* CTA + Related (client component for i18n) */}
          <PostFooter relatedPosts={related} />
        </div>
      </article>
    </>
  );
}
