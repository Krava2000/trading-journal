// Inline <script> bodies rendered by the root layout, kept as EXACT string
// constants so proxy.ts can hash them into the Content-Security-Policy
// (`script-src 'sha256-…'`). Under the strict CSP that /dashboard and /admin
// get, an inline script runs only if its text hashes to an allowed value —
// so the text the browser sees and the text we hash must be byte-identical.
// Editing a snippet here updates its hash automatically; editing the layout
// to inline something else would break it (the script would be blocked).

// Applies the saved theme/accent before first paint to avoid a flash.
export const THEME_INIT_SCRIPT =
  "try{const t=JSON.parse(localStorage.getItem('theme')||'{}');" +
  "if(t.state?.theme==='light')document.documentElement.classList.add('light');" +
  "else document.documentElement.classList.add('dark');" +
  "const a=t.state?.accent;if(a&&a!=='blue')document.documentElement.classList.add('accent-'+a);}catch(e){}";

export const YANDEX_METRIKA_ID = 108501900;

export const YANDEX_METRIKA_SCRIPT =
  "(function(m,e,t,r,i,k,a){m[i]=m[i]||function(){(m[i].a=m[i].a||[]).push(arguments)};" +
  "m[i].l=1*new Date();" +
  "for(var j=0;j<document.scripts.length;j++){if(document.scripts[j].src===r){return;}}" +
  "k=e.createElement(t),a=e.getElementsByTagName(t)[0],k.async=1,k.src=r,a.parentNode.insertBefore(k,a)})" +
  `(window,document,'script','https://mc.yandex.ru/metrika/tag.js?id=${YANDEX_METRIKA_ID}','ym');` +
  `ym(${YANDEX_METRIKA_ID},'init',{clickmap:true,trackLinks:true,accurateTrackBounce:true,webvisor:true});`;

// GA4 bootstrap; page_view is sent manually by <Analytics> on route changes.
export function gaConfigScript(gaId: string): string {
  return (
    "window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}" +
    `gtag('js',new Date());gtag('config','${gaId}',{send_page_view:false});`
  );
}

// Every inline snippet the layout may render, for the CSP hash list.
export function inlineScriptsForCsp(gaId: string | undefined): string[] {
  const list = [THEME_INIT_SCRIPT, YANDEX_METRIKA_SCRIPT];
  if (gaId) list.push(gaConfigScript(gaId));
  return list;
}
