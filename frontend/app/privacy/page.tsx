import Link from "next/link";

export default function PrivacyPage() {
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
        <h1 className="text-3xl font-bold mb-2">Privacy Policy</h1>
        <p className="text-sm text-gray-500 mb-10">Last updated: {new Date().toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" })}</p>

        <div className="space-y-8 text-sm text-gray-300 leading-relaxed">
          <section>
            <h2 className="text-lg font-semibold text-white mb-3">1. Information We Collect</h2>
            <p className="mb-3">When you use TradeLens, we collect the following information:</p>
            <ul className="list-disc pl-6 space-y-2">
              <li><strong>Account information:</strong> Email address, username, and password (hashed with bcrypt — we never store plain text passwords).</li>
              <li><strong>Trading data:</strong> Trades synced from your MetaTrader 5 or Bybit accounts, including symbol, entry/exit prices, lot sizes, profit/loss, timestamps, and any notes or classifications you add.</li>
              <li><strong>Journal entries:</strong> Text content, mood ratings, and any images you upload to your trading journal.</li>
              <li><strong>MT5/Bybit credentials:</strong> MT5 login, password, and server; Bybit API keys. These are encrypted with Fernet symmetric encryption at rest and never exposed in API responses.</li>
              <li><strong>Usage data:</strong> We may collect basic analytics such as pages visited, feature usage, and error logs to improve the service.</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-white mb-3">2. How We Use Your Information</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li>To provide the trading journal service — syncing trades, computing analytics, and displaying your data.</li>
              <li>To authenticate you and secure your account.</li>
              <li>To improve the product and fix bugs.</li>
              <li>To send important service updates (e.g., security alerts, planned maintenance). We do not send marketing emails without your consent.</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-white mb-3">3. Data Security</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li>Passwords are hashed with <strong>bcrypt</strong> before storage.</li>
              <li>Broker credentials (MT5 password, Bybit API keys) are encrypted with <strong>Fernet (AES-128-CBC)</strong> at rest.</li>
              <li>Authentication uses <strong>httpOnly secure cookies</strong> — tokens are not accessible to JavaScript and cannot be stolen via XSS.</li>
              <li>All API communication should use <strong>HTTPS</strong> in production.</li>
              <li>Login endpoints are protected with <strong>rate limiting</strong> (5 attempts per 5 minutes per IP).</li>
              <li>We do not share, sell, or transfer your data to third parties.</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-white mb-3">4. Data Retention & Deletion</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li>Your data is retained for as long as your account is active.</li>
              <li>You can <strong>export all your data</strong> at any time as a ZIP file (trades, journal, images, settings).</li>
              <li>You can request complete account deletion by contacting support. All data including trades, journal entries, images, and account credentials will be permanently deleted.</li>
              <li>Backups may be retained for up to 30 days after deletion for disaster recovery purposes.</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-white mb-3">5. Third-Party Services</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li><strong>Google OAuth:</strong> If you sign in with Google, we receive your email and name from Google. We do not access your Google data beyond authentication.</li>
              <li><strong>MetaTrader 5:</strong> We connect to your MT5 broker&apos;s server to sync trades. Your MT5 credentials are encrypted and used solely for trade synchronization.</li>
              <li><strong>Bybit:</strong> We use your API keys to fetch trade history from Bybit Exchange. Keys are encrypted at rest and have read-only access.</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-white mb-3">6. Cookies</h2>
            <p>We use a single <strong>httpOnly cookie</strong> for authentication (session management). We do not use tracking cookies, advertising cookies, or third-party analytics cookies.</p>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-white mb-3">7. Your Rights</h2>
            <ul className="list-disc pl-6 space-y-2">
              <li><strong>Access:</strong> You can view all your data within the application.</li>
              <li><strong>Export:</strong> Full data export is available at any time (ZIP with all trades, journal, images).</li>
              <li><strong>Deletion:</strong> You may request complete account deletion.</li>
              <li><strong>Correction:</strong> You can edit your trades, journal entries, and account settings at any time.</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-white mb-3">8. Changes to This Policy</h2>
            <p>We may update this Privacy Policy from time to time. We will notify you of significant changes by posting a notice within the application. Continued use after changes constitutes acceptance.</p>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-white mb-3">9. Contact</h2>
            <p>If you have questions about this Privacy Policy or your data, contact us at <a href="mailto:support@tradelens.app" className="text-blue-400 hover:underline">support@tradelens.app</a>.</p>
          </section>
        </div>
      </main>
    </div>
  );
}
