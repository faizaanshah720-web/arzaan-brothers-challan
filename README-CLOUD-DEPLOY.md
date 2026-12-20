# Arzaan Brothers Challan App — Cloud deployment package

This package is prepared for Render with HTTPS, a persistent disk for the SQLite database, and environment-based login credentials.

## Important
- This is a deployment-ready package, **not yet a live website**.
- A Render account and your authorization are required to publish it.
- The included Render configuration uses a paid Starter web service and a 1 GB persistent disk so challan records survive restarts/redeploys. Confirm current pricing in Render before creating the service.
- Do not upload your local `server-credentials.json`, `LOGIN-DETAILS.txt`, or local SQLite database to a public Git repository.

## Deploy
1. Create/sign in to Render and connect a GitHub account.
2. Create a **private** GitHub repository and upload the contents of this folder.
3. In Render choose **New → Blueprint**, connect that private repository, and apply `render.yaml`.
4. When prompted, set `CHALLAN_USER` and a strong unique `CHALLAN_PASSWORD` (at least 16 characters). Do not share these in chat.
5. Wait for deployment. Open the generated `https://...onrender.com` address and sign in.
6. Test creating a sample challan, then sign in from another device/browser and confirm it syncs.

## Existing data
This cloud package intentionally does not include the local database or login files. Before moving real challans, export/backup them from the current app and keep a separate copy. Import/migration should be tested before using the cloud app as the only copy.
