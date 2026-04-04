#!/bin/bash
# Get initial SSL certificate from Let's Encrypt
# Usage: DOMAIN=yourdomain.com EMAIL=you@email.com ./ssl/init-ssl.sh

set -e

if [ -z "$DOMAIN" ] || [ -z "$EMAIL" ]; then
  echo "Usage: DOMAIN=yourdomain.com EMAIL=you@email.com ./ssl/init-ssl.sh"
  exit 1
fi

echo "Getting SSL certificate for $DOMAIN..."

# Start nginx with HTTP only for ACME challenge
docker compose -f docker-compose.prod.yml run --rm certbot certonly \
  --webroot \
  --webroot-path=/var/www/certbot \
  --email "$EMAIL" \
  --agree-tos \
  --no-eff-email \
  -d "$DOMAIN"

# Copy certs to ssl dir
cp /etc/letsencrypt/live/$DOMAIN/fullchain.pem ssl/fullchain.pem
cp /etc/letsencrypt/live/$DOMAIN/privkey.pem ssl/privkey.pem

echo "SSL certificate obtained! Now run: docker compose -f docker-compose.prod.yml up -d"
