/**
 * Pathways Map: the master workbook's connection to the public map.
 *
 * Staff never edit the map's data by hand. They use the "Pathways Map" menu, which opens a
 * sidebar to fix, hide or add a listing, or add or hide an orientation. Each change becomes one
 * row in the "Map Changes" tab. The map reads those rows (through this script's web app feed)
 * on every update, checks them again and reports back whether each one is live.
 *
 * Every hour this script also copies what the map publishes into read-only tabs:
 *   - "On the Map": every listing students can find on the map.
 *   - "Live Orientations": upcoming orientations and info sessions for staff. The public map does not show them.
 *   - "Needs Attention": anything a person should look at (broken links, changes that need a fix).
 *   - "Sync Status": every data source behind the map and whether it is working.
 * If the map cannot be reached or returns unexpected data, nothing is overwritten.
 */

const MAP_SITE = 'https://ajolguin.github.io/california-wioa-workforce-map-preview/';
const DEFAULT_REPO = 'ajolguin/california-wioa-workforce-map-preview';
const TZ = 'America/Los_Angeles';
const GUIDE_TAB = 'How to Update the Map';
const CHANGES_TAB = 'Map Changes';
const LISTINGS_TAB = 'On the Map';
const LIVE_TAB = 'Live Orientations';
const ATTENTION_TAB = 'Needs Attention';
const STATUS_TAB = 'Sync Status';
const MAIN_TABS = [GUIDE_TAB, CHANGES_TAB, LISTINGS_TAB, LIVE_TAB, ATTENTION_TAB, STATUS_TAB];
// Earlier hand-maintained tabs. They are hidden, never deleted, so nothing that refers to them breaks.
const LEGACY_TABS = ['Start Here', 'Local WIOA', 'California Conservation Corps', 'Federal Job Corps',
  'Local Conservation Corps', 'YouthBuild', 'Centers', 'Orientations', 'Comprehensive', 'Affiliate', 'County View',
  'Referral Resources', 'Programs', 'Import Queue', 'Samples — Do Not Publish'];

const CHANGE_HEADERS = ['Status', 'Change', 'Listing or session', 'What changes', 'Note', 'Submitted by',
  'Submitted (PT)', 'Change ID', 'Change data (automatic — do not edit)'];
const FEED_COLUMNS = ['change_id', 'action', 'kind', 'target_id', 'name', 'pathway', 'residential', 'address',
  'address2', 'city', 'zip', 'county', 'lat', 'lng', 'phone', 'website', 'apply_url', 'date', 'start', 'end',
  'delivery', 'venue', 'submitted'];
const LISTING_HEADERS = ['Name', 'Program type', 'Live-in', 'Street address', 'Suite or building', 'City', 'ZIP',
  'County', 'Phone', 'Website', 'How to apply', 'Changed by staff', 'Map ID'];
const LIVE_HEADERS = ['Title', 'Date', 'Time (PT)', 'In person or online', 'Where', 'Street address', 'City',
  'County', 'Organizer page', 'Listed by', 'Session ID'];
const ATTENTION_HEADERS = ['What needs attention', 'Listing, session or source', 'What the map did', 'What to do'];
const STATUS_HEADERS = ['Source', 'What it provides', 'How it updates', 'County', 'Working?',
  'Last updated (PT)', 'Last checked (PT)', 'Records or upcoming sessions', 'Problem or note', 'Source URL',
  'Source ID'];

const PATHWAY_LABELS = {
  'local-wioa': 'WIOA', 'california-conservation-corps': 'California Conservation Corps',
  'job-corps': 'Federal Job Corps', 'local-conservation-corps': 'Local Conservation Corps', youthbuild: 'YouthBuild',
  'other-programs': 'Other youth program',
};
const LIVE_IN_LABELS = {
  Residential: 'Live-in', 'Non-residential': 'Commute (no housing)', Both: 'Live-in or commute',
  'Not confirmed': 'Not confirmed',
};
const HEALTHY = ['ok', 'paused'];
const STATUS_LABELS = {
  ok: 'Working', failed: 'Failing — showing last good listings', stale: 'Not working — listings removed',
  'needs-review': 'Needs review — page changed', 'needs-confirmation': 'Checking a large drop in sessions',
  paused: 'Paused',
};
const METHOD_LABELS = {
  tribe: 'Calendar sync, 5 times a day', ics: 'Calendar sync, 5 times a day', jsonld: 'Calendar sync, 5 times a day',
  mec: 'Calendar sync, 5 times a day', sitemap: 'Calendar sync, 5 times a day', watch: 'Page-change check, 5 times a day',
};
const CHANGE_STATES = {
  live: '✓ On the map', done: '✓ Already off the map', sessionLive: '✓ In Live Orientations',
  sessionDone: '✓ Already gone from Live Orientations', ended: 'Ended — the date has passed',
  rejected: '⚠ Needs a fix', waiting: '⏳ Waiting for the next map update',
};

/* ---------- Menu and setup ---------- */

function onOpen() {
  SpreadsheetApp.getUi().createMenu('Pathways Map')
    .addItem('Update the map…', 'showSidebar')
    .addItem('Undo the selected change', 'undoSelectedChange')
    .addSeparator()
    .addItem('Refresh these tabs from the map', 'syncFromMap')
    .addItem('Publish changes to the map now', 'publishNow')
    .addSeparator()
    .addSubMenu(SpreadsheetApp.getUi().createMenu('Setup')
      .addItem('1. Set up the workbook', 'setupWorkbook')
      .addItem('2. Connect to GitHub for instant updates', 'connectGitHub'))
    .addToUi();
}

function showSidebar() {
  const html = HtmlService.createTemplateFromFile('Sidebar').evaluate().setTitle('Update the map');
  SpreadsheetApp.getUi().showSidebar(html);
}

function setupWorkbook() {
  const book = SpreadsheetApp.getActive();
  writeGuide_(book);
  const changes = book.getSheetByName(CHANGES_TAB) || book.insertSheet(CHANGES_TAB);
  if (changes.getLastRow() === 0) {
    changes.getRange(1, 1, 1, CHANGE_HEADERS.length).setValues([CHANGE_HEADERS]).setFontWeight('bold')
      .setBackground('#14294a').setFontColor('#ffffff');
    changes.setFrozenRows(1);
    changes.setColumnWidths(1, 1, 190);
    changes.setColumnWidths(2, 1, 150);
    changes.setColumnWidths(3, 1, 260);
    changes.setColumnWidths(4, 1, 340);
    changes.setColumnWidths(5, 3, 170);
  }
  changes.hideColumns(8, 2);
  changes.protect().setDescription('Use Pathways Map → Update the map to add changes').setWarningOnly(true);
  [LISTINGS_TAB, LIVE_TAB, ATTENTION_TAB, STATUS_TAB].forEach(name => book.getSheetByName(name) || book.insertSheet(name));
  MAIN_TABS.forEach((name, index) => {
    const sheet = book.getSheetByName(name);
    book.setActiveSheet(sheet);
    book.moveActiveSheet(index + 1);
  });
  LEGACY_TABS.forEach(name => {
    const sheet = book.getSheetByName(name);
    if (sheet) sheet.hideSheet();
  });
  installTriggers_();
  syncFromMap();
  book.setActiveSheet(book.getSheetByName(GUIDE_TAB));
  SpreadsheetApp.getUi().alert('The workbook is set up.\n\nUse Pathways Map → Update the map… to make changes. ' +
    'The tabs refresh from the map every hour. The older tabs are hidden, not deleted; View → Hidden sheets shows them again.');
}

function installTriggers_() {
  ScriptApp.getProjectTriggers()
    .filter(trigger => ['syncFromMap', 'hourlyUpdate'].indexOf(trigger.getHandlerFunction()) !== -1)
    .forEach(trigger => ScriptApp.deleteTrigger(trigger));
  ScriptApp.newTrigger('hourlyUpdate').timeBased().everyHours(1).create();
}

function writeGuide_(book) {
  const sheet = book.getSheetByName(GUIDE_TAB) || book.insertSheet(GUIDE_TAB);
  sheet.clear();
  const rows = [
    ['How to update the Pathways map'],
    [''],
    ['The map updates itself several times a day from official sources. Use this workbook only when you spot something wrong or missing.'],
    [''],
    ['To fix, hide or add a listing or orientation'],
    ['1. Open the menu Pathways Map → Update the map…'],
    ['2. Pick what you want to do, find the listing, and fill in only what is wrong. Leave everything else blank.'],
    ['3. Press Save. Your change appears in the Map Changes tab with its status.'],
    [''],
    ['What the statuses mean'],
    ['✓ On the map — your change is live.'],
    ['⏳ Waiting for the next map update — it will go live within a few minutes (or within about 4 hours if instant updates are off).'],
    ['⚠ Needs a fix — read the message next to it, then undo the change and submit it again.'],
    [''],
    ['To undo a change: click its row in Map Changes, then Pathways Map → Undo the selected change.'],
    [''],
    ['The tabs'],
    ['Map Changes — every change staff have made. Use the menu to add to it.'],
    ['On the Map — every listing students can find right now. Read-only; refreshed every hour.'],
    ['Live Orientations — upcoming orientations and info sessions from organizer calendars, plus any staff added. ' +
      'For staff only: students do not see these on the map, and only some centers publish a calendar. Read-only.'],
    ['Needs Attention — broken links, live-in corrections and anything else a person should check.'],
    ['Sync Status — every source the map reads, and whether it is working.'],
    [''],
    ['The map checks every website link and the live-in status of Conservation Corps and Job Corps campuses each day. ' +
      'A link that stays broken is taken off the map, and a live-in label that the official site no longer supports is corrected, ' +
      'so students are never sent somewhere that is wrong.'],
  ];
  sheet.getRange(1, 1, rows.length, 1).setValues(rows).setWrap(true).setVerticalAlignment('top');
  sheet.setColumnWidth(1, 760);
  sheet.getRange(1, 1).setFontSize(16).setFontWeight('bold').setFontColor('#14294a');
  [5, 10, 17].forEach(row => sheet.getRange(row, 1).setFontWeight('bold').setFontColor('#14294a'));
  sheet.setHiddenGridlines(true);
}

/* ---------- Sidebar data ---------- */

function getListings() {
  const data = mapData_();
  return listingRecords(data).map(r => ({
    id: String(r.id), name: r.name, type: typeLabel_(r), pathway: r.pathway || 'local-wioa',
    residential: r.residential || '', address: r.address || '', address2: r.address2 || '', city: r.city || '',
    zip: r.zip || '', county: r.county || '', phone: r.phone || '', website: r.website || r.sourceUrl || '',
    apply: r.referral || '', center: !isProgram_(r),
  }));
}

function getSessions() {
  const data = mapData_();
  const today = today_(new Date());
  return (data.orientations || [])
    .filter(item => (item.date || item.through || '9999') >= today && item.type !== 'Organizer calendar')
    .sort((a, b) => (a.date || '9999').localeCompare(b.date || '9999'))
    .map(item => ({id: item.id, name: item.name, date: item.date || '', when: item.when || '',
      where: item.venue || '', county: item.county || '', synced: Boolean(item.sourceId)}));
}

function getSetupState() {
  const props = PropertiesService.getScriptProperties();
  return {instant: Boolean(props.getProperty('GITHUB_TOKEN'))};
}

/* ---------- Submitting changes ---------- */

function submitChange(change) {
  const clean = validateChange(change);
  if (clean.needsPlace) Object.assign(clean.fields, geocode_(clean.fields));
  const book = SpreadsheetApp.getActive();
  const sheet = book.getSheetByName(CHANGES_TAB);
  if (!sheet) throw new Error('Run Pathways Map → Setup → Set up the workbook first.');
  const now = new Date();
  const id = 'chg-' + Utilities.formatDate(now, TZ, 'yyyyMMdd') + '-' +
    Utilities.getUuid().replace(/-/g, '').slice(0, 6).toLowerCase();
  const feed = Object.assign({change_id: id, action: clean.action, kind: clean.kind, target_id: clean.targetId || '',
    submitted: now.toISOString()}, clean.fields);
  const lock = LockService.getDocumentLock();
  lock.waitLock(30000);
  try {
    sheet.appendRow([CHANGE_STATES.waiting, changeLabel(clean), clean.targetName || clean.fields.name || '',
      changeSummary(clean), String(change.note || '').slice(0, 500), Session.getActiveUser().getEmail() || '',
      Utilities.formatDate(now, TZ, 'MMM d, yyyy h:mm a'), id, JSON.stringify(feed)]);
  } finally {
    lock.releaseLock();
  }
  const sent = requestPublish_(true);
  const where = clean.kind === 'orientation' ? 'in Live Orientations' : 'on the map';
  return {id: id, message: sent ? 'Saved. It will be ' + where + ' in about 10 minutes.'
    : 'Saved. It will be ' + where + ' after the next update (within about 4 hours).'};
}

/** Shared with the tests: checks a sidebar change and returns {action, kind, targetId, fields, needsPlace}. */
function validateChange(change) {
  const action = change.action;
  const kind = change.kind;
  if (['fix', 'add', 'hide'].indexOf(action) === -1 || ['listing', 'orientation'].indexOf(kind) === -1 ||
      (kind === 'orientation' && action === 'fix')) {
    throw new Error('Choose what you want to do first.');
  }
  const raw = change.fields || {};
  const fields = {};
  Object.keys(raw).forEach(key => {
    const value = String(raw[key] == null ? '' : raw[key]).trim();
    if (value && FEED_COLUMNS.indexOf(key) !== -1) fields[key] = value;
  });
  if ((action === 'fix' || action === 'hide') && !change.targetId) throw new Error('Pick the listing first.');
  if (action === 'hide') return {action, kind, targetId: change.targetId, targetName: change.targetName, fields: {}};
  ['website', 'apply_url'].forEach(key => {
    if (fields[key] && !/^https?:\/\/[^\s/]+\.[^\s]+$/i.test(fields[key])) {
      if (/^[^\s/]+\.[^\s]+$/.test(fields[key])) fields[key] = 'https://' + fields[key];
      else throw new Error('Web addresses should look like https://example.org/page');
    }
  });
  if (fields.zip && !/^9[0-6]\d{3}$/.test(fields.zip)) throw new Error('Use a five-digit California ZIP code.');
  if (fields.phone && fields.phone.replace(/\D/g, '').length < 10) throw new Error('Include the area code in the phone number.');
  if (action === 'fix' && !Object.keys(fields).length) throw new Error('Change at least one field before saving.');
  if (kind === 'listing' && action === 'add') {
    const missing = [['name', 'name'], ['pathway', 'program type'], ['address', 'street address'], ['city', 'city'],
      ['zip', 'ZIP code']].filter(pair => !fields[pair[0]]).map(pair => pair[1]);
    if (missing.length) throw new Error('Please add the ' + missing.join(', ') + '.');
    if (!fields.website && !fields.phone) throw new Error('Please add a website or phone number so students can reach them.');
  }
  if (kind === 'orientation') {
    if (!fields.name || !fields.date || !fields.start || !fields.delivery || !fields.website) {
      throw new Error('Please add the title, date, start time, in person or online, and the organizer’s page.');
    }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(fields.date)) throw new Error('Pick the date from the calendar.');
    if (fields.end && fields.end < fields.start) throw new Error('The end time is before the start time.');
    if (fields.delivery === 'In person' && (!fields.address || !fields.city || !fields.zip)) {
      throw new Error('In-person sessions need a street address, city and ZIP code.');
    }
  }
  const placeChanged = Boolean(fields.address || fields.city || fields.zip);
  const needsPlace = placeChanged && !(kind === 'orientation' && fields.delivery === 'Online');
  if (action === 'fix' && placeChanged) {
    const current = change.current || {};
    ['address', 'city', 'zip'].forEach(key => { if (!fields[key] && current[key]) fields[key] = current[key]; });
  }
  return {action, kind, targetId: change.targetId || '', targetName: change.targetName || '', fields, needsPlace};
}

function geocode_(fields) {
  const query = [fields.address, fields.city, 'CA', fields.zip].filter(Boolean).join(', ');
  const response = Maps.newGeocoder().setRegion('us').geocode(query);
  const result = response.status === 'OK' && response.results[0];
  if (!result) throw new Error('Google could not find “' + query + '”. Check the street and city.');
  const part = type => (result.address_components.filter(c => c.types.indexOf(type) !== -1)[0] || {});
  if (part('administrative_area_level_1').short_name !== 'CA') throw new Error('That address is not in California.');
  if (result.partial_match || ['street_address', 'premise', 'subpremise', 'establishment', 'point_of_interest']
      .every(type => result.types.indexOf(type) === -1)) {
    throw new Error('Google could not find that exact address (' + result.formatted_address +
      '). Check the street number and spelling.');
  }
  const county = part('administrative_area_level_2').long_name || '';
  return {lat: String(result.geometry.location.lat), lng: String(result.geometry.location.lng),
    county: county, zip: fields.zip || part('postal_code').short_name || ''};
}

function changeLabel(change) {
  if (change.kind === 'orientation') return change.action === 'add' ? 'Add an orientation' : 'Hide an orientation';
  return {fix: 'Fix a listing', add: 'Add a listing', hide: 'Hide a listing'}[change.action];
}

function changeSummary(change) {
  const f = change.fields;
  if (change.action === 'hide') return 'Remove from the map';
  const labels = {name: 'Name', pathway: 'Program type', residential: 'Live-in', address: 'Address', address2: 'Suite',
    city: 'City', zip: 'ZIP', phone: 'Phone', website: 'Website', apply_url: 'How to apply', date: 'Date',
    start: 'Starts', end: 'Ends', delivery: 'Format', venue: 'Where'};
  return Object.keys(labels).filter(key => f[key]).map(key => {
    const value = key === 'pathway' ? PATHWAY_LABELS[f[key]] || f[key]
      : key === 'residential' ? LIVE_IN_LABELS[f[key]] || f[key] : f[key];
    return labels[key] + ': ' + value;
  }).join('\n');
}

function undoSelectedChange() {
  const ui = SpreadsheetApp.getUi();
  const sheet = SpreadsheetApp.getActiveSheet();
  const row = sheet.getActiveRange() && sheet.getActiveRange().getRow();
  if (sheet.getName() !== CHANGES_TAB || !row || row < 2) {
    ui.alert('Click the change you want to undo in the Map Changes tab, then try again.');
    return;
  }
  const values = sheet.getRange(row, 1, 1, CHANGE_HEADERS.length).getValues()[0];
  const answer = ui.alert('Undo this change?', values[1] + ': ' + values[2] + '\n\n' + values[3], ui.ButtonSet.YES_NO);
  if (answer !== ui.Button.YES) return;
  sheet.deleteRow(row);
  const sent = requestPublish_(true);
  SpreadsheetApp.getActive().toast(sent ? 'Undone. The map will update in about 5 minutes.'
    : 'Undone. The map updates within about 4 hours.');
}

/* ---------- The feed the map reads ---------- */

function doGet() {
  return ContentService.createTextOutput(feedCsv(changeRows_())).setMimeType(ContentService.MimeType.CSV);
}

function changeRows_() {
  const sheet = SpreadsheetApp.getActive().getSheetByName(CHANGES_TAB);
  if (!sheet || sheet.getLastRow() < 2) return [];
  return sheet.getRange(2, 1, sheet.getLastRow() - 1, CHANGE_HEADERS.length).getValues().map(row => row[8]);
}

function feedCsv(jsonCells) {
  const rows = jsonCells.map(cell => {
    try { return JSON.parse(cell); } catch (error) { return null; }
  }).filter(Boolean);
  const quote = value => {
    const text = String(value == null ? '' : value);
    return /[",\n\r]/.test(text) ? '"' + text.replace(/"/g, '""') + '"' : text;
  };
  return [FEED_COLUMNS.join(',')].concat(rows.map(row => FEED_COLUMNS.map(key => quote(row[key])).join(','))).join('\n') + '\n';
}

/* ---------- Starting map updates on GitHub ---------- */

/** Why a pasted web app URL can't be used as the map's feed, or '' when it can. */
function feedUrlProblem(url, fetchFeed) {
  if (!/^https:\/\/script\.google\.com\/macros\/s\/[\w-]+\/exec$/.test(url)) {
    if (/\/a\/macros\//.test(url) || /\/dev$/.test(url)) {
      return 'That address only works for signed-in editors. In Deploy → Manage deployments, set "Who has access" ' +
        'to "Anyone", then copy the Web app URL shown there.';
    }
    return 'Copy the Web app URL from Deploy → Manage deployments. It starts with ' +
      'https://script.google.com/macros/s/ and ends with /exec.';
  }
  const response = fetchFeed(url);
  if (response.code === 200 && response.text.indexOf(FEED_COLUMNS[0] + ',') === 0) return '';
  if (response.code === 404) {
    return 'Google says that deployment does not exist. Copy the Web app URL again from Deploy → Manage deployments.';
  }
  return 'That web app did not return the Map Changes feed. In Deploy → Manage deployments, check "Execute as: Me" ' +
    'and "Who has access: Anyone", and that the deployment uses the latest version of this script.';
}

function connectGitHub() {
  const ui = SpreadsheetApp.getUi();
  const props = PropertiesService.getScriptProperties();
  const url = ui.prompt('Web app URL', 'In the Apps Script editor open Deploy → Manage deployments and copy the ' +
    'Web app URL (it ends in /exec). No deployment yet? Use Deploy → New deployment → Web app, with ' +
    '"Execute as: Me" and "Who has access: Anyone".', ui.ButtonSet.OK_CANCEL);
  if (url.getSelectedButton() !== ui.Button.OK) return;
  const feedUrl = url.getResponseText().trim();
  const problem = feedUrlProblem(feedUrl, address => {
    const response = UrlFetchApp.fetch(address, {muteHttpExceptions: true, followRedirects: true});
    return {code: response.getResponseCode(), text: response.getContentText()};
  });
  if (problem) {
    ui.alert(problem + '\n\nThen run this step again.');
    return;
  }
  const savedToken = props.getProperty('GITHUB_TOKEN');
  const repo = ui.prompt('GitHub repository', 'Owner and name, for example ' + DEFAULT_REPO +
    '. Leave blank to use ' + (props.getProperty('GITHUB_REPO') || DEFAULT_REPO) + '.', ui.ButtonSet.OK_CANCEL);
  if (repo.getSelectedButton() !== ui.Button.OK) return;
  const token = ui.prompt('GitHub access token', 'Paste a fine-grained token limited to this one repository with ' +
    '"Actions: Read and write" permission. It is stored in this script only.' +
    (savedToken ? '\n\nLeave blank to keep the token you connected before.' : ''), ui.ButtonSet.OK_CANCEL);
  if (token.getSelectedButton() !== ui.Button.OK) return;
  const newToken = token.getResponseText().trim() || savedToken;
  if (!newToken) return;
  props.setProperties({GITHUB_REPO: repo.getResponseText().trim() || props.getProperty('GITHUB_REPO') || DEFAULT_REPO,
    GITHUB_TOKEN: newToken, FEED_URL: feedUrl});
  if (!dispatch_({staff_only: 'true', feed_url: feedUrl})) {
    props.deleteProperty('GITHUB_TOKEN');
    ui.alert('GitHub did not accept that token. Check that it has "Actions: Read and write" for the repository.');
    return;
  }
  ui.alert('Connected. Staff changes now reach the map in about 5 minutes, and the workbook starts a map update ' +
    'whenever GitHub’s own schedule runs late.');
}

function publishNow() {
  const sent = requestPublish_(true);
  SpreadsheetApp.getActive().toast(sent ? 'The map will update in about 5 minutes.'
    : 'Instant updates are off. Use Pathways Map → Setup → Connect to GitHub to turn them on.');
}

function requestPublish_(staffOnly) {
  if (!PropertiesService.getScriptProperties().getProperty('GITHUB_TOKEN')) return false;
  const sent = dispatch_({staff_only: staffOnly ? 'true' : 'false'});
  const pending = ScriptApp.getProjectTriggers().some(trigger => trigger.getHandlerFunction() === 'syncFromMap');
  if (sent && !pending) ScriptApp.newTrigger('syncFromMap').timeBased().after(6 * 60 * 1000).create();
  return sent;
}

function dispatch_(inputs) {
  const props = PropertiesService.getScriptProperties();
  const token = props.getProperty('GITHUB_TOKEN');
  if (!token) return false;
  const repo = props.getProperty('GITHUB_REPO') || DEFAULT_REPO;
  const response = UrlFetchApp.fetch('https://api.github.com/repos/' + repo + '/actions/workflows/pages.yml/dispatches', {
    method: 'post', contentType: 'application/json', muteHttpExceptions: true,
    headers: {Authorization: 'Bearer ' + token, Accept: 'application/vnd.github+json'},
    payload: JSON.stringify({ref: 'main', inputs: inputs}),
  });
  return response.getResponseCode() === 204;
}

/** Hourly: refresh the tabs, and start a full map update when GitHub's own schedule has fallen behind. */
function hourlyUpdate() {
  ScriptApp.getProjectTriggers()
    .filter(trigger => trigger.getHandlerFunction() === 'syncFromMap' && trigger.getEventType() === ScriptApp.EventType.CLOCK)
    .forEach(trigger => ScriptApp.deleteTrigger(trigger));
  const status = syncFromMap();
  const hour = Number(Utilities.formatDate(new Date(), TZ, 'H'));
  const age = status && status.lastRunAt ? (Date.now() - new Date(status.lastRunAt)) / 3600000 : Infinity;
  if (hour >= 6 && hour <= 21 && age > 4.5) requestPublish_(false);
}

/* ---------- Copying the map into the workbook ---------- */

function syncFromMap() {
  const data = mapData_(true);
  const status = fetchJson_(MAP_SITE + 'orientation-sync-status.json');
  const now = new Date();
  const lock = LockService.getDocumentLock();
  lock.waitLock(30000);
  try {
    const book = SpreadsheetApp.getActive();
    writeTable_(book, LISTINGS_TAB, LISTING_HEADERS, listingRows(data));
    writeTable_(book, LIVE_TAB, LIVE_HEADERS, liveRows(data.orientations || [], today_(now)));
    if (status) {
      writeTable_(book, STATUS_TAB, STATUS_HEADERS, statusRows(status, now));
      writeTable_(book, ATTENTION_TAB, ATTENTION_HEADERS, attentionRows(status, changeNames_(book)));
      updateChangeStatuses_(book, status.staffChanges);
    }
    const note = 'Copied from the map ' + Utilities.formatDate(now, TZ, 'MMM d, yyyy h:mm a') +
      ' PT. Read-only: use Pathways Map → Update the map… to change anything.';
    [LISTINGS_TAB, LIVE_TAB].forEach(name => book.getSheetByName(name).getRange(1, 1).setNote(note));
  } finally {
    lock.releaseLock();
  }
  return status;
}

function mapData_(fresh) {
  const cache = CacheService.getScriptCache();
  if (!fresh) {
    const cached = cache.get('map-data');
    if (cached) return JSON.parse(cached);
  }
  const data = fetchJson_(MAP_SITE + 'map-data.json') || fetchJson_(MAP_SITE + 'directory-data.json');
  if (!data || data.schemaVersion !== 1 || !Array.isArray(data.programs)) {
    throw new Error('The map data could not be read. The workbook was left unchanged.');
  }
  if (!Array.isArray(data.centers)) data.centers = [];
  try { cache.put('map-data', JSON.stringify(data), 600); } catch (error) { /* too large to cache */ }
  return data;
}

function isProgram_(record) {
  return record.type === 'Program' || record.type === 'Youth program';
}

function typeLabel_(record) {
  return isProgram_(record) ? PATHWAY_LABELS[record.pathway] || 'Youth program' : PATHWAY_LABELS['local-wioa'];
}

function listingRecords(data) {
  return (data.centers || []).concat(data.programs || [])
    .slice().sort((a, b) => String(a.county).localeCompare(String(b.county)) || String(a.name).localeCompare(String(b.name)));
}

function listingRows(data) {
  return listingRecords(data).map(r => [
    r.name, typeLabel_(r), isProgram_(r) ? LIVE_IN_LABELS[r.residential] || 'Not confirmed' : '',
    r.address || '', r.address2 || '', r.city || '', r.zip || '', r.county || '', r.phone || '',
    r.website || r.sourceUrl || '', r.referral || '', r.staffEdited || r.staffAdded ? 'Yes' : '', String(r.id),
  ]);
}

function liveRows(orientations, today) {
  return orientations
    .filter(item => !(item.date && item.date < today) && !(item.through && item.through < today) &&
      item.type !== 'Organizer calendar')
    .sort((a, b) => (a.date || '9999').localeCompare(b.date || '9999') || String(a.id).localeCompare(String(b.id)))
    .map(item => [
      item.name, item.date || (item.through ? 'Ongoing until ' + item.through : 'Ongoing'), item.when || '',
      item.delivery || '', item.venue || '', item.address || '', item.city || '', item.county || '',
      item.sourceUrl || '',
      item.sourceId ? 'Organizer calendar (automatic)' : item.staffEntered ? 'Pathways staff (Map Changes)' : 'Staff listing',
      item.id,
    ]);
}

function changeNames_(book) {
  const sheet = book.getSheetByName(CHANGES_TAB);
  const names = {};
  if (!sheet || sheet.getLastRow() < 2) return names;
  sheet.getRange(2, 1, sheet.getLastRow() - 1, CHANGE_HEADERS.length).getValues()
    .forEach(row => { names[row[7]] = row[1] + ': ' + row[2]; });
  return names;
}

function attentionRows(status, changeNames) {
  const rows = [];
  const feed = status.staffChanges || {};
  if (feed.state === 'failed') {
    rows.push(['The map could not read the Map Changes tab', 'Map Changes',
      'Kept using the changes it last read' + (feed.lastGoodAt ? ' (' + pacific_(feed.lastGoodAt, true) + ')' : ''),
      'Check that the script is still deployed as a web app, then use Publish changes to the map now.']);
  }
  Object.keys(feed.results || {}).forEach(id => {
    const result = feed.results[id];
    if (result.state === 'rejected') {
      rows.push(['A staff change was not applied: ' + result.message, (changeNames || {})[id] || id,
        'Left the map unchanged', 'Undo the change in Map Changes and submit a corrected one.']);
    }
  });
  ((status.listingChecks || {}).flags || []).forEach(flag => rows.push([
    flag.problem, flag.name, flag.action,
    flag.problem.indexOf('link') !== -1 ? 'Find the right web address and use Update the map → Fix a listing.'
      : flag.handled ? 'Nothing — it comes back automatically when the official page changes.'
        : 'Confirm with the provider, then fix the listing if needed.',
  ]));
  sourceList_(status)
    .filter(source => source.status && HEALTHY.indexOf(source.status) === -1)
    .forEach(source => rows.push([
      'Orientation source: ' + (STATUS_LABELS[source.status] || source.status), source.organizer || source.id,
      source.status === 'stale' ? 'Removed its sessions so staff do not see old dates' : 'Kept its last good sessions',
      source.lastError || 'Adrian will check the source.',
    ]));
  return rows;
}

function updateChangeStatuses_(book, staffChanges) {
  const sheet = book.getSheetByName(CHANGES_TAB);
  if (!sheet || sheet.getLastRow() < 2 || !staffChanges) return;
  const results = staffChanges.results || {};
  const range = sheet.getRange(2, 1, sheet.getLastRow() - 1, CHANGE_HEADERS.length);
  const values = range.getValues();
  const statuses = values.map(row => [changeStatus(results[row[7]], /orientation/.test(row[1]))]);
  sheet.getRange(2, 1, statuses.length, 1).setValues(statuses);
  sheet.getRange(2, 1, statuses.length, 1).setBackgrounds(statuses.map(row => [
    row[0].indexOf('✓') === 0 ? '#e3f4e8' : row[0].indexOf('⚠') === 0 ? '#fde7e9' : '#fff7e0']));
}

function changeStatus(result, isSession) {
  if (!result) return CHANGE_STATES.waiting;
  const session = isSession && (result.state === 'live' || result.state === 'done');
  const label = CHANGE_STATES[session ? 'session' + result.state[0].toUpperCase() + result.state.slice(1) : result.state] ||
    result.state;
  return result.state === 'rejected' ? label + ': ' + result.message : label;
}

function sourceList_(status) {
  const sources = status.sources || [];
  return Array.isArray(sources) ? sources : Object.keys(sources).map(id => Object.assign({id: id}, sources[id]));
}

function pacific_(stamp, withTime) {
  if (!stamp) return 'Never';
  const value = /^\d{4}-\d{2}-\d{2}$/.test(stamp) ? new Date(stamp + 'T12:00:00Z') : new Date(stamp);
  if (isNaN(value)) return stamp;
  return Utilities.formatDate(value, TZ, withTime ? 'MMM d, yyyy h:mm a' : 'MMM d, yyyy');
}

function statusRows(status, now) {
  const runHours = status.lastRunAt ? (now - new Date(status.lastRunAt)) / 3600000 : Infinity;
  const summary = status.summary || {};
  const feed = status.staffChanges || {};
  const checks = status.listingChecks || {};
  const published = status.published || {};
  const rows = [
    ['Map update (GitHub)', 'Runs every source below and publishes the map',
      '5 times a day (about 5 and 9 a.m., 1, 5 and 9 p.m. PT); this workbook starts one if a run is late',
      'Statewide', runHours <= 6 ? 'Working' : runHours <= 30 ? 'Running late — the workbook will start one'
        : 'Not working — no update in over a day',
      pacific_(status.lastRunAt, true), pacific_(status.lastRunAt, true),
      (summary.upcomingSessions || 0) + ' synced sessions; ' + (published.centers || 0) + ' centers and ' +
        (published.programs || 0) + ' programs published', '', MAP_SITE, 'map-update'],
    ['Staff changes (Map Changes tab)', 'Fixes, additions and removals made by Pathways staff',
      'Read on every map update; instantly when GitHub is connected', 'Statewide',
      feed.state === 'ok' ? 'Working' : feed.state === 'not-configured' ? 'Not connected yet — run Setup step 2'
        : feed.state === 'failed' ? 'Failing — using the last changes it read' : 'Using the last changes it read',
      pacific_(feed.lastGoodAt || (feed.state === 'ok' ? feed.checkedAt : ''), true), pacific_(feed.checkedAt, true),
      (feed.live || 0) + ' live, ' + (feed.rejected || 0) + ' need a fix', feed.message || '', '', 'staff-changes'],
    ['Listing accuracy checks', 'Checks every website link, and live-in status against the official CCC and Job Corps pages',
      'Once a day', 'Statewide', checks.checkedAt ? 'Working' : 'Not run yet',
      pacific_(checks.checkedAt, true), pacific_(checks.checkedAt, true),
      (checks.linksChecked || 0) + ' links and ' + (checks.liveInChecked || 0) + ' live-in campuses checked',
      ((checks.flags || []).length ? (checks.flags || []).length + ' item(s) in Needs Attention' : ''), '', 'listing-checks'],
    ['This workbook', 'On the Map, Live Orientations, Needs Attention and Sync Status tabs', 'Every hour',
      'Statewide', 'Working', pacific_(now.toISOString(), true), pacific_(now.toISOString(), true), '', '', '',
      'workbook-mirror'],
  ];
  (status.datasets || []).forEach(dataset => rows.push([
    dataset.name, dataset.provides || '', dataset.methodLabel || 'Manual',
    'Statewide', dataset.method === 'static' ? 'Reference data — no sync needed' : 'Manual — not synced automatically',
    pacific_(dataset.lastUpdated) + (dataset.version ? ' (' + dataset.version + ')' : ''), '',
    dataset.records == null ? '' : dataset.records + ' records', dataset.note || '', dataset.url || '', dataset.id]));
  sourceList_(status)
    .sort((a, b) => (a.adapter === 'watch') - (b.adapter === 'watch') || String(a.organizer).localeCompare(String(b.organizer)))
    .forEach(source => {
      const watched = source.adapter === 'watch';
      const note = [source.lastError, (source.warnings || []).join('; ')].filter(Boolean).join(' — ');
      rows.push([
        source.organizer || source.id,
        watched ? 'Watches an orientation page backing ' + ((source.backsListings || []).length ?
          'staff listings: ' + source.backsListings.join(', ') : 'no listing yet') : 'Orientation and information sessions',
        METHOD_LABELS[source.adapter] || source.adapter || '', source.county || '',
        STATUS_LABELS[source.status] || source.status || 'Not yet checked',
        pacific_(source.lastSuccessAt, true), pacific_(source.lastAttemptAt, true),
        watched ? '' : (source.upcoming == null ? '' : source.upcoming + ' upcoming sessions'),
        (source.consecutiveFailures ? 'Failed ' + source.consecutiveFailures + ' run(s) in a row. ' : '') + note,
        source.url || source.sourceUrl || '', source.id,
      ]);
    });
  return rows;
}

function today_(now) {
  return Utilities.formatDate(now, TZ, 'yyyy-MM-dd');
}

function fetchJson_(url) {
  try {
    const response = UrlFetchApp.fetch(url + '?t=' + Date.now(), {muteHttpExceptions: true, followRedirects: true});
    return response.getResponseCode() === 200 ? JSON.parse(response.getContentText()) : null;
  } catch (error) {
    return null;
  }
}

function writeTable_(book, name, headers, rows) {
  const sheet = book.getSheetByName(name) || book.insertSheet(name);
  sheet.getRange(1, 1, Math.max(sheet.getMaxRows(), 1), Math.max(sheet.getMaxColumns(), headers.length)).clearContent();
  sheet.getRange(1, 1, 1, headers.length).setValues([headers]).setFontWeight('bold')
    .setBackground('#14294a').setFontColor('#ffffff');
  if (rows.length) sheet.getRange(2, 1, rows.length, headers.length).setValues(rows);
  sheet.setFrozenRows(1);
  if (sheet.getFilter()) sheet.getFilter().remove();
  if (rows.length) sheet.getRange(1, 1, rows.length + 1, headers.length).createFilter();
  const protections = sheet.getProtections(SpreadsheetApp.ProtectionType.SHEET);
  if (!protections.length) sheet.protect().setDescription('Written by Pathways Map').setWarningOnly(true);
}

if (typeof module !== 'undefined') {
  module.exports = {liveRows, statusRows, listingRows, attentionRows, changeStatus, changeSummary, changeLabel,
    validateChange, feedCsv, feedUrlProblem, FEED_COLUMNS};
}
