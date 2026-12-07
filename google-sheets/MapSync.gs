/**
 * Keeps the master directory workbook in step with what the map actually publishes.
 *
 * Once a day (and from the "Map sync" menu) this reads the public files the site
 * deploys and rewrites two read-only tabs:
 *   - "Live Orientations": every orientation listing currently published on the map,
 *     marked as synced from an organizer calendar or entered by staff.
 *   - "Sync Status": the health of each automated organizer source.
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
const STATUS_HEADERS = ['Source ID', 'Organizer', 'County', 'Status', 'Upcoming sessions', 'Last success',
  'Last attempt', 'Consecutive failures', 'Problem', 'Warnings', 'Source URL'];
const HEALTHY = ['ok', 'paused'];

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
  // The site refreshes around 8:30 a.m. Pacific; read it afterwards.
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
      writeTable_(book, STATUS_TAB, STATUS_HEADERS, statusRows(status));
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

function statusRows(status) {
  return sourceList_(status).map(source => [
    source.id, source.organizer || '', source.county || '', source.status || '',
    source.upcoming == null ? '' : source.upcoming, source.lastSuccessAt || '', source.lastAttemptAt || '',
    source.consecutiveFailures || 0, source.lastError || '',
    (source.warnings || []).join('\n'), source.url || source.sourceUrl || '',
  ]);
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
