# Arzaan Brothers Challan App — Supabase + Render

This package uses Supabase PostgreSQL for shared cloud data and Render's free web service for the app server. It does not include your database password or app login password.

## Before deploying
- Your Supabase project must contain `public.challans` and `public.parties` with the columns created in the setup SQL.
- Use the Supabase **Session pooler** connection URI. Do not use the direct IPv6 connection.
- Keep the complete connection URI private. Never put it in HTML, GitHub, or chat.
- Render free web services may sleep when idle and have usage limits. Supabase Free also has quotas; keep independent backups.

## Deploy
1. Create a private GitHub repository and upload the *contents* of this folder.
2. In Render, choose **New → Blueprint**, connect the private repository, and apply `render.yaml`.
3. In Render's environment-variable prompt, enter:
   - `DATABASE_URL`: your Supabase Session pooler URI, with your database password inserted locally.
   - `CHALLAN_USER`: the username you want to use to sign in to the challan app.
   - `CHALLAN_PASSWORD`: a strong app login password (different from the Supabase database password).
4. Wait for deployment. Open the Render URL and sign in with `CHALLAN_USER` and `CHALLAN_PASSWORD`.
5. Check `/api/health` on the Render URL. It should report `ok: true` and `database: connected`.
6. Create a test challan, then open the app on another device and verify that the same data appears.

## Security
- `DATABASE_URL` is a server-side secret. Do not commit it to GitHub or place it in browser-side HTML.
- The browser never receives database credentials.
- Keep independent exports/backups of important challan records.
