# TradeLens — Launch Checklist

## Business Logic (Critical)

- [ ] **Subscription system (tiers)**
  - Model `Subscription` in DB (user_id, plan, status, expires_at)
  - Plan limits: Free (1 account, basic analytics), Gold (3 accounts, full analytics), Max (unlimited)
  - Middleware to check feature access per plan

- [ ] **Payments**
  - Stripe / LemonSqueezy / NOWPayments integration
  - Webhook for payment processing
  - Billing page in dashboard (current plan, history, cancel)

## Infrastructure (Critical)

- [ ] **Domain & DNS**
  - Buy domain (tradelens.app or similar)
  - Configure DNS records

- [ ] **Server + Deploy**
  - VPS (Hetzner/Vultr, ~$10/mo)
  - Docker Compose prod (already have `docker-compose.prod.yml`)
  - Nginx + SSL via Certbot (already have `nginx/nginx.conf`)
  - MT5 terminal on server (Windows VPS or Wine)

- [ ] **Database**
  - PostgreSQL backups (cron + pg_dump)
  - Migrations via Alembic (currently raw ALTER TABLE)

- [ ] **Email**
  - Replace Gmail SMTP with service (SendGrid/Resend) — Gmail limit is 500 emails/day
  - Configure SPF/DKIM/DMARC for domain

## Security (Critical)

- [ ] **CORS**
  - Replace `localhost:3000` with production domain in `main.py`

- [ ] **Environment**
  - Generate new `SECRET_KEY`, `ENCRYPTION_KEY` for production
  - Remove default values

- [ ] **Rate limiting**
  - Currently in-memory — resets on restart. OK for single instance, Redis is better

## Legal

- [ ] **Privacy Policy / Terms**
  - Update contact email (support@tradelens.app)
  - Verify GDPR compliance if targeting EU users

## UX / Polish

- [ ] **SEO**
  - Meta tags, Open Graph for landing page
  - sitemap.xml, robots.txt

- [ ] **PWA** (optional)
  - manifest.json, service worker for mobile

- [ ] **Onboarding**
  - What new user sees after registration (empty dashboard -> hints/tooltips)

- [ ] **Account deletion**
  - "Delete account" button in settings (GDPR requires this)

- [ ] **404 page**
  - Custom error page

## Monitoring (Post-Launch)

- [ ] **Error tracking**
  - Sentry or similar for catching errors

- [ ] **Uptime monitoring**
  - UptimeRobot (free)

---

**Minimum for MVP launch**: Business Logic + Infrastructure + Security sections.
Everything else can be added after first users.
