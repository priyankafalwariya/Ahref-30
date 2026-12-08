"""Thin wrapper around the Google Search Console API."""
import json
import os
from datetime import date, timedelta

SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]


def get_service(cfg):
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    raw = os.environ.get("GSC_CREDENTIALS_JSON")
    if raw:
        creds = service_account.Credentials.from_service_account_info(json.loads(raw), scopes=SCOPES)
    else:
        creds = service_account.Credentials.from_service_account_file(
            cfg["gsc"]["credentials_file"], scopes=SCOPES)
    return build("searchconsole", "v1", credentials=creds, cache_discovery=False)


def date_window(days, end_offset=3):
    """Search Console data lags ~2-3 days, so windows end a few days ago."""
    end = date.today() - timedelta(days=end_offset)
    return end - timedelta(days=days - 1), end


def query(service, prop, start, end, dimensions, row_limit=25000, max_rows=200000):
    rows, start_row = [], 0
    while True:
        body = {"startDate": start.isoformat(), "endDate": end.isoformat(),
                "dimensions": dimensions, "rowLimit": row_limit, "startRow": start_row}
        resp = service.searchanalytics().query(siteUrl=prop, body=body).execute()
        batch = resp.get("rows", [])
        for r in batch:
            rec = dict(zip(dimensions, r.get("keys", [])))
            rec.update(clicks=r["clicks"], impressions=r["impressions"],
                       ctr=r["ctr"], position=r["position"])
            rows.append(rec)
        if len(batch) < row_limit or len(rows) >= max_rows:
            return rows
        start_row += row_limit
