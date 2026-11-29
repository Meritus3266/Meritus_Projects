from datetime import datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from app.schemas.reports import ReportListQuery, ReportSearch


def build_rpc_params(
    filters: ReportListQuery, tz_name: str, report_id: UUID | None = None
) -> dict:
    """Translate API filters into get_visible_reports parameters.

    Dates are calendar days in the organisation's timezone. The end date is
    inclusive, so the database receives the start of the following day.
    """
    tz = ZoneInfo(tz_name)
    params: dict = {"p_limit": filters.limit, "p_offset": filters.offset}

    if report_id is not None:
        params["p_report_id"] = str(report_id)
    if filters.category_id is not None:
        params["p_category_id"] = str(filters.category_id)
    if filters.agent_id is not None:
        params["p_agent_id"] = str(filters.agent_id)
    if filters.sentiment is not None:
        params["p_sentiment"] = filters.sentiment
    if filters.start_date is not None:
        params["p_start"] = datetime.combine(filters.start_date, time.min, tz).isoformat()
    if filters.end_date is not None:
        end = datetime.combine(filters.end_date + timedelta(days=1), time.min, tz)
        params["p_end"] = end.isoformat()

    if isinstance(filters, ReportSearch):
        if filters.search is not None:
            params["p_search"] = filters.search
        if filters.phone is not None:
            params["p_phone_query"] = filters.phone

    return params
