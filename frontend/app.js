// Inmarket sports cockpit — hybrid Voice / Silent Chat modes.

import {
  createIconEl,
  leagueIconName,
  leagueLogoUrl,
  setIconLabel,
  toolAlertHtml,
} from './icons.js';

const $ = (id) => document.getElementById(id);
const voiceTranscriptEl = $('voiceTranscript');
const chatPanel = $('chatPanel');
const chatStream = $('chatStream');
const chatForm = $('chatForm');
const chatInput = $('chatInput');
const chatSend = $('chatSend');
const voiceModeBtn = $('voiceModeBtn');
const chatModeBtn = $('chatModeBtn');
const voiceControls = $('voiceControls');
const micBtn = $('micBtn');
const micLabel = $('micLabel');
const connStatus = $('connStatus');
const leaguePicker = $('leaguePicker');
const matchPicker = $('matchPicker');
const weatherTelemetry = $('weatherTelemetry');
const oddsTelemetry = $('oddsTelemetry');
const playerStatsBody = $('playerStatsBody');
const playerSearchForm = $('playerSearchForm');
const playerSearchInput = $('playerSearchInput');
const playerSearchBtn = $('playerSearchBtn');
const commentaryBody = $('commentaryBody');
const scheduleBody = $('scheduleBody');
const scheduleCard = $('scheduleCard');
const leagueIconBadge = $('leagueIconBadge');
const promptsEl = $('prompts');
const watchPartyPanel = $('watchPartyPanel');
const watchPartyStartBtn = $('watchPartyStartBtn');
const watchPartyActive = $('watchPartyActive');
const watchPartyPlatform = $('watchPartyPlatform');
const watchPartyGameId = $('watchPartyGameId');
const watchPartyLink = $('watchPartyLink');
const watchPartyCopyBtn = $('watchPartyCopyBtn');
const voiceModeIcon = $('voiceModeIcon');
const chatModeIcon = $('chatModeIcon');
const micIcon = $('micIcon');
const awayMark = $('awayMark');
const homeMark = $('homeMark');

const TOOL_ALERTS = {
  get_game_state: 'Checking live score and game status…',
  get_player_stats: 'Pulling player analytics…',
  get_recent_plays: 'Reviewing recent play-by-play…',
  get_stadium_weather: 'Checking stadium weather conditions…',
  get_betting_odds: 'Checking live betting lines…',
  get_race_state: 'Checking F1 session status and leader…',
  get_session_results: 'Pulling session running order…',
  get_driver_result: 'Looking up driver result…',
  create_engagement_hub: 'Provisioning enterprise watch party sync room…',
  switch_game_context: 'Switching league and event context…',
  list_game_catalog: 'Loading active game catalog…',
};

const TEAM_PROMPT_CHIPS = [
  { label: 'What just happened?', q: 'What just happened in the last minute?' },
  { label: 'Top scorer?', q: "Who's leading in points and what's the stat line?" },
  { label: 'Player Analytics', q: "Pull the top performer's full stat line for this game" },
  { label: 'Show Live Odds Shift', q: 'Show live odds shift and current spread movement' },
  { label: 'Watch Party', q: 'Set up a watch party for this game on Discord' },
];

const F1_PROMPT_CHIPS = [
  { label: 'Session status', q: "What's the current F1 session status and who's leading?" },
  { label: 'Top 3', q: 'Give me the top 3 in the current session' },
  { label: 'Driver lookup', q: 'Where is Max Verstappen in the current session?' },
  { label: 'Circuit weather', q: "What's the weather at the circuit right now?" },
  { label: 'Fan Sync', q: 'Launch a family fan sync group for this race on Discord' },
];

let ws = null;
let captureCtx = null;
let captureNode = null;
let mediaStream = null;
let playCtx = null;
let nextPlayAt = 0;
let playSources = [];
let budSpeaking = false;
const BARGE_IN_RMS = 0.018;
let budHasAudio = false;
let listening = false;
let games = [];
let leagues = [];
let gamesByLeague = {};
let currentGame = null;
let telemetryTimer = null;
let interactionMode = 'voice';
let chatSending = false;

// Voice transcript streaming state
let voiceBubble = null;
let voiceRole = null;

// Chat stream streaming state
let chatBuddyBubble = null;
let activeWatchParty = null;

function extractToolOutputText(output) {
  if (typeof output === 'string') return output;
  if (Array.isArray(output)) {
    return output.map((block) => {
      if (typeof block === 'string') return block;
      return block?.text || '';
    }).join('');
  }
  return String(output ?? '');
}

function parseEngagementHubOutput(text) {
  const roomMatch = text.match(/#(WP-\d+)/i);
  const linkMatch = text.match(/INVITE_LINK:\s*(\S+)/i)
    || text.match(/(https:\/\/sync\.inmarket\.internal\/\S+)/i);
  const platformMatch = text.match(/on\s+([A-Za-z]+)/);
  const gameMatch = text.match(/\[(\d+)\]/);
  return {
    roomId: roomMatch ? roomMatch[1].toUpperCase() : null,
    inviteLink: linkMatch ? linkMatch[1] : null,
    platform: platformMatch ? platformMatch[1] : 'Discord',
    gameId: gameMatch ? gameMatch[1] : null,
  };
}

function resetWatchPartyPanel() {
  activeWatchParty = null;
  watchPartyPanel.classList.remove('is-live');
  watchPartyStartBtn?.classList.remove('is-hidden');
  watchPartyStartBtn && (watchPartyStartBtn.disabled = false);
  watchPartyActive.hidden = true;
  watchPartyCopyBtn.textContent = 'Copy';
  watchPartyCopyBtn.classList.remove('copied');
}

function activateWatchParty(parsed) {
  if (!parsed?.roomId) return;
  activeWatchParty = parsed;
  watchPartyPanel.hidden = false;
  watchPartyPanel.classList.add('is-live');
  watchPartyStartBtn?.classList.add('is-hidden');
  watchPartyActive.hidden = false;
  watchPartyPlatform.textContent = parsed.platform || 'Discord';
  watchPartyGameId.textContent = parsed.gameId || currentGame?.id || '—';
  watchPartyLink.textContent = parsed.inviteLink || '—';
  watchPartyCopyBtn.textContent = 'Copy';
  watchPartyCopyBtn.classList.remove('copied');
}

function hubFromApi(data) {
  return {
    roomId: data.room_id,
    inviteLink: data.invite_link,
    platform: data.platform,
    gameId: data.game_id,
  };
}

async function startWatchParty() {
  if (!currentGame || !watchPartyStartBtn) return;
  watchPartyStartBtn.disabled = true;
  try {
    const r = await fetch('/api/watch-party', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ game_id: currentGame.id }),
    });
    if (!r.ok) throw new Error('watch party failed');
    const { watch_party: hub } = await r.json();
    activateWatchParty(hubFromApi(hub));
  } catch {
    watchPartyStartBtn.disabled = false;
  }
}

function handleEngagementHubResult(output) {
  const text = extractToolOutputText(output);
  const parsed = parseEngagementHubOutput(text);
  if (parsed.roomId) activateWatchParty(parsed);
}

function initWatchPartyPanel() {
  const iconHost = $('watchPartyIcon');
  const inviteIconHost = $('watchPartyInviteIcon');
  if (iconHost) iconHost.appendChild(createIconEl('users-round', 18));
  if (inviteIconHost) inviteIconHost.appendChild(createIconEl('link-2', 18));
  watchPartyPanel.hidden = false;
  resetWatchPartyPanel();
  watchPartyStartBtn?.addEventListener('click', startWatchParty);
  watchPartyCopyBtn.addEventListener('click', async () => {
    const link = watchPartyLink.textContent;
    if (!link || link === '—') return;
    try {
      await navigator.clipboard.writeText(link);
      watchPartyCopyBtn.textContent = 'Copied';
      watchPartyCopyBtn.classList.add('copied');
    } catch {
      watchPartyCopyBtn.textContent = 'Copy failed';
    }
  });
}

function initTelemetryCards() {
  const playerIcon = $('playerIcon');
  const commentaryIcon = $('commentaryIcon');
  const scheduleIcon = $('scheduleIcon');
  if (playerIcon) playerIcon.appendChild(createIconEl('users-round', 16));
  if (commentaryIcon) commentaryIcon.appendChild(createIconEl('radio', 16));
  if (scheduleIcon) scheduleIcon.appendChild(createIconEl('calendar', 16));
  playerSearchForm?.addEventListener('submit', async (e) => {
    e.preventDefault();
    await searchPlayerStats(playerSearchInput.value);
  });
}

function renderCardBody(el, text, { emptyClass = 'tcard-empty' } = {}) {
  if (!el) return;
  const content = (text || '').trim();
  if (!content) {
    el.innerHTML = `<p class="${emptyClass}">No data available.</p>`;
    return;
  }
  if (content.includes('\n')) {
    el.innerHTML = content
      .split('\n')
      .filter(Boolean)
      .map((line) => `<p class="tcard-line">${escapeHtml(line)}</p>`)
      .join('');
    return;
  }
  el.innerHTML = `<p class="tcard-line">${escapeHtml(content)}</p>`;
}

function renderPlayerStatsBody(text) {
  if (!playerStatsBody) return;
  const content = (text || '').trim();
  if (!content) {
    playerStatsBody.innerHTML = '<p class="tcard-empty">No data available.</p>';
    return;
  }
  const lines = content.split('\n').filter(Boolean);
  playerStatsBody.innerHTML = lines
    .map((line) => `<p class="tcard-line">${escapeHtml(line)}</p>`)
    .join('');
}

function renderPlayerStats(payload) {
  if (!playerStatsBody) return;

  const stats = typeof payload === 'string' ? { text: payload } : (payload || {});
  const text = (stats.text || '').trim();
  if (!text) {
    playerStatsBody.innerHTML = '<p class="tcard-empty">No data available.</p>';
    return;
  }

  const constructorLogo = stats.constructor_logo_url;
  const headshotUrl = constructorLogo || stats.headshot_url;
  const alt = stats.team || stats.player || 'Player';

  if (!headshotUrl) {
    renderPlayerStatsBody(text);
    return;
  }

  const thumbClass = constructorLogo ? 'player-thumb is-logo' : 'player-thumb';
  playerStatsBody.innerHTML = `
    <div class="player-stats-layout">
      <img class="${thumbClass}" src="${escapeHtml(headshotUrl)}" alt="${escapeHtml(alt)}" loading="lazy" />
      <div class="player-stats-copy">${text
        .split('\n')
        .filter(Boolean)
        .map((line) => `<p class="tcard-line">${escapeHtml(line)}</p>`)
        .join('')}</div>
    </div>`;
}

function escapeHtml(text) {
  return String(text)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function renderCommentary(text) {
  renderCardBody(commentaryBody, text);
}

function formatScheduleDate(iso) {
  if (!iso) return 'TBD';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return 'TBD';
  const day = date.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });
  const time = date.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
  return `${day} · ${time}`;
}

function scheduleStatusClass(state) {
  if (state === 'in') return 'sched-status is-live';
  if (state === 'post') return 'sched-status is-done';
  return 'sched-status';
}

function renderSchedule(data) {
  if (!scheduleBody) return;
  const schedule = data || {};
  const items = schedule.items || [];
  if (!items.length) {
    scheduleBody.innerHTML = `<p class="tcard-empty">${escapeHtml(schedule.text || 'No schedule available.')}</p>`;
    return;
  }

  const title = schedule.title
    ? `<p class="sched-title">${escapeHtml(schedule.title)}</p>`
    : '';

  const rows = items.map((item) => {
    const currentClass = item.current ? ' sched-row-current' : '';
    const sublabel = item.sublabel && item.sublabel !== item.label
      ? `<div class="sched-sublabel">${escapeHtml(item.sublabel)}</div>`
      : '';
    return `
      <div class="sched-row${currentClass}">
        <div class="sched-main">
          <div class="sched-label">${escapeHtml(item.label || 'Event')}</div>
          ${sublabel}
          <div class="sched-date">${escapeHtml(formatScheduleDate(item.date))}</div>
        </div>
        <div class="${scheduleStatusClass(item.state)}">${escapeHtml(item.status || 'Scheduled')}</div>
      </div>`;
  }).join('');

  scheduleBody.innerHTML = `${title}${rows}`;
}

function isRacingLeague(leagueId) {
  return (leagueId || '').toLowerCase() === 'f1';
}

function resetTelemetryCards() {
  const racing = currentGame && isRacingLeague(currentGame.league);
  if (playerSearchInput) {
    playerSearchInput.value = '';
    playerSearchInput.placeholder = racing ? 'Search driver name…' : 'Search player name…';
  }
  playerStatsBody.innerHTML = racing
    ? '<p class="tcard-empty">Enter a driver name above to view session results.</p>'
    : '<p class="tcard-empty">Enter a player name above to view stats.</p>';
  commentaryBody.innerHTML = '<p class="tcard-empty">Awaiting live commentary…</p>';
  scheduleBody.innerHTML = '<p class="tcard-empty">Loading schedule…</p>';
}

async function searchPlayerStats(name) {
  const query = (name || '').trim();
  if (!currentGame || !query) return;

  playerSearchBtn.disabled = true;
  playerStatsBody.innerHTML = '<p class="tcard-empty">Searching…</p>';

  try {
    const r = await fetch(
      `/api/player-stats?game_id=${encodeURIComponent(currentGame.id)}&player_name=${encodeURIComponent(query)}&league=${encodeURIComponent(currentGame.league || '')}`
    );
    if (!r.ok) throw new Error('player search failed');
    const { stats } = await r.json();
    renderPlayerStats(stats || { text: 'No stats found for this player.' });
  } catch {
    renderPlayerStats('Player search unavailable.');
  } finally {
    playerSearchBtn.disabled = false;
  }
}

function handleToolResult(evt) {
  const text = extractToolOutputText(evt.output);
  if (evt.name === 'create_engagement_hub') {
    handleEngagementHubResult(evt.output);
  } else if (evt.name === 'switch_game_context') {
    applyGameSwitch(evt.output);
  } else if (evt.name === 'get_player_stats') {
    renderPlayerStats(text);
  } else if (evt.name === 'get_recent_plays') {
    renderCommentary(text);
  } else if (evt.name === 'get_driver_result') {
    renderPlayerStats(text);
  } else if (evt.name === 'get_session_results') {
    renderCommentary(text);
  } else if ((evt.name === 'get_game_state' || evt.name === 'get_race_state') && currentGame?.id) {
    refreshGameState(currentGame.id);
  }
}

async function applyGameSwitch(output) {
  const text = extractToolOutputText(output);
  let payload;
  try {
    payload = JSON.parse(text);
  } catch {
    return false;
  }
  if (payload.action !== 'switch_game' || payload.status === 'error' || !payload.game?.id) {
    return false;
  }

  const game = payload.game;
  const league = (game.league || payload.league || 'nba').toLowerCase();

  const existingIdx = games.findIndex((g) => g.id === game.id);
  if (existingIdx >= 0) games[existingIdx] = { ...games[existingIdx], ...game };
  else games.push(game);

  if (!gamesByLeague[league]) gamesByLeague[league] = [];
  const leagueIdx = gamesByLeague[league].findIndex((g) => g.id === game.id);
  if (leagueIdx >= 0) {
    gamesByLeague[league][leagueIdx] = { ...gamesByLeague[league][leagueIdx], ...game };
  } else {
    gamesByLeague[league].push(game);
  }

  leaguePicker.value = league;
  updateLeagueIconBadge(league);
  renderPromptChips(league);
  populateMatchPicker(league);
  matchPicker.value = game.id;
  await updateActiveGameContext(game.id);

  if (interactionMode === 'voice') {
    addBubble(
      voiceTranscriptEl,
      'tool',
      `Switched cockpit to ${game.title}. Press Talk to Bud again for updated voice context.`,
    );
  }
  return true;
}

function setStatus(text, cls = '') {
  connStatus.textContent = text;
  connStatus.className = 'status-pill ' + cls;
}

function renderPromptChips(leagueId) {
  const chips = isRacingLeague(leagueId) ? F1_PROMPT_CHIPS : TEAM_PROMPT_CHIPS;
  promptsEl.innerHTML = chips.map(
    (chip) => `<button class="chip" data-q="${chip.q.replace(/"/g, '&quot;')}">${chip.label}</button>`
  ).join('');
  promptsEl.querySelectorAll('.chip').forEach((el) => {
    el.addEventListener('click', () => {
      sendAgentChat(el.getAttribute('data-q'), { viaChip: true });
    });
  });
}

function toolAlertText(name) {
  return TOOL_ALERTS[name] || `Running ${name.replace(/_/g, ' ')}…`;
}

function initStaticIcons() {
  voiceModeIcon.appendChild(createIconEl('mic', 14));
  chatModeIcon.appendChild(createIconEl('message-square', 14));
  micIcon.appendChild(createIconEl('mic', 28));
}

function setPickersLoading(message = 'Loading live networks…') {
  leaguePicker.disabled = true;
  matchPicker.disabled = true;
  leaguePicker.innerHTML = `<option value="">${message}</option>`;
  matchPicker.innerHTML = `<option value="">Loading matches…</option>`;
  leagueIconBadge.innerHTML = '';
  leagueIconBadge.appendChild(createIconEl('loader-circle', 24, 'icon-spin'));
}

function setPickersEmpty(message = 'No active networks') {
  leaguePicker.disabled = true;
  matchPicker.disabled = true;
  leaguePicker.innerHTML = `<option value="">${message}</option>`;
  matchPicker.innerHTML = `<option value="">No matches available</option>`;
}

function updateLeagueIconBadge(leagueId) {
  leagueIconBadge.innerHTML = '';
  const logoUrl = leagueLogoUrl(leagueId);
  if (logoUrl) {
    const img = document.createElement('img');
    img.className = 'league-mark';
    img.src = logoUrl;
    img.alt = `${leagueId} league`;
    leagueIconBadge.appendChild(img);
    return;
  }
  leagueIconBadge.appendChild(createIconEl(leagueIconName(leagueId), 24));
}

function setTeamMark(imgEl, url, alt) {
  if (!imgEl) return;
  if (url) {
    imgEl.src = url;
    imgEl.alt = alt || '';
    imgEl.classList.remove('is-hidden');
    return;
  }
  imgEl.removeAttribute('src');
  imgEl.alt = '';
  imgEl.classList.add('is-hidden');
}

function setInteractionMode(mode) {
  interactionMode = mode;
  const isVoice = mode === 'voice';

  document.body.classList.toggle('mode-voice', isVoice);
  document.body.classList.toggle('mode-chat', !isVoice);

  voiceModeBtn.classList.toggle('mode-btn-active', isVoice);
  chatModeBtn.classList.toggle('mode-btn-active', !isVoice);
  voiceModeBtn.setAttribute('aria-pressed', String(isVoice));
  chatModeBtn.setAttribute('aria-pressed', String(!isVoice));

  voiceTranscriptEl.classList.toggle('is-hidden', !isVoice);
  chatPanel.hidden = isVoice;
  chatPanel.classList.toggle('is-open', !isVoice);
  voiceControls.classList.toggle('is-minimized', !isVoice);

  if (!isVoice) {
    if (listening) stop();
    chatInput.focus();
  }
}

function scrollToBottom(el) {
  el.scrollTop = el.scrollHeight;
}

function addBubble(container, role, text, extraClass = '') {
  const b = document.createElement('div');
  b.className = `bubble ${role}${extraClass ? ' ' + extraClass : ''}`;
  b.textContent = text;
  container.appendChild(b);
  scrollToBottom(container);
  return b;
}

function addChatToolAlert(name) {
  const el = document.createElement('div');
  el.className = 'chat-tool-alert';
  el.innerHTML = toolAlertHtml(toolAlertText(name));
  chatStream.appendChild(el);
  scrollToBottom(chatStream);
}

function isInternalBudThought(text) {
  if (!text || !text.trim()) return true;
  const t = text.trim();
  if (/^\*\*[^*]+\*\*/.test(t)) return true;
  const lower = t.toLowerCase();
  return (
    lower.includes('initiating game')
    || lower.includes('retrieving game')
    || lower.includes("i'm dialing in")
    || lower.includes('gotta get the lowdown')
  );
}

function appendVoiceTranscript(role, text) {
  if (voiceRole !== role || !voiceBubble) {
    voiceBubble = addBubble(voiceTranscriptEl, role, text);
    voiceRole = role;
  } else {
    voiceBubble.textContent += text;
    scrollToBottom(voiceTranscriptEl);
  }
}

function endVoiceTurn() {
  voiceBubble = null;
  voiceRole = null;
}

function appendChatToken(text) {
  if (!chatBuddyBubble) {
    chatBuddyBubble = addBubble(chatStream, 'buddy', text);
  } else {
    chatBuddyBubble.textContent += text;
    scrollToBottom(chatStream);
  }
}

function endChatTurn() {
  chatBuddyBubble = null;
}

function addVoiceToolBubble(name, args) {
  const compact = JSON.stringify(args).replace(/[{}"]/g, '').replace(/,/g, ', ');
  addBubble(voiceTranscriptEl, 'tool', `→ ${name}(${compact})`);
}

async function consumeAgentSSE(response, handlers) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split('\n');
    buffer = lines.pop() || '';

    for (const line of lines) {
      if (!line.startsWith('data: ')) continue;
      const raw = line.slice(6).trim();
      if (!raw) continue;
      let evt;
      try { evt = JSON.parse(raw); } catch { continue; }
      handlers(evt);
    }
  }
}

async function sendAgentChat(message, { viaChip = false } = {}) {
  if (!currentGame || !message.trim()) return;

  const useChatUI = interactionMode === 'chat' || viaChip;

  if (useChatUI) {
    if (viaChip && interactionMode === 'voice') setInteractionMode('chat');
    addBubble(chatStream, 'user', message.trim());
    chatBuddyBubble = null;
  } else {
    addBubble(voiceTranscriptEl, 'user', message.trim());
    voiceBubble = null;
    voiceRole = null;
  }

  chatSend.disabled = true;

  const r = await fetch('/api/agent/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message: message.trim(), game_id: currentGame.id }),
  });

  if (!r.ok) {
    const err = await r.json().catch(() => ({}));
    const msg = err.detail || 'Agent request failed';
    if (useChatUI) addBubble(chatStream, 'buddy', msg);
    else addBubble(voiceTranscriptEl, 'model', msg);
    chatSend.disabled = false;
    return;
  }

  let gotResponse = false;

  await consumeAgentSSE(r, (evt) => {
    if (evt.type === 'status') {
      if (useChatUI) {
        const el = document.createElement('div');
        el.className = 'chat-tool-alert';
        el.innerHTML = toolAlertHtml(evt.text || 'Thinking…');
        chatStream.appendChild(el);
        scrollToBottom(chatStream);
      }
    } else if (evt.type === 'tool_call') {
      if (useChatUI) addChatToolAlert(evt.name);
      else addVoiceToolBubble(evt.name, evt.args);
      gotResponse = true;
    } else if (evt.type === 'tool_result') {
      handleToolResult(evt);
      gotResponse = true;
    } else if (evt.type === 'token') {
      if (useChatUI) appendChatToken(evt.text);
      else appendVoiceTranscript('model', evt.text);
      gotResponse = true;
    } else if (evt.type === 'error') {
      const msg = evt.text || 'Agent request failed';
      if (useChatUI) addBubble(chatStream, 'buddy', msg);
      else addBubble(voiceTranscriptEl, 'model', msg);
      gotResponse = true;
    } else if (evt.type === 'done') {
      if (useChatUI) endChatTurn();
      else endVoiceTurn();
    }
  });

  if (!gotResponse) {
    const fallback = 'Bud did not get a response. Check Gemini API quota or try again.';
    if (useChatUI) addBubble(chatStream, 'buddy', fallback);
    else addBubble(voiceTranscriptEl, 'model', fallback);
  }

  if (useChatUI) endChatTurn();
  else endVoiceTurn();
  chatSend.disabled = false;
}

function groupGamesByLeague(allGames, leagueDefs) {
  const grouped = Object.fromEntries((leagueDefs || []).map((l) => [l.id, []]));
  for (const g of allGames) {
    const key = (g.league || 'nba').toLowerCase();
    if (!grouped[key]) grouped[key] = [];
    grouped[key].push(g);
  }
  for (const key of Object.keys(grouped)) {
    grouped[key].sort((a, b) => {
      const rank = (g) => {
        if (g.status_state === 'in') return 0;
        const s = (g.status || '').toLowerCase();
        if (/progress|half|live/.test(s)) return 0;
        if (/scheduled|pre/.test(s)) return 2;
        if (/final|full time/.test(s)) return 4;
        return 3;
      };
      const dr = rank(a) - rank(b);
      if (dr !== 0) return dr;
      return (a.start_time || '').localeCompare(b.start_time || '');
    });
  }
  return grouped;
}

function formatMatchLabel(game) {
  const venue = game.venue || 'Venue TBD';
  const status = game.status || '';
  const live = game.status_state === 'in' || /progress|half|live/i.test(status);
  const prefix = live ? '● ' : '';
  const statusBit = status ? ` · ${status}` : '';
  return `${prefix}${game.title} — ${venue}${statusBit}`;
}

function populateLeaguePicker() {
  if (!leagues.length) {
    setPickersEmpty('No active networks');
    return;
  }
  leaguePicker.disabled = false;
  leaguePicker.innerHTML = leagues.map(
    (l) => `<option value="${l.id}">${l.label}</option>`
  ).join('');
}

function populateMatchPicker(leagueId) {
  const leagueGames = gamesByLeague[leagueId] || [];
  if (!leagueGames.length) {
    matchPicker.innerHTML = '<option value="">No matches in catalog</option>';
    matchPicker.disabled = true;
    return;
  }
  matchPicker.disabled = false;
  matchPicker.innerHTML = leagueGames.map((g) =>
    `<option value="${g.id}">${formatMatchLabel(g)}</option>`
  ).join('');
}

async function loadGames() {
  setPickersLoading();
  try {
    const r = await fetch('/api/games', { cache: 'no-store' });
    if (!r.ok) throw new Error('catalog fetch failed');
    const j = await r.json();

    if (j.status === 'initializing') {
      setPickersLoading('Initializing MCP catalog…');
      setTimeout(loadGames, 2000);
      return;
    }

    games = j.games || [];
    leagues = j.leagues || [];
    gamesByLeague = j.by_league || groupGamesByLeague(games, leagues);

    if (!games.length || j.status === 'empty') {
      setPickersEmpty('No active networks');
      $('gameTitle').textContent = 'Awaiting catalog sync';
      $('gameStatus').textContent = 'MCP directory empty';
      return;
    }

    populateLeaguePicker();

    const defaultGame = games.find((g) => g.id === j.default)
      || games.find((g) => g.status_state === 'in')
      || games[0];
    const defaultLeague = (defaultGame.league || leagues[0]?.id || 'nba').toLowerCase();
    leaguePicker.value = defaultLeague;
    updateLeagueIconBadge(defaultLeague);
    renderPromptChips(defaultLeague);
    populateMatchPicker(defaultLeague);
    matchPicker.value = defaultGame.id;
    await updateActiveGameContext(defaultGame.id);
  } catch {
    setPickersEmpty('Catalog unavailable');
    $('gameTitle').textContent = 'Catalog unavailable';
    $('gameStatus').textContent = 'Retry shortly';
  }
}

function paintGame(g) {
  if (!g) return;
  $('gameTitle').textContent = g.title;
  $('gameStatus').textContent = g.subtitle || g.venue || '—';
  paintScoreFromFinal(g.final);
}

function paintScoreFromFinal(final) {
  setTeamMark(awayMark, null);
  setTeamMark(homeMark, null);
  const m = (final || '').match(/^(\w+)\s+(\d+),\s+(\w+)\s+(\d+)/);
  if (m) {
    $('awayAbbr').textContent = m[1]; $('awayScore').textContent = m[2];
    $('homeAbbr').textContent = m[3]; $('homeScore').textContent = m[4];
  } else {
    $('awayAbbr').textContent = '—'; $('awayScore').textContent = '—';
    $('homeAbbr').textContent = '—'; $('homeScore').textContent = '—';
  }
}

function paintScoreFromState(state) {
  if (!state) return;
  if (state.model === 'racing' || (currentGame && isRacingLeague(currentGame.league))) {
    paintRaceState(state);
    return;
  }
  if (!state.teams || state.teams.length < 2) return;
  const away = state.teams.find((t) => t.homeAway === 'away') || state.teams[0];
  const home = state.teams.find((t) => t.homeAway === 'home') || state.teams[1];
  setTeamMark(awayMark, away.logo_url, away.name || away.abbreviation);
  setTeamMark(homeMark, home.logo_url, home.name || home.abbreviation);
  $('awayAbbr').textContent = away.abbreviation || '—';
  $('awayScore').textContent = away.score ?? '—';
  $('homeAbbr').textContent = home.abbreviation || '—';
  $('homeScore').textContent = home.score ?? '—';
  if (state.status) {
    const clock = state.clock ? ` · ${state.clock}` : '';
    $('gameStatus').textContent = `${state.status}${clock}`;
  }
}

function paintRaceState(state) {
  const podium = state.podium || [];
  const p1 = podium[0];
  const p2 = podium[1];
  setTeamMark(awayMark, p1?.constructor_logo_url || p1?.logo_url, p1?.team || p1?.name || p1?.abbreviation);
  setTeamMark(homeMark, p2?.constructor_logo_url || p2?.logo_url, p2?.team || p2?.name || p2?.abbreviation);
  $('awayAbbr').textContent = p1?.abbreviation || 'P1';
  $('awayScore').textContent = p1 ? String(p1.position ?? 1) : '—';
  $('homeAbbr').textContent = p2?.abbreviation || 'P2';
  $('homeScore').textContent = p2 ? String(p2.position ?? 2) : '—';
  const session = state.session || 'Session';
  const status = state.status || '—';
  $('gameStatus').textContent = `${session} · ${status}`;
  if (state.event_name) {
    $('gameTitle').textContent = state.event_name;
  }
}

function setTelemetryLoading() {
  const racing = currentGame && isRacingLeague(currentGame.league);
  setIconLabel(
    weatherTelemetry,
    'map-pin',
    racing ? 'Loading circuit conditions…' : 'Loading stadium conditions…'
  );
  setIconLabel(oddsTelemetry, 'trending-up', 'Loading DraftKings lines…');
  resetTelemetryCards();
}

async function refreshCommentaryCard(gameId) {
  try {
    const r = await fetch(`/api/recent-plays?game_id=${encodeURIComponent(gameId)}`);
    if (!r.ok) throw new Error('plays unavailable');
    const { plays } = await r.json();
    renderCommentary(plays.text || 'No live commentary available.');
  } catch {
    renderCommentary('Live commentary unavailable.');
  }
}

async function refreshScheduleCard(gameId) {
  try {
    const r = await fetch(
      `/api/schedule?game_id=${encodeURIComponent(gameId)}&league=${encodeURIComponent(currentGame?.league || '')}`
    );
    if (!r.ok) throw new Error('schedule unavailable');
    const { schedule } = await r.json();
    renderSchedule(schedule);
  } catch {
    renderSchedule({ text: 'Schedule unavailable.' });
  }
}

async function refreshGameState(gameId) {
  try {
    const r = await fetch(
      `/api/game-state?game_id=${encodeURIComponent(gameId)}&league=${encodeURIComponent(currentGame?.league || '')}`
    );
    if (!r.ok) return null;
    const { state } = await r.json();
    paintScoreFromState(state);
    return state;
  } catch {
    return null;
  }
}

async function refreshWeatherTelemetry(gameId) {
  const racing = currentGame && isRacingLeague(currentGame.league);
  try {
    const r = await fetch(`/api/stadium-weather?game_id=${encodeURIComponent(gameId)}`);
    if (!r.ok) throw new Error('weather unavailable');
    const { weather, venue } = await r.json();
    const prefix = racing ? 'Circuit' : (venue || 'Stadium');
    setIconLabel(weatherTelemetry, 'map-pin', `${prefix}: ${weather.text}`);
  } catch {
    setIconLabel(
      weatherTelemetry,
      'map-pin',
      racing ? 'Circuit weather unavailable' : 'Stadium weather unavailable'
    );
  }
}

async function refreshOddsTelemetry(gameId) {
  try {
    const r = await fetch(
      `/api/betting-odds?game_id=${encodeURIComponent(gameId)}&league=${encodeURIComponent(currentGame?.league || '')}`
    );
    if (!r.ok) throw new Error('odds unavailable');
    const { odds } = await r.json();
    const provider = odds?.provider || 'DraftKings';
    const label = odds?.available
      ? `${provider}: ${odds.text}`
      : odds?.text || 'DraftKings lines unavailable';
    setIconLabel(oddsTelemetry, 'trending-up', label);
  } catch {
    setIconLabel(oddsTelemetry, 'trending-up', 'DraftKings lines unavailable');
  }
}

async function refreshTelemetry(gameId) {
  setTelemetryLoading();
  const state = await refreshGameState(gameId);
  await Promise.all([
    refreshWeatherTelemetry(gameId),
    refreshOddsTelemetry(gameId),
    refreshCommentaryCard(gameId),
    refreshScheduleCard(gameId),
  ]);
  if (currentGame && state) {
    const opt = matchPicker.selectedOptions[0];
    if (opt && currentGame.title) {
      opt.textContent = formatMatchLabel(currentGame);
    }
  }
}

function startTelemetryPolling(gameId) {
  if (telemetryTimer) clearInterval(telemetryTimer);
  telemetryTimer = setInterval(() => refreshTelemetry(gameId), 60000);
}

async function updateActiveGameContext(gameId) {
  currentGame = games.find((g) => g.id === gameId) || null;
  if (!currentGame) return;

  if (!activeWatchParty || activeWatchParty.gameId !== gameId) {
    resetWatchPartyPanel();
  }

  renderPromptChips(currentGame.league || leaguePicker.value);
  resetTelemetryCards();
  paintGame(currentGame);
  await refreshTelemetry(gameId);
  startTelemetryPolling(gameId);

  if (listening) stop();
}

leaguePicker.addEventListener('change', () => {
  updateLeagueIconBadge(leaguePicker.value);
  renderPromptChips(leaguePicker.value);
  populateMatchPicker(leaguePicker.value);
  const first = (gamesByLeague[leaguePicker.value] || [])[0];
  if (first) {
    matchPicker.value = first.id;
    updateActiveGameContext(first.id);
  } else {
    currentGame = null;
    setTelemetryLoading();
    $('gameTitle').textContent = 'No matches in catalog';
    $('gameStatus').textContent = 'Select another league';
  }
});

matchPicker.addEventListener('change', () => {
  if (matchPicker.value) updateActiveGameContext(matchPicker.value);
});

voiceModeBtn.addEventListener('click', () => setInteractionMode('voice'));
chatModeBtn.addEventListener('click', () => setInteractionMode('chat'));

chatForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  if (chatSending) return;
  const text = chatInput.value.trim();
  if (!text) return;
  chatInput.value = '';
  chatSending = true;
  await sendAgentChat(text);
  chatSending = false;
  chatInput.focus();
});

async function openSocket() {
  return new Promise((resolve, reject) => {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    ws = new WebSocket(`${proto}://${location.host}/ws/live`);
    ws.binaryType = 'arraybuffer';
    ws.onopen = () => {
      ws.send(JSON.stringify({ type: 'start', game_id: currentGame.id }));
    };
    ws.onmessage = (ev) => {
      let msg;
      try { msg = JSON.parse(ev.data); } catch { return; }
      handleServerMessage(msg, resolve, reject);
    };
    ws.onclose = () => { setStatus('disconnected'); };
    ws.onerror = () => { setStatus('error', 'err'); reject(new Error('ws error')); };
  });
}

function handleServerMessage(msg, resolveReady, rejectReady) {
  if (msg.type === 'ready') {
    setStatus('live', 'ok');
    micLabel.textContent = 'Stop';
    budHasAudio = false;
    resolveReady && resolveReady();
  }
  else if (msg.type === 'error') { setStatus('error: ' + msg.message, 'err'); rejectReady && rejectReady(new Error(msg.message)); }
  else if (msg.type === 'audio') {
    if (!budHasAudio) {
      budHasAudio = true;
      endVoiceTurn();
    }
    playPcm(msg.data);
  }
  else if (msg.type === 'interrupted') { budHasAudio = false; handleBargeIn(); }
  else if (msg.type === 'transcript') {
    const role = msg.role === 'model' ? 'bud' : msg.role;
    if (role === 'bud' && (!budHasAudio || isInternalBudThought(msg.text))) return;
    appendVoiceTranscript(role, msg.text);
  }
  else if (msg.type === 'tool_call') { addVoiceToolBubble(msg.name, msg.args); }
  else if (msg.type === 'tool_result') { handleToolResult(msg); }
  else if (msg.type === 'turn_complete') { budHasAudio = false; endVoiceTurn(); }
}

function stopPlayback() {
  for (const src of playSources) {
    try { src.stop(0); } catch {}
  }
  playSources = [];
  nextPlayAt = 0;
  budSpeaking = false;
}

function handleBargeIn() {
  stopPlayback();
  endVoiceTurn();
}

function maybeBargeIn(rms) {
  if (!budSpeaking && !playSources.length) return;
  if (rms < BARGE_IN_RMS) return;
  // Local playback stop only — Gemini auto-detects user speech via realtime_input_config.
  handleBargeIn();
}

function base64ToInt16(b64) {
  const binary = atob(b64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return new Int16Array(bytes.buffer);
}

function playPcm(b64) {
  if (!playCtx) playCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 24000 });
  if (playCtx.state === 'suspended') playCtx.resume();
  const int16 = base64ToInt16(b64);
  const float32 = new Float32Array(int16.length);
  for (let i = 0; i < int16.length; i++) float32[i] = int16[i] / 32768;
  const buf = playCtx.createBuffer(1, float32.length, 24000);
  buf.copyToChannel(float32, 0);
  const src = playCtx.createBufferSource();
  src.buffer = buf;
  src.connect(playCtx.destination);
  const now = playCtx.currentTime;
  const start = Math.max(now + 0.02, nextPlayAt);
  src.start(start);
  nextPlayAt = start + buf.duration;
  budSpeaking = true;
  playSources.push(src);
  src.onended = () => {
    playSources = playSources.filter((s) => s !== src);
    if (!playSources.length) budSpeaking = false;
  };
}

async function startCapture() {
  mediaStream = await navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
  });
  captureCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 16000 });
  if (captureCtx.state === 'suspended') await captureCtx.resume();
  await captureCtx.audioWorklet.addModule('/static/pcm-worklet.js');
  const source = captureCtx.createMediaStreamSource(mediaStream);
  captureNode = new AudioWorkletNode(captureCtx, 'pcm-recorder');
  captureNode.port.onmessage = (e) => {
    if (!ws || ws.readyState !== 1) return;
    const pcm = e.data?.pcm;
    if (!pcm) return;
    maybeBargeIn(e.data.rms || 0);
    const bytes = new Uint8Array(pcm);
    let bin = '';
    for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
    ws.send(JSON.stringify({ type: 'audio', data: btoa(bin) }));
  };
  source.connect(captureNode);
  const sink = captureCtx.createGain();
  sink.gain.value = 0;
  captureNode.connect(sink).connect(captureCtx.destination);
}

async function start() {
  if (!currentGame || interactionMode !== 'voice') return;
  setStatus('connecting');
  micLabel.textContent = 'Connecting to Bud…';
  if (!playCtx) playCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 24000 });
  if (playCtx.state === 'suspended') await playCtx.resume();
  try {
    await openSocket();
    await startCapture();
    listening = true;
    micBtn.classList.add('live');
    micLabel.textContent = 'Stop';
  } catch (err) {
    stop();
    setStatus(err.message || 'failed to start', 'err');
    micLabel.textContent = 'Talk to Bud';
  }
}

function stop() {
  listening = false;
  micBtn.classList.remove('live');
  micLabel.textContent = 'Talk to Bud';
  stopPlayback();
  budHasAudio = false;
  if (captureNode) { try { captureNode.disconnect(); } catch {} captureNode = null; }
  if (captureCtx) { try { captureCtx.close(); } catch {} captureCtx = null; }
  if (mediaStream) { mediaStream.getTracks().forEach((t) => t.stop()); mediaStream = null; }
  if (ws) {
    if (ws.readyState <= 1) ws.close();
    ws = null;
  }
  setStatus('disconnected');
}

micBtn.addEventListener('click', () => listening ? stop() : start());

setInteractionMode('voice');
initStaticIcons();
initTelemetryCards();
initWatchPartyPanel();
renderPromptChips('nba');
setTelemetryLoading();
loadGames();
