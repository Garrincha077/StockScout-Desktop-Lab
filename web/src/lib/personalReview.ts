export const REVIEW_KEY = "scout:mobile:reviews:v1";
export const PERSONAL_EVENT = "scout:personal-workspace";
export const REVIEW_STATUSES = ["accepted", "wait", "rejected"] as const;
export type ReviewStatus = typeof REVIEW_STATUSES[number];
export type PersonalReview = {
  ticker: string;
  status: ReviewStatus | null;
  note: string;
  runId: string;
  savedAt: string;
};
export type ReviewStore = { version: 1; reviews: PersonalReview[] };

export const REVIEW_LABELS: Record<ReviewStatus, string> = {
  accepted: "Keep for review",
  wait: "Wait / needs confirmation",
  rejected: "Pass on setup",
};

export function validTicker(value: unknown): value is string {
  return typeof value === "string" && /^[A-Z0-9^][A-Z0-9.^=-]{0,24}$/.test(value);
}

export function isPersonalReview(value: unknown): value is PersonalReview {
  if (!value || typeof value !== "object") return false;
  const v = value as Record<string, unknown>;
  return validTicker(v.ticker)
    && (v.status === null || REVIEW_STATUSES.includes(v.status as ReviewStatus))
    && typeof v.note === "string" && v.note.length <= 10000
    && typeof v.runId === "string" && /^\d{4}-\d{2}-\d{2}(?: \([1-9]\d{0,5}\)|_[A-Za-z0-9_-]+)?$/.test(v.runId)
    && typeof v.savedAt === "string" && Number.isFinite(Date.parse(v.savedAt));
}

export function parseReviews(raw: string | null): ReviewStore {
  try {
    const value: unknown = JSON.parse(raw ?? "null");
    if (!value || typeof value !== "object") return { version: 1, reviews: [] };
    const v = value as Record<string, unknown>;
    if (v.version !== 1 || !Array.isArray(v.reviews)) return { version: 1, reviews: [] };
    const seen = new Set<string>();
    const reviews = v.reviews.filter(isPersonalReview).filter((r) => {
      if (seen.has(r.ticker)) return false;
      seen.add(r.ticker);
      return true;
    });
    return { version: 1, reviews };
  } catch {
    return { version: 1, reviews: [] };
  }
}

/** Called only from a deliberate save action; opening a chart never records a review. */
export function upsertReview(store: ReviewStore, review: PersonalReview): ReviewStore {
  if (!isPersonalReview(review)) throw new Error("Review is invalid. Please check the note and ticker.");
  return { version: 1, reviews: [...store.reviews.filter((r) => r.ticker !== review.ticker), review] };
}

export function reviewNeighbors(tickers: string[], current: string) {
  const list = [...new Set(tickers.map((t) => t.toUpperCase()))];
  const index = list.indexOf(current.toUpperCase());
  return {
    index,
    count: list.length,
    previous: index > 0 ? list[index - 1] : null,
    next: index >= 0 && index < list.length - 1 ? list[index + 1] : null,
  };
}

export function saveReviewQueue(date: string, fromHref: string, tickers: string[]) {
  if (typeof window === "undefined") return;
  try { window.sessionStorage.setItem(`scout:review-queue:${date}:${fromHref}`, JSON.stringify([...new Set(tickers.map((t) => t.toUpperCase()).filter(validTicker))])); }
  catch { /* List navigation still has its candidate / watchlist fallback. */ }
}

export function readReviewQueue(date: string, fromHref: string): string[] {
  if (typeof window === "undefined") return [];
  try {
    const parsed = JSON.parse(window.sessionStorage.getItem(`scout:review-queue:${date}:${fromHref}`) ?? "[]");
    return Array.isArray(parsed) && parsed.length <= 10000 && parsed.every(validTicker) ? parsed : [];
  } catch { return []; }
}
