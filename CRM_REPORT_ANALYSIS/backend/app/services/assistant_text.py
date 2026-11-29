"""Fixed wording for every answer. Only numbers the database returned are filled in,
so the assistant cannot misquote or invent a figure."""

from app.services.assistant_exec import Result, ResolvedTime, fmt_date

EXAMPLES = (
    'Try questions such as "How many negative feedback reports did we get this week?", '
    '"Which agents submitted the most reports this month?" or "Show the messages flagged for review."'
)

CLARIFY = {
    "missing_period": "Which period do you mean? For example: today, yesterday, this week, last week, "
                      "this month, the last 7 days, or two dates.",
    "missing_metric": "What would you like me to count? For example: all reports, negative feedback, "
                      "reports per agent, or reports per category.",
    "unclear": "I did not understand that question. " + EXAMPLES,
}

UNSUPPORTED = {
    "forecast": "I can only report what has already been recorded. I cannot predict future figures.",
    "customer_lookup": "I cannot look up individual customers or phone numbers here. Use the report search for that.",
    "modify_data": "I can only read figures. I cannot change, delete or create any records.",
    "off_topic": "I can only answer questions about the recorded reports and their analysis.",
    "other": "I cannot answer that. " + EXAMPLES,
}

COUNT_KEY = {
    "total": "total_reports", "feedback": "feedback_reports", "positive": "positive",
    "negative": "negative", "neutral": "neutral", "pending": "pending",
    "failed": "failed", "review": "review_flagged",
}
NOUN = {
    "total": ("report", "reports"),
    "feedback": ("customer feedback report", "customer feedback reports"),
    "positive": ("positive feedback report", "positive feedback reports"),
    "negative": ("negative feedback report", "negative feedback reports"),
    "neutral": ("neutral feedback report", "neutral feedback reports"),
    "pending": ("feedback report still waiting for analysis", "feedback reports still waiting for analysis"),
    "failed": ("feedback report whose analysis failed", "feedback reports whose analysis failed"),
    "review": ("classified feedback report flagged for review", "classified feedback reports flagged for review"),
}


def cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def plural(n: int, singular: str, many: str | None = None) -> str:
    return f"{n} {singular if n == 1 else (many or singular + 's')}"


def noun(n: int, focus: str | None) -> str:
    singular, many = NOUN[focus or "total"]
    return plural(n, singular, many)


def clarification(reason: str) -> str:
    return CLARIFY.get(reason, CLARIFY["unclear"])


def unsupported(reason: str) -> str:
    return UNSUPPORTED.get(reason, UNSUPPORTED["other"])


def _change_clause(focus: str | None, now_value: int, before: int, change: dict) -> tuple[str, str]:
    """Returns (subject, what happened), for example ('positive feedback reports', 'went up from 3 to 5 (...)')."""
    many = NOUN[focus or "total"][1]
    if now_value == before:
        return many, f"did not change ({before} then and {now_value} now)"
    direction = "up" if now_value > before else "down"
    percent = change["percent"]
    detail = (
        "no percentage is available because the earlier figure was 0"
        if percent is None
        else f"a change of {abs(percent):.1f} percent"
    )
    return many, f"went {direction} from {before} to {now_value} ({detail})"


def _comparison(compare_label: str, foci: list[str | None], counts: dict, previous: dict, change: dict) -> str:
    sentences = []
    for index, focus in enumerate(foci):
        key = COUNT_KEY[focus or "total"]
        subject, what = _change_clause(focus, counts[key], previous[key], change[key])
        if index == 0:
            sentences.append(f"Compared with {compare_label}, {subject} {what}.")
        else:
            sentences.append(f"{cap(subject)} {what}.")
    return " ".join(sentences)


def overview(resolved: ResolvedTime, focus: str | None, compare: bool, result: Result) -> str:
    counts = result.data["counts"]
    feedback = counts["feedback_reports"]
    if focus is None:
        lead = (f"{cap(resolved.label)}: {plural(counts['total_reports'], 'report')} in total, "
                f"of which {feedback} {'is' if feedback == 1 else 'are'} customer feedback.")
    else:
        lead = f"{cap(resolved.label)}: {noun(counts[COUNT_KEY[focus]], focus)}."
    sentences = [lead]

    if feedback and focus in (None, "feedback", "positive", "negative", "neutral", "pending", "failed", "review"):
        sentences.append(
            f"Of the {plural(feedback, 'customer feedback report')}, {counts['positive']} "
            f"{'is' if counts['positive'] == 1 else 'are'} positive, {counts['negative']} negative and "
            f"{counts['neutral']} neutral; {counts['pending']} "
            f"{'is' if counts['pending'] == 1 else 'are'} still waiting for analysis and {counts['failed']} failed."
        )
    if counts["review_flagged"] and focus in ("positive", "negative", "neutral"):
        sentences.append(
            f"{plural(counts['review_flagged'], 'classified report')} "
            f"{'is' if counts['review_flagged'] == 1 else 'are'} flagged for supervisor review."
        )
    if compare:
        foci = ["feedback", "positive", "negative", "neutral"] if focus == "feedback" else [focus]
        sentences.append(
            _comparison(
                resolved.compare_label, foci, counts, result.data["previous_counts"], result.data["change"]
            )
        )
    return " ".join(sentences)


def by_category(resolved: ResolvedTime, result: Result) -> str:
    selected = result.data["selected"]
    if selected:
        n = selected["report_count"]
        return f"{cap(resolved.label)}: {n} {selected['name']} {'report' if n == 1 else 'reports'}."
    parts = "; ".join(f"{c['name']} {c['report_count']}" for c in result.data["categories"])
    return f"Reports by category for {resolved.label}: {parts}. Total: {result.data['total_reports']}."


def by_agent(resolved: ResolvedTime, result: Result) -> str:
    data = result.data
    if result.outcome == "agent_not_found":
        names = ", ".join(data.get("known_agents", [])) or "none yet"
        return f"I could not find an agent with that name. Agents I know: {names}."
    if result.outcome == "agent_ambiguous":
        return f"More than one agent matches that name: {', '.join(data['matches'])}. Which one do you mean?"
    chosen = data["selected"]
    if chosen:
        return (
            f"{cap(resolved.label)}: {chosen['agent_name']} submitted {plural(chosen['total_reports'], 'report')}, "
            f"of which {chosen['feedback_reports']} {'is' if chosen['feedback_reports'] == 1 else 'are'} customer feedback "
            f"({chosen['positive']} positive, {chosen['negative']} negative, {chosen['neutral']} neutral, "
            f"{chosen['pending']} waiting for analysis, {chosen['failed']} failed)."
        )
    if data["total_reports"] == 0:
        return f"No agent submitted any report {resolved.label}."
    top = [a for a in data["agents"] if a["total_reports"] > 0][:5]
    ranking = "; ".join(f"{i}. {a['agent_name']}, {plural(a['total_reports'], 'report')}" for i, a in enumerate(top, 1))
    return (
        f"Agents ranked by reports submitted {resolved.label}: {ranking}. "
        f"In total {plural(data['total_reports'], 'report')} from {plural(data['agent_count'], 'agent')}."
    )


def _bucket_name(bucket: str, day) -> str:
    from datetime import date

    d = date.fromisoformat(day) if isinstance(day, str) else day
    if bucket == "week":
        return f"the week starting {fmt_date(d)}"
    if bucket == "month":
        return f"{d:%B %Y}"
    return fmt_date(d)


def timeseries(resolved: ResolvedTime, focus: str | None, result: Result) -> str:
    bucket, points = result.data["bucket"], result.data["points"]
    key = COUNT_KEY.get(focus or "total", "total_reports")
    if key == "review_flagged":
        key, focus = "total_reports", None
    total = sum(p[key] for p in points)
    if total == 0:
        return f"{cap(resolved.label)}: no {NOUN[focus or 'total'][1]} were recorded."
    best = max(points, key=lambda p: p[key])
    worst = min(points, key=lambda p: p[key])
    return (
        f"{cap(resolved.label)}: {noun(total, focus)} over {plural(len(points), bucket)}. "
        f"Highest: {_bucket_name(bucket, best['bucket_start'])} with {best[key]}. "
        f"Lowest: {_bucket_name(bucket, worst['bucket_start'])} with {worst[key]}."
    )


def queue(resolved: ResolvedTime | None, result: Result) -> str:
    status, total, shown = result.data["status"], result.data["total"], len(result.data["items"])
    where = f" {resolved.label}" if resolved else " across all time"
    verb_one, verb_many = ("is", "are")
    if status == "review":
        subject, tail = "classified feedback report", "flagged for supervisor review"
        none = f"No classified feedback reports are flagged for supervisor review{where}."
    elif status == "failed":
        subject, tail = "feedback report", "marked as failed because their analysis could not be completed"
        none = f"No feedback reports have a failed analysis{where}."
    else:
        subject, tail = "feedback report", "still waiting for analysis"
        none = f"No feedback reports are waiting for analysis{where}."
    if total == 0:
        return none
    text = f"{plural(total, subject)} {verb_one if total == 1 else verb_many} {tail}{where}."
    if shown < total:
        text += f" Showing the newest {shown}."
    return text


def list_messages(resolved: ResolvedTime, sentiment: str | None, category: str | None, result: Result) -> str:
    total, shown = result.data["total"], len(result.data["items"])
    adjective = f"{sentiment.lower()} " if sentiment else ""
    place = f" in the {category} category" if category else ""
    if total == 0:
        return f"{cap(resolved.label)}: no {adjective}reports{place} were found."
    text = f"{cap(resolved.label)}: found {plural(total, adjective + 'report', adjective + 'reports')}{place}."
    if shown < total:
        text += f" Showing the newest {shown}."
    return text
