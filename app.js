const STORAGE_KEY = "contestly-tracker-v1";
const DAY_IN_MS = 1000 * 60 * 60 * 24;
const PAGE_SIZE = 24;

const PROGRESS = {
  saved: { label: "관심 있음", shortLabel: "관심" },
  researching: { label: "자료 조사", shortLabel: "조사" },
  preparing: { label: "제작 중", shortLabel: "제작" },
  submitted: { label: "제출 완료", shortLabel: "제출" },
};

const state = {
  contests: [],
  keyword: "",
  mode: "all",
  sort: "deadline",
  category: "all",
  eligibility: "all",
  deadlineRange: "all",
  source: "all",
  currentPage: 1,
  status: "active",
  apiMode: false,
  serverPage: null,
  boardContests: [],
  facets: null,
  tracker: loadTracker(),
  editingId: null,
};

const elements = {
  list: document.getElementById("list"),
  search: document.getElementById("search"),
  sort: document.getElementById("sort"),
  categoryFilter: document.getElementById("categoryFilter"),
  eligibilityFilter: document.getElementById("eligibilityFilter"),
  deadlineFilter: document.getElementById("deadlineFilter"),
  sourceFilter: document.getElementById("sourceFilter"),
  statusFilter: document.getElementById("statusFilter"),
  sourceUpdateLabel: document.getElementById("sourceUpdateLabel"),
  resetFilters: document.getElementById("resetFilters"),
  resultCount: document.getElementById("resultCount"),
  pagination: document.getElementById("pagination"),
  openCount: document.getElementById("openCount"),
  itCount: document.getElementById("itCount"),
  urgentCount: document.getElementById("urgentCount"),
  savedCount: document.getElementById("savedCount"),
  todayLabel: document.getElementById("todayLabel"),
  filterButtons: [...document.querySelectorAll(".filter-button")],
  challengeBoard: document.getElementById("challengeBoard"),
  savedSummary: document.getElementById("savedSummary"),
  trackerDialog: document.getElementById("trackerDialog"),
  trackerForm: document.getElementById("trackerForm"),
  trackerContestTitle: document.getElementById("trackerContestTitle"),
  trackerProgress: document.getElementById("trackerProgress"),
  trackerNote: document.getElementById("trackerNote"),
  toast: document.getElementById("toast"),
};

function loadTracker() {
  try {
    const value = JSON.parse(localStorage.getItem(STORAGE_KEY));
    return value && typeof value === "object" ? value : {};
  } catch {
    return {};
  }
}

function saveTracker() {
  if (Api.user) return;
  const catalogue = new Map([...state.contests, ...state.boardContests].map((contest) => [contest.id, contest]));
  for (const [id, entry] of Object.entries(state.tracker)) {
    const contest = catalogue.get(id);
    if (!contest) continue;
    const previous = entry.snapshot?.deadline;
    if (previous && contest.deadline && previous !== contest.deadline) {
      entry.deadlineChange = { before: previous, after: contest.deadline };
    }
    entry.snapshot = contest;
  }
  localStorage.setItem(STORAGE_KEY, JSON.stringify(state.tracker));
}

function getContestId(contest) {
  if (contest.id) return String(contest.id);
  try {
    return `legacy-${new URL(contest.link).searchParams.get("contest_pk") || contest.link}`;
  } catch {
    return `legacy-${contest.title}-${contest.deadline}`;
  }
}

function normalizeContest(contest) {
  const legacyCategory = contest.category === "IT" || contest.category === "ETC";
  return {
    ...contest,
    id: getContestId(contest),
    sources: Array.isArray(contest.sources) && contest.sources.length
      ? contest.sources
      : [{ id: getContestId(contest), name: contest.source || "씽굿", url: contest.link }],
    category: legacyCategory ? (contest.category === "IT" ? "IT · 테크" : "기타") : contest.category || "기타",
    category_group: contest.category_group || (contest.category === "IT" ? "IT" : "ETC"),
    eligibility: contest.eligibility || "공고에서 확인",
    award: contest.award || "공고에서 확인",
    status: contest.status || (getDDay(contest.deadline) < 0 ? "접수 종료" : "접수 중"),
  };
}

function migrateTrackerAliases() {
  let changed = false;
  const progressOrder = Object.keys(PROGRESS);
  if (Api.user) return;
  for (const contest of [...state.contests, ...state.boardContests]) {
    for (const alias of contest.aliases || []) {
      if (alias === contest.id || !state.tracker[alias]) continue;
      const oldEntry = state.tracker[alias];
      const current = state.tracker[contest.id];
      if (!current) {
        state.tracker[contest.id] = oldEntry;
      } else {
        if (progressOrder.indexOf(oldEntry.progress) > progressOrder.indexOf(current.progress)) {
          current.progress = oldEntry.progress;
        }
        current.checklist = [...new Set([...(current.checklist || []), ...(oldEntry.checklist || [])])];
        current.note = [...new Set([current.note, oldEntry.note].filter(Boolean))].join("\n\n");
        current.savedAt = [current.savedAt, oldEntry.savedAt].filter(Boolean).sort()[0];
      }
      delete state.tracker[alias];
      changed = true;
    }
  }
  if (changed) saveTracker();
}

function parseDate(dateString) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(dateString))) return new Date(NaN);
  const [year, month, day] = dateString.split("-").map(Number);
  return new Date(Date.UTC(year, month - 1, day));
}

function todayKst() {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date());
  const value = (type) => parts.find((part) => part.type === type).value;
  return `${value("year")}-${value("month")}-${value("day")}`;
}

function getDDay(deadline) {
  return Math.round((parseDate(deadline) - parseDate(todayKst())) / DAY_IN_MS);
}

function getDeadlineInfo(deadline, startDate = "") {
  const dDay = getDDay(deadline);
  if (!Number.isFinite(dDay)) return { label: "미정", status: "closed", statusText: "일정 확인" };
  if (dDay < 0) return { label: "마감", status: "closed", statusText: "접수 종료" };
  if (startDate && startDate > todayKst()) return { label: `D-${dDay}`, status: "upcoming", statusText: "접수 예정" };
  if (dDay === 0) return { label: "D-DAY", status: "urgent", statusText: "오늘 마감" };
  if (dDay <= 7) return { label: `D-${dDay}`, status: "urgent", statusText: "마감 임박" };
  return { label: `D-${dDay}`, status: "open", statusText: "접수 중" };
}

function formatDate(dateString) {
  const date = parseDate(dateString);
  if (Number.isNaN(date.getTime())) return "일정 미정";
  return new Intl.DateTimeFormat("ko-KR", {
    timeZone: "UTC",
    month: "short",
    day: "numeric",
    weekday: "short",
  }).format(date);
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function safeLink(value) {
  try {
    const url = new URL(value);
    return ["http:", "https:"].includes(url.protocol) ? escapeHtml(url.href) : "#";
  } catch {
    return "#";
  }
}

function isSaved(id) {
  return Boolean(state.tracker[id]);
}

function createCard(contest) {
  const deadline = getDeadlineInfo(contest.deadline, contest.start_date);
  const saved = isSaved(contest.id);
  const categoryClass = contest.category_group === "IT" ? "it" : "etc";
  const progress = state.tracker[contest.id]?.progress || "saved";

  return `
    <article class="card" data-contest-id="${escapeHtml(contest.id)}">
      <div class="card-top">
        <span class="category-badge ${categoryClass}" title="${escapeHtml(contest.category)}">${escapeHtml(contest.category)}</span>
        <div class="card-top-actions">
          <span class="status-badge ${deadline.status}">${deadline.statusText}</span>
          <button class="bookmark-button${saved ? " active" : ""}" type="button" data-action="bookmark" aria-pressed="${saved}" aria-label="${escapeHtml(contest.title)} ${saved ? "찜 해제" : "찜하기"}">
            <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M5 3.5h10v14l-5-3-5 3v-14Z"/></svg>
          </button>
        </div>
      </div>
      <h3>${escapeHtml(contest.title)}</h3>
      <p class="organization" title="${escapeHtml(contest.organization)}">
        <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3.5 17V6.5L10 3l6.5 3.5V17M7 17v-3h6v3M7 8h.01M10 8h.01M13 8h.01M7 11h.01M10 11h.01M13 11h.01"/></svg>
        ${escapeHtml(contest.organization || "주최 기관 미정")}
      </p>
      <div class="contest-details">
        <span title="${escapeHtml(contest.eligibility)}">대상 · ${escapeHtml(contest.eligibility)}</span>
        <span title="${escapeHtml(contest.award)}">시상 · ${escapeHtml(contest.award)}</span>
      </div>
      <div class="contest-sources" aria-label="공모전 출처">
        <span>출처</span>
        ${contest.sources.map((source) => `<a href="${safeLink(source.url)}" target="_blank" rel="noopener noreferrer" aria-label="${escapeHtml(source.name)}에서 공고 열기">${escapeHtml(source.name)} ↗</a>`).join("")}
        ${contest.deadline_correction ? `<a href="${safeLink(contest.deadline_correction.evidence_url)}" target="_blank" rel="noopener noreferrer" title="수집 마감일 ${escapeHtml(contest.deadline_correction.original_deadline)}">마감일 정정 근거 ↗</a>` : ""}
        ${state.apiMode ? '<button class="history-button" type="button" data-action="history">변경 이력</button>' : ""}
      </div>
      ${saved ? `
        <button class="progress-chip" type="button" data-action="tracker">
          ${escapeHtml(PROGRESS[progress]?.label || PROGRESS.saved.label)} · 기록 열기
        </button>` : ""}
      <div class="card-footer">
        <div>
          <span class="deadline-label">Deadline</span>
          <span class="deadline-date"><strong class="${deadline.status}">${deadline.label}</strong>${formatDate(contest.deadline)}</span>
        </div>
        <div class="card-links">
          <button class="calendar-button" type="button" data-action="calendar" aria-label="${escapeHtml(contest.title)} 캘린더에 추가">
            <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M4 5.5h12v11H4zM4 8.5h12M7 3v4M13 3v4M7 12h6"/></svg>
          </button>
          <a class="card-link" href="${safeLink(contest.link)}" target="_blank" rel="noopener noreferrer" aria-label="${escapeHtml(contest.title)} 상세 페이지 열기">
            <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M5 15 15 5m0 0H8m7 0v7"/></svg>
          </a>
        </div>
      </div>
    </article>
  `;
}

function matchesEligibility(contest, filter) {
  if (filter === "all") return true;
  const value = contest.eligibility.replaceAll(" ", "");
  const matchers = {
    student: ["대학생", "대학원생"],
    youth: ["청소년", "초등학생", "중학생", "고등학생"],
    adult: ["일반인"],
    anyone: ["누구나", "제한없음", "전국민"],
  };
  return matchers[filter].some((keyword) => value.includes(keyword));
}

function getFilteredContests() {
  const normalizedKeyword = state.keyword.trim().toLocaleLowerCase("ko-KR");
  const range = state.deadlineRange === "all" ? Infinity : Number(state.deadlineRange);

  const catalogue = state.apiMode && state.mode === "saved" && !Api.user ? state.boardContests : state.contests;
  const filtered = catalogue.filter((contest) => {
    const dDay = getDDay(contest.deadline);
    const reception = getDeadlineInfo(contest.deadline, contest.start_date).status;
    const open = reception === "open" || reception === "urgent";
    const matchesStatus = state.status === "all" || (state.status === "active" && dDay >= 0) ||
      (state.status === "open" && open) || (state.status === "upcoming" && reception === "upcoming") ||
      (state.status === "closed" && reception === "closed");
    const matchesMode =
      state.mode === "all" ||
      (state.mode === "it" && contest.category_group === "IT") ||
      (state.mode === "urgent" && open && dDay <= 7) ||
      (state.mode === "saved" && isSaved(contest.id));
    const searchableText = `${contest.title} ${contest.organization} ${contest.category} ${contest.eligibility} ${contest.sources.map((source) => source.name).join(" ")}`.toLocaleLowerCase("ko-KR");
    const matchesCategory = state.category === "all" || contest.category === state.category;
    const matchesDeadline = range === Infinity || (dDay >= 0 && dDay <= range);
    const matchesSource = state.source === "all" || contest.sources.some((source) => source.name === state.source);

    return matchesMode && matchesStatus && matchesSource && matchesCategory && matchesEligibility(contest, state.eligibility) &&
      matchesDeadline && searchableText.includes(normalizedKeyword);
  });

  return filtered.sort((a, b) => {
    if (state.sort === "title") return a.title.localeCompare(b.title, "ko");
    const direction = state.sort === "latest" ? -1 : 1;
    return (parseDate(a.deadline) - parseDate(b.deadline)) * direction;
  });
}

function render() {
  const server = usesServerPage();
  const filtered = server ? state.contests : getFilteredContests();
  const total = server ? state.serverPage?.total || 0 : filtered.length;
  const totalPages = server ? state.serverPage?.pages || 1 : Math.max(1, Math.ceil(total / PAGE_SIZE));
  state.currentPage = Math.min(state.currentPage, totalPages);
  const startIndex = (state.currentPage - 1) * PAGE_SIZE;
  const visible = server ? filtered : filtered.slice(startIndex, startIndex + PAGE_SIZE);
  elements.list.setAttribute("aria-busy", "false");
  elements.resultCount.textContent = total.toLocaleString("ko-KR");

  if (filtered.length === 0) {
    elements.list.innerHTML = `
      <div class="empty-state">
        <svg viewBox="0 0 40 40" aria-hidden="true"><circle cx="18" cy="18" r="11"/><path d="m27 27 7 7M13.5 18h9"/></svg>
        <strong>조건에 맞는 공모전이 없어요</strong>
        <p>${state.mode === "saved" ? "마음에 드는 공모전을 먼저 찜해 보세요." : "검색어나 상세 필터를 바꿔보세요."}</p>
      </div>`;
  } else {
    elements.list.innerHTML = visible.map(createCard).join("");
  }

  renderPagination(total, totalPages);
  renderBoard();
  updateSavedCount();
}

function getPaginationItems(totalPages) {
  if (totalPages <= 7) return Array.from({ length: totalPages }, (_, index) => index + 1);

  const pages = new Set([1, totalPages, state.currentPage - 1, state.currentPage, state.currentPage + 1]);
  if (state.currentPage <= 4) [2, 3, 4, 5].forEach((page) => pages.add(page));
  if (state.currentPage >= totalPages - 3) {
    [totalPages - 4, totalPages - 3, totalPages - 2, totalPages - 1].forEach((page) => pages.add(page));
  }

  const sorted = [...pages].filter((page) => page > 0 && page <= totalPages).sort((a, b) => a - b);
  const items = [];
  sorted.forEach((page, index) => {
    if (index && page - sorted[index - 1] > 1) items.push("ellipsis");
    items.push(page);
  });
  return items;
}

function renderPagination(resultCount, totalPages) {
  elements.pagination.hidden = resultCount <= PAGE_SIZE;
  if (elements.pagination.hidden) {
    elements.pagination.innerHTML = "";
    return;
  }

  const pageButtons = getPaginationItems(totalPages).map((item) => {
    if (item === "ellipsis") return '<span class="pagination-ellipsis" aria-hidden="true">…</span>';
    const isCurrent = item === state.currentPage;
    return `<button type="button" data-page="${item}"${isCurrent ? ' class="active" aria-current="page"' : ""} aria-label="${item}페이지">${item}</button>`;
  }).join("");

  elements.pagination.innerHTML = `
    <button class="pagination-arrow" type="button" data-page="prev" aria-label="이전 페이지"${state.currentPage === 1 ? " disabled" : ""}>←</button>
    ${pageButtons}
    <button class="pagination-arrow" type="button" data-page="next" aria-label="다음 페이지"${state.currentPage === totalPages ? " disabled" : ""}>→</button>
  `;
}

async function goToPage(page) {
  const totalPages = usesServerPage() ? state.serverPage?.pages || 1 : Math.max(1, Math.ceil(getFilteredContests().length / PAGE_SIZE));
  state.currentPage = Math.min(Math.max(page, 1), totalPages);
  await refreshCatalogue();
  document.getElementById("browse-title").scrollIntoView({
    behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
    block: "start",
  });
}

function createBoardItem(contest) {
  const tracker = state.tracker[contest.id];
  const completed = tracker.checklist?.length || 0;
  const deadline = getDeadlineInfo(contest.deadline, contest.start_date);
  const days = getDDay(contest.deadline);
  const near = tracker.progress !== "submitted" && deadline.status === "urgent" && days <= 3;
  const change = tracker.deadlineChange;
  const notices = [
    near ? `<span class="board-notice urgent">${days === 0 ? "오늘 마감" : "3일 내 마감"}</span>` : "",
    change ? `<span class="board-notice">마감일 변경 · ${formatDate(change.before)} → ${formatDate(change.after)}</span>` : "",
  ].filter(Boolean);
  return `
    <article class="board-card" data-contest-id="${escapeHtml(contest.id)}">
      <span class="board-dday">${deadline.label}</span>
      <h4>${escapeHtml(contest.title)}</h4>
      <p>${completed}/5 체크 · ${tracker.note ? "메모 있음" : "메모 없음"}</p>
      ${notices.length ? `<div class="board-notices">${notices.join("")}</div>` : ""}
      <div class="board-card-actions">
        <select data-action="progress" aria-label="${escapeHtml(contest.title)} 진행 상태">
          ${Object.entries(PROGRESS).map(([value, item]) => `<option value="${value}"${tracker.progress === value ? " selected" : ""}>${item.label}</option>`).join("")}
        </select>
        <button type="button" data-action="tracker">기록</button>
      </div>
    </article>
  `;
}

function renderBoard() {
  const catalogue = new Map([...state.contests, ...state.boardContests].map((contest) => [contest.id, contest]));
  const savedContests = [...catalogue.values()].filter((contest) => isSaved(contest.id));
  elements.savedSummary.textContent = savedContests.length
    ? `${savedContests.length}개의 도전을 준비하고 있어요.`
    : "찜한 공모전의 준비 과정을 한곳에서 관리하세요.";

  if (!savedContests.length) {
    elements.challengeBoard.innerHTML = `
      <div class="board-empty">
        <strong>아직 시작한 도전이 없어요</strong>
        <p>위 목록에서 북마크 아이콘을 누르면 이곳에 준비 보드가 만들어집니다.</p>
        <a href="#browse-title">공모전 둘러보기</a>
      </div>`;
    return;
  }

  elements.challengeBoard.innerHTML = Object.entries(PROGRESS).map(([key, progress]) => {
    const items = savedContests.filter((contest) => state.tracker[contest.id].progress === key);
    return `
      <section class="board-column">
        <header><h3>${progress.label}</h3><span>${items.length}</span></header>
        <div class="board-column-list">
          ${items.length ? items.map(createBoardItem).join("") : '<p class="column-empty">아직 항목이 없어요</p>'}
        </div>
      </section>`;
  }).join("");
}

function updateStats() {
  if (state.apiMode && state.serverPage?.stats) {
    elements.openCount.textContent = state.serverPage.stats.open.toLocaleString("ko-KR");
    elements.itCount.textContent = state.serverPage.stats.it.toLocaleString("ko-KR");
    elements.urgentCount.textContent = state.serverPage.stats.urgent.toLocaleString("ko-KR");
    return;
  }
  const isOpen = (contest) => ["open", "urgent"].includes(getDeadlineInfo(contest.deadline, contest.start_date).status);
  const open = state.contests.filter(isOpen).length;
  const it = state.contests.filter((contest) => contest.category_group === "IT" && isOpen(contest)).length;
  const urgent = state.contests.filter((contest) => {
    const dDay = getDDay(contest.deadline);
    return isOpen(contest) && dDay <= 7;
  }).length;

  elements.openCount.textContent = open.toLocaleString("ko-KR");
  elements.itCount.textContent = it.toLocaleString("ko-KR");
  elements.urgentCount.textContent = urgent.toLocaleString("ko-KR");
}

function updateSavedCount() {
  const count = Object.keys(state.tracker).length;
  elements.savedCount.textContent = count.toLocaleString("ko-KR");
}

function populateCategoryFilter() {
  const categories = state.facets?.categories || [...new Set(state.contests.map((contest) => contest.category))]
    .filter(Boolean)
    .sort((a, b) => a.localeCompare(b, "ko"));
  elements.categoryFilter.innerHTML = '<option value="all">모든 분야</option>' + categories.map((category) => `<option value="${escapeHtml(category)}">${escapeHtml(category)}</option>`).join("");
  const sources = state.facets?.sources || [...new Set(state.contests.flatMap((contest) => contest.sources.map((source) => source.name)))];
  elements.sourceFilter.innerHTML = '<option value="all">모든 사이트</option>' + sources.map((source) => `<option value="${escapeHtml(source)}">${escapeHtml(source)}</option>`).join("");
  elements.categoryFilter.value = state.category;
  elements.sourceFilter.value = state.source;
}

async function toggleBookmark(contest) {
  if (Api.user) {
    try {
      const current = state.tracker[contest.id];
      await Api.request(`/api/tracker/${encodeURIComponent(contest.id)}${current ? `?version=${current.version}` : ""}`, {
        method: current ? "DELETE" : "PUT", ...(current ? {} : { body: { progress: "saved", note: "", checklist: [] } }),
      });
      await refreshTracker();
      await refreshCatalogue();
      showToast(current ? "찜한 공모전에서 삭제했어요." : "내 도전 보드에 추가했어요.");
    } catch (error) { showToast(error.message); await refreshTracker(); render(); }
    return;
  }
  if (isSaved(contest.id)) {
    delete state.tracker[contest.id];
    showToast("찜한 공모전에서 삭제했어요.");
  } else {
    state.tracker[contest.id] = {
      progress: "saved",
      note: "",
      checklist: [],
      savedAt: new Date().toISOString(),
      snapshot: contest,
    };
    showToast("내 도전 보드에 추가했어요.");
  }
  saveTracker();
  state.boardContests = Object.values(state.tracker).filter((entry) => entry.snapshot).map((entry) => normalizeContest(entry.snapshot));
  await refreshCatalogue();
}

function escapeIcs(value) {
  return String(value).replaceAll("\\", "\\\\").replaceAll(";", "\\;").replaceAll(",", "\\,").replaceAll(/\r?\n/g, "\\n");
}

function addOneDay(dateString) {
  const date = parseDate(dateString);
  date.setUTCDate(date.getUTCDate() + 1);
  return `${date.getUTCFullYear()}${String(date.getUTCMonth() + 1).padStart(2, "0")}${String(date.getUTCDate()).padStart(2, "0")}`;
}

function downloadCalendar(contest) {
  const date = contest.deadline.replaceAll("-", "");
  const ics = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//Contestly//Contest Deadline//KO",
    "CALSCALE:GREGORIAN",
    "BEGIN:VEVENT",
    `UID:${escapeIcs(contest.id)}@contestly`,
    `DTSTAMP:${new Date().toISOString().replaceAll(/[-:]/g, "").replace(/\.\d{3}Z$/, "Z")}`,
    `DTSTART;VALUE=DATE:${date}`,
    `DTEND;VALUE=DATE:${addOneDay(contest.deadline)}`,
    `SUMMARY:${escapeIcs(`[마감] ${contest.title}`)}`,
    `DESCRIPTION:${escapeIcs(`${contest.organization}\n${contest.link}`)}`,
    `URL:${escapeIcs(contest.link)}`,
    "END:VEVENT",
    "END:VCALENDAR",
  ].join("\r\n");
  const blob = new Blob([ics], { type: "text/calendar;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `contestly-${contest.deadline}.ics`;
  anchor.click();
  URL.revokeObjectURL(url);
  showToast("캘린더 파일을 만들었어요.");
}

async function showTracker(contest) {
  if (!isSaved(contest.id)) await toggleBookmark(contest);
  const tracker = state.tracker[contest.id];
  if (!tracker) return;
  state.editingId = contest.id;
  elements.trackerContestTitle.textContent = contest.title;
  elements.trackerProgress.value = tracker.progress;
  elements.trackerNote.value = tracker.note;
  elements.trackerForm.querySelectorAll('input[type="checkbox"]').forEach((checkbox) => {
    checkbox.checked = tracker.checklist.includes(checkbox.value);
  });
  elements.trackerDialog.showModal();
}

function closeTracker() {
  elements.trackerDialog.close();
  state.editingId = null;
}

async function saveTrackerForm(event) {
  event.preventDefault();
  const tracker = state.tracker[state.editingId];
  if (!tracker) return closeTracker();
  const next = { ...tracker, progress: elements.trackerProgress.value, note: elements.trackerNote.value.trim() };
  next.checklist = [...elements.trackerForm.querySelectorAll('input[type="checkbox"]:checked')]
    .map((checkbox) => checkbox.value);
  if (!await persistEntry(state.editingId, next)) return;
  closeTracker();
  render();
  showToast("도전 기록을 저장했어요.");
}

let toastTimer;
function showToast(message) {
  clearTimeout(toastTimer);
  elements.toast.textContent = message;
  elements.toast.classList.add("show");
  toastTimer = setTimeout(() => elements.toast.classList.remove("show"), 2400);
}

function findContest(element) {
  const card = element.closest("[data-contest-id]");
  return [...state.contests, ...state.boardContests].find((contest) => contest.id === card?.dataset.contestId);
}

function handleContestAction(event) {
  const control = event.target.closest("[data-action]");
  if (!control) return;
  const contest = findContest(control);
  if (!contest) return;

  if (control.dataset.action === "bookmark" && event.type === "click") toggleBookmark(contest);
  if (control.dataset.action === "calendar" && event.type === "click") downloadCalendar(contest);
  if (control.dataset.action === "tracker" && event.type === "click") showTracker(contest);
  if (control.dataset.action === "history" && event.type === "click") showHistory(contest);
  if (control.dataset.action === "progress" && event.type === "change") {
    persistEntry(contest.id, { ...state.tracker[contest.id], progress: control.value });
  }
}

function resetFilters() {
  state.keyword = "";
  state.mode = "all";
  state.sort = "deadline";
  state.category = "all";
  state.eligibility = "all";
  state.deadlineRange = "all";
  state.source = "all";
  state.status = "active";
  state.currentPage = 1;
  elements.search.value = "";
  elements.sort.value = "deadline";
  elements.categoryFilter.value = "all";
  elements.eligibilityFilter.value = "all";
  elements.deadlineFilter.value = "all";
  elements.sourceFilter.value = "all";
  elements.statusFilter.value = "active";
  elements.filterButtons.forEach((button) => {
    const isActive = button.dataset.mode === "all";
    button.classList.toggle("active", isActive);
    button.setAttribute("aria-pressed", String(isActive));
  });
  refreshCatalogue();
}

function showError() {
  elements.list.setAttribute("aria-busy", "false");
  elements.list.innerHTML = `
    <div class="error-state">
      <svg viewBox="0 0 40 40" aria-hidden="true"><circle cx="20" cy="20" r="15"/><path d="M20 12v10m0 6h.01"/></svg>
      <strong>공모전 정보를 불러오지 못했어요</strong>
      <p>로컬에서는 웹 서버를 실행한 뒤 접속해 주세요.</p>
    </div>`;
}

async function loadContests() {
  try {
    await Api.initialize();
    state.apiMode = Api.enabled;
    if (state.apiMode) {
      state.facets = await Api.request("/api/facets");
      populateCategoryFilter();
      await refreshTracker();
      await refreshCatalogue();
      return;
    }
    const response = await fetch("data/contests.json");
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    state.contests = Array.isArray(data) ? data.map(normalizeContest) : [];
    const current = new Map(state.contests.map((contest) => [contest.id, contest]));
    state.boardContests = Object.values(state.tracker)
      .filter((entry) => entry.snapshot && !current.has(getContestId(entry.snapshot)))
      .map((entry) => normalizeContest(entry.snapshot));
    migrateTrackerAliases();
    saveTracker();
    populateCategoryFilter();
    updateStats();
    render();
  } catch (error) {
    console.error("공모전 데이터를 불러오지 못했습니다.", error);
    showError();
    renderBoard();
  }
}

async function loadCollectionStatus() {
  try {
    const response = await fetch(state.apiMode ? "/api/collection-status" : "data/collection-status.json");
    if (!response.ok) return;
    const metadata = await response.json();
    const activeSources = Object.values(metadata.sources || {}).filter((source) => source.count > 0);
    const updateDate = new Date(metadata.updated_at);
    if (!Number.isNaN(updateDate.getTime())) {
      elements.todayLabel.textContent = `${new Intl.DateTimeFormat("ko-KR", {
        timeZone: "Asia/Seoul", month: "long", day: "numeric", hour: "2-digit", minute: "2-digit",
      }).format(updateDate)} 수집`;
    }
    elements.sourceUpdateLabel.textContent = `${activeSources.length}개 사이트의 공모전`;
  } catch {
    // Contest data remains usable when optional collection metadata is unavailable.
  }
}

function usesServerPage() {
  return state.apiMode && !(state.mode === "saved" && !Api.user);
}

let catalogueRequest = 0;
let catalogueAbort;
async function refreshCatalogue() {
  const request = ++catalogueRequest;
  catalogueAbort?.abort();
  if (!usesServerPage()) { render(); return; }
  catalogueAbort = new AbortController();
  elements.list.setAttribute("aria-busy", "true");
  const params = new URLSearchParams({ q: state.keyword, source: state.source, category: state.category,
    eligibility: state.eligibility, status: state.status, mode: state.mode, sort: state.sort,
    page: state.currentPage, page_size: PAGE_SIZE });
  if (state.deadlineRange !== "all") params.set("days", state.deadlineRange);
  try {
    const result = await Api.request(`/api/contests?${params}`, { signal: catalogueAbort.signal });
    if (request !== catalogueRequest) return;
    state.serverPage = result;
    state.currentPage = result.page;
    state.contests = result.items.map(normalizeContest);
    updateStats();
    render();
  } catch (error) {
    if (error.name === "AbortError" || request !== catalogueRequest) return;
    elements.list.setAttribute("aria-busy", "false");
    showToast(error.message);
  }
}

async function refreshTracker() {
  if (Api.user) {
    const result = await Api.request("/api/tracker");
    state.tracker = {};
    state.boardContests = result.entries.map((entry) => {
      state.tracker[entry.contest.id] = { progress: entry.progress, note: entry.note, checklist: entry.checklist,
        version: entry.version, savedAt: entry.savedAt, deadlineChange: entry.deadlineChange };
      return normalizeContest(entry.contest);
    });
  } else {
    state.tracker = loadTracker();
    const snapshots = Object.values(state.tracker).filter((entry) => entry.snapshot).map((entry) => normalizeContest(entry.snapshot));
    const records = new Map(snapshots.map((contest) => [contest.id, contest]));
    const ids = Object.keys(state.tracker);
    for (let offset = 0; offset < ids.length; offset += 200) {
      const result = await Api.request("/api/contests/lookup", { method: "POST", body: { ids: ids.slice(offset, offset + 200) } });
      result.items.forEach((contest) => records.set(contest.id, normalizeContest(contest)));
    }
    state.boardContests = [...records.values()];
    migrateTrackerAliases();
    saveTracker();
  }
  document.getElementById("importGuest").hidden = !Api.user || !Object.keys(loadTracker()).length;
}

async function persistEntry(id, next) {
  try {
    if (Api.user) {
      await Api.request(`/api/tracker/${encodeURIComponent(id)}`, { method: "PUT", body: {
        progress: next.progress, note: next.note, checklist: next.checklist, version: next.version,
      } });
      await refreshTracker();
    } else {
      state.tracker[id] = next;
      saveTracker();
    }
    await refreshCatalogue();
    return true;
  } catch (error) {
    showToast(error.message);
    if (Api.user) { await refreshTracker(); render(); }
    return false;
  }
}

async function showHistory(contest) {
  try {
    const result = await Api.request(`/api/contests/${encodeURIComponent(contest.id)}/history`);
    const fields = { title: "제목", organization: "주최기관", start_date: "접수 시작", deadline: "마감일", category: "분야", eligibility: "응모 대상", award: "시상", sources: "출처", category_group: "분류", award_detail: "시상 상세", apply_method: "접수 방법" };
    const valueText = (value) => Array.isArray(value) ? value.map((source) => source.name).join(", ") : String(value ?? "미정");
    const labels = { created: "처음 확인한 공고", source_updated: "출처 정보 변경",
      deadline_corrected: "관리자 마감일 정정", deadline_reverted: "마감일 정정 취소" };
    document.getElementById("historyList").innerHTML = `<p class="dialog-contest-title">${escapeHtml(result.title)}</p>` + result.items.map((item) => `
      <article class="history-item"><strong>${labels[item.kind] || "수집 정보 변경"}</strong>
      <time>${escapeHtml(new Date(item.detected_at).toLocaleString("ko-KR", { timeZone: "Asia/Seoul" }))}</time>
      ${Object.entries(item.changes).map(([field, change]) => `<p>${escapeHtml(fields[field] || field)}: ${escapeHtml(valueText(change.before))} → ${escapeHtml(valueText(change.after))}</p>`).join("")}</article>`).join("");
    document.getElementById("historyDialog").showModal();
  } catch (error) { showToast(error.message); }
}

document.getElementById("closeHistory").addEventListener("click", () => document.getElementById("historyDialog").close());
document.addEventListener("contestly:session", async () => {
  state.currentPage = 1;
  try { await refreshTracker(); await refreshCatalogue(); } catch (error) { showToast(error.message); }
});
document.getElementById("importGuest").addEventListener("click", async () => {
  const button = document.getElementById("importGuest");
  button.disabled = true;
  try {
    const entries = Object.entries(loadTracker()).map(([id, entry]) => ({ contest_id: id, progress: entry.progress,
      note: entry.note, checklist: entry.checklist }));
    for (let offset = 0; offset < entries.length; offset += 200) {
      await Api.request("/api/tracker/import", { method: "POST", body: { entries: entries.slice(offset, offset + 200) } });
    }
    await refreshTracker(); await refreshCatalogue(); showToast("이 기기의 기록을 계정으로 가져왔어요.");
  } catch (error) { showToast(error.message); } finally { button.disabled = false; }
});

let searchTimer;
elements.search.addEventListener("input", (event) => {
  state.keyword = event.target.value;
  state.currentPage = 1;
  clearTimeout(searchTimer);
  searchTimer = setTimeout(refreshCatalogue, state.apiMode ? 200 : 0);
});

elements.sort.addEventListener("change", (event) => {
  state.sort = event.target.value;
  state.currentPage = 1;
  refreshCatalogue();
});

elements.categoryFilter.addEventListener("change", (event) => {
  state.category = event.target.value;
  state.currentPage = 1;
  refreshCatalogue();
});

elements.eligibilityFilter.addEventListener("change", (event) => {
  state.eligibility = event.target.value;
  state.currentPage = 1;
  refreshCatalogue();
});

elements.deadlineFilter.addEventListener("change", (event) => {
  state.deadlineRange = event.target.value;
  state.currentPage = 1;
  refreshCatalogue();
});

elements.sourceFilter.addEventListener("change", (event) => {
  state.source = event.target.value;
  state.currentPage = 1;
  refreshCatalogue();
});

elements.statusFilter.addEventListener("change", (event) => {
  state.status = event.target.value;
  state.currentPage = 1;
  refreshCatalogue();
});

elements.filterButtons.forEach((button) => {
  button.addEventListener("click", () => {
    if (button.dataset.mode === "saved") state.status = "all";
    else if (state.mode === "saved") state.status = "active";
    elements.statusFilter.value = state.status;
    state.mode = button.dataset.mode;
    state.currentPage = 1;
    elements.filterButtons.forEach((item) => {
      const isActive = item === button;
      item.classList.toggle("active", isActive);
      item.setAttribute("aria-pressed", String(isActive));
    });
    refreshCatalogue();
  });
});

elements.resetFilters.addEventListener("click", resetFilters);
elements.pagination.addEventListener("click", (event) => {
  const button = event.target.closest("[data-page]");
  if (!button || button.disabled) return;
  const target = button.dataset.page;
  if (target === "prev") return goToPage(state.currentPage - 1);
  if (target === "next") return goToPage(state.currentPage + 1);
  goToPage(Number(target));
});
elements.list.addEventListener("click", handleContestAction);
elements.challengeBoard.addEventListener("click", handleContestAction);
elements.challengeBoard.addEventListener("change", handleContestAction);
elements.trackerForm.addEventListener("submit", saveTrackerForm);
document.querySelectorAll("[data-close-dialog]").forEach((button) => button.addEventListener("click", closeTracker));
elements.trackerDialog.addEventListener("click", (event) => {
  if (event.target === elements.trackerDialog) closeTracker();
});

document.addEventListener("keydown", (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    elements.search.focus();
  }
});

elements.todayLabel.textContent = `${new Intl.DateTimeFormat("ko-KR", {
  year: "numeric",
  month: "long",
  day: "numeric",
}).format(new Date())} 기준`;

renderBoard();
loadContests().then(loadCollectionStatus);
