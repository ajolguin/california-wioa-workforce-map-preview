/**
 * Keeps the master directory workbook in step with what the map actually publishes.
 *
 * Once a day (and from the "Map sync" menu) this reads the public files the site
 * deploys and rewrites two read-only tabs:
 *   - "Live Orientations": every orientation listing currently published on the map,
 *     marked as synced from an organizer calendar or entered by staff.
 *   - "Sync Status": every data source behind the map (daily calendar syncs, watched pages,
 *     CareerOneStop and workbook data), whether it is working, and when it last updated.
 * Problems that need a person (a failing or stale source, a changed organizer page,
 * a new orientation found by discovery) are added once to "Import Queue".
 *
 * Staff-edited tabs (Centers, Programs, Orientations, ...) are never modified.
 * If the site cannot be reached or returns unexpected data, nothing is overwritten.
 */

const MAP_SITE = 'https://ajolguin.github.io/california-wioa-workforce-map-preview/';
const LIVE_TAB = 'Live Orientations';
const STATUS_TAB = 'Sync Status';
const QUEUE_TAB = 'Import Queue';
const LIVE_HEADERS = ['Event ID', 'Title', 'Listing type', 'County', 'Site or venue', 'Event date (PT)',
  'Time or schedule (PT)', 'In person or virtual', 'Street address', 'City', 'ZIP', 'Organizer URL',
  'Origin', 'Source ID', 'Listed through'];
const STATUS_HEADERS = ['Source', 'What it provides', 'How it updates', 'County', 'Working?',
  'Last updated (PT)', 'Last checked (PT)', 'Records or upcoming sessions', 'Problem or note', 'Source URL',
  'Source ID'];
const HEALTHY = ['ok', 'paused'];
const STATUS_LABELS = {
  ok: 'Working',
  failed: 'Failing — showing last good listings',
  stale: 'Not working — listings removed',
  'needs-review': 'Needs review — page changed',
  'needs-confirmation': 'Checking a large drop in sessions',
  paused: 'Paused',
};
const METHOD_LABELS = {
  tribe: 'Daily calendar sync', ics: 'Daily calendar sync', jsonld: 'Daily calendar sync',
  mec: 'Daily calendar sync', sitemap: 'Daily calendar sync', watch: 'Daily page-change check',
};

function onOpen() {
  SpreadsheetApp.getUi().createMenu('Map sync')
    .addItem('Sync now', 'syncFromMap')
    .addItem('Turn on daily sync', 'installDailyTrigger')
    .addToUi();
}

function installDailyTrigger() {
  ScriptApp.getProjectTriggers()
    .filter(trigger => trigger.getHandlerFunction() === 'syncFromMap')
    .forEach(trigger => ScriptApp.deleteTrigger(trigger));
  // The site refreshes by about 8:30 a.m. Pacific; read it afterwards.
  ScriptApp.newTrigger('syncFromMap').timeBased().everyDays(1).atHour(10).inTimezone('America/Los_Angeles').create();
  SpreadsheetApp.getActive().toast('The workbook will sync with the map every morning around 10 a.m. PT.');
}

function syncFromMap() {
  const data = fetchJson_(MAP_SITE + 'directory-data.json');
  if (!data || data.schemaVersion !== 1 || !Array.isArray(data.orientations)) {
    throw new Error('The map data could not be read. The workbook was left unchanged.');
  }
  const status = fetchJson_(MAP_SITE + 'orientation-sync-status.json');
  const now = new Date();
  const lock = LockService.getDocumentLock();
  lock.waitLock(30000);
  try {
    const book = SpreadsheetApp.getActive();
    writeTable_(book, LIVE_TAB, LIVE_HEADERS, liveRows(data.orientations, today_(now)));
    if (status) {
      writeTable_(book, STATUS_TAB, STATUS_HEADERS, statusRows(status, now));
      appendToQueue_(book, queueRows(status, now));
    }
    book.getSheetByName(LIVE_TAB).getRange(1, LIVE_HEADERS.length + 2)
      .setValue('Copied from the map ' + Utilities.formatDate(now, 'America/Los_Angeles', 'yyyy-MM-dd h:mm a') +
        ' PT. Read-only: edit the Orientations tab instead.');
  } finally {
    lock.releaseLock();
  }
}

function liveRows(orientations, today) {
  return orientations
    .filter(item => !(item.date && item.date < today) && !(item.through && item.through < today) &&
      item.type !== 'Organizer calendar')
    .sort((a, b) => (a.date || '9999').localeCompare(b.date || '9999') || String(a.id).localeCompare(String(b.id)))
    .map(item => [
      item.id, item.name, item.type, item.county, item.venue, item.date || '', item.when || '',
      item.delivery || '', item.address || '', item.city || '', item.zip || '', item.sourceUrl || '',
      item.sourceId ? 'Organizer calendar (synced)' : 'Staff listing', item.sourceId || '', item.through || '',
    ]);
}

function sourceList_(status) {
  const sources = status.sources || [];
  return Array.isArray(sources) ? sources : Object.keys(sources).map(id => Object.assign({id: id}, sources[id]));
}

function pacific_(stamp, withTime) {
  if (!stamp) return 'Never';
  const value = /^\d{4}-\d{2}-\d{2}$/.test(stamp) ? new Date(stamp + 'T12:00:00Z') : new Date(stamp);
  if (isNaN(value)) return stamp;
  return Utilities.formatDate(value, 'America/Los_Angeles', withTime ? 'MMM d, yyyy h:mm a' : 'MMM d, yyyy');
}

function statusRows(status, now) {
  const runHours = status.lastRunAt ? (now - new Date(status.lastRunAt)) / 3600000 : Infinity;
  const summary = status.summary || {};
  const rows = [
    ['Daily map sync (GitHub)', 'Runs every source below and publishes the map',
      'Every morning, about 5:23 a.m. PT with a backup run at 8:23 a.m.',
      'Statewide', runHours <= 30 ? 'Working' : runHours <= 54 ? 'Missed today’s run — check GitHub Actions'
        : 'Not working — no run in over 2 days',
      pacific_(status.lastRunAt, true), pacific_(status.lastRunAt, true),
      (summary.upcomingSessions || 0) + ' synced sessions', '', MAP_SITE, 'daily-sync'],
    ['Master workbook mirror (this sheet)', 'Live Orientations and Sync Status tabs', 'Every morning, about 10 a.m. PT',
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

function queueRows(status, now) {
  const runDate = Utilities.formatDate(now, 'America/Los_Angeles', 'yyyy-MM-dd');
  const rows = sourceList_(status)
    .filter(source => source.status && HEALTHY.indexOf(source.status) === -1)
    .map(source => ['sync-' + source.id + '-' + source.status + '-' + (source.lastSuccessAt || 'never').slice(0, 10),
      runDate, 'Source issue', 'Orientation', source.organizer || source.id, source.id, '',
      source.organizer || source.id, 'Status: ' + source.status, source.url || source.sourceUrl || '',
      'Needs review', source.lastError || (source.warnings || []).join(' ')]);
  (status.candidates || []).forEach(candidate => rows.push([
    'candidate-' + (candidate.id || candidate.url), runDate, 'New orientation found', 'Orientation',
    candidate.site || candidate.organizer || '', '', '', candidate.title || '', 'Not yet on the map',
    candidate.url || '', 'Needs review', candidate.note || '']));
  return rows;
}

function today_(now) {
  return Utilities.formatDate(now, 'America/Los_Angeles', 'yyyy-MM-dd');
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
  sheet.getRange(1, 1, Math.max(sheet.getMaxRows(), 1), headers.length).clearContent();
  sheet.getRange(1, 1, 1, headers.length).setValues([headers]).setFontWeight('bold');
  if (rows.length) sheet.getRange(2, 1, rows.length, headers.length).setValues(rows);
  sheet.setFrozenRows(1);
  const protection = sheet.protect().setDescription('Written by Map sync');
  protection.setWarningOnly(true);
}

function appendToQueue_(book, rows) {
  const sheet = book.getSheetByName(QUEUE_TAB);
  if (!sheet || !rows.length) return;
  const existing = new Set(sheet.getRange(1, 1, Math.max(sheet.getLastRow(), 1), 1).getValues().map(row => row[0]));
  const fresh = rows.filter(row => !existing.has(row[0]));
  if (fresh.length) sheet.getRange(sheet.getLastRow() + 1, 1, fresh.length, fresh[0].length).setValues(fresh);
}

if (typeof module !== 'undefined') module.exports = {liveRows, statusRows, queueRows};
