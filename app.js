(() => {
  'use strict';

  const state = {
    jobs: [],
    companies: [],
    summary: {},
    filters: { query: '', discipline: '', region: '', company: '', quick: 'all', sort: 'recent' }
  };

  const $ = (selector) => document.querySelector(selector);
  const escapeHtml = (value) => String(value ?? '').replace(/[&<>"']/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  })[char]);

  function companyInitials(name) {
    const clean = String(name || '').replace(/\b(Aerospace|Technologies|Research|and|Space|Labs|Cosmos)\b/gi, '').trim();
    const words = clean.split(/\s+/).filter(Boolean);
    if (!words.length) return 'T/';
    if (words.length > 1) return (words[0][0] + words[1][0]).toUpperCase();
    return words[0].slice(0, 2).toUpperCase();
  }

  function shortDate(value) {
    if (!value) return '';
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return '';
    return new Intl.DateTimeFormat('en-IN', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'Asia/Kolkata' }).format(date);
  }

  function snapshotDate() {
    const dates = state.jobs.map((job) => job.snapshot_checked_at).filter(Boolean).sort();
    return dates.length ? shortDate(dates[dates.length - 1]) : shortDate(state.summary.snapshot_checked_at || state.summary.updated_at);
  }

  function postedText(job) {
    if (job.date_posted) return `Posted ${shortDate(job.date_posted)}`;
    const label = String(job.posted_label || '').trim();
    const relative = label.match(/posted date shown as (\d+) days before/i);
    if (relative) return `Posted ~${relative[1]} days before index check`;
    if (label && !/^not stated/i.test(label)) return label;
    return 'Publication date not stated';
  }

  function displayRegion(job) {
    const raw = String(job.location || job.region || '').trim();
    if (!raw || /location not stated|location not specified|not disclosed/i.test(raw)) return 'Location not disclosed';
    return raw.replace(/,\s*India$/i, '').replace(/,\s*India\s*$/i, '');
  }

  function hasJd(job) {
    return ['full_summary', 'overview'].includes(String(job.jd_status || '').toLowerCase());
  }

  function sourceKind(job) {
    const value = `${job.source_type || ''} ${job.verification_status || ''}`.toLowerCase();
    return /third.party|external|linkedin|discovery|job.board/.test(value) ? 'external' : 'employer';
  }

  function sourceLabel(job) {
    const origin = String(job.source || '').trim();
    if (sourceKind(job) === 'external') return origin ? `External · ${origin}` : 'External discovery';
    return origin || 'Employer source';
  }

  function buildOptions(select, values, initialLabel) {
    const current = select.value;
    select.innerHTML = `<option value="">${escapeHtml(initialLabel)}</option>` + values.map((value) => {
      const label = typeof value === 'string' ? value : value.name;
      return `<option value="${escapeHtml(label)}">${escapeHtml(label)}</option>`;
    }).join('');
    if (values.some((value) => (typeof value === 'string' ? value : value.name) === current)) select.value = current;
  }

  function populateFilters() {
    const disciplines = [...new Set(state.jobs.flatMap((job) => job.categories || []))].sort((a, b) => a.localeCompare(b));
    const regions = [...new Set(state.jobs.map(displayRegion))].sort((a, b) => a.localeCompare(b));
    const companies = state.companies.map((company) => company.name).sort((a, b) => a.localeCompare(b));
    buildOptions($('#discipline-filter'), disciplines, 'All disciplines');
    buildOptions($('#region-filter'), regions, 'All regions');
    buildOptions($('#company-filter'), companies, 'All companies');
  }

  function renderMetrics() {
    const categories = new Set(state.jobs.flatMap((job) => job.categories || []));
    $('#metric-roles').textContent = state.jobs.length.toLocaleString('en-IN');
    $('#metric-companies').textContent = state.companies.length.toLocaleString('en-IN');
    $('#metric-functions').textContent = categories.size.toLocaleString('en-IN');
    $('#metric-date').textContent = snapshotDate() || '—';
    $('#header-update').textContent = `Checked ${snapshotDate() || '—'}`;
  }

  function roleCount(companyName) {
    return state.jobs.filter((job) => job.company === companyName).length;
  }

  function renderCompanies() {
    const activeCompany = state.filters.company;
    $('#company-rail').innerHTML = state.companies.map((company) => {
      const count = roleCount(company.name);
      const active = activeCompany === company.name;
      return `<button class="company-chip ${active ? 'selected' : ''}" type="button" data-company="${escapeHtml(company.name)}" aria-pressed="${active}">
        <span class="company-monogram">${escapeHtml(companyInitials(company.name))}</span>
        <span class="company-chip-copy"><strong>${escapeHtml(company.name)}</strong><span>${count} ${count === 1 ? 'opening' : 'openings'}</span></span>
      </button>`;
    }).join('');
  }

  function filteredJobs() {
    const { query, discipline, region, company, quick, sort } = state.filters;
    const q = query.toLowerCase().trim();
    const results = state.jobs.filter((job) => {
      const searchable = [job.title, job.company, job.location, ...(job.categories || []), ...(job.skills || []), job.jd_summary, job.analysis]
        .filter(Boolean).join(' ').toLowerCase();
      if (q && !searchable.includes(q)) return false;
      if (discipline && !(job.categories || []).includes(discipline)) return false;
      if (region && displayRegion(job) !== region) return false;
      if (company && job.company !== company) return false;
      if (quick === 'early' && !isEarlyCareer(job)) return false;
      if (quick === 'jd' && !hasJd(job)) return false;
      return true;
    });

    if (sort === 'company') results.sort((a, b) => a.company.localeCompare(b.company) || a.title.localeCompare(b.title));
    else if (sort === 'role') results.sort((a, b) => a.title.localeCompare(b.title));
    else results.sort((a, b) => {
      const da = a.date_posted ? new Date(a.date_posted).getTime() : 0;
      const db = b.date_posted ? new Date(b.date_posted).getTime() : 0;
      if (da !== db) return db - da;
      return a.company.localeCompare(b.company) || a.title.localeCompare(b.title);
    });
    return results;
  }

  function jdBlock(job) {
    const status = String(job.jd_status || '').toLowerCase();
    const summary = String(job.jd_summary || job.description_excerpt || '').trim();
    const bullets = Array.isArray(job.jd_bullets) ? job.jd_bullets.filter(Boolean) : [];
    if (hasJd(job) && summary) {
      return `<span class="jd-label">${status === 'full_summary' ? 'TRANSONIC SUMMARY OF PUBLIC JD' : 'ROLE OVERVIEW FROM PUBLIC SOURCE'}</span>
        <p>${escapeHtml(summary)}</p>
        ${bullets.length ? `<ul>${bullets.map((item) => `<li>${escapeHtml(item)}</li>`).join('')}</ul>` : ''}
        <p class="jd-caveat">Condensed summary, not a verbatim reproduction. Review the original posting for complete responsibilities, qualifications and application instructions.</p>`;
    }
    if (status === 'title_only') {
      return `<span class="jd-label">JOB DESCRIPTION NOT EXPOSED</span><p>The public source confirms the role title, but no accessible job description or requirements were available in the indexed page.</p><p class="jd-caveat">Open the employer’s careers page to check the full description and application route.</p>`;
    }
    return `<span class="jd-label">ROLE INDEXED · FULL JD NOT AVAILABLE HERE</span><p>The public listing confirms this role and limited metadata. The full job description was not accessible from the source used for this index.</p><p class="jd-caveat">Open the original listing to confirm current availability and requirements. Transonic does not infer missing qualifications.</p>`;
  }

  function isEarlyCareer(job) {
    const seniority = `${job.seniority || ''} ${job.employment_type || ''} ${job.title || ''}`.toLowerCase();
    if (/(intern|internship|fresher|graduate|entry.level|junior|trainee|apprentice)/.test(seniority)) return true;
    if (/up to\s*[123]\s*(?:years?|yrs?)/.test(seniority)) return true;
    const range = seniority.match(/(\d+)\s*[-–to]+\s*(\d+)\s*(?:years?|yrs?)/);
    if (range && Number(range[1]) <= 2) return true;
    return /\b2\+\s*(?:years?|yrs?)\b/.test(seniority);
  }

  function renderJob(job) {
    const categories = (job.categories || []).slice(0, 2);
    const skills = (job.skills || []).slice(0, 5);
    const status = sourceKind(job);
    const detailsId = `details-${String(job.id || `${job.company}-${job.title}`).replace(/[^a-zA-Z0-9_-]/g, '-')}`;
    const experience = job.seniority && !/not stated|not specified/i.test(job.seniority) ? job.seniority : 'Experience not stated';
    const employment = job.employment_type || job.employment || 'Employment type not stated';
    const arrangement = job.work_arrangement && !/not stated/i.test(job.work_arrangement) ? job.work_arrangement : '';
    const checked = shortDate(job.snapshot_checked_at || job.last_seen_at || job.first_seen_at);
    const sourceUrl = job.url || job.jd_url || '#';
    return `<article class="job-card">
      <div class="job-card-top">
        <div class="job-company"><span class="company-monogram">${escapeHtml(companyInitials(job.company))}</span>${escapeHtml(job.company)}</div>
        <span class="source-badge ${status === 'external' ? 'external' : ''}" title="${escapeHtml(job.source_type || sourceLabel(job))}">${escapeHtml(sourceLabel(job))}</span>
      </div>
      <h3 class="job-title">${escapeHtml(job.title)}</h3>
      <div class="job-tags">${categories.map((category) => `<span class="job-tag">${escapeHtml(category)}</span>`).join('')}</div>
      <div class="job-meta">
        <span class="meta-strong">⌖ ${escapeHtml(displayRegion(job))}</span>
        <span><i class="meta-dot"></i>${escapeHtml(experience)}</span>
        <span><i class="meta-dot"></i>${escapeHtml(employment)}${arrangement ? ` · ${escapeHtml(arrangement)}` : ''}</span>
        <span><i class="meta-dot"></i>${escapeHtml(postedText(job))}</span>
      </div>
      <div class="job-bottom">
        <div class="job-skills">${skills.length ? `<strong>Skills:</strong> ${skills.map(escapeHtml).join(' · ')}` : '<strong>Skills:</strong> not specified in source'}<br><span>Source checked ${escapeHtml(checked || 'date unavailable')}</span></div>
        <div class="job-actions"><button class="details-toggle" type="button" aria-expanded="false" aria-controls="${escapeHtml(detailsId)}">View JD / details ↓</button><a class="apply-link" href="${escapeHtml(sourceUrl)}" target="_blank" rel="noopener noreferrer">Original listing ↗</a></div>
      </div>
      <div class="job-details" id="${escapeHtml(detailsId)}" hidden>${jdBlock(job)}
        <p class="jd-caveat">Publisher date: ${escapeHtml(postedText(job))} · Source checked: ${escapeHtml(checked || 'not recorded')} · First indexed by Transonic: ${escapeHtml(shortDate(job.first_seen_at) || 'not recorded')}.</p>
      </div>
    </article>`;
  }

  function renderJobs() {
    const jobs = filteredJobs();
    $('#visible-count').textContent = jobs.length;
    $('#results-description').textContent = `Showing ${jobs.length} of ${state.jobs.length} indexed openings`;
    $('#results-source-note').textContent = `${jobs.filter((job) => sourceKind(job) === 'employer').length} employer source · ${jobs.filter((job) => sourceKind(job) === 'external').length} external discovery`;
    $('#job-list').innerHTML = jobs.map(renderJob).join('');
    $('#empty-state').classList.toggle('hidden', jobs.length > 0);
    $('#job-list').classList.toggle('hidden', jobs.length === 0);
  }

  function renderBars() {
    const counts = new Map();
    state.jobs.forEach((job) => (job.categories || []).forEach((category) => counts.set(category, (counts.get(category) || 0) + 1)));
    const rows = [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 7);
    const max = Math.max(1, ...rows.map((row) => row[1]));
    $('#discipline-bars').innerHTML = rows.map(([name, count]) => `<div class="bar-row"><span class="bar-row-name">${escapeHtml(name)}</span><b class="bar-row-count">${count}</b><div class="bar-track"><div class="bar-fill" style="width:${Math.round(count / max * 100)}%"></div></div></div>`).join('');
  }

  function renderSkills() {
    const counts = new Map();
    state.jobs.forEach((job) => (job.skills || []).forEach((skill) => counts.set(skill, (counts.get(skill) || 0) + 1)));
    const rows = [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, 12);
    $('#skill-cloud').innerHTML = rows.map(([name, count]) => `<span class="skill-pill">${escapeHtml(name)}<b>${count}</b></span>`).join('');
  }

  function renderRegions() {
    const counts = new Map();
    state.jobs.forEach((job) => {
      const region = displayRegion(job);
      counts.set(region, (counts.get(region) || 0) + 1);
    });
    const rows = [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    $('#region-list').innerHTML = rows.map(([name, count]) => `<div class="region-row"><span>${escapeHtml(name)}</span><b>${count} ${count === 1 ? 'role' : 'roles'}</b></div>`).join('');
  }

  function renderInsights() {
    renderBars();
    renderSkills();
    renderRegions();
    const note = state.summary.trend && state.summary.trend.note;
    $('#trend-note p').textContent = note || 'Initial baseline. Hiring movement will be shown only after repeated daily snapshots are available.';
    const noteEl = state.summary.snapshot_note || state.summary.methodology;
    if (noteEl) $('#snapshot-note').textContent = `${noteEl} Always check the employer source before applying.`;
  }

  function syncControls() {
    $('#search-input').value = state.filters.query;
    $('#discipline-filter').value = state.filters.discipline;
    $('#region-filter').value = state.filters.region;
    $('#company-filter').value = state.filters.company;
    $('#sort-filter').value = state.filters.sort;
    document.querySelectorAll('.quick-filter').forEach((button) => {
      const selected = button.dataset.quick === state.filters.quick;
      button.classList.toggle('selected', selected);
      button.setAttribute('aria-pressed', String(selected));
    });
  }

  function resetFilters() {
    state.filters = { query: '', discipline: '', region: '', company: '', quick: 'all', sort: 'recent' };
    syncControls();
    renderCompanies();
    renderJobs();
  }

  function bindEvents() {
    $('#search-input').addEventListener('input', (event) => { state.filters.query = event.target.value; renderJobs(); });
    $('#discipline-filter').addEventListener('change', (event) => { state.filters.discipline = event.target.value; renderJobs(); });
    $('#region-filter').addEventListener('change', (event) => { state.filters.region = event.target.value; renderJobs(); });
    $('#company-filter').addEventListener('change', (event) => { state.filters.company = event.target.value; renderCompanies(); renderJobs(); });
    $('#sort-filter').addEventListener('change', (event) => { state.filters.sort = event.target.value; renderJobs(); });
    $('#clear-filters').addEventListener('click', resetFilters);
    $('#reset-empty').addEventListener('click', resetFilters);
    $('#company-rail').addEventListener('click', (event) => {
      const button = event.target.closest('[data-company]');
      if (!button) return;
      state.filters.company = state.filters.company === button.dataset.company ? '' : button.dataset.company;
      syncControls();
      renderCompanies();
      renderJobs();
      $('#openings').scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    document.querySelectorAll('.quick-filter').forEach((button) => button.addEventListener('click', () => {
      state.filters.quick = button.dataset.quick;
      syncControls();
      renderJobs();
    }));
    $('#job-list').addEventListener('click', (event) => {
      const button = event.target.closest('.details-toggle');
      if (!button) return;
      const details = document.getElementById(button.getAttribute('aria-controls'));
      if (!details) return;
      const opening = details.hidden;
      details.hidden = !opening;
      button.setAttribute('aria-expanded', String(opening));
      button.textContent = opening ? 'Hide details ↑' : 'View JD / details ↓';
    });
  }

  async function loadJson(path) {
    const response = await fetch(path, { cache: 'no-store' });
    if (!response.ok) throw new Error(`Could not load ${path}: ${response.status}`);
    return response.json();
  }

  async function init() {
    try {
      const [jobsData, companiesData, summaryData] = await Promise.all([
        loadJson('data/jobs.json'), loadJson('data/companies.json'), loadJson('data/summary.json')
      ]);
      state.jobs = Array.isArray(jobsData.jobs) ? jobsData.jobs : [];
      state.companies = Array.isArray(companiesData.companies) ? companiesData.companies : [];
      state.summary = summaryData || {};
      if (!state.jobs.length) throw new Error('The index contains no listings.');
      populateFilters();
      renderMetrics();
      renderCompanies();
      renderInsights();
      renderJobs();
      bindEvents();
    } catch (error) {
      $('#job-list').innerHTML = `<div class="loading-state">The Transonic data files could not be loaded. Open this site through a local web server or GitHub Pages rather than directly as a file.<br><small>${escapeHtml(error.message)}</small></div>`;
      $('#metric-roles').textContent = '—';
    }
  }

  document.addEventListener('DOMContentLoaded', init);
})();
