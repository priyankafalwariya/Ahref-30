# SEO Toolkit: an in-house replacement for Ahrefs keyword research, rank tracking and site audits

Runs every Monday at 9:00 IST, posts a summary to Slack, and produces a full HTML report plus CSVs.

| Ahrefs feature | Replaced by | Data source |
|---|---|---|
| Rank Tracker | `rank_tracker.py` | Google Search Console (your real Google data) |
| Keywords Explorer (for your site) | `keyword_research.py` | Search Console + Google autocomplete |
| Site Audit | `site_audit.py` | Crawls your site directly |

Cost: free (Search Console API and GitHub Actions free tier).

## One-time setup (about 20 minutes)

### 1. Give the toolkit read access to Search Console
1. Go to https://console.cloud.google.com, create a project (e.g. "seo-toolkit").
2. **APIs & Services → Library**, search **Google Search Console API**, click **Enable**.
3. **IAM & Admin → Service Accounts → Create service account**. Name it, skip the optional roles.
4. Open the service account → **Keys → Add key → JSON**. A `.json` file downloads. Keep it private.
5. Copy the service account's email (looks like `seo-toolkit@your-project.iam.gserviceaccount.com`).
6. In Search Console → **Settings → Users and permissions → Add user**, paste that email,
   permission **Restricted** (read-only is all it needs).

### 2. Configure
Edit `config.yaml`:
- `site.url` and `site.gsc_property`. The property must match Search Console exactly:
  `sc-domain:yoursite.com` for a domain property, or `https://www.yoursite.com/` for a URL-prefix property.
- `rank_tracking.tracked_keywords`: your priority keywords (copy these from your Ahrefs Rank Tracker).
- `keywords.seeds`: topics you want new keyword ideas for.
- `audit.max_pages`: set above your site's page count for a full crawl.

### 3. Test it on your computer
```bash
pip install -r requirements.txt
# put the downloaded key next to config.yaml as service-account.json
python run_all.py                 # everything
python run_all.py --only audit    # just the audit (no Google setup needed)
```
Open `reports/seo-report-<date>.html`.

### 4. Automate with GitHub Actions
1. Create a **private** GitHub repository and push this folder to it.
   (`.gitignore` keeps the key file out of the repo.)
2. Repo **Settings → Secrets and variables → Actions → New repository secret**:
   - `GSC_CREDENTIALS_JSON`: paste the entire contents of the key file.
   - `SLACK_WEBHOOK_URL` (optional): create one at https://api.slack.com/apps → Incoming Webhooks.
3. **Actions** tab → *Weekly SEO report* → **Run workflow** to test.
   After that it runs automatically every Monday. Change the `cron` line in
   `.github/workflows/seo-report.yml` to change the schedule.
4. The full report is attached to each run (Actions → the run → *Artifacts*); the Slack
   message links to it. Ranking history is saved to `data/history.db` in the repo, so
   tracked-keyword trend lines build up week by week.

## Reading the report
- **Striking distance**: keywords at positions 4–20 with real impressions. Usually your fastest wins.
- **Low CTR**: page-1 rankings clicked far less than typical. Rewrite title and meta description.
- **Cannibalization**: several of your pages competing for one query. Merge or differentiate them.
- **Content gaps**: autocomplete ideas you get no impressions for yet. Candidates for new content.
- **Health score**: share of crawled pages with no errors (same idea as Ahrefs).

## Good to know
- Search Console positions are *average* positions across all searches, and data lags 2–3 days.
  This is Google's own data, so it's more accurate for your site than any third-party estimate.
- Google keeps 16 months of Search Console data; the local history DB keeps weekly snapshots beyond that.
- The autocomplete endpoint is unofficial and can rate-limit; the script backs off automatically.
  Turn off `use_alphabet_expansion` for fewer requests.

## What this does NOT replace
- **Search volume and keyword difficulty for keywords you don't rank for.** Free option: Google
  Ads Keyword Planner (needs a Google Ads account, no spend required). Cheap option: a
  pay-per-use API such as DataForSEO, typically a few dollars a month at this scale.
- **Competitors' rankings and backlinks.** That needs a third-party index.
