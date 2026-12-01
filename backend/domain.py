from datetime import datetime, timedelta, timezone
import re
import unicodedata

KST = timezone(timedelta(hours=9))
PROGRESS = ("saved", "researching", "preparing", "submitted")
CHECKLIST = {"eligibility", "guideline", "document", "submission", "final"}


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def today_kst():
    return datetime.now(KST).date().isoformat()


def identity(value):
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    text = re.sub(r"[\[(]\s*(?:접수\s*)?기간\s*연장\s*[\])]", "", text)
    return re.sub(r"[^\w가-힣]", "", text)


def status_for(start_date, deadline, today=None):
    today = today or today_kst()
    if deadline < today:
        return "closed"
    if start_date and start_date > today:
        return "upcoming"
    return "open"


def effective_deadline(contest):
    return contest.corrected_deadline or contest.deadline


def deadline_correction(contest):
    if contest.corrected_deadline:
        return {"deadline": contest.corrected_deadline, "original_deadline": contest.deadline,
                "evidence_url": contest.deadline_evidence_url}
    return None


def contest_payload(contest):
    deadline = effective_deadline(contest)
    return {**contest.data, "id": contest.id, "deadline": deadline,
            "status_code": status_for(contest.start_date, deadline),
            "deadline_correction": deadline_correction(contest), "last_seen_at": contest.last_seen_at}
