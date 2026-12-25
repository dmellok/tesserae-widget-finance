// finance_mood, daily mentions and sentiment. One ticker gets the stat
// archetype (hero mention count, sentiment badge, 7 days of bars); two to
// four become list rows. No day is compared with another: stock mentions
// drop at weekends, so the date (and the bars, where there is room) show the
// weekday instead. A day without a reading is a gap or "-", never a zero.

function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function parseDay(iso) {
  const d = new Date(`${iso}T00:00:00Z`);
  return Number.isNaN(d.getTime()) ? null : d;
}

function fmtDay(iso, short = false) {
  const d = parseDay(iso);
  if (!d) return "";
  const date = `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
  return short ? date : `${WEEKDAYS[d.getUTCDay()]} ${date}`;
}

function fmtCount(n) {
  if (n == null) return "-";
  if (n >= 1e6) return `${(n / 1e6).toFixed(1)}M`;
  if (n >= 1e4) return `${(n / 1e3).toFixed(1)}k`;
  return String(n);
}

function moodAccent(label) {
  if (/bullish/i.test(label || "")) return "var(--accent-3)";
  if (/bearish/i.test(label || "")) return "var(--accent-1)";
  return "var(--text-muted)";
}

function moodBadge(row) {
  const accent = moodAccent(row.mood_label);
  const text = row.mood == null
    ? "sentiment -"
    : [Math.round(row.mood), row.mood_label].filter((v) => v != null).join(" · ");
  return `<span class="mood-badge" style="color:${accent};background:color-mix(in oklab, ${accent} 14%, var(--surface))">${escapeHtml(text)}</span>`;
}

function bars(row, { letters = false, moods = false } = {}) {
  const days = Array.isArray(row.days) ? row.days : [];
  const max = Math.max(1, ...days.map((d) => d.mentions ?? 0));
  // Labels and gaps only fit a short window
  const dense = days.length > 14;
  const columns = days.map((d) => {
    const day = parseDay(d.date);
    const height = d.mentions == null ? 0 : (d.mentions / max) * 100;
    const latest = d.date === row.date ? " is-latest" : "";
    return `
      <div class="mood-col">
        <div class="mood-track">${d.mentions == null ? "" : `<div class="mood-bar${latest}" style="height:${height.toFixed(1)}%"></div>`}</div>
        ${letters && !dense && day ? `<span class="mood-day">${WEEKDAYS[day.getUTCDay()][0]}</span>` : ""}
        ${moods && !dense ? `<span class="mood-num">${d.mood == null ? "-" : Math.round(d.mood)}</span>` : ""}
      </div>`;
  });
  return `<div class="mood-bars${dense ? " is-dense" : ""}">${columns.join("")}</div>`;
}

const STYLE = `
  .mood-badge {
    display: inline-block;
    padding: 1px var(--space-2);
    border-radius: var(--pill-radius, 999px);
    font-size: var(--fs-caption);
    font-weight: var(--fw-black);
    text-transform: var(--label-transform, uppercase);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .mood-name {
    color: var(--text-muted);
    font-size: var(--fs-caption);
    font-weight: var(--fw-semi);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    min-width: 0;
  }
  .mood-bars {
    display: flex;
    gap: 3px;
    align-items: stretch;
    min-width: 0;
  }
  .mood-bars.is-dense { gap: 0; }
  .mood-note { font-size: var(--fs-caption); margin: 0; }
  .mood-col {
    flex: 1 1 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    min-width: 0;
  }
  .mood-track {
    flex: 1 1 0;
    width: 100%;
    min-height: 0;
    display: flex;
    align-items: flex-end;
  }
  .mood-bar {
    width: 100%;
    background: color-mix(in oklab, var(--accent-5) 45%, var(--surface));
  }
  .mood-bar.is-latest { background: var(--accent-5); }
  .mood-day, .mood-num {
    font-size: var(--fs-caption);
    font-weight: var(--fw-bold);
    color: var(--text-muted);
    font-variant-numeric: tabular-nums;
  }
  .mood-num { color: var(--text-primary); }
  .mood-hero > .mood-bars { flex: 1 1 0; min-height: 24px; width: 100%; }
  .mood-caption { display: flex; align-items: center; gap: var(--space-2); min-width: 0; }
  .mood-list .list-row {
    flex: 1 1 0;
    min-height: 0;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto;
  }
  .mood-list .mood-bars { height: 70%; }
  .mood-ticker {
    font-weight: var(--fw-black);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .mood-figures { display: flex; flex-direction: column; align-items: flex-end; }
  .size-sm .mood-figures { flex-direction: row; align-items: center; gap: var(--space-2); }
  .size-sm .list-row { padding-top: 0; padding-bottom: 0; grid-template-columns: 4.5em minmax(0, 1fr) auto; }
  .mood-count { font-weight: var(--fw-black); font-variant-numeric: tabular-nums; }
  .mood-error { grid-column: 2 / -1; font-size: var(--fs-caption); }
`;

export default function render(shadow, ctx) {
  const data = ctx?.data ?? {};
  const size = ctx?.cell?.size || "md";
  const css = `<link rel="stylesheet" href="/static/style/spectra-widgets.css">`;
  let rows = Array.isArray(data.rows) ? data.rows : [];
  if (size === "xs") rows = rows.slice(0, 1);

  const message = data.error || (rows.length === 1 && rows[0].error) || (!rows.length && "No data yet.");
  if (message) {
    shadow.innerHTML = `
      ${css}
      <div class="w" data-widget="finance_mood">
        <div class="w-title"><i class="ph-bold ph-warning-circle"></i><h3>Mood</h3></div>
        <div class="w-body"><p class="u-muted">${escapeHtml(message)}</p></div>
      </div>`;
    return;
  }

  const dates = [...new Set(rows.filter((r) => !r.error).map((r) => r.date))];
  const shared = dates.length === 1 ? fmtDay(dates[0], size === "xs") : "";
  const single = rows.length === 1;

  let body;
  if (single) {
    const row = rows[0];
    const roomy = size !== "xs";
    body = `
      <div class="w-body stat-body mood-hero">
        <div class="stat-value">${escapeHtml(fmtCount(row.mentions))}<span class="unit">mentions</span></div>
        <div class="stat-caption mood-caption">
          ${moodBadge(row)}
          ${size === "md" || size === "lg" ? `<span class="mood-name">${escapeHtml(row.name)}</span>` : ""}
        </div>
        ${bars(row, { letters: roomy, moods: size === "md" || size === "lg" })}
      </div>`;
  } else {
    body = `
      <div class="w-body list-body mood-list size-${escapeHtml(size)}">
        ${rows.map((row, i) => `
          <div class="list-row${i % 2 ? " is-zebra" : ""}">
            <span class="mood-ticker">${escapeHtml(row.ticker)}</span>
            ${row.error ? `<span class="mood-error u-muted">${escapeHtml(row.error)}</span>` : `
              ${bars(row, { letters: size === "lg" })}
              <span class="mood-figures">
                <span class="mood-count">${escapeHtml(fmtCount(row.mentions))}</span>
                ${moodBadge(row)}
                ${shared ? "" : `<span class="mood-day">${escapeHtml(fmtDay(row.date))}</span>`}
              </span>`}
          </div>`).join("")}
      </div>`;
  }

  const notes = [...new Set(rows.map((r) => r.note).filter(Boolean))];
  const note = notes.map((n) => `<p class="u-muted mood-note">${escapeHtml(n)}</p>`).join("");

  shadow.innerHTML = `
    ${css}
    <style>${STYLE}</style>
    <div class="w" data-widget="finance_mood">
      <div class="w-title">
        <i class="ph-bold ph-chats-circle" style="color:var(--accent-5)"></i>
        <h3>${escapeHtml(single ? rows[0].ticker : "Mentions")}</h3>
        ${shared ? `<span class="w-title-meta">${escapeHtml(shared)}</span>` : ""}
      </div>
      ${body}
      ${note}
    </div>`;
}
