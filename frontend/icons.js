/** Inmarket sports cockpit — Lucide icon helpers (inline SVGs matching lucide.dev paths) */

const ATTRS =
  'xmlns="http://www.w3.org/2000/svg" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"';

const PATHS = {
  'map-pin':
    '<path d="M20 10c0 4.993-5.539 10.193-7.399 11.799a1 1 0 0 1-1.202 0C9.539 20.193 4 14.993 4 10a8 8 0 0 1 16 0"/><circle cx="12" cy="10" r="3"/>',
  'bar-chart-2':
    '<path d="M5 21v-6"/><path d="M12 21V3"/><path d="M19 21V9"/>',
  'trending-up':
    '<path d="M16 7h6v6"/><path d="m22 7-8.5 8.5-5-5L2 17"/>',
  calendar:
    '<path d="M8 2v4"/><path d="M16 2v4"/><rect width="18" height="18" x="3" y="4" rx="2"/><path d="M3 10h18"/>',
  mic:
    '<path d="M12 19v3"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><rect x="9" y="2" width="6" height="13" rx="3"/>',
  'message-square':
    '<path d="M22 17a2 2 0 0 1-2 2H6.828a2 2 0 0 0-1.414.586l-2.202 2.202A.71.71 0 0 1 2 21.286V5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2z"/>',
  bot:
    '<path d="M12 8V4H8"/><rect width="16" height="12" x="4" y="8" rx="2"/><path d="M2 14h2"/><path d="M20 14h2"/><path d="M15 13v2"/><path d="M9 13v2"/>',
  circle: '<circle cx="12" cy="12" r="10"/>',
  'circle-dot':
    '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="1" fill="currentColor"/>',
  activity:
    '<path d="M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2"/>',
  shield:
    '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/>',
  trophy:
    '<path d="M10 14.66v1.626a2 2 0 0 1-.976 1.696A5 5 0 0 0 7 21.978"/><path d="M14 14.66v1.626a2 2 0 0 0 .976 1.696A5 5 0 0 1 17 21.978"/><path d="M18 9h1.5a1 1 0 0 0 0-5H18"/><path d="M4 22h16"/><path d="M6 9a6 6 0 0 0 12 0V3a1 1 0 0 0-1-1H7a1 1 0 0 0-1 1z"/><path d="M6 9H4.5a1 1 0 0 1 0-5H6"/>',
  target:
    '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
  radio:
    '<path d="M16.247 7.761a6 6 0 0 1 0 8.478"/><path d="M19.075 4.933a10 10 0 0 1 0 14.134"/><path d="M4.925 19.067a10 10 0 0 1 0-14.134"/><path d="M7.753 16.239a6 6 0 0 1 0-8.478"/><circle cx="12" cy="12" r="2"/>',
  'arrow-right':
    '<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/>',
  'loader-circle':
    '<path d="M21 12a9 9 0 1 1-6.219-8.56"/>',
  gauge:
    '<path d="m12 14 4-4"/><path d="M3.34 19a10 10 0 1 1 17.32 0"/>',
  'users-round':
    '<path d="M18 21a8 8 0 0 0-16 0"/><circle cx="10" cy="8" r="5"/><path d="M22 21a8 8 0 0 0-4.44-7.15"/><circle cx="18" cy="8" r="3"/>',
  'link-2':
    '<path d="M9 17H7A5 5 0 0 1 7 7h2"/><path d="M15 7h2a5 5 0 1 1 0 10h-2"/><line x1="8" x2="16" y1="12" y2="12"/>',
};

const LEAGUE_ICONS = {
  nba: 'activity',
  nfl: 'shield',
  fifa: 'trophy',
  epl: 'trophy',
  mlb: 'target',
  f1: 'gauge',
};

export const LEAGUE_LOGOS = {
  nba: 'https://a.espncdn.com/i/teamlogos/leagues/500/nba.png',
  nfl: 'https://a.espncdn.com/i/teamlogos/leagues/500/nfl.png',
  mlb: 'https://a.espncdn.com/i/teamlogos/leagues/500/mlb.png',
  fifa: 'https://a.espncdn.com/i/leaguelogos/soccer/500/4.png',
  f1: 'https://a.espncdn.com/combiner/i?img=/i/teamlogos/leagues/500/f1.png',
};

export function iconSvg(name, size = 16, extraClass = '') {
  const body = PATHS[name];
  if (!body) return '';
  const cls = extraClass ? `lucide-icon ${extraClass}` : 'lucide-icon';
  return `<svg class="${cls}" width="${size}" height="${size}" viewBox="0 0 24 24" ${ATTRS}>${body}</svg>`;
}

export function createIconEl(name, size = 16, extraClass = '') {
  const wrap = document.createElement('span');
  wrap.innerHTML = iconSvg(name, size, extraClass);
  return wrap.firstElementChild;
}

export function setIconLabel(el, iconName, text, iconSize = 14) {
  el.innerHTML = '';
  const row = document.createElement('span');
  row.className = 'icon-row';
  row.appendChild(createIconEl(iconName, iconSize));
  const label = document.createElement('span');
  label.className = 'icon-label';
  label.textContent = text;
  row.appendChild(label);
  el.appendChild(row);
}

export function leagueIconName(leagueId) {
  return LEAGUE_ICONS[leagueId] || 'activity';
}

export function leagueLogoUrl(leagueId) {
  return LEAGUE_LOGOS[leagueId] || null;
}

export function matchStatusPrefix(isLive) {
  const icon = isLive ? 'radio' : 'circle-dot';
  const cls = isLive ? 'status-icon-live' : 'status-icon-final';
  return iconSvg(icon, 12, `status-icon ${cls}`);
}

export function toolAlertHtml(message) {
  return `<span class="icon-row chat-tool-row">${iconSvg('bot', 14)}<span class="icon-label">${message}</span></span>`;
}
