(async () => {
  const syncStatusRequest = fetch('./orientation-sync-status.json', {signal: AbortSignal.timeout(5000)})
    .then(response => response.ok ? response.json() : null)
    .then(data => data?.schemaVersion === 1 ? data : null)
    .catch(() => null);
  const dataset = await DIRECTORY_DATA;
  const locations = typeof SEARCH_LOCATIONS === 'undefined' ? {places:[], zipCodes:{}} : SEARCH_LOCATIONS;
  const listings = Array.isArray(dataset?.orientations) ? dataset.orientations : null;
  const filter = document.querySelector('#event-county');
  const format = document.querySelector('#event-format');
  const searchForm = document.querySelector('#event-search');
  const placeInput = document.querySelector('#event-place');
  const radius = document.querySelector('#event-radius');
  const distanceFilter = document.querySelector('#event-distance');
  const resetFilters = document.querySelector('#event-reset');
  const mapFilter = document.querySelector('#countySelect');
  const mapNav = document.querySelector('#show-map');
  const eventsNav = document.querySelector('#show-events');
  const eventView = document.querySelector('#orientations');
  const eventList = document.querySelector('#event-list');
  const eventStatus = document.querySelector('#event-status');
  const eventSync = document.querySelector('#event-sync');
  const mapPanels = document.querySelectorAll('.sidebar, .map-wrap');
  const mapLink = document.querySelector('#event-map-link');
  const timeZone = 'America/Los_Angeles';
  const pacificDay = new Intl.DateTimeFormat('en-US', {timeZone, year:'numeric', month:'2-digit', day:'2-digit'});
  const eventDate = new Intl.DateTimeFormat('en-US', {
    timeZone, weekday:'short', month:'short', day:'numeric', year:'numeric'
  });
  const checkedDate = new Intl.DateTimeFormat('en-US', {timeZone, month:'short', day:'numeric', year:'numeric'});
  let syncStatus = null;
  let useEventCountyOnMap = false;
  let origin = null;
  let placeError = '';

  for (const name of COUNTIES.features.map(f => f.properties.name.replace(/ County$/, '')).sort()) {
    filter.append(new Option(name, name));
  }

  function normalizePlace(value) {
    return value.trim().toLowerCase().replace(/,?\s+(?:ca|california)$/, '').replace(/\s+/g, ' ');
  }

  function searchLocation(value) {
    const query = normalizePlace(value);
    const zip = query.match(/^(\d{5})(?:-\d{4})?$/)?.[1];
    if (zip && locations.zipCodes[zip]) {
      const [lat, lng] = locations.zipCodes[zip];
      return {lat, lng, label:zip};
    }
    const matches = locations.places.filter(([name]) => normalizePlace(name) === query);
    if (matches.length !== 1) return null;
    const [label, lat, lng] = matches[0];
    return {label, lat, lng};
  }

  function distanceMiles(start, item) {
    const radians = Math.PI / 180;
    const lat = (item.lat - start.lat) * radians;
    const lng = (item.lng - start.lng) * radians;
    const a = Math.sin(lat / 2) ** 2 +
      Math.cos(start.lat * radians) * Math.cos(item.lat * radians) * Math.sin(lng / 2) ** 2;
    return 3958.76 * 2 * Math.asin(Math.sqrt(Math.min(1, a)));
  }

  function itemLocation(item) {
    if (Number.isFinite(item.lat) && Number.isFinite(item.lng)) return item;
    return searchLocation(item.zip || item.city || '');
  }

  function isOnline(item) {
    return /^online$/i.test(item.delivery || '') || /\bonline\b/i.test(item.venue || '') ||
      item.type === 'Self-paced orientation';
  }

  function textElement(tag, text, className) {
    const element = document.createElement(tag);
    element.textContent = text;
    if (className) element.className = className;
    return element;
  }

  function eventCard(item) {
    const article = document.createElement('article');
    article.className = 'event-card';
    const [center, oldAddress] = (item.venue || '').split(' · ', 2);
    const address = [item.address || oldAddress, [item.city, item.city ? 'CA' : '', item.zip].filter(Boolean).join(' ')]
      .filter(Boolean).join(', ');
    article.append(textElement('h3', item.name), textElement('p', center, 'event-center'));
    const location = isOnline(item) ? 'Online' : address;
    if (location) article.append(textElement('p', location, 'event-meta'));
    const line = document.createElement('p');
    if (item.date) {
      const date = textElement('time', eventDate.format(new Date(item.date + 'T12:00:00Z')) + ' · ' + item.when);
      date.dateTime = item.date;
      line.append(date);
    } else {
      line.textContent = item.when;
    }
    article.append(line);
    if (/^https?:\/\//i.test(item.sourceUrl || '')) {
      const link = textElement('a', 'View organizer’s page');
      link.href = item.sourceUrl;
      link.target = '_blank';
      link.rel = 'noopener';
      article.append(link);
    }
    article.append(textElement('p', originText(item), 'event-origin'));
    return article;
  }

  function formatChecked(timestamp) {
    const moment = new Date(timestamp || '');
    return Number.isNaN(moment.getTime()) ? '' : checkedDate.format(moment);
  }

  function originText(item) {
    if (!item.sourceId) return 'Listed by Pathways staff';
    const source = syncStatus?.sources?.[item.sourceId];
    const confirmed = source && source.status !== 'ok' ? formatChecked(source.lastSuccessAt) : '';
    return 'From the organizer’s calendar' + (confirmed ? ` · last confirmed ${confirmed}` : '');
  }

  function showSyncStatus() {
    const calendars = syncStatus?.summary?.organizerCalendars;
    const checked = formatChecked(syncStatus?.lastRunAt);
    eventSync.hidden = !(calendars && checked);
    if (eventSync.hidden) return;
    eventSync.textContent = `Schedules checked daily from ${calendars} organizer ${calendars === 1 ? 'calendar' : 'calendars'}` +
      ` · last checked ${checked}`;
  }

  function renderEvents() {
    const now = new Date();
    const parts = Object.fromEntries(pacificDay.formatToParts(now).map(part => [part.type, part.value]));
    const today = `${parts.year}-${parts.month}-${parts.day}`;
    const searchingNearby = origin && format.value !== 'online';
    distanceFilter.hidden = !searchingNearby;
    resetFilters.hidden = !(origin || placeInput.value.trim() || filter.value || format.value || radius.value !== '25');
    if (!listings || (placeError && format.value !== 'online')) {
      eventList.replaceChildren();
      eventStatus.textContent = placeError || 'The orientation listings are temporarily unavailable.';
      return;
    }

    const visible = listings.filter(item => {
      if (item.type === 'Organizer calendar' || (item.date && item.date < today) ||
          (item.endsAt && Date.parse(item.endsAt) <= now.getTime()) || (item.through && item.through < today)) return false;
      if (!searchingNearby && filter.value && item.county?.replace(/ County$/, '') !== filter.value) return false;
      const online = isOnline(item);
      if (format.value === 'online') return online;
      if (format.value === 'in-person' && online) return false;
      if (!searchingNearby) return true;
      const point = !online && itemLocation(item);
      return point && distanceMiles(origin, point) <= Number(radius.value);
    }).sort((a,b) => (a.date || '9999').localeCompare(b.date || '9999'));

    eventList.replaceChildren(...visible.map(eventCard));
    const area = searchingNearby ? ` within ${radius.value} miles of ${origin.label}` :
      filter.value ? ` in ${filter.value} County` : '';
    eventStatus.textContent = visible.length
      ? `${visible.length} ${visible.length === 1 ? 'session' : 'sessions'}${area}${searchingNearby ? ' (approximate distance).' : '.'}`
      : `No upcoming sessions are listed${area}.`;
  }

  function showView() {
    const showEvents = location.hash === '#orientations';
    eventView.hidden = !showEvents;
    mapPanels.forEach(panel => { panel.hidden = showEvents; });
    (showEvents ? mapNav : eventsNav).removeAttribute('aria-current');
    (showEvents ? eventsNav : mapNav).setAttribute('aria-current', 'page');

    if (showEvents) {
      renderEvents();
      return;
    }

    window.dispatchEvent(new Event('resize'));
    if (useEventCountyOnMap && mapFilter.options.length > 1) {
      document.querySelector('#search').value = '';
      mapFilter.value = filter.value ? filter.value + ' County' : '';
      mapFilter.dispatchEvent(new Event('change'));
    }
    useEventCountyOnMap = false;
  }

  searchForm.addEventListener('submit', event => {
    event.preventDefault();
    const query = placeInput.value.trim();
    origin = query ? searchLocation(query) : null;
    placeError = query && !origin ? 'Enter a California ZIP code or a city with a unique name.' : '';
    if (query && format.value === 'online') format.value = 'in-person';
    if (query) filter.value = '';
    renderEvents();
  });
  placeInput.addEventListener('input', () => {
    if (!placeInput.value.trim()) {
      origin = null;
      placeError = '';
      renderEvents();
    } else {
      resetFilters.hidden = false;
    }
  });
  resetFilters.addEventListener('click', () => {
    placeInput.value = '';
    filter.value = '';
    format.value = '';
    radius.value = '25';
    origin = null;
    placeError = '';
    renderEvents();
    placeInput.focus();
  });
  filter.addEventListener('change', () => {
    placeInput.value = '';
    origin = null;
    placeError = '';
    renderEvents();
  });
  format.addEventListener('change', renderEvents);
  radius.addEventListener('change', renderEvents);
  eventsNav.addEventListener('click', () => {
    if (location.hash !== '#orientations' && !origin && mapFilter.value) {
      filter.value = mapFilter.value.replace(/ County$/, '');
    }
  });
  mapLink.addEventListener('click', () => { useEventCountyOnMap = true; });
  window.addEventListener('orientations:filter', ({detail}) => {
    placeError = '';
    if (detail?.county) {
      placeInput.value = '';
      origin = null;
      filter.value = detail.county.replace(/ County$/, '');
    } else if (Number.isFinite(detail?.lat) && Number.isFinite(detail?.lng)) {
      // A browser location has no place name, so it fills the origin without echoing it into the search box.
      placeInput.value = detail.label === 'your location' ? '' : detail.label;
      origin = {label:detail.label, lat:detail.lat, lng:detail.lng};
      filter.value = '';
      if (format.value === 'online') format.value = '';
    }
    if (!eventView.hidden) renderEvents();
  });
  window.addEventListener('hashchange', showView);
  window.addEventListener('pageshow', showView);
  showView();
  syncStatus = await syncStatusRequest;
  showSyncStatus();
  if (!eventView.hidden) renderEvents();
})();
