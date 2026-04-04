import Link from "next/link";

export default function TermsPage() {
  return (
    <div className="min-h-screen bg-[#0a0a0f] text-gray-100">
      <nav className="border-b border-white/5 py-4 px-6">
        <div className="max-w-3xl mx-auto flex items-center justify-between">
          <Link href="/" className="flex items-center gap-2 font-bold">
            <div className="w-7 h-7 rounded-lg bg-gradient-to-br from-blue-500 to-violet-600 flex items-center justify-center text-white text-xs font-bold">T</div>
            TradeLens
          </Link>
          <Link href="/" className="text-sm text-gray-400 hover:text-white">← Back</Link>
        </div>
      </nav>

      <main className="max-w-3xl mx-auto px-6 py-16">
        <h1 className="text-3xl font-bold mb-2">Terms of Service</h1>
        <p className="text-sm text-gray-500 mb-10">Last updated: {new Date().toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" })}</p>

        <div className="space-y-8 text-sm text-gray-300 leading-relaxed">
          <section>
            <h2 className="text-lg font-semibold text-white mb-3">1. Acceptance of Terms</h2>
            <p>By accessing or using TradeLens (&quot;the Service&quot;), you agree to be bound by these Terms of Service. If you do not agree, do not use the Service.</p>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-white mb-3">2. Description of Service</h2>
            <p>TradeLens is a trading journal and analytics platform. It allows you to:</p>
            <ul className="list-disc pl-6 space-y-2 mt-3">
              <li>Automatically sync trades from MetaTrader 5 and Bybit Exchange accounts.</li>
              <li>Manually log and categorize trades.</li>
              <li>Analyze trading performance through charts, statistics, and simulations.</li>
              <li>Keep a trading journal with text, images, and mood tracking.</li>
              <li>Set goals, define rules, and track compliance.</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-white mb-3">3. Account Registration</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li>You must provide accurate and complete information when creating an account.</li>
              <li>You are responsible for maintaining the security of your account credentials.</li>
              <li>You must be at least 18 years old to use the Service.</li>
              <li>One person may not maintain more than one free account.</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-white mb-3">4. Subscriptions & Payments</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li>TradeLens offers Free, Gold, and Max subscription tiers.</li>
              <li>Paid subscriptions are billed monthly or annually. Prices are displayed on the pricing page.</li>
              <li>You may cancel your subscription at any time. Access continues until the end of the current billing period.</li>
              <li>Refunds are handled on a case-by-case basis within 14 days of purchase.</li>
              <li>We reserve the right to change pricing with 30 days notice.</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-white mb-3">5. Acceptable Use</h2>
            <p>You agree not to:</p>
            <ul className="list-disc pl-6 space-y-2 mt-3">
              <li>Use the Service for any illegal purpose.</li>
              <li>Attempt to gain unauthorized access to other users&apos; accounts or data.</li>
              <li>Reverse engineer, decompile, or disassemble any part of the Service.</li>
              <li>Use automated tools to scrape or overload the Service.</li>
              <li>Upload malicious content, viruses, or harmful code.</li>
              <li>Resell or redistribute access to the Service without permission.</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-white mb-3">6. Your Data</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li>You retain ownership of all data you enter into TradeLens.</li>
              <li>You can export all your data at any time using the built-in backup feature.</li>
              <li>We do not sell, share, or monetize your trading data.</li>
              <li>See our <Link href="/privacy" className="text-blue-400 hover:underline">Privacy Policy</Link> for details on data handling.</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-white mb-3">7. Disclaimer</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li><strong>TradeLens is not financial advice.</strong> The Service provides tools for tracking and analyzing trades. It does not recommend trades, strategies, or investments.</li>
              <li>Past performance metrics shown in the Service do not guarantee future results.</li>
              <li>You are solely responsible for your trading decisions.</li>
              <li>TradeLens is not a broker, financial advisor, or money manager.</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-white mb-3">8. Service Availability</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li>We strive for high availability but do not guarantee 100% uptime.</li>
              <li>The Service may be temporarily unavailable for maintenance, updates, or due to circumstances beyond our control.</li>
              <li>We are not liable for any trading losses resulting from Service downtime.</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-white mb-3">9. Limitation of Liability</h2>
            <p>To the maximum extent permitted by law, TradeLens and its creators shall not be liable for any indirect, incidental, special, consequential, or punitive damages, including but not limited to loss of profits, data, or trading capital, arising from your use of the Service.</p>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-white mb-3">10. Termination</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li>You may delete your account at any time.</li>
              <li>We may suspend or terminate accounts that violate these Terms.</li>
              <li>Upon termination, your data will be deleted per our retention policy (see Privacy Policy).</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-white mb-3">11. Changes to Terms</h2>
            <p>We may update these Terms from time to time. Material changes will be communicated through the application or via email. Continued use of the Service after changes constitutes acceptance of the updated Terms.</p>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-white mb-3">12. Contact</h2>
            <p>For questions about these Terms, contact us at <a href="mailto:support@tradelens.app" className="text-blue-400 hover:underline">support@tradelens.app</a>.</p>
          </section>
        </div>
      </main>
    </div>
  );
}
