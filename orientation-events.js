(async () => {
  // Update the listings from organizer pages. Dates and expiry are in Pacific Time.
  const checked = 'December 2, 2026';
  const fallbackListings = [
    {
      title: 'Meet & Greet', county: 'Solano', venue: 'Vallejo Career Center · 1440 Marin Street',
      type: 'Meet & greet', date: '2026-12-03', when: '9–11 a.m. PT',
      note: 'Free walk-in session. Arrive early.',
      url: 'https://solanoemployment.org/events-calendar/meet-greet-vallejo/'
    },
    {
      title: 'WIOA Information Session', county: 'Contra Costa',
      venue: 'Concord AJCC · 4071 Port Chicago Highway, Conference Room A',
      type: 'In-person orientation', date: '2026-12-08', when: '10–11 a.m. PT',
      note: 'Use the organizer’s page to register.',
      url: 'https://www.eastbayworks.com/events/onsite-wioa-info-session-625-124-429-157/'
    },
    {
      title: 'Meet & Greet', county: 'Solano', venue: 'Fairfield Career Center · 500 Chadbourne Road, Suite A',
      type: 'Meet & greet', date: '2026-12-16', when: '1–3 p.m. PT',
      note: 'Free walk-in session. Arrive early.',
      url: 'https://solanoemployment.org/events-calendar/meet-greet-fairfield/'
    },
    {
      title: 'WIOA Orientation', county: 'Alameda', venue: 'Oakland Career Center West & Downtown · online',
      type: 'Recurring orientation', when: 'Wednesdays at 2 p.m. PT',
      url: 'https://www.eastbayworks.com/events/opic-wioa-orientation-wednesday-at-2pm-via-zoom/'
    },
    {
      title: 'WIOA Orientation and Enrollment', county: 'Alameda',
      venue: 'Oakland Career Center · 1720 Broadway Avenue, third floor',
      type: 'Recurring orientation', when: 'Third Tuesday of the month at 1 p.m. PT',
      note: 'Sign in 30 minutes early.',
      url: 'https://oaklandpic.org/the-wioa-connection/'
    },
    {
      title: 'WIOA Orientation', county: 'Los Angeles', venue: 'Antelope Valley AJCC · 1420 W. Avenue I, Lancaster',
      type: 'Recurring orientation', when: 'Mondays at 9 a.m. and 2 p.m. PT, except holidays',
      url: 'https://avworklocal.com/events/list/'
    },
    {
      title: 'Workforce Connection Orientation', county: 'Fresno', venue: 'Workforce Connection',
      type: 'Self-paced orientation', when: 'Available online',
      note: 'The organizer also offers orientation at its offices.',
      url: 'https://www.workforce-connection.com/participant-roadmap/'
    },
    {
      title: 'WIOA Orientation for Veterans', county: 'Santa Cruz', venue: 'Workforce Santa Cruz County',
      type: 'Self-paced orientation', when: 'Available online',
      url: 'https://workforcescc.com/job-seekers/veterans/'
    },
    {
      title: 'Solano Meet & Greet Schedule', county: 'Solano', venue: 'Fairfield and Vallejo career centers',
      type: 'Organizer calendar', when: 'Open the Meet & Greet section for newly posted sessions.',
      url: 'https://solanoemployment.org/workshops-resources/'
    },
    {
      title: 'East Bay Orientation Calendar', county: 'Contra Costa', venue: 'East Bay Works',
      type: 'Organizer calendar', when: 'Check the calendar for newly posted information sessions.',
      url: 'https://www.eastbayworks.com/mec-category/orientation/'
    },
    {
      title: 'Job Link Orientations and Training Info Sessions', county: 'Sonoma',
      venue: 'Sonoma County Job Link', type: 'Organizer calendar',
      when: 'Check the organizer for English and Spanish sessions and registration instructions.',
      url: 'https://joblink.sonomacounty.gov/workshops/'
    },
    {
      title: 'South LA and East LA AJCC Orientations', county: 'Los Angeles',
      venue: 'Archdiocesan Youth Employment Services', type: 'Organizer calendar',
      when: 'Check the organizer for upcoming South LA and East LA/West San Gabriel Valley orientation times.',
      url: 'https://ayela.org/calendar'
    },
    {
      title: 'Vernon-Central/LATTC WorkSource Orientation', county: 'Los Angeles',
      venue: 'Vernon-Central/LATTC WorkSource Center', type: 'Organizer calendar',
      when: 'Check the adult workforce program page for orientation details and contact information.',
      url: 'https://coalitionrcd.org/programs/workforce-development-for-adults/'
    },
    {
      title: 'Golden Sierra Calendar', county: 'Placer', venue: 'Golden Sierra Job Training Agency',
      type: 'Organizer calendar', when: 'Check the organizer for upcoming events.',
      url: 'https://goldensierra.com/calendar'
    },
    {
      title: 'Sacramento Works Calendar', county: 'Sacramento', venue: 'Sacramento Employment and Training Agency',
      type: 'Organizer calendar', when: 'Check the organizer for upcoming events.',
      url: 'https://www.seta.net/events/category/sacramento-works/'
    },
    {
      title: 'San Bernardino County Workforce Calendar', county: 'San Bernardino', venue: 'Workforce Development Department',
      type: 'Organizer calendar', when: 'Check the organizer for upcoming events.',
      url: 'https://workforce.sbcounty.gov/events/'
    },
    {
      title: 'Madera Workforce Calendar', county: 'Madera', venue: 'Workforce Assistance Center',
      type: 'Organizer calendar', when: 'Check the organizer for upcoming events.',
      url: 'https://www.maderaworkforce.org/events/'
    }
  ];

  const dataset = await DIRECTORY_DATA;
  const listings = Array.isArray(dataset?.orientations)
    ? dataset.orientations.map(item => ({...item, title:item.name, county:item.county?.replace(/ County$/, ''), url:item.sourceUrl}))
    : fallbackListings;

  const filter = document.querySelector('#event-county');
  const mapFilter = document.querySelector('#countySelect');
  const mapNav = document.querySelector('#show-map');
  const eventsNav = document.querySelector('#show-events');
  const eventView = document.querySelector('#orientations');
  const eventList = document.querySelector('#event-list');
  const eventStatus = document.querySelector('#event-status');
  const mapPanels = document.querySelectorAll('.sidebar, .map-wrap');
  const mapLink = document.querySelector('#event-map-link');
  let useEventCountyOnMap = false;
  for (const name of COUNTIES.features.map(f => f.properties.name.replace(/ County$/, '')).sort()) {
    filter.append(new Option(name, name));
  }

  function pacificDateKey() {
    const parts = new Intl.DateTimeFormat('en', {
      timeZone: 'America/Los_Angeles', year: 'numeric', month: '2-digit', day: '2-digit'
    }).formatToParts(new Date());
    const fields = Object.fromEntries(parts.map(part => [part.type, part.value]));
    return [fields.year, fields.month, fields.day].join('-');
  }

  function textElement(tag, text, className) {
    const element = document.createElement(tag);
    element.textContent = text;
    if (className) element.className = className;
    return element;
  }

  function eventCard(item, today) {
    const article = document.createElement('article');
    article.className = 'event-card';
    const needsRefresh = item.type === 'Recurring orientation' && today >= '2027-03-02';
    const schedule = needsRefresh ? 'Check the organizer for the current schedule.' : item.when;
    article.append(textElement('span', item.type, 'pill'), textElement('h3', item.title));
    if (item.date) {
      const day = new Date(item.date + 'T12:00:00Z').toLocaleDateString('en-US', {
        timeZone: 'America/Los_Angeles', weekday: 'short', month: 'short', day: 'numeric', year: 'numeric'
      });
      const date = textElement('time', day + ' · ' + schedule);
      date.dateTime = item.date;
      const line = document.createElement('p');
      line.append(date);
      article.append(line);
    } else {
      article.append(textElement('p', schedule));
    }
    article.append(textElement('p', item.county + ' County · ' + item.venue, 'event-meta'));
    if (item.note && !needsRefresh) article.append(textElement('p', item.note, 'event-meta'));
    const link = textElement('a', 'View organizer’s page');
    link.href = item.url;
    link.target = '_blank';
    link.rel = 'noopener';
    article.append(link, textElement('p', item.type === 'Organizer calendar' ? 'Organizer calendar link' : 'Source checked ' + (item.verified || checked), 'event-meta'));
    return article;
  }

  function renderEvents() {
    const today = pacificDateKey();
    const visible = listings.filter(item =>
      (!filter.value || item.county === filter.value) && (!item.date || item.date >= today)
    ).sort((a, b) => (a.date || '9999').localeCompare(b.date || '9999'));
    eventList.replaceChildren(...visible.map(item => eventCard(item, today)));
    eventStatus.textContent = visible.length
      ? visible.length + (visible.length === 1 ? ' listing' : ' listings')
      : 'No upcoming sessions are listed here' + (filter.value ? ' for ' + filter.value + ' County.' : '.');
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

  filter.addEventListener('change', renderEvents);
  eventsNav.addEventListener('click', () => {
    if (location.hash !== '#orientations' && mapFilter.value) {
      filter.value = mapFilter.value.replace(/ County$/, '');
    }
  });
  mapLink.addEventListener('click', () => { useEventCountyOnMap = true; });
  window.addEventListener('hashchange', showView);
  window.addEventListener('pageshow', showView);
  showView();
})();
