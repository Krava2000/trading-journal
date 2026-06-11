import type { MDXComponents as MDXComponentsType } from "mdx/types";

const CYR: Record<string, string> = {
  а:"a",б:"b",в:"v",г:"g",д:"d",е:"e",ё:"yo",ж:"zh",з:"z",и:"i",й:"j",к:"k",
  л:"l",м:"m",н:"n",о:"o",п:"p",р:"r",с:"s",т:"t",у:"u",ф:"f",х:"h",ц:"ts",
  ч:"ch",ш:"sh",щ:"shch",ъ:"",ы:"y",ь:"",э:"e",ю:"yu",я:"ya",
};

export function slugify(text: string): string {
  return text
    .toLowerCase()
    .split("")
    .map((ch) => CYR[ch] ?? ch)
    .join("")
    .replace(/\s+/g, "-")
    .replace(/[^\w-]/g, "")
    .replace(/-+/g, "-")
    .replace(/^-|-$/g, "");
}

export const mdxComponents: MDXComponentsType = {
  h2: (props) => (
    <h2
      id={typeof props.children === "string" ? slugify(props.children) : undefined}
      className="text-2xl font-bold text-gray-900 dark:text-white mt-10 mb-4 scroll-mt-24"
      {...props}
    />
  ),
  h3: (props) => (
    <h3 className="text-xl font-bold text-gray-900 dark:text-white mt-8 mb-3 scroll-mt-24" {...props} />
  ),
  p: (props) => (
    <p className="text-base text-gray-700 dark:text-gray-300 leading-[1.8] mb-4" {...props} />
  ),
  ul: (props) => (
    <ul className="list-disc pl-6 space-y-2 text-gray-700 dark:text-gray-300 mb-4" {...props} />
  ),
  ol: (props) => (
    <ol className="list-decimal pl-6 space-y-2 text-gray-700 dark:text-gray-300 mb-4" {...props} />
  ),
  li: (props) => (
    <li className="leading-[1.8]" {...props} />
  ),
  a: (props) => (
    <a
      className="text-blue-600 dark:text-blue-400 hover:underline"
      target={props.href?.startsWith("http") ? "_blank" : undefined}
      rel={props.href?.startsWith("http") ? "noopener noreferrer" : undefined}
      {...props}
    />
  ),
  strong: (props) => (
    <strong className="font-semibold text-gray-900 dark:text-white" {...props} />
  ),
  blockquote: (props) => (
    <blockquote className="border-l-2 border-blue-500/50 pl-4 py-1 my-4 text-gray-600 dark:text-gray-400 italic" {...props} />
  ),
  code: (props) => (
    <code className="bg-gray-900/[0.06] text-gray-800 dark:bg-white/5 dark:text-gray-200 rounded px-1.5 py-0.5 text-sm font-mono" {...props} />
  ),
  pre: (props) => (
    <pre className="bg-gray-900/[0.04] dark:bg-white/5 rounded-xl p-4 overflow-x-auto mb-4 text-sm" {...props} />
  ),
  img: (props) => (
    // eslint-disable-next-line @next/next/no-img-element
    <img className="rounded-xl border border-gray-200 dark:border-white/10 w-full my-6" alt={props.alt ?? ""} {...props} />
  ),
  hr: () => (
    <hr className="border-gray-200 dark:border-white/10 my-8" />
  ),
  table: (props) => (
    <div className="overflow-x-auto mb-6">
      <table className="w-full text-sm border-collapse" {...props} />
    </div>
  ),
  thead: (props) => (
    <thead className="border-b border-gray-300 dark:border-white/10" {...props} />
  ),
  th: (props) => (
    <th className="text-left text-gray-900 dark:text-white font-semibold py-2 px-3" {...props} />
  ),
  td: (props) => (
    <td className="text-gray-700 dark:text-gray-300 py-2 px-3 border-b border-gray-200 dark:border-white/5" {...props} />
  ),
};
